// Prints the X04G's display overlay registers on its panel, then stops. Used in
// place of stub_x04g.S; XNU is never entered. Reads the registers only.
//
// Two 8-digit numbers per row (the panel is mounted sideways). White row:
// layer enables, output size. Then three rows per layer 0-3, in red, green,
// yellow and cyan: control, source size | position, picture address | pitch,
// fetch control.
typedef unsigned int u32;

#define FB	((volatile u32 *)0x7f2c0000UL)
#define WIDTH	480
#define HEIGHT	800
#define SCALE	5
#ifndef OVL
#define OVL	0x14007000UL
#endif

__asm__(".section .text.start\n.global _start\n_start:\n"
    "msr daifset, #0xf\n"
    "ldr x0, =0x10007000\n mov w1, #0x22000000\n str w1, [x0]\n"	// watchdog off
    "ldr x0, =0x40070000\n mov sp, x0\n b show\n .ltorg\n");

static u32 reg(u32 offset)
{
	return *(volatile u32 *)(OVL + offset);
}

static void hex(u32 x, u32 y, u32 v, u32 colour)
{
	static const unsigned short font[16] = {
		0x7b6f, 0x2c97, 0x73e7, 0x73cf, 0x5bc9, 0x79cf, 0x79ef, 0x7249,
		0x7bef, 0x7bcf, 0x7bed, 0x6bae, 0x7927, 0x6b6e, 0x79e7, 0x79e4,
	};
	for (u32 n = 0; n < 8; n++) {
		u32 g = font[(v >> (28 - 4 * n)) & 15];
		u32 left = x + n * 4 * SCALE + (n / 4) * 10;
		for (u32 j = 0; j < 5 * SCALE; j++)
			for (u32 i = 0; i < 3 * SCALE; i++)
				if ((g >> (14 - (j / SCALE * 3 + i / SCALE))) & 1)
					FB[(y + j) * WIDTH + left + i] = colour;
	}
}

__attribute__((noreturn, used)) void show(void)
{
	static const u32 colours[4] = { 0xffff5050, 0xff50ff50, 0xffffff40, 0xff40ffff };
	u32 y = 8;

	for (u32 i = 0; i < WIDTH * HEIGHT; i++)
		FB[i] = 0xff000000;
	hex(30, y, reg(0x2c), 0xffffffff);
	hex(265, y, reg(0x20), 0xffffffff);
	for (u32 n = 0; n < 4; n++) {
		static const unsigned short offsets[6] = { 0x30, 0x38, 0x3c, 0xf40, 0x44, 0xc0 };
		for (u32 k = 0; k < 6; k++) {
			if (!(k & 1))
				y += k ? 33 : 38;
			hex(k & 1 ? 265 : 30, y, reg(offsets[k] + n * 0x20), colours[n]);
		}
	}
	__asm__ volatile("dsb sy");
	for (;;)
		__asm__ volatile("wfi");
}
