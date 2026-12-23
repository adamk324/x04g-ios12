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
#define FB_SIZE	0x700000		// all of LK's framebuffer memory
#ifndef OVL
#define OVL	0x14007000		// display overlay engine (disp_ovl0)
#endif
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
	// the image, 1 MiB past boot_args (the page tables), and the display memory.
	ldr	x0, =BLOB
	add	x1, x20, #0x100000
	bl	flush
	ldr	x0, =FB
	add	x1, x0, #FB_SIZE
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

	// LK shows its own messages on another display layer, on top of ours and
	// blended by alpha. Erase its picture, which makes it transparent. Only
	// read the display's registers: turning the layer off garbled the panel.
	ldr	x0, =OVL
	ldr	w1, [x0, #0x2c]			// OVL_SRC_CON: bit n enables layer n
	ldr	x7, =FB
	ldr	x8, =(FB + FB_PX * 4)		// other pictures are after the panel's
	ldr	x9, =(FB + FB_SIZE)
	mov	w2, #0				// is some layer showing the panel's picture?
	mov	x3, #0				// n, first pass
3:	lsr	w4, w1, w3
	tbz	w4, #0, 4f
	add	x5, x0, x3, lsl #5		// registers of layer n are 0x20 apart
	ldr	w6, [x5, #0xf40]		// OVL_Ln_ADDR
	cmp	x6, x7
	ccmp	x6, x8, #2, hs
	csinc	w2, w2, wzr, hs
4:	add	x3, x3, #1
	cmp	x3, #4
	b.lo	3b
	cbz	w2, 8f				// not the setup we know: touch nothing

	mov	x3, #0				// second pass
5:	lsr	w4, w1, w3
	tbz	w4, #0, 7f
	add	x5, x0, x3, lsl #5
	ldr	w6, [x5, #0xf40]
	// Whole registers only: 16-bit reads did not work on the clock.
	ldr	w10, [x5, #0x38]		// OVL_Ln_SRC_SIZE: height << 16 | width
	lsr	w10, w10, #16
	ldr	w11, [x5, #0x44]		// OVL_Ln_PITCH: bytes per row in the low half
	and	w11, w11, #0xffff
	umaddl	x10, w10, w11, x6		// end of the picture
	cmp	x6, x8
	b.lo	7f				// the panel's own, or elsewhere in RAM
	cmp	x10, x9
	b.hi	7f				// not all in LK's framebuffer memory
	orr	x11, x6, x10
	tst	x11, #3
	b.ne	7f
6:	cmp	x6, x10
	b.hs	7f
	str	wzr, [x6], #4
	b	6b
7:	add	x3, x3, #1
	cmp	x3, #4
	b.lo	5b
	dsb	sy
8:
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
