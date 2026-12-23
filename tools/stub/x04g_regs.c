// Prints the X04G's display overlay registers on its panel, then stops. Used in
// place of stub_x04g.S; XNU is never entered. Reads the registers only.
//
// Two 8-digit numbers per row (the panel is mounted sideways). White row:
// layer enables, output size. Then three rows per layer 0-3, in red, green,
// yellow and cyan: control, source size | position, picture address | pitch,
// fetch control.
#include "x04g_panel.h"

#ifndef OVL
#define OVL	0x14007000UL
#endif

static u32 reg(u32 offset)
{
	return *(volatile u32 *)(OVL + offset);
}

__attribute__((noreturn, used)) void show(void)
{
	static const u32 colours[4] = { 0xffff5050, 0xff50ff50, 0xffffff40, 0xff40ffff };
	u32 y = 8;

	clear_panel();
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
	stop();
}
