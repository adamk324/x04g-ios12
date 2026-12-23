// Register access and timeouts for emmc_ro.h on the clock.
#ifdef MOCK
#include "../tests/emmc_mock.h"
#else
#define MSDC0	0x11120000UL

static u32 rd(u32 offset)
{
	u32 v = *(volatile u32 *)(MSDC0 + offset);
	__asm__ volatile("dsb sy");
	return v;
}

static void wr(u32 offset, u32 v)
{
	__asm__ volatile("dsb sy");
	*(volatile u32 *)(MSDC0 + offset) = v;
	__asm__ volatile("dsb sy");
}
#endif

static u64 counter(void)
{
	u64 v;
	__asm__ volatile("isb; mrs %0, cntpct_el0" : "=r"(v));
	return v;
}

// 50 ms at the clock's 13 MHz. Kept in a register: the image has no data.
#define start_timer()	u64 deadline = counter() + 650000
#define expired()	(counter() > deadline)
#include "emmc_ro.h"
