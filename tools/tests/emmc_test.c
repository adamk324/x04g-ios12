// Runs tools/stub/emmc_ro.h and gpt_check.h on the PC against a pretend eMMC:
//   zig cc -Wall -Wextra -Werror -o out/emmc_test.exe tools/tests/emmc_test.c && out/emmc_test.exe
// With a backup of the whole eMMC as argument, prints what the clock should show.
#include <stdio.h>
#include <string.h>

typedef unsigned int u32;
static u32 disk[34 * 128 + 128];	// blocks 0-33, then the last one
static u32 last_block;
static const u32 *mock_block(u32 lba)
{
	return lba < 34 ? disk + lba * 128 : lba == last_block ? disk + 34 * 128 : 0;
}
#include "emmc_mock.h"
#define start_timer()	u32 tries = 0
#define expired()	(++tries > 1000)
#include "../stub/emmc_ro.h"
#include "../stub/gpt_check.h"

static int failures;

static void test(const char *name, u32 error, const char *commands, u32 end_state, int cid)
{
	struct emmc_id r;
	char got[256] = "";
	int ok;

	emmc_identify(&r);
	for (u32 i = 0; i < mock.count && i < 64; i++)
		sprintf(got + strlen(got), "%u:%x ", mock.sent[i] & 63, mock.args[i] >> 16);
	ok = r.error == error && !strcmp(got, commands) && mock.state == end_state &&
	    !mock.bad_write && r.crc_ok == (u32)cid;
	for (int i = 0; i < 3; i++)
		ok &= r.cid[i] == (cid ? mock_cid[i] : 0);
	for (u32 i = 0; i < mock.count && i < 64; i++)	// no data, write or stop bits
		ok &= !(mock.sent[i] & ~0x3bfu);
	failures += !ok;
	printf("%s %s: error %x, sent %s, ends in state %u, bad access %x\n",
	    ok ? "ok  " : "FAIL", name, r.error, got, mock.state, mock.bad_write);
}

/* A small but valid table: 3 partitions, on a disk of 1000 blocks. */
static void make_disk(void)
{
	u32 *h = disk + 128, *e = disk + 256;

	memset(disk, 0, sizeof(disk));
	disk[127] = 0xaa550000;
	for (u32 i = 0; i < 3; i++)
		e[i * 32] = e[i * 32 + 4] = i + 1, e[i * 32 + 8] = 64 + 100 * i;
	memcpy(h, "EFI PART", 8);
	h[3] = 92, h[6] = 1, h[8] = last_block = 999, h[18] = 2, h[20] = 128, h[21] = 128;
	h[22] = crc32(0, e, 128 * 128);
	h[4] = crc32(0, h, 92);
	memcpy(disk + 34 * 128, h, 512);
}

static void test_gpt(const char *name, u32 error, u32 lba, u32 retries, u32 flags)
{
	struct gpt_check g;
	int ok;

	gpt_check(&g);
	ok = g.error == error && g.lba == lba && g.retries == retries && !mock.bad_write &&
	    (g.header_ok | g.entries_ok << 1) == flags;
	if (!error)
		ok &= g.partitions == 3 && g.first_start == 64 && g.last_lba == 999 && g.after == 0x900 &&
		    g.crc_mbr == crc32(0, disk, 512) && g.crc_header == crc32(0, disk + 128, 512) &&
		    g.crc_entries == crc32(0, disk + 256, 32 * 512) &&
		    g.crc_backup == crc32(0, disk + 34 * 128, 512);
	for (u32 i = 0; i < mock.count && i < 64; i++)	// reads only
		ok &= !(mock.sent[i] & 1 << 13) && (mock.sent[i] & 63) != 24 && (mock.sent[i] & 63) != 25;
	failures += !ok;
	printf("%s %s: error %x at block %u, %u read again, table checksums %u%u, bad access %x\n",
	    ok ? "ok  " : "FAIL", name, g.error, g.lba, g.retries, g.header_ok, g.entries_ok, mock.bad_write);
}

/* What the clock should show, from a backup of the whole eMMC. */
static int expect(const char *path)
{
	struct gpt_check g;
	FILE *f = fopen(path, "rb"), *out;

	if (!f || fread(disk, 512, 34, f) != 34)
		return printf("cannot read %s\n", path), 1;
	last_block = disk[128 + 8];
	if (_fseeki64(f, last_block * 512LL, SEEK_SET) || fread(disk + 34 * 128, 512, 1, f) != 1)
		return printf("no last block %u\n", last_block), 1;
	mock_init(1, 4);
	gpt_check(&g);
	printf("white  %08X %08X\nred    %08X %08X\nyellow %08X %08X\n", 2, g.error, g.lba, g.retries, g.rca, g.after);
	printf("green  %08X %08X\n       %08X %08X\n", g.crc_mbr, g.crc_header, g.crc_entries, g.crc_backup);
	printf("cyan   %08X %08X\n       %08X %08X\n       %08X %08X\n", g.signature, g.partitions,
	    g.header_ok, g.entries_ok, g.last_lba, g.first_start);
	out = fopen("out/gpt-blocks.bin", "wb");	// for the image built with MOCK_DISK
	if (out)
		fwrite(disk, 1, sizeof(disk), out), fclose(out);
	return g.error != 0;
}

int main(int argc, char **argv)
{
	if (argc > 1)
		return expect(argv[1]);
	mock_init(1, 4);
	test("normal", OK, "13:1 7:0 10:1 7:1 13:1 ", 4, 1);
	mock_init(3, 4);
	test("chip at address 3", OK, "13:1 13:2 13:3 7:0 10:3 7:3 13:3 ", 4, 1);
	mock_init(1, 3);
	test("already deselected", OK, "13:1 10:1 13:1 ", 3, 1);
	mock_init(99, 4);
	test("no chip", NO_CARD, "13:1 13:2 13:3 13:4 13:5 13:6 13:7 13:8 13:9 13:a 13:b 13:c 13:d 13:e 13:f 13:10 ", 4, 0);
	mock_init(1, 7);
	test("chip busy programming", CARD_STATE, "13:1 ", 7, 0);
	mock_init(1, 4), mock.fail_op = 10, mock.fail_how = 1 << 10;
	test("corrupt ID reply", 10 << 8 | CMD_CRC, "13:1 7:0 10:1 7:1 13:1 ", 4, 0);
	mock_init(1, 4), mock.fail_op = 10, mock.fail_how = 1 << 9;
	test("no ID reply", 10 << 8 | CMD_TIMEOUT, "13:1 7:0 10:1 7:1 13:1 ", 4, 0);
	mock_init(1, 4), mock.fail_op = 13, mock.fail_how = ~0u;
	test("controller never answers", 13 << 8 | CMD_NO_ANSWER, "13:1 ", 4, 0);
	mock_init(1, 4), mock.sts = 2;
	test("controller stuck busy", 13 << 8 | CMD_BUSY, "", 4, 0);
	mock_init(1, 4), mock.cfg = 0;
	test("controller off", CTRL_OFF, "", 4, 0);
	mock_init(1, 4), mock.cfg = 0x11;
	test("clock not running", CTRL_CLOCK, "", 4, 0);

	make_disk();
	mock_init(1, 4);
	test_gpt("partition table", OK, 999, 0, 3);
	mock_init(1, 4), mock.bad_block = 5, mock.bad_how = 1 << 15, mock.bad_times = 2;
	test_gpt("block 5 corrupt twice", OK, 999, 2, 3);
	mock_init(1, 4), mock.bad_block = 5, mock.bad_how = 1 << 15, mock.bad_times = 9;
	test_gpt("block 5 always corrupt", 17 << 8 | DATA_CRC, 5, 2, 1);
	mock_init(1, 4), mock.bad_block = 0, mock.bad_how = 1 << 14, mock.bad_times = 9;
	test_gpt("no data", 17 << 8 | DATA_TIMEOUT, 0, 2, 0);
	mock_init(1, 4), mock.bad_block = 1, mock.bad_how = 0, mock.bad_times = 9;
	test_gpt("data never arrives", 17 << 8 | DATA_STUCK, 1, 2, 0);
	mock_init(1, 3);
	test_gpt("chip not selected", CARD_STATE, 0, 0, 0);
	mock_init(1, 4);
	disk[256 + 70] ^= 4;		// an entry changed behind its checksum
	test_gpt("one changed bit in an entry", OK, 999, 0, 1);
	make_disk(), disk[128] = 0, mock_init(1, 4);
	test_gpt("no partition table", GPT_NONE, 1, 0, 0);
	make_disk(), disk[128 + 20] = 4096, mock_init(1, 4);
	test_gpt("absurd table size", GPT_LAYOUT, 1, 0, 0);

	mock_init(1, 4);
	for (u32 op = 0; op < 64; op++)		// nothing else may reach the chip
		if (op != 7 && op != 10 && op != 13 && op != 17 && command(op, 0, 1) != (op << 8 | CMD_REFUSED))
			failures++;
	failures += mock.count != 0;
	printf("%s all 60 other commands refused, %u sent\n", mock.count ? "FAIL" : "ok  ", mock.count);
	printf(failures ? "%d FAILED\n" : "all passed\n", failures);
	return failures != 0;
}
