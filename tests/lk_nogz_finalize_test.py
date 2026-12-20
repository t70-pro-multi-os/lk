#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Execute LK's real final GZ gate on the ARM64 build, without issuing HVC."""
import argparse
from pathlib import Path
import struct
import subprocess

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import (
    UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP, UC_ARM64_REG_X0,
)

BASE = 0xFFFF000050F00000
STACK = 0x70000000
STOP = 0x70008000
NO_GZ = 0x4E6F475A

def run(image, symbols, flags, marker, expected_hvc):
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(BASE, 0x400000)
    uc.mem_write(BASE, image)
    uc.mem_map(STACK, 0x10000)
    uc.mem_write(symbols["d_0bc0a8"], struct.pack("<I", flags))
    uc.mem_write(symbols["d_0bc0a8"] + 0x60, struct.pack("<I", marker))
    uc.reg_write(UC_ARM64_REG_SP, STACK + 0xff00)
    uc.reg_write(UC_ARM64_REG_LR, STOP)
    trace = []
    def code(emu, pc, _size, _extra):
        if pc == symbols["f_019d58"]:
            assert struct.unpack("<I", emu.mem_read(pc, 4))[0] == 0xd4000002
            trace.append("GZ HVC")
            emu.emu_stop()
            return
        for fn, result in (("f_01e4bc",1),("f_01e59c",BASE+0x1000),("f_06a6d4",0x50f01000)):
            if pc == symbols[fn]:
                emu.reg_write(UC_ARM64_REG_X0,result)
                emu.reg_write(UC_ARM64_REG_PC,emu.reg_read(UC_ARM64_REG_LR))
                return
    uc.hook_add(UC_HOOK_CODE,code)
    uc.emu_start(symbols["f_01ec70"], STOP, count=2000)
    assert bool(trace) == expected_hvc, (flags, marker, trace)
    if not expected_hvc:
        assert uc.reg_read(UC_ARM64_REG_PC) == STOP
    print(f"GZ_INFO={flags:#x} marker={marker:#010x}: {'existing HVC' if trace else 'returned to normal boot handoff'}")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf",type=Path)
    parser.add_argument("image",type=Path)
    args=parser.parse_args()
    entries=subprocess.check_output(["aarch64-linux-gnu-nm",str(args.elf)],text=True)
    symbols={a[2]:int(a[0],16) for l in entries.splitlines() if len(a:=l.split())==3}
    for case in ((1,NO_GZ,False),(2,NO_GZ,True),(1,0,True),(0,NO_GZ,True)):
        run(args.image.read_bytes(),symbols,*case)

if __name__=="__main__":
    main()
