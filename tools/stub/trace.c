// On-screen boot trace for XNU on the X04G clock, which has no serial port.
// tools/xnu_trace.py links this into unused executable space in the built
// kernel and redirects chosen calls through it. Runs from read-only memory, so
// it keeps no state of its own: "already drawn" is read back from the panel.
//
//   right half: checkpoint N is a bar in row N, drawn BEFORE the call it names.
//   left half : the first exception, panic, etc., as registers in hex.
typedef unsigned int u32;
typedef unsigned long u64;

#define ROW 16			// 50 rows on an 800-line panel
#define SCALE 4
#define L2_BLOCK 0x200000UL

extern volatile u64 vinfo_baseaddr[];	// XNU's own framebuffer mapping, once it has one
extern volatile u64 k_const_boot_args[];	// XNU's copy; [4] is topOfKernelData, the bootstrap table

// Ask the MMU whether the kernel can write to an address, without touching it.
static int writable(u64 va)
{
	u64 saved, par;
	__asm__ volatile("mrs %0, par_el1; at s1e1w, %2; isb; mrs %1, par_el1; msr par_el1, %0"
	    : "=&r"(saved), "=&r"(par) : "r"(va));
	return !(par & 1);
}

static void set_ttbr0(u64 v)
{
	__asm__ volatile("dsb sy; msr ttbr0_el1, %0; isb; tlbi vmalle1; dsb ish; isb" : : "r"(v));
}

// The panel's address, or 0. Pass *undo to release() afterwards.
static volatile u32 *panel(u64 *undo)
{
	u64 va = vinfo_baseaddr[0];
	*undo = 0;
	if (va)
		return (volatile u32 *)va;

	// Before XNU maps the panel, use the low-half table from start.s (4 KiB
	// granule, 39-bit), which maps RAM, and add the panel to it. After
	// arm_vm_init() an empty table is active, so switch back for a moment.
	u64 ttbr;
	__asm__ volatile("mrs %0, ttbr0_el1" : "=r"(ttbr));
	volatile u64 *l1 = (volatile u64 *)((ttbr & 0xfffffffff000UL) - PHYS_BASE + VIRT_BASE);
	if (!writable((u64)l1) || (l1[FB >> 30] & 3) != 3) {
		*undo = ttbr;
		set_ttbr0(k_const_boot_args[4]);
		return writable(FB) ? (volatile u32 *)FB : 0;
	}
	volatile u64 *l2 = (volatile u64 *)((l1[FB >> 30] & 0xfffffffff000UL) - PHYS_BASE + VIRT_BASE);
	if (!writable((u64)l2))
		return 0;
	for (u64 pa = FB & ~(L2_BLOCK - 1); pa < FB + WIDTH * HEIGHT * 4UL; pa += L2_BLOCK)
		if (!(l2[(pa >> 21) & 511] & 1))	// block, device, AF, no execute
			l2[(pa >> 21) & 511] = pa | 1 | (3 << 2) | (1 << 10) | (3UL << 53);
	__asm__ volatile("dsb ish; isb");
	return writable(FB) ? (volatile u32 *)FB : 0;
}

static void release(u64 undo)
{
	__asm__ volatile("dsb sy");
	if (undo)
		set_ttbr0(undo);
}

static void hold(void)
{
	for (;;)
		__asm__ volatile("msr daifset, #15; wfi");
}

static void rect(volatile u32 *fb, u32 x, u32 y, u32 w, u32 h, u32 c)
{
	for (u32 j = y; j < y + h; j++)
		for (u32 i = x; i < x + w; i++)
			fb[j * WIDTH + i] = c;
}

static void hex(volatile u32 *fb, u32 y, u64 v, u32 c)
{
	static const unsigned short font[16] = {
		0x7b6f, 0x2c97, 0x73e7, 0x73cf, 0x5bc9, 0x79cf, 0x79ef, 0x7249,
		0x7bef, 0x7bcf, 0x7bed, 0x6bae, 0x7927, 0x6b6e, 0x79e7, 0x79e4,
	};
	for (u32 n = 0; n < 16; n++) {
		u32 g = font[(v >> (60 - 4 * n)) & 15];
		// 3x5 cells, first cell in the top bit; a gap after every 4 digits
		for (u32 b = 0; b < 15; b++)
			rect(fb, n * 14 + (n / 4) * 4 + (b % 3) * SCALE, y + (b / 3) * SCALE,
			    SCALE, SCALE, (g >> (14 - b)) & 1 ? c : 0xff000000);
	}
}

void trace_checkpoint(u32 n)
{
	static const u32 colour[8] = {
		0xffffffff, 0xffff0000, 0xff00ff00, 0xff0000ff,
		0xffffff00, 0xffff00ff, 0xff00ffff, 0xffff8000,
	};
	u64 undo;
	volatile u32 *fb = panel(&undo);
	if (fb)
		rect(fb, WIDTH / 2, n * ROW, WIDTH / 2, ROW - 4, colour[n & 7]);
	release(undo);
	if (n == STOP_AT)
		hold();
}

// kind 0: sync exception, 1: SError, 2: panic. a, b, c are shown as hex.
void trace_event(u32 kind, u64 a, u64 b, u64 c)
{
	static const u32 colour[3] = { 0xffff4040, 0xffff40ff, 0xffffff40 };
	u64 undo;
	volatile u32 *fb = panel(&undo);
	u32 y = 400 + kind * 100;
	// only the first of each kind
	if (fb && fb[(y + 4) * WIDTH + 236] != colour[kind]) {
		rect(fb, 0, y, 238, 92, 0xff000000);
		rect(fb, 0, y, 238, 8, colour[kind]);
		hex(fb, y + 14, a, 0xffffffff);
		hex(fb, y + 40, b, 0xffffffff);
		hex(fb, y + 66, c, 0xffffffff);
	}
	release(undo);
	if (kind == 2)
		hold();			// a panic's own output would cover all this
}
