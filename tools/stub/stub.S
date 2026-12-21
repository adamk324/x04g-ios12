// QEMU loader stub for XNU 4903 on raspi3b.
// Prints a marker on the PL011 (QEMU's captured serial), then enters XNU with
// x0 = boot_args. The last 16 bytes are patched by tools/xnu4903_image.py:
//   .quad boot_args_pa
//   .quad entry_pa
	.section .text
	.global _start
_start:
	movz	x1, #0x1000		// PL011 base 0x3F201000
	movk	x1, #0x3F20, lsl #16
	mov	w2, #0
	str	w2, [x1, #0x30]
	mov	w2, #26
	str	w2, [x1, #0x24]
	mov	w2, #3
	str	w2, [x1, #0x28]
	mov	w2, #0x70
	str	w2, [x1, #0x2c]
	mov	w2, #0x301
	str	w2, [x1, #0x30]
	adr	x3, msg
1:
	ldrb	w4, [x3], #1
	cbz	w4, 2f
3:
	ldr	w5, [x1, #0x18]
	tst	w5, #0x20
	b.ne	3b
	str	w4, [x1, #0x0]
	b	1b
2:
	ldr	x0, ba
	ldr	x1, entry
	mrs	x2, CurrentEL
	lsr	x2, x2, #2
	cmp	x2, #3
	b.eq	4f
	cmp	x2, #2
	b.eq	5f
	br	x1
4:	// EL3 -> EL2
	mov	x2, #0x401		// SCR_EL3: NS=1, RW=1
	msr	scr_el3, x2
	msr	cptr_el3, xzr
	mov	x2, #0x3c9		// EL2h, DAIF masked
	msr	spsr_el3, x2
	adr	x2, 5f
	msr	elr_el3, x2
	eret
5:	// EL2 -> EL1
	mov	x2, #1
	lsl	x2, x2, #31		// HCR_EL2.RW
	msr	hcr_el2, x2
	mov	x2, #0x3c5
	msr	spsr_el2, x2
	msr	elr_el2, x1
	eret
msg:
	.asciz	"XNU LOADER OK\r\n"
	.align 3
ba:
	.quad	0
entry:
	.quad	0
