// SPDX-License-Identifier: GPL-3.0-or-later
// bl2_ext: make the GenieZone hypervisor keep the PSCI context_id.
//
// The stock gz (G3D1 V1.08) handles the host's PSCI CPU_ON, CPU_SUSPEND and
// SYSTEM_SUSPEND itself and starts the core in the OS with x0 = 0 instead of
// the caller's context_id (Arm DEN0022). Linux passes 0 and never reads it;
// Windows takes its per-core start block from x0, so its secondary cores died.
// The fix (Mu-Silicium Platforms/Teclast/t70proPkg/Docs/gz-psci-context.md,
// Tools/gz-psci-context.py) adds the missing store after GenieZone clears the
// target core's register frame: 15 words, 54 bytes changed.
//
// The gz partition stays stock. bl2_ext loads it in gz_part_load_image
// (0x158cc): 0x15a98 `bl load_partition(part, image, buffer, size)`. That call
// comes here: load as before, and when the image is "gz", the load worked and
// every checked word is the stock V1.08 one, patch the loaded copy and push it
// to the point of coherency (GenieZone starts with its MMU off). Anything else
// is left as loaded. The load result is returned unchanged.
//
// Linked at bl2_ext payload offset 0x380 (zero padding between the start
// code's literals and the vector table at 0x800, inside the RX text mapping
// [0, 0x77000)); tools/bl2_patch.py checks and places it.

	.set	EXPECTED_COUNT, 13
	.set	PATCH_COUNT, 15

	.text
	.global	t70_gz_load
t70_gz_load:
	stp	x29, x30, [sp, #-48]!
	mov	x29, sp
	stp	x19, x20, [sp, #16]
	stp	x21, x22, [sp, #32]
	mov	x19, x1			// image name
	mov	x20, x2			// load buffer: gz offset 0 lands here
	mov	x21, x3			// buffer size
	bl	load_partition
	mov	x22, x0
	tbnz	w0, #31, 9f		// load failed: as before

	ldrb	w9, [x19]		// image name "gz"
	cmp	w9, #'g'
	b.ne	9f
	ldrb	w9, [x19, #1]
	cmp	w9, #'z'
	b.ne	9f
	ldrb	w9, [x19, #2]
	cbnz	w9, 9f
	movz	x9, #0x3710		// the gz image is 0x263710 bytes
	movk	x9, #0x26, lsl #16
	cmp	x21, x9
	b.lo	8f

	adr	x10, expected		// every word the patch relies on is stock
	mov	w11, #EXPECTED_COUNT
1:	ldp	w12, w13, [x10], #8
	ldr	w14, [x20, x12]
	cmp	w14, w13
	b.ne	8f
	subs	w11, w11, #1
	b.ne	1b
	movz	x12, #0xe5e4		// the padding the routines go into is empty
	movk	x12, #0x6, lsl #16
	movz	x13, #0xf000
	movk	x13, #0x6, lsl #16
2:	ldr	w14, [x20, x12]
	cbnz	w14, 8f
	add	x12, x12, #4
	cmp	x12, x13
	b.lo	2b

	adr	x10, patch
	mov	w11, #PATCH_COUNT
3:	ldp	w12, w13, [x10], #8
	str	w13, [x20, x12]
	add	x14, x20, x12
	dc	civac, x14
	subs	w11, w11, #1
	b.ne	3b
	dsb	sy
	ic	iallu
	dsb	sy
	isb
	adr	x0, msg_patched
	bl	lk_printf
	b	9f
8:	adr	x0, msg_left
	bl	lk_printf
9:	mov	x0, x22
	ldp	x21, x22, [sp, #32]
	ldp	x19, x20, [sp, #16]
	ldp	x29, x30, [sp], #48
	ret

	.balign	8
// gz offset, stock word
expected:
	.word	0x49720, 0x8b060394	// add  x20, x28, x6        target core's per-cpu block
	.word	0x49724, 0x91400680	// add  x0, x20, #0x1000    its register frame
	.word	0x49728, 0x94008f1d	// bl   memset              CPU_ON clear
	.word	0x4972c, 0xf94037a0	// ldr  x0, [x29, #104]     entry point
	.word	0x49730, 0xf9088280	// str  x0, [x20, #4352]    frame ELR
	.word	0x49788, 0xd2800003	// mov  x3, #0              to the monitor
	.word	0x47524, 0xf9400c3b	// ldr  x27, [x1, #24]      CPU_SUSPEND context_id
	.word	0x47570, 0x914006bc	// add  x28, x21, #0x1000   this core's frame
	.word	0x47584, 0xaa1c03e0	// mov  x0, x28
	.word	0x47588, 0x94009785	// bl   memset              suspend clear
	.word	0x4758c, 0xf90882ba	// str  x26, [x21, #4352]   frame ELR
	.word	0x47684, 0xf940083b	// ldr  x27, [x1, #16]      SYSTEM_SUSPEND context_id
	.word	0x01c84, 0xa8c107e0	// ldp  x0, x1, [sp], #16   guest return loads x0 from frame + 0
expected_end:
	.if	(expected_end - expected) != EXPECTED_COUNT * 8
	.error	"EXPECTED_COUNT does not match the table"
	.endif

// gz offset, new word
patch:
	.word	0x6e600, 0xa9bf7bfd	// stp  x29, x30, [sp, #-16]!
	.word	0x6e604, 0x910003fd	// mov  x29, sp
	.word	0x6e608, 0x97fffb65	// bl   memset
	.word	0x6e60c, 0xf9400ea1	// ldr  x1, [x21, #24]      caller's x3 = context_id
	.word	0x6e610, 0xf9080281	// str  x1, [x20, #4096]    target frame x0
	.word	0x6e614, 0xa8c17bfd	// ldp  x29, x30, [sp], #16
	.word	0x6e618, 0xd65f03c0	// ret
	.word	0x6e620, 0xa9bf7bfd	// stp  x29, x30, [sp, #-16]!
	.word	0x6e624, 0x910003fd	// mov  x29, sp
	.word	0x6e628, 0x97fffb5d	// bl   memset
	.word	0x6e62c, 0xf90802bb	// str  x27, [x21, #4096]   frame x0 = context_id
	.word	0x6e630, 0xa8c17bfd	// ldp  x29, x30, [sp], #16
	.word	0x6e634, 0xd65f03c0	// ret
	.word	0x49728, 0x940093b6	// bl   0x6e600 (CPU_ON)
	.word	0x47588, 0x94009c26	// bl   0x6e620 (CPU_SUSPEND / SYSTEM_SUSPEND)
patch_end:
	.if	(patch_end - patch) != PATCH_COUNT * 8
	.error	"PATCH_COUNT does not match the table"
	.endif

msg_patched:
	.asciz	"t70: gz psci patched (context_id kept)\n"
msg_left:
	.asciz	"t70: gz psci left as loaded (not the V1.08 gz)\n"
	.balign	4
