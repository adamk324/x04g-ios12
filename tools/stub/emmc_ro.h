// Read-only access to the X04G's eMMC (MSDC0): its ID and single blocks. LK has
// already started the chip and the controller. command() refuses every command
// that is not listed there, and none of those can change stored data.
// The includer provides rd(), wr() and expired()/start_timer().
#define MSDC_CFG	0x00
#define MSDC_PS		0x08
#define MSDC_INT	0x0c
#define MSDC_FIFOCS	0x14
#define SDC_CMD		0x34
#define SDC_ARG		0x38
#define SDC_STS		0x3c
#define SDC_RESP0	0x40		// up to RESP3, 0x4c
#define SDC_BLK_NUM	0x50
#define MSDC_RXDATA	0x1c

#define CFG_MODE	(1u << 0)	// set: SD/eMMC mode
#define CFG_RST		(1u << 2)
#define CFG_PIO		(1u << 3)	// data through MSDC_RXDATA, not DMA
#define CFG_CKSTB	(1u << 7)	// clock is stable
#define FIFOCS_CLR	(1u << 31)
#define FIFOCS_RXCNT	0xffu		// bytes waiting
#define STS_SDCBUSY	(1u << 0)
#define STS_CMDBUSY	(1u << 1)
#define INT_CMDRDY	(1u << 8)
#define INT_CMDTMO	(1u << 9)
#define INT_RSPCRCERR	(1u << 10)
#define INT_XFER_COMPL	(1u << 12)
#define INT_DATTMO	(1u << 14)
#define INT_DATCRCERR	(1u << 15)
#define CMD_ONE_BLOCK	(1u << 11 | 512 << 16)	// bit 13 would make it a write

enum { RESP_NONE = 0, RESP_R1 = 1, RESP_R2 = 2 };
enum { STATE_STBY = 3, STATE_TRAN = 4 };

// What went wrong; 0 is success. A failed command adds its number * 0x100.
enum { OK, CTRL_OFF, CTRL_MODE, CTRL_CLOCK, NO_CARD, CARD_STATE,
       CMD_REFUSED = 0x10, CMD_BUSY, CMD_TIMEOUT, CMD_CRC, CMD_NO_ANSWER, CMD_RESET,
       DATA_TIMEOUT, DATA_CRC, DATA_STUCK };

struct emmc_id {
	u32 error, rca;
	u32 cfg, sts, ps, intr;		// controller, as LK left it
	u32 before, after;		// the chip's status
	u32 cid[4];
	u32 crc_ok;
};

static u32 wait_clear(u32 offset, u32 bits)
{
	start_timer();
	while (rd(offset) & bits)
		if (expired())
			return 0;
	return 1;
}

// Reset the controller and empty its FIFO, as Linux does. Not the chip.
static u32 reset_controller(void)
{
	wr(MSDC_CFG, rd(MSDC_CFG) | CFG_RST);
	if (!wait_clear(MSDC_CFG, CFG_RST))
		return 0;
	wr(MSDC_FIFOCS, rd(MSDC_FIFOCS) | FIFOCS_CLR);
	return wait_clear(MSDC_FIFOCS, FIFOCS_CLR);
}

static u32 command(u32 opcode, u32 arg, u32 resp)
{
	u32 seen, data = 0;

	// The only commands this file can send: none of them can write or erase.
	switch (opcode) {
	case 7:				// select or deselect the chip
	case 10:			// send its ID
	case 13:			// send its status
		break;
	case 17:			// read one block
		data = CMD_ONE_BLOCK;
		break;
	default:
		return opcode << 8 | CMD_REFUSED;
	}
	if (!wait_clear(SDC_STS, STS_CMDBUSY))
		return opcode << 8 | CMD_BUSY;
	wr(MSDC_INT, rd(MSDC_INT));	// write 1 to clear
	wr(SDC_ARG, arg);
	wr(SDC_CMD, opcode | (resp & 7) << 7 | data);
	start_timer();
	while (!((seen = rd(MSDC_INT)) & (INT_CMDRDY | INT_CMDTMO | INT_RSPCRCERR)))
		if (expired())
			return opcode << 8 | CMD_NO_ANSWER;
	wr(MSDC_INT, seen & (INT_CMDRDY | INT_CMDTMO | INT_RSPCRCERR));
	if (!(seen & (INT_CMDTMO | INT_RSPCRCERR)))
		return OK;

	if (!reset_controller())
		return opcode << 8 | CMD_RESET;
	return opcode << 8 | (seen & INT_CMDTMO ? CMD_TIMEOUT : CMD_CRC);
}

// The ID ends in a CRC7 of its first 15 bytes.
static inline u32 cid_crc_ok(const u32 *cid)
{
	u32 crc = 0;

	for (u32 i = 0; i < 120; i++) {
		u32 bit = cid[i / 32] >> (31 - i % 32) & 1;
		crc = crc << 1 ^ ((crc >> 6 & 1) ^ bit ? 0x89 : 0);
		crc &= 0x7f;
	}
	return crc == (cid[3] >> 1 & 0x7f);
}

// Is the controller usable, and at which address is the chip? LK chose the
// address; the chip ignores others. Fills in the status it answers with.
static u32 emmc_find(u32 cfg, u32 *rca, u32 *status)
{
	u32 error;

	*rca = *status = 0;
	if (cfg == 0 || cfg == ~0u)
		return CTRL_OFF;
	if (!(cfg & CFG_MODE))
		return CTRL_MODE;
	if (!(cfg & CFG_CKSTB))
		return CTRL_CLOCK;
	for (u32 i = 1; i <= 16; i++) {
		error = command(13, i << 16, RESP_R1);
		if (error == OK) {
			*rca = i;
			*status = rd(SDC_RESP0);
			return OK;
		}
		if ((error & 0xff) != CMD_TIMEOUT)
			return error;
	}
	return NO_CARD;
}

static inline void emmc_identify(struct emmc_id *r)
{
	u32 state, error;

	r->after = r->crc_ok = 0;
	for (u32 i = 0; i < 4; i++)
		r->cid[i] = 0;
	r->cfg = rd(MSDC_CFG);
	r->sts = rd(SDC_STS);
	r->ps = rd(MSDC_PS);
	r->intr = rd(MSDC_INT);
	r->error = emmc_find(r->cfg, &r->rca, &r->before);
	if (r->error)
		return;

	// The ID can only be read while the chip is deselected.
	state = r->before >> 9 & 15;
	if (state != STATE_TRAN && state != STATE_STBY) {
		r->error = CARD_STATE;
		return;
	}
	if (state == STATE_TRAN && (r->error = command(7, 0, RESP_NONE)))
		return;
	r->error = command(10, r->rca << 16, RESP_R2);
	if (!r->error)
		for (u32 i = 0; i < 4; i++)
			r->cid[i] = rd(SDC_RESP0 + 4 * (3 - i));
	r->crc_ok = !r->error && cid_crc_ok(r->cid);

	// Leave the chip as it was, also after a failure.
	if (state == STATE_TRAN) {
		error = command(7, r->rca << 16, RESP_R1);
		r->error = r->error ? r->error : error;
	}
	error = command(13, r->rca << 16, RESP_R1);
	if (!error)
		r->after = rd(SDC_RESP0);
	r->error = r->error ? r->error : error;
}

// Read block "lba" (512 bytes) into buf. The chip must be selected and ready.
// It is larger than 2 GB, so it takes block numbers, not byte addresses.
static inline u32 emmc_read_block(u32 lba, u32 *buf)
{
	const u32 bad = INT_DATTMO | INT_DATCRCERR;
	u32 error, seen, words = 0;

	if (!wait_clear(SDC_STS, STS_SDCBUSY))
		return 17 << 8 | CMD_BUSY;
	if (rd(MSDC_FIFOCS) & FIFOCS_RXCNT && !reset_controller())
		return 17 << 8 | CMD_RESET;
	wr(MSDC_CFG, rd(MSDC_CFG) | CFG_PIO);
	wr(SDC_BLK_NUM, 1);
	error = command(17, lba, RESP_R1);
	if (error)
		return error;
	start_timer();
	for (;;) {
		seen = rd(MSDC_INT);
		while (words < 128 && (rd(MSDC_FIFOCS) & FIFOCS_RXCNT) >= 4)
			buf[words++] = rd(MSDC_RXDATA);
		if (seen & bad || (seen & INT_XFER_COMPL && words == 128))
			break;
		if (expired()) {
			reset_controller();
			return 17 << 8 | DATA_STUCK;
		}
	}
	wr(MSDC_INT, seen);
	if (!(seen & bad))
		return OK;
	reset_controller();
	return 17 << 8 | (seen & INT_DATTMO ? DATA_TIMEOUT : DATA_CRC);
}
