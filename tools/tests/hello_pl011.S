// Minimal PL011 test. QEMU raspi3b: UART0 at 0x3F201000; QEMU virt: 0x09000000.
// Pass the base address with -defsym UART_BASE=...
#ifndef UART_BASE
#define UART_BASE 0x3F201000
#endif
	.section .text
	.global _start
_start:
	ldr	x1, =UART_BASE
	mov	w2, #0
	str	w2, [x1, #0x30]		// CR = 0
	mov	w2, #26
	str	w2, [x1, #0x24]		// IBRD
	mov	w2, #3
	str	w2, [x1, #0x28]		// FBRD
	mov	w2, #0x70
	str	w2, [x1, #0x2c]		// LCR_H: 8N1, FIFO
	mov	w2, #0x301
	str	w2, [x1, #0x30]		// CR: UARTEN|TXE|RXE
	adr	x3, msg
1:
	ldrb	w4, [x3], #1
	cbz	w4, 2f
3:
	ldr	w5, [x1, #0x18]		// FR
	tst	w5, #0x20		// TXFF
	b.ne	3b
	str	w4, [x1, #0x0]		// DR
	b	1b
2:
	// heartbeat: one dot ~every second so the window visibly stays alive
	movz	x6, #0x20, lsl #16
3:
	subs	x6, x6, #1
	b.ne	3b
4:
	ldr	w5, [x1, #0x18]
	tst	w5, #0x20
	b.ne	4b
	mov	w4, #'.'
	str	w4, [x1, #0x0]
	b	2b
msg:
	.asciz	"PL011 HELLO\r\n"
	.align 3
