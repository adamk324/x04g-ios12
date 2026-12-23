// Diagnostic variant of stub_x04g.S: disable the watchdog, paint the panel
// green, and spin forever WITHOUT entering XNU. If the green holds steady, the
// watchdog is really off and the shim/framebuffer are solid, so whatever resets
// the clock on a real boot is XNU. If the green still flashes and the clock
// resets, the watchdog disable below is wrong and must be fixed first.
//
// Same trailing layout as stub_x04g.S (ba/entry are patched but unused here).

#define FB	0x7f2c0000
#define FB_PX	(480 * 800)
#define WDT	0x10007000
#define WDT_DIS	0x22000000

	.section .text
	.global _start
_start:
	msr	daifset, #0xf

	ldr	x0, =WDT
	movz	w1, #(WDT_DIS >> 16), lsl #16
	str	w1, [x0]
	dsb	sy

	ldr	x0, =FB
	mov	w1, #(FB_PX & 0xffff)
	movk	w1, #(FB_PX >> 16), lsl #16
	movz	w3, #0xff00, lsl #16		// green 0xff00ff00
	movk	w3, #0xff00
1:	str	w3, [x0], #4
	subs	w1, w1, #1
	b.ne	1b
	dsb	sy

2:	wfi
	b	2b

	.ltorg
	.align 3
ba:	.quad	0
entry:	.quad	0
