// A pretend MSDC controller and eMMC chip, for tools/tests/emmc_test.c and for
// the clock's test programs built with -DMOCK. A test may define
// mock_block(lba), which returns 128 words, or 0 past the end of the disk.
#ifdef MOCK_DISK			// blocks 0-33, then the last one, in RAM
static const u32 *mock_block(u32 lba)
{
	const u32 *disk = (const u32 *)MOCK_DISK;
	return lba < 34 ? disk + lba * 128 : lba == disk[128 + 8] ? disk + 34 * 128 : 0;
}
#elif defined(MOCK)
static const u32 *mock_block(u32 lba) { (void)lba; return 0; }
#endif

static struct {
	u32 cfg, sts, intr, fifocs, arg, resp[4];
	u32 rca, state;			// the chip
	u32 fail_op, fail_how;		// answer this command with these interrupt bits
	u32 sent[64], args[64], count;
	const u32 *data;		// the block being sent
	u32 at, blocks, polls;
	u32 bad_block, bad_how, bad_times;	// a block that fails
	u32 bad_write;			// a write the real code must never make
} mock;

static const u32 mock_cid[4] = { 0x15010038, 0x474d4534, 0x52011223, 0x3344a500 };

static void mock_init(u32 rca, u32 state)
{
	volatile unsigned char *p = (volatile unsigned char *)&mock;
	for (u32 i = 0; i < sizeof(mock); i++)
		p[i] = 0;
	mock.cfg = 0x1 | 0x80 | 0x10;
	mock.intr = 0x40;		// an old interrupt, to be cleared
	mock.rca = rca;
	mock.state = state;
}

static u32 mock_crc7(void)
{
	u32 crc = 0;
	for (u32 i = 0; i < 120; i++) {
		crc = crc << 1 | (mock_cid[i / 32] >> (31 - i % 32) & 1);
		if (crc & 0x80)
			crc ^= 0x89;
	}
	for (u32 i = 0; i < 7; i++) {
		crc <<= 1;
		if (crc & 0x80)
			crc ^= 0x89;
	}
	return crc;
}

static u32 rd(u32 offset)
{
	switch (offset) {
	case 0x00: return mock.cfg;
	case 0x08: return 0x81ff0002;
	case 0x0c: return mock.intr;
	case 0x14:			// data trickles in, at most 128 bytes at a time
		if (!mock.data || ++mock.polls % 3)
			return 0;
		return (128 - mock.at) * 4 < 128 ? (128 - mock.at) * 4 : 128;
	case 0x1c:
		if (!mock.data || mock.at >= 128)
			break;		// reading an empty FIFO is a bug
		offset = mock.data[mock.at++];
		if (mock.at == 128)
			mock.intr |= 1 << 12, mock.data = 0;
		return offset;
	case 0x3c: return mock.sts;
	case 0x40: case 0x44: case 0x48: case 0x4c: return mock.resp[(offset - 0x40) / 4];
	}
	mock.bad_write = 0x1000 | offset;
	return 0;
}

static void mock_command(u32 v)
{
	u32 op = v & 63, resp = v >> 7 & 7, mine = mock.arg >> 16 == mock.rca;

	mock.sent[mock.count & 63] = v;
	mock.args[mock.count++ & 63] = mock.arg;
	if (op == mock.fail_op && mock.fail_how) {
		mock.intr |= mock.fail_how == ~0u ? 0 : mock.fail_how;
		return;
	}
	mock.intr |= 1 << 9;		// timeout, unless the chip answers below
	if (op == 7 && mock.arg == 0 && resp == 0) {
		mock.state = mock.state == 4 ? 3 : mock.state;
	} else if (op == 7 && mine && resp == 1 && mock.state == 3) {
		mock.resp[0] = mock.state << 9 | 0x100;
		mock.state = 4;
	} else if (op == 13 && mine && resp == 1) {
		mock.resp[0] = mock.state << 9 | 0x100;
	} else if (op == 10 && mine && resp == 2 && mock.state == 3) {
		for (u32 i = 0; i < 4; i++)
			mock.resp[3 - i] = mock_cid[i];
		mock.resp[0] |= mock_crc7() << 1 | 1;
	} else if (op == 17 && resp == 1 && mock.state == 4 && mock.blocks == 1 &&
	    (v & 0x0fff3800) == (512 << 16 | 1 << 11) && (mock.cfg & 8) && mock_block(mock.arg)) {
		mock.resp[0] = mock.state << 9 | 0x100;
		mock.data = mock_block(mock.arg);
		mock.at = 0;
		if (mock.bad_times && mock.arg == mock.bad_block) {
			mock.bad_times--;
			mock.data = 0;
			mock.intr |= mock.bad_how;
		}
	} else {
		return;
	}
	mock.intr = (mock.intr & ~(1u << 9)) | 1 << 8;
}

static void wr(u32 offset, u32 v)
{
	switch (offset) {
	case 0x00:			// only a controller reset and PIO mode are allowed
		if ((v & ~0xcu) != (mock.cfg & ~0xcu))
			mock.bad_write = 0x2000;
		mock.cfg = v & ~4u;
		if (v & 4)
			mock.data = 0;
		return;
	case 0x50: mock.blocks = v; return;
	case 0x0c: mock.intr &= ~v; return;
	case 0x14: mock.fifocs = v & 0x7fffffff; return;
	case 0x34: mock_command(v); return;
	case 0x38: mock.arg = v; return;
	}
	mock.bad_write = 0x3000 | offset;
}
