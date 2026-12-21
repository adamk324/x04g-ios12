// Minimal BCM2837 mini-UART test for QEMU raspi3b.
// AUX base 0x3F215000: IO 0x40, LSR 0x54 (bit 5 TX empty), CNTL 0x60.
	.section .text
	.global _start
_start:
	ldr	x1, =0x3F215000
	mov	w2, #1
	str	w2, [x1, #0x4]		// AUX_ENABLES: enable mini UART
	mov	w2, #3
	str	w2, [x1, #0x60]		// AUX_MU_CNTL_REG: TX+RX
	adr	x3, msg
1:
	ldrb	w4, [x3], #1
	cbz	w4, 2f
3:
	ldr	w5, [x1, #0x54]
	tst	w5, #0x20		// TX FIFO can accept
	b.eq	3b
	str	w4, [x1, #0x40]
	b	1b
2:
	b	2b
msg:
	.asciz	"HELLO FROM QEMU RASPI3B\r\n"
	.align 3
