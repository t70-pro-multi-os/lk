#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline EL2 contract check for exact Teclast T70 Pro G3D1 V1.08 firmware.

Run in the ARM64 analysis environment with Unicorn and UnRAR:
    python3 -B tests/bl2_el2_handoff_test.py /path/to/stock-V1.08.rar

No firmware image is emitted or written. This verifies native NoGZ setup
and BL31's entry descriptor, not real bring-up, signing acceptance,
memory protection/DMA policy, resume, or Hyper-V itself.
"""
import argparse
import hashlib
import json
import pathlib
import struct
import subprocess
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import *
sys_root = pathlib.Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(sys_root / "tools"))
from lk_img import parts

if not __debug__:
 raise SystemExit("Run without python -O: assertions are part of the verifier.")
cli=argparse.ArgumentParser(description=__doc__.splitlines()[0])
cli.add_argument("archive", type=pathlib.Path)
args=cli.parse_args()
rom=args.archive.resolve(strict=True)
def member(name):
 return subprocess.check_output(["unrar","p","-inul",str(rom),"Firmware/"+name])
stock_lk=member("lk.img")
stock_parts=list(parts(stock_lk))
bl2,=(p["payload"] for p in stock_parts if p["name"]=="bl2_ext")
tee=member("tee.img")
atf=tee[0x200:0x30258]
sha=lambda b:hashlib.sha256(b).hexdigest()
assert sha(bl2)=="340da9b31b680a2c7671e9d3e5c741f6f9a557a22d4a174157cd6e742596251f"
assert sha(atf)=="aef336a779622d82224da174b7772aef673c7bb1747d15952e5616b1cedfe8d5"
assert struct.unpack_from("<QII",atf,0x2c000)==(0x48204df0,0x82000115,0xc2000115)
call=0x1541c
def bl(off,target):
 assert not (target-off)&3
 return struct.pack("<I",0x94000000|(((target-off)//4)&0x3ffffff))
assert bl2[call:call+4]==bl(call,0x15280)
candidate=bl2[:call]+bl(call,0x14c14)+bl2[call+4:]
assert candidate[:call]==bl2[:call] and candidate[call+4:]==bl2[call+4:]
B=0x10000000
A=0x48200000
STACK=0x60000000
RETURN=0x60008000
ENTRY=0x40000000
DTB=0x47C80000  # Stock reserved DTB window; 0x44000000 is the FD destination.
# Test only the EL2 entry contract. Leave cold-boot peripherals outside the
# emulator; see the explicit hardware-leaf stubs below.
def vm(base, image):
 u=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
 u.mem_map(base,0x100000)
 u.mem_write(base,image)
 u.mem_map(STACK,0x10000)
 u.reg_write(UC_ARM64_REG_SP,STACK+0xff00)
 return u
def get(u,addr,n=8):
 return int.from_bytes(u.mem_read(addr,n),"little")
def put(u,addr,num,n=8):
 u.mem_write(addr,num.to_bytes(n,"little"))
def ret(u):
 u.reg_write(UC_ARM64_REG_PC,u.reg_read(UC_ARM64_REG_LR))
b=vm(B,candidate)
def bl2_hook(u,pc,size,user):
 if pc==B+0x5c16c:
  p=u.reg_read(UC_ARM64_REG_X0)
  v=u.reg_read(UC_ARM64_REG_X1)
  n=u.reg_read(UC_ARM64_REG_X2)
  assert (p,v,n)==(B+0x959c0,0,0x248)
  u.mem_write(p,bytes(n))
  ret(u)
b.hook_add(UC_HOOK_CODE,bl2_hook)
b.emu_start(B+call,B+call+4,count=500)
assert b.reg_read(UC_ARM64_REG_PC)==B+call+4
nogz_flag=get(b,B+0x959c0,4)
assert nogz_flag==1 and get(b,B+0x95a20,4)==0x4e6f475a
def dispatch(flag,has_el2):
 u=vm(A,atf)
 arg=STACK+0x100
 scratch=STACK+0x200
 put(u,arg,flag,4)
 u.reg_write(UC_ARM64_REG_X0,arg)
 u.reg_write(UC_ARM64_REG_LR,RETURN)
 u.emu_start(A+0xa678,RETURN,count=140)
 assert get(u,A+0x2ffb4,4)==flag
 seen=[]
 def atf_hook(m,pc,size,user):
  if pc==A+0x48b0:
   m.reg_write(UC_ARM64_REG_X8,0x100 if has_el2 else 0)
   m.reg_write(UC_ARM64_REG_PC,pc+4)
  if pc==A+0x5a48:
   desc=m.reg_read(UC_ARM64_REG_X0)
   seen.append((get(m,desc+0x10,4),get(m,desc+0x18),get(m,desc+0x20)))
   m.emu_stop()
  if pc==A+0xf6b0:
   ret(m)
  if pc==A+0xf0c8:
   m.emu_stop()
 for reg,value in [(UC_ARM64_REG_X0,0xc2000115),(UC_ARM64_REG_X1,ENTRY),(UC_ARM64_REG_X2,DTB),(UC_ARM64_REG_X3,1),(UC_ARM64_REG_X5,scratch),(UC_ARM64_REG_LR,RETURN)]:
  u.reg_write(reg,value)
 u.hook_add(UC_HOOK_CODE,atf_hook)
 u.emu_start(A+0x4df0,RETURN,count=500)
 return seen
results={"unmodified_gz_enabled":dispatch(2,True),"native_nogz_el2":dispatch(nogz_flag,True),"nogz_without_el2_feature":dispatch(nogz_flag,False)}
assert results=={"unmodified_gz_enabled":[],"native_nogz_el2":[(0x3c9,ENTRY,DTB)],"nogz_without_el2_feature":[(0x3c5,ENTRY,DTB)]},results
print(json.dumps({"virtual_only":True,"changed_bytes":sum(a!=b for a,b in zip(candidate,bl2)),"cases":{k:[[hex(x) for x in row] for row in vs] for k,vs in results.items()}},indent=2))
