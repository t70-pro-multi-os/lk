#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run the patched bl2_ext's gz load routine (bl2/gz_psci.S at 0x380, called
from 0x15a98) in Unicorn and check what it leaves in the load buffer.

    bl2_gz_test.py PATCHED_BL2_EXT STOCK_GZ_IMG

STOCK_GZ_IMG is Firmware/gz.img of the G3D1 V1.08 package. The routine runs
from the patched bl2_ext bytes; load_partition (0x60a14) is a stub that copies
the gz image (or another payload) into the buffer and returns a chosen
result, and the log call (0x5d898) records its format string. The result
must equal the gz-psci-context patch of Mu-Silicium (payload SHA-256 below)
when the loaded image is the stock gz, and leave the buffer exactly as
loaded otherwise.
"""
import hashlib
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn.arm64_const import UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_X0, UC_ARM64_REG_X1, \
    UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X19, UC_ARM64_REG_X30

GZ_SHA256 = "7fe3c74e7ef689660b703760a8d0cd8109b75cb93b29d6ff897e367e6d1f9148"
GZ_PAYLOAD = 0x263710
STOCK_PAYLOAD_SHA256 = "4134f188b5185ba399a962383ac91cb4126eb6c4fef13ea90740ff42dd57b085"
FIXED_PAYLOAD_SHA256 = "6198f19af665d4e2ab6098e031a8c2ab525403f6c7e35fca187426cc1d92b4ff"

CALL, ROUTINE, LOAD_PARTITION, PRINTF = 0x15a98, 0x380, 0x60a14, 0x5d898
SRC = 0x1000000      # what the load stub copies
BUF = 0x2000000      # the load buffer
NAMES = 0x3000000
RECORD = 0x3001000
STACK = 0x3100000
DONE = 0x3002000


def movz_movk(reg, value):
    words = [0xd2800000 | ((value & 0xffff) << 5) | reg]
    for shift in (16, 32, 48):
        part = (value >> shift) & 0xffff
        if part:
            words.append(0xf2800000 | ((shift // 16) << 21) | (part << 5) | reg)
    return words


def load_stub(length, result):
    # memcpy(x2, SRC, length) when x3 >= length; w0 = result; ret
    w = movz_movk(9, SRC) + movz_movk(10, length)
    w += [0xeb0a007f,                 # cmp  x3, x10
          0x540000c3,                 # b.lo +24 (skip the copy)
          0xb40000aa,                 # cbz  x10, +20
          0xf840852b,                 # ldr  x11, [x9], #8
          0xf800844b,                 # str  x11, [x2], #8
          0xd100214a,                 # sub  x10, x10, #8
          0x17fffffc]                 # b    -16 (cbz)
    w += movz_movk(0, result & 0xffffffff) + [0xd65f03c0]
    return w


def run(bl2, payload, image_name, size, result):
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(0, 0x100000)
    mu.mem_write(0, bl2)
    mu.mem_map(SRC, 0x400000)
    mu.mem_write(SRC, payload)
    mu.mem_map(BUF, 0x400000)
    mu.mem_write(BUF, b"\xa5" * 0x400000)
    mu.mem_map(NAMES, 0x200000)
    mu.mem_write(NAMES, b"gz\0\0" + image_name + b"\0")
    stub = load_stub((len(payload) + 7) & ~7, result)
    mu.mem_write(LOAD_PARTITION, struct.pack(f"<{len(stub)}I", *stub))
    log = movz_movk(9, RECORD) + [0xf9400128, 0x9100212a, 0xf8287940,  # ldr x8,[x9]; add x10,x9,#8; str x0,[x10,x8,lsl#3]
                                  0x91000508, 0xf9000128, 0xd65f03c0]   # add x8,x8,#1; str x8,[x9]; ret
    mu.mem_write(PRINTF, struct.pack(f"<{len(log)}I", *log))
    mu.mem_write(DONE, struct.pack("<I", 0x14000000))
    mu.reg_write(UC_ARM64_REG_X0, NAMES)
    mu.reg_write(UC_ARM64_REG_X1, NAMES + 4)
    mu.reg_write(UC_ARM64_REG_X2, BUF)
    mu.reg_write(UC_ARM64_REG_X3, size)
    mu.reg_write(UC_ARM64_REG_X19, 0x1919191919191919)
    mu.reg_write(UC_ARM64_REG_SP, STACK)
    mu.reg_write(UC_ARM64_REG_X30, DONE)
    # Enter the way gz_part_load_image does: through its (patched) call, and
    # stop where the routine returns to (the stock tbnz after the call).
    mu.emu_start(CALL, CALL + 4, timeout=30_000_000)
    assert mu.reg_read(UC_ARM64_REG_PC) == CALL + 4
    count = struct.unpack("<Q", bytes(mu.mem_read(RECORD, 8)))[0]
    messages = []
    for i in range(count):
        at = struct.unpack("<Q", bytes(mu.mem_read(RECORD + 8 + 8 * i, 8)))[0]
        messages.append(bytes(mu.mem_read(at, 80)).split(b"\0")[0].decode())
    return {
        "buffer": bytes(mu.mem_read(BUF, len(payload))),
        "after": bytes(mu.mem_read(BUF + len(payload), 64)),
        "x0": mu.reg_read(UC_ARM64_REG_X0) & 0xffffffff,
        "x19": mu.reg_read(UC_ARM64_REG_X19),
        "sp": mu.reg_read(UC_ARM64_REG_SP),
        "messages": messages,
    }


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    bl2 = Path(sys.argv[1]).read_bytes()
    image = Path(sys.argv[2]).read_bytes()
    if hashlib.sha256(image).hexdigest() != GZ_SHA256:
        sys.exit("not the G3D1 V1.08 gz.img")
    stock = image[0x200:0x200 + GZ_PAYLOAD]
    assert hashlib.sha256(stock).hexdigest() == STOCK_PAYLOAD_SHA256
    checks = 0

    def check(condition, text):
        nonlocal checks
        checks += 1
        if not condition:
            sys.exit("FAIL: " + text)

    check(struct.unpack_from("<I", bl2, CALL)[0] == 0x94000000 | (((ROUTINE - CALL) // 4) & 0x3ffffff),
          "0x15a98 calls the routine")

    big = 0x2a00000 - 0x2000000
    r = run(bl2, stock, b"gz", big, 0)
    check(hashlib.sha256(r["buffer"]).hexdigest() == FIXED_PAYLOAD_SHA256, "stock gz: buffer = the fixed gz")
    check(r["x0"] == 0, "stock gz: load result returned")
    check(r["messages"] == ["t70: gz psci patched (context_id kept)\n"], f"stock gz: log {r['messages']}")
    check(r["x19"] == 0x1919191919191919 and r["sp"] == STACK, "callee-saved registers and stack kept")
    check(r["after"] == b"\xa5" * 64, "nothing written past the image")

    r = run(bl2, stock, b"gz", big, 0x263710)
    check(hashlib.sha256(r["buffer"]).hexdigest() == FIXED_PAYLOAD_SHA256 and r["x0"] == 0x263710,
          "positive load result: patched, result returned")

    for name in (b"mkp_service", b"unmap2", b"gzx", b"g"):
        r = run(bl2, stock, name, big, 0)
        check(r["buffer"] == stock and r["messages"] == [], f"image {name}: left as loaded, no log")

    r = run(bl2, stock, b"gz", big, -5)
    check(r["buffer"] == stock and r["x0"] == 0xfffffffb and r["messages"] == [],
          "failed load: result -5 returned, buffer untouched")

    r = run(bl2, stock, b"gz", GZ_PAYLOAD - 8, 0)
    check(r["messages"] == ["t70: gz psci left as loaded (not the V1.08 gz)\n"], "small buffer: left, logged")

    for offset in (0x49728, 0x47588, 0x1c84, 0x47684):
        other = bytearray(stock)
        other[offset] ^= 1
        r = run(bl2, bytes(other), b"gz", big, 0)
        check(r["buffer"] == bytes(other) and r["messages"] == ["t70: gz psci left as loaded (not the V1.08 gz)\n"],
              f"gz with {offset:#x} changed: left as loaded")
    other = bytearray(stock)
    other[0x6efff] = 1
    r = run(bl2, bytes(other), b"gz", big, 0)
    check(r["buffer"] == bytes(other), "gz with non-empty padding: left as loaded")
    print(f"bl2_gz_test: {checks} checks passed")


if __name__ == "__main__":
    main()
