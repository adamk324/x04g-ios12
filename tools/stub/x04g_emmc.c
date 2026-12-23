// Prints the X04G's eMMC ID on its panel, then stops; XNU is never entered. It
// cannot write to the eMMC: see emmc_ro.h.
//
// White:  2 once finished (1: stuck reading the controller) | error, 0 = none
// Red:    controller config | status, then pins | interrupts, as LK left them
// Yellow: chip address | ID checksum ok (1), then chip status before | after
// Green:  the ID, 4 numbers
#include "x04g_panel.h"

#include "x04g_msdc.h"

__attribute__((noreturn, used)) void show(void)
{
	struct emmc_id id;
	const u32 white = 0xffffffff, red = 0xffff5050, yellow = 0xffffff40, green = 0xff50ff50;

	clear_panel();
#ifdef MOCK
	mock_init(1, 4);
#endif
	hex(30, 8, 1, white);
	emmc_identify(&id);
	hex(30, 8, 2, white);
	hex(265, 8, id.error, white);
	hex(30, 56, id.cfg, red);
	hex(265, 56, id.sts, red);
	hex(30, 94, id.ps, red);
	hex(265, 94, id.intr, red);
	hex(30, 142, id.rca, yellow);
	hex(265, 142, id.crc_ok, yellow);
	hex(30, 180, id.before, yellow);
	hex(265, 180, id.after, yellow);
	hex(30, 228, id.cid[0], green);
	hex(265, 228, id.cid[1], green);
	hex(30, 266, id.cid[2], green);
	hex(265, 266, id.cid[3], green);
	stop();
}
