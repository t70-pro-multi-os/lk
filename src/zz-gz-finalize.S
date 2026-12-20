// SPDX-License-Identifier: GPL-3.0-or-later
// Leave the stock final export untouched except for explicit NoGZ boots.
.section .text.t70_gz_finalize, "ax", %progbits
.global t70_gz_finalize
.type t70_gz_finalize, %function
t70_gz_finalize:
    adrp x9, d_0bc0a8
    add  x9, x9, :lo12:d_0bc0a8
    ldr  w10, [x9]
    cmp  w10, #1
    b.ne L_01eb4c
    ldr  w9, [x9, #0x60]
    movz w10, #0x475a
    movk w10, #0x4e6f, lsl #16
    cmp  w9, w10
    b.ne L_01eb4c
    ret
.size t70_gz_finalize, . - t70_gz_finalize
