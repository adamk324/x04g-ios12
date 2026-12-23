// Loader shim for the MT8167 kernel on the Xiaomi Mi Smart Clock (X04G).
//
// The clock's LK (Little Kernel) decompresses our gzip'd blob to 0x40080000 and
// jumps here in AArch64, non-secure, normally at EL2 (the boot image cmdline
// says bootopt=...,64N2). ATF (EL3) has already put the GIC interrupts in the
// normal-world group, so -- unlike the QEMU shim (stub_virt.S) -- we touch no
// GIC here. We paint the panel first, so a dead shim can be told from a black
// screen, then drop to EL1 and enter XNU with x0 = boot_args.
//
// Position-independent: every constant is loaded PC-relative, so the image
// builder can place this anywhere. The last 16 bytes are patched by
// tools/xnu4903_image.py / tools/mk_x04g_boot.py:
//   .quad boot_args_pa
//   .quad entry_pa

#define FB	0x7f2c0000		// LK framebuffer (atag,videolfb on the clock)
#define FB_PX	(480 * 800)		// a8r8g8b8, measured on the device

	.section .text
	.global _start
_start:
	msr	daifset, #0xf

	// Fill the panel with green: proof the shim ran, before XNU draws over it.
	ldr	x0, =FB
	mov	w1, #(FB_PX & 0xffff)
	movk	w1, #(FB_PX >> 16), lsl #16
	movz	w2, #0xff00, lsl #16		// a8r8g8b8: A=ff G=ff -> green
	movk	w2, #0xff00
1:	str	w2, [x0], #4
	subs	w1, w1, #1
	b.ne	1b
	dsb	sy

	ldr	x20, ba
	ldr	x21, entry
	mrs	x2, CurrentEL
	lsr	x2, x2, #2
	cmp	x2, #3
	b.eq	at_el3
	cmp	x2, #2
	b.eq	at_el2
	b	at_el1

at_el3:
	// Not expected with 64N2, but drop cleanly if LK hands us EL3. We do no
	// GIC group setup, so interrupts would not reach EL1 -- but at least XNU
	// runs and can report. SCR_EL3: RW=1 (EL2 AArch64), NS=1 (non-secure).
	mov	x2, #0x401
	msr	scr_el3, x2
	msr	cptr_el3, xzr
	mov	x2, #0x3c9			// EL2h, exceptions masked
	msr	spsr_el3, x2
	adr	x2, at_el2
	msr	elr_el3, x2
	isb
	eret

at_el2:
	mov	x2, #3				// CNTHCTL_EL2: EL1 may use the physical timer
	msr	cnthctl_el2, x2
	msr	cntvoff_el2, xzr
	mov	x2, #0x33ff			// CPTR_EL2: no traps
	msr	cptr_el2, x2
	mov	x2, #(1 << 31)			// HCR_EL2.RW: EL1 is AArch64
	msr	hcr_el2, x2
	mov	x2, #0x3c5			// EL1h, exceptions masked
	msr	spsr_el2, x2
	adr	x2, at_el1
	msr	elr_el2, x2
	isb
	eret

at_el1:
	mov	x0, x20
	br	x21

	.ltorg
	.align 3
ba:	.quad	0
entry:	.quad	0
