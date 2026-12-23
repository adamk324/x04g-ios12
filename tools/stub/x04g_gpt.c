// Reads the X04G's partition table and prints checksums of it on the panel, to
// compare with a backup; then stops. It cannot write: see emmc_ro.h.
//
// White:  2 once finished (1: stuck) | error, 0 = none
// Red:    last block tried | blocks read again after an error
// Yellow: chip address | chip status at the end
// Green:  CRC32 of block 0 | block 1, then of the entries | the backup header
// Cyan:   "EFI " | number of partitions, then the table's own checksums ok (1) |
//         (1), then the disk's last block | first partition's start
#include "x04g_panel.h"
#include "x04g_msdc.h"
#include "gpt_check.h"

__attribute__((noreturn, used)) void show(void)
{
	struct gpt_check g;
	const u32 white = 0xffffffff, red = 0xffff5050, yellow = 0xffffff40;
	const u32 green = 0xff50ff50, cyan = 0xff40ffff;

	clear_panel();
#ifdef MOCK
	mock_init(1, 4);
#endif
	hex(30, 8, 1, white);
	gpt_check(&g);
	hex(30, 8, 2, white);
	hex(265, 8, g.error, white);
	hex(30, 56, g.lba, red);
	hex(265, 56, g.retries, red);
	hex(30, 104, g.rca, yellow);
	hex(265, 104, g.after, yellow);
	hex(30, 152, g.crc_mbr, green);
	hex(265, 152, g.crc_header, green);
	hex(30, 190, g.crc_entries, green);
	hex(265, 190, g.crc_backup, green);
	hex(30, 238, g.signature, cyan);
	hex(265, 238, g.partitions, cyan);
	hex(30, 276, g.header_ok, cyan);
	hex(265, 276, g.entries_ok, cyan);
	hex(30, 314, g.last_lba, cyan);
	hex(265, 314, g.first_start, cyan);
	stop();
}
