#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Patch the stock bl2_ext payload so it loads GenieZone with the PSCI
context_id fix (bl2/gz_psci.S).

    bl2_patch.py STOCK_BL2_EXT ROUTINE_BIN OUT_BL2_EXT

STOCK_BL2_EXT is the bl2_ext payload from the stock G3D1 V1.08 lk.img
(tools/lk_img.py split: 03-bl2_ext.bin, checked by SHA-256). ROUTINE_BIN is
bl2/gz_psci.S linked at 0x380 (build.mk). The routine goes into the zero
padding 0x370..0x800 (after the start code's literal pool, before the vector
table, inside the read-only executable mapping [0, 0x77000) the start code
sets up), and the one call gz_part_load_image makes to load_partition
(0x15a98) is pointed at it. Nothing else changes.
"""
import hashlib
import struct
import sys
from pathlib import Path

STOCK_SHA256 = "340da9b31b680a2c7671e9d3e5c741f6f9a557a22d4a174157cd6e742596251f"
ROUTINE = 0x380
PAD_START, PAD_END = 0x370, 0x800
TEXT_END = 0x77000
LOAD_PARTITION = 0x60a14
CALL = 0x15a98

# Stock words around the call site: gz_part_load_image builds the load
# arguments, calls load_partition, and checks its sign.
EXPECTED = {
    0x15a88: 0xf94002e1,  # ldr  x1, [x23]            image name
    0x15a8c: 0xf9400508,  # ldr  x8, [x8, #8]         table offset
    0x15a90: 0xcb080123,  # sub  x3, x9, x8           size
    0x15a94: 0x8b080142,  # add  x2, x10, x8          buffer
    0x15a98: 0x94012bdf,  # bl   load_partition (0x60a14)
    0x15a9c: 0x37f802e0,  # tbnz w0, #31, 0x15af8
    0x15aa0: 0x2a1f03e0,  # mov  w0, wzr
}


def bl(source, target):
    delta = (target - source) // 4
    assert -(1 << 25) <= delta < (1 << 25)
    return 0x94000000 | (delta & 0x3ffffff)


def word(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def patch(stock, routine):
    if hashlib.sha256(stock).hexdigest() != STOCK_SHA256:
        raise SystemExit("not the G3D1 V1.08 bl2_ext payload (sha256 differs)")
    assert EXPECTED[CALL] == bl(CALL, LOAD_PARTITION)
    for offset, value in EXPECTED.items():
        if word(stock, offset) != value:
            raise SystemExit(f"bl2_ext {offset:#x}: {word(stock, offset):#010x}, expected {value:#010x}")
    if any(stock[PAD_START:PAD_END]):
        raise SystemExit("bl2_ext padding 0x370..0x800 is not empty")
    if not routine or len(routine) % 4 or ROUTINE + len(routine) > PAD_END:
        raise SystemExit(f"routine of {len(routine)} bytes does not fit 0x380..0x800")
    assert PAD_END <= TEXT_END
    out = bytearray(stock)
    out[ROUTINE:ROUTINE + len(routine)] = routine
    struct.pack_into("<I", out, CALL, bl(CALL, ROUTINE))
    return bytes(out)


def main(argv):
    if len(argv) != 3:
        sys.exit(__doc__)
    stock = Path(argv[0]).read_bytes()
    routine = Path(argv[1]).read_bytes()
    out = patch(stock, routine)
    Path(argv[2]).write_bytes(out)
    changed = sum(1 for a, b in zip(stock, out) if a != b)
    print(f"{argv[2]}: {len(out):#x} bytes, {changed} bytes changed, sha256 {hashlib.sha256(out).hexdigest()}")


if __name__ == "__main__":
    main(sys.argv[1:])
