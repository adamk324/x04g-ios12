// Loader shim for the MT8167 kernel on the Xiaomi Mi Smart Clock (X04G).
//
// The clock's LK (Little Kernel), on the 64N2 path, decompresses our gzip'd blob
// to 0x40080000 and jumps here in AArch64, non-secure. ATF (EL3) has already put
// the GIC interrupts in the normal-world group, so -- unlike the QEMU shim
// (stub_virt.S) -- we touch no GIC. We disable the watchdog (so an early kernel
// hang holds the screen instead of resetting), drop to EL1, and enter XNU with
// x0 = boot_args.
//
// With no serial on the clock, the panel is our only output. We paint it a solid
// colour that encodes the exception level LK handed us -- EL3 red, EL2 green,
// EL1 blue -- just before entering XNU. A successful boot overwrites it with the
// XNU console; a held colour means the kernel stalled before its console, and
// names the entry EL (EL1 would mean the physical timer was never enabled here).
//
// Position-independent. The last 16 bytes are patched by the image builder:
//   .quad boot_args_pa
//   .quad entry_pa

#define BLOB	0x40080000		// where LK puts this image
#define FB	0x7f2c0000		// LK framebuffer (atag,videolfb on the clock)
#define FB_PX	(480 * 800)		// a8r8g8b8, measured on the device
#define WDT	0x10007000		// MTK toprgu watchdog WDT_MODE
#define WDT_DIS	0x22000000		// key 0x22, enable bit clear -> disabled

	.section .text
	.global _start
_start:
	msr	daifset, #0xf

	// Disable the watchdog so an early hang holds the screen for a photo.
	ldr	x0, =WDT
	movz	w1, #(WDT_DIS >> 16), lsl #16
	str	w1, [x0]
	dsb	sy

	mrs	x22, CurrentEL			// remember the entry EL across the drop
	lsr	x22, x22, #2
	ldr	x20, ba
	ldr	x21, entry

	// XNU's start.s reads boot_args and builds its page tables with caches off,
	// then turns them on. Write back and drop whatever LK left in the caches for
	// the image, 1 MiB past boot_args (the page tables), and the panel.
	ldr	x0, =BLOB
	add	x1, x20, #0x100000
	bl	flush
	ldr	x0, =FB
	add	x1, x0, #(FB_PX * 4) & 0xfff000
	bl	flush
	ic	iallu
	dsb	sy
	isb

	cmp	x22, #3
	b.eq	at_el3
	cmp	x22, #2
	b.eq	at_el2
	b	at_el1

at_el3:
	// Not expected with 64N2. Drop to EL2 non-secure; no GIC group setup.
	mov	x2, #0x401			// SCR_EL3: RW=1, NS=1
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
	ldr	x2, =0x30d00800			// SCTLR_EL1: MMU and caches off
	msr	sctlr_el1, x2
	mov	x2, #0x3c5			// EL1h, exceptions masked
	msr	spsr_el2, x2
	adr	x2, at_el1
	msr	elr_el2, x2
	isb
	eret

at_el1:
	// Paint the panel with the entry-EL colour (held, since the watchdog is off).
	movz	w3, #0xff00, lsl #16		// EL2 -> green 0xff00ff00
	movk	w3, #0xff00
	cmp	x22, #3
	b.ne	1f
	movz	w3, #0xffff, lsl #16		// EL3 -> red   0xffff0000
	b	paint
1:	cmp	x22, #2
	b.eq	paint
	movz	w3, #0xff00, lsl #16		// EL1 -> blue  0xff0000ff
	movk	w3, #0x00ff
paint:
	ldr	x0, =FB
	mov	w1, #(FB_PX & 0xffff)
	movk	w1, #(FB_PX >> 16), lsl #16
2:	str	w3, [x0], #4
	subs	w1, w1, #1
	b.ne	2b
	dsb	sy

	mov	x0, x20
	br	x21

// Clean and invalidate [x0, x1) by address, to memory. 64-byte lines.
flush:
	dc	civac, x0
	add	x0, x0, #64
	cmp	x0, x1
	b.lo	flush
	dsb	sy
	ret

	.ltorg
	.align 3
ba:	.quad	0
entry:	.quad	0
