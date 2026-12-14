# SPDX-License-Identifier: GPL-3.0-or-later
# Build a T70 Pro lk.img from your own stock lk.img (Teclast G3D1 V1.08).
#
#   make STOCK_LK_IMG=/path/to/lk.img          -> out/lk.img (stock lk + our code)
#   make check STOCK_LK_IMG=/path/to/lk.img    -> the generated source rebuilds the stock lk
#   make relocheck STOCK_LK_IMG=...            -> every stock reference in out/lk.img is intact
#   make OUT=out/diag DIAG=1 STOCK_LK_IMG=...  -> diagnostic build: two lines of stock console text
#                                                 and a record in misc (src/diag.c, tools/lk_diag.py)
#
# No MediaTek code is stored here: tools/lk_disasm.py turns the stock payload
# into source under out/ at build time.
STOCK_LK_IMG ?=
OUT ?= out
PYTHON ?= python3
EXTRA := $(sort $(wildcard src/*.c src/*.S))
DIAG ?= 0
XCFLAGS := $(if $(filter 1,$(DIAG)),-DT70_DIAG)

all: $(OUT)/lk.img

$(OUT)/stock/parts.json: $(STOCK_LK_IMG) tools/lk_img.py
	@test -n "$(STOCK_LK_IMG)" || { echo "set STOCK_LK_IMG to the stock lk.img (sha256 18f56d90...0846)"; exit 1; }
	$(PYTHON) tools/lk_img.py split $(STOCK_LK_IMG) $(OUT)/stock

$(OUT)/gen/lk.ld: $(OUT)/stock/parts.json tools/lk_disasm.py names.txt hooks.txt
	$(PYTHON) tools/lk_disasm.py $(OUT)/stock/00-lk.bin $(OUT)/gen --names names.txt --hooks hooks.txt >/dev/null

$(OUT)/lk.bin: $(OUT)/gen/lk.ld $(EXTRA) $(wildcard src/*.h) build.mk
	$(MAKE) -f build.mk SRC=$(OUT)/gen OUT=$(OUT)/build STOCK_LAYOUT=0 EXTRA="$(EXTRA)" XCFLAGS="$(XCFLAGS)"
	cp $(OUT)/build/lk.bin $@

# bl2_ext: load GenieZone with the PSCI context_id fix (bl2/gz_psci.S at 0x380,
# called from gz_part_load_image's load_partition call; tools/bl2_patch.py).
CROSS ?= aarch64-linux-gnu-
$(OUT)/bl2/gz_psci.bin: bl2/gz_psci.S
	@mkdir -p $(dir $@)
	$(CROSS)as -march=armv8-a -o $(OUT)/bl2/gz_psci.o $<
	$(CROSS)ld -nostdlib -static --build-id=none -Ttext=0x380 -e t70_gz_load \
		--defsym load_partition=0x60a14 --defsym lk_printf=0x5d898 \
		-o $(OUT)/bl2/gz_psci.elf $(OUT)/bl2/gz_psci.o
	$(CROSS)objcopy -O binary -j .text $(OUT)/bl2/gz_psci.elf $@

$(OUT)/bl2_ext.bin: $(OUT)/stock/parts.json $(OUT)/bl2/gz_psci.bin tools/bl2_patch.py
	$(PYTHON) tools/bl2_patch.py $(OUT)/stock/03-bl2_ext.bin $(OUT)/bl2/gz_psci.bin $@

$(OUT)/lk.img: $(OUT)/lk.bin $(OUT)/bl2_ext.bin
	$(PYTHON) tools/lk_img.py repack $(STOCK_LK_IMG) $@ lk=$< bl2_ext=$(OUT)/bl2_ext.bin

# The bl2_ext gz routine on the stock gz.img (Firmware/gz.img of the V1.08
# package) in Unicorn.
gztest: $(OUT)/bl2_ext.bin
	@test -n "$(STOCK_GZ_IMG)" || { echo "set STOCK_GZ_IMG to the stock gz.img (sha256 7fe3c74e...9148)"; exit 1; }
	$(PYTHON) tests/bl2_gz_test.py $(OUT)/bl2_ext.bin $(STOCK_GZ_IMG)

check: $(OUT)/stock/parts.json
	$(PYTHON) tools/lk_disasm.py $(OUT)/stock/00-lk.bin $(OUT)/gen-stock >/dev/null
	$(MAKE) -f build.mk SRC=$(OUT)/gen-stock OUT=$(OUT)/build-stock STOCK_LAYOUT=1
	$(PYTHON) tools/lk_compare.py $(OUT)/stock/00-lk.bin $(OUT)/build-stock/lk.bin

relocheck: $(OUT)/lk.bin
	$(PYTHON) tools/lk_relocheck.py $(OUT)/stock/00-lk.bin $(OUT)/gen $(OUT)/build/lk.elf \
		--names names.txt --hooks hooks.txt

# Menu logic on the build host, with the stock lk functions simulated.
HOSTCC ?= cc
test:
	@mkdir -p $(OUT)
	$(HOSTCC) -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -DT70_HOST_TEST -Isrc \
		-o $(OUT)/host_menu_test tests/host_menu_test.c tests/sim_font.c $(filter %.c,$(EXTRA))
	$(OUT)/host_menu_test
	$(HOSTCC) -O1 -g -Wall -Wextra -Werror -fsanitize=address,undefined -DT70_HOST_TEST -DT70_DIAG -Isrc \
		-o $(OUT)/host_menu_test_diag tests/host_menu_test.c tests/sim_font.c $(filter %.c,$(EXTRA))
	$(OUT)/host_menu_test_diag

# Pictures of the screens: the menu code run on the host, drawing into a
# 2240x1400 frame buffer with the font of your stock lk (out/demo/*.png).
demo: $(OUT)/stock/parts.json
	$(HOSTCC) -O2 -Wall -Wextra -Werror -DT70_HOST_TEST -Isrc \
		-o $(OUT)/demo_screen tests/demo_screen.c tests/sim_font.c $(filter %.c,$(EXTRA))
	$(PYTHON) tools/lk_demo.py $(OUT)/stock/00-lk.bin $(OUT)/demo_screen $(OUT)/demo

clean:
	rm -rf $(OUT)

.PHONY: all check relocheck test gztest demo clean
