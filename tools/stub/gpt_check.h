// Read the eMMC's partition table (GPT) and sum it up in a few numbers that
// can be compared with a backup. Needs emmc_ro.h.
struct gpt_check {
	u32 error, lba;			// lba: the last block tried
	u32 retries;			// blocks that needed a second or third try
	u32 rca, after;			// the chip's address, and its status at the end
	u32 crc_mbr, crc_header;	// CRC32 of block 0 and block 1
	u32 crc_entries, crc_backup;	// of the entry blocks, and of the backup header
	u32 signature;			// "EFI "
	u32 partitions, last_lba, first_start;
	u32 header_ok, entries_ok;	// the table's own two checksums
};

enum { GPT_NONE = 0x30, GPT_LAYOUT };

static u32 crc32(u32 crc, const u32 *buf, u32 bytes)
{
	crc = ~crc;
	for (u32 i = 0; i < bytes; i++) {
		crc ^= buf[i / 4] >> (i % 4 * 8) & 0xff;
		for (u32 k = 0; k < 8; k++)
			crc = crc >> 1 ^ (crc & 1 ? 0xedb88320 : 0);
	}
	return ~crc;
}

static u32 gpt_read(struct gpt_check *r, u32 lba, u32 *buf)
{
	r->lba = lba;
	for (u32 i = 0;; i++) {
		r->error = emmc_read_block(lba, buf);
		if (!r->error || i == 2)
			return !r->error;
		r->retries++;
	}
}

static void gpt_check(struct gpt_check *r)
{
	u32 buf[128], status, stored, count, size, bytes, wanted, own = 0;

	for (u32 i = 0; i < sizeof(*r) / 4; i++)
		((volatile u32 *)r)[i] = 0;
	r->error = emmc_find(rd(MSDC_CFG), &r->rca, &status);
	if (!r->error && (status >> 9 & 15) != STATE_TRAN)
		r->error = CARD_STATE;
	if (r->error || !gpt_read(r, 0, buf))
		return;
	r->crc_mbr = crc32(0, buf, 512);

	if (!gpt_read(r, 1, buf))
		return;
	r->crc_header = crc32(0, buf, 512);
	r->signature = __builtin_bswap32(buf[0]);
	if (buf[0] != 0x20494645 || buf[1] != 0x54524150) {	// "EFI PART"
		r->error = GPT_NONE;
		return;
	}
	r->last_lba = buf[8];
	count = buf[20];
	size = buf[21];
	wanted = buf[22];
	stored = buf[4];
	bytes = buf[3];
	buf[4] = 0;
	r->header_ok = bytes >= 92 && bytes <= 512 && crc32(0, buf, bytes) == stored;
	if (buf[18] != 2 || size != 128 || count == 0 || count > 128 || r->last_lba < 34) {
		r->error = GPT_LAYOUT;
		return;
	}

	bytes = count * size;
	for (u32 done = 0; done < bytes; done += 512) {
		if (!gpt_read(r, 2 + done / 512, buf))
			return;
		r->crc_entries = crc32(r->crc_entries, buf, 512);
		own = crc32(own, buf, bytes - done < 512 ? bytes - done : 512);
		for (u32 e = 0; e < 4 && done + e * 128 < bytes; e++) {
			const u32 *p = buf + e * 32;
			if (!(p[0] | p[1] | p[2] | p[3]))
				continue;		// unused
			if (!r->partitions++)
				r->first_start = p[8];
		}
	}
	r->entries_ok = own == wanted;

	if (!gpt_read(r, r->last_lba, buf))
		return;
	r->crc_backup = crc32(0, buf, 512);
	r->error = command(13, r->rca << 16, RESP_R1);
	if (!r->error)
		r->after = rd(SDC_RESP0);
}
