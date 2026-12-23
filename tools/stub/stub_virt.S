// Loader stub for the MT8167 kernel on QEMU's virt machine:
//   -M virt,secure=on,virtualization=on,gic-version=2,highmem=off -cpu cortex-a35
//   -device pci-serial,addr=2
// Like the X04G clock, that is a Cortex-A35 with a GICv2, secure firmware
// below the kernel and RAM at 0x40000000. The PCI card is a 16550 UART.
//
// Does the job of the clock's secure firmware and boot shim: gives interrupts
// to the normal world, drops to EL1 and enters XNU with x0 = boot_args. The
// last 16 bytes are patched by tools/xnu4903_image.py:
//   .quad boot_args_pa
//   .quad entry_pa

#define PCI_SERIAL_CFG	0x3F010000	// ECAM 0x3F000000, device 2
#define UART_PORT	0x1000
#define UART		0x3EFF1000	// PIO window 0x3EFF0000 + UART_PORT
#define GICD		0x08000000
#define GICC		0x08010000

	.section .text
	.global _start
_start:
	msr	daifset, #0xf
	ldr	x5, =PCI_SERIAL_CFG
	mov	w6, #(UART_PORT | 1)
	str	w6, [x5, #0x10]		// BAR0: I/O port
	mov	w6, #1
	strh	w6, [x5, #4]		// command: I/O space on
	dsb	sy

	adr	x3, msg
	bl	puts
	mrs	x4, CurrentEL
	lsr	x4, x4, #2
	add	w4, w4, #'0'
	bl	putc
	adr	x3, crlf
	bl	puts

	ldr	x20, ba
	ldr	x21, entry
	mrs	x2, CurrentEL
	cmp	x2, #(3 << 2)
	b.ne	at_el2

	// EL3: put every interrupt in group 1 (normal world), as ATF does.
	ldr	x5, =GICD
	mov	w6, #-1
	ldr	w7, [x5, #4]		// GICD_TYPER
	and	w7, w7, #0x1f		// number of 32-interrupt banks - 1
	add	x8, x5, #0x80		// GICD_IGROUPR0
1:	str	w6, [x8], #4
	subs	w7, w7, #1
	b.pl	1b
	ldr	x5, =GICC
	mov	w6, #0xff
	str	w6, [x5, #4]		// GICC_PMR: let the normal world use priorities
	mov	x2, #0x401		// SCR_EL3: RW, NS
	msr	scr_el3, x2
	msr	cptr_el3, xzr
	mov	x2, #0x3c9		// EL2h, exceptions masked
	msr	spsr_el3, x2
	adr	x2, at_el2
	msr	elr_el3, x2
	isb
	eret

at_el2:
	mrs	x2, CurrentEL
	cmp	x2, #(2 << 2)
	b.ne	at_el1
	mov	x2, #3			// CNTHCTL_EL2: EL1 may use the physical timer
	msr	cnthctl_el2, x2
	msr	cntvoff_el2, xzr
	mov	x2, #0x33ff		// CPTR_EL2: no traps
	msr	cptr_el2, x2
	mov	x2, #(1 << 31)		// HCR_EL2.RW: EL1 is AArch64
	msr	hcr_el2, x2
at_el1:
	mov	x2, #0x3c5		// EL1h, exceptions masked
	mrs	x3, CurrentEL
	cmp	x3, #(1 << 2)
	b.eq	2f
	msr	spsr_el2, x2
	adr	x2, 2f
	msr	elr_el2, x2
	isb
	eret
2:	mov	x0, x20
	br	x21

puts:
	mov	x9, x30
1:	ldrb	w4, [x3], #1
	cbz	w4, 2f
	bl	putc
	b	1b
2:	br	x9

putc:	// w4; clobbers x1, w5
	ldr	x1, =UART
1:	ldrb	w5, [x1, #5]		// LSR
	tbz	w5, #5, 1b		// THR empty
	strb	w4, [x1]
	ret

	.ltorg
msg:	.asciz	"XNU LOADER OK, EL"
crlf:	.asciz	"\r\n"
	.align 3
ba:	.quad	0
entry:	.quad	0
