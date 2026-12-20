#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build an experimental EL2 LK image from the verified T70 LK menu baseline.

This changes one existing BL2 call from the loader's GZ initialization to
its native NoGZ setup, leaving the LK menu and the rest of the image intact.
It does not resign any container, change signature checks, or write a device.
"""
import argparse
import hashlib
import pathlib
import struct
from lk_img import parts

BASE_SHA = "d4f3ec38c0f3ad76cc0aa537e3f33e94586686e1369e72395ad33dc9a13919ed"
BL2_SHA = "340da9b31b680a2c7671e9d3e5c741f6f9a557a22d4a174157cd6e742596251f"
CALL, GZ_INIT, NO_GZ_INIT = 0x1541C, 0x15280, 0x14C14

def sha(data):
    return hashlib.sha256(data).hexdigest()

def bl(at, dest):
    delta = dest - at
    if delta % 4 or not -(1 << 27) <= delta < (1 << 27):
        raise ValueError("Unencodable AArch64 BL")
    return struct.pack("<I", 0x94000000 | ((delta // 4) & 0x3FFFFFF))

def trial(base):
    if sha(base) != BASE_SHA:
        raise ValueError("Expected exact T70 G3D1 LK menu watchdog-handoff image")
    old = list(parts(base))
    bl2, = (p for p in old if p["name"] == "bl2_ext")
    if sha(bl2["payload"]) != BL2_SHA or bl2["payload"][CALL:CALL+4] != bl(CALL, GZ_INIT):
        raise ValueError("Unexpected stock BL2 or modified call")
    at = bl2["offset"] + len(bl2["header"]) + CALL
    image = base[:at] + bl(CALL, NO_GZ_INIT) + base[at+4:]
    new = list(parts(image))
    if len(old) != len(new):
        raise ValueError("Part count changed")
    for a, b in zip(old, new, strict=True):
        if a["header"] != b["header"] or a["offset"] != b["offset"]:
            raise ValueError("Part metadata changed")
        if a["name"] != "bl2_ext" and a != b:
            raise ValueError("Other component changed: " + a["name"])
    changed = [i for i,(a,b) in enumerate(zip(base,image,strict=True)) if a != b]
    if len(changed) != 2 or any(not at <= i < at+4 for i in changed):
        raise ValueError("Unexpected image delta")
    return image

def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("baseline", type=pathlib.Path)
    parser.add_argument("output", type=pathlib.Path)
    args=parser.parse_args()
    image=trial(args.baseline.read_bytes())
    if args.output.exists():
        if args.output.read_bytes() != image:
            raise SystemExit("Output exists with different bytes; not replacing it")
    else:
        with args.output.open("xb") as output:
            output.write(image)
    print(f"{len(image)} bytes sha256 {sha(image)}")
    print("LK menu, certificate bytes and every other component were preserved; no signing or device verification.")

if __name__ == "__main__":
    main()
