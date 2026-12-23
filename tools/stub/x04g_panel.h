// For small test images that run in place of XNU on the X04G clock: start-up
// code and large hex digits on the panel. The image defines show().
typedef unsigned int u32;
typedef unsigned long long u64;

#define FB	((volatile u32 *)0x7f2c0000UL)
#define WIDTH	480
#define HEIGHT	800
#define SCALE	5

__asm__(".section .text.start\n.global _start\n_start:\n"
    "msr daifset, #0xf\n"
    "ldr x0, =0x10007000\n mov w1, #0x22000000\n str w1, [x0]\n"	// watchdog off
    "ldr x0, =0x40070000\n mov sp, x0\n b show\n .ltorg\n .text\n");

static void clear_panel(void)
{
	for (u32 i = 0; i < WIDTH * HEIGHT; i++)
		FB[i] = 0xff000000;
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
				FB[(y + j) * WIDTH + left + i] =
				    (g >> (14 - (j / SCALE * 3 + i / SCALE))) & 1 ? colour : 0xff000000;
	}
}

__attribute__((noreturn)) static void stop(void)
{
	__asm__ volatile("dsb sy");
	for (;;)
		__asm__ volatile("wfi");
}
