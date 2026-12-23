/*
 * First user process for bring-up: /sbin/launchd on mockfs or HFS+.
 *
 * Freestanding: raw XNU system calls, no libSystem and no writable data
 * segment. tools/mk_init.py compiles it and wraps it in a static Mach-O.
 * Every check prints a line on /dev/console, which is the serial port.
 */
typedef unsigned long u64;
typedef unsigned int u32;

enum {
	SYS_read = 3, SYS_write = 4, SYS_open = 5, SYS_close = 6, SYS_unlink = 10,
	SYS_getpid = 20, SYS_readlink = 58, SYS_select = 93, SYS_fsync = 95,
	SYS_mkdir = 136, SYS_rmdir = 137, SYS_mount = 167,
	SYS_bsdthread_create = 360, SYS_bsdthread_terminate = 361,
	SYS_bsdthread_register = 366, SYS_thread_selfid = 372,
};

#define PTHREAD_START_CUSTOM 0x01000000

#define O_RDONLY	0x0000
#define O_RDWR		0x0002
#define O_CREAT		0x0200
#define O_TRUNC		0x0400
#define MNT_UPDATE	0x00010000

/* Must match tools/mk_hfs_image.sh. */
#define BIG_SIZE	(1024 * 1024 + 123)
#define MANY_FILES	300

/* Returns the result, or -errno: XNU reports errors in the carry flag. */
static long
sys(long n, u64 a, u64 b, u64 c, u64 d, u64 e, u64 f, u64 g)
{
	register u64 x0 __asm__("x0") = a;
	register u64 x1 __asm__("x1") = b;
	register u64 x2 __asm__("x2") = c;
	register u64 x3 __asm__("x3") = d;
	register u64 x4 __asm__("x4") = e;
	register u64 x5 __asm__("x5") = f;
	register u64 x6 __asm__("x6") = g;
	register long x16 __asm__("x16") = n;

	__asm__ volatile("svc #0x80\n\tb.cc 1f\n\tneg x0, x0\n1:"
	    : "+r"(x0), "+r"(x1)
	    : "r"(x2), "r"(x3), "r"(x4), "r"(x5), "r"(x6), "r"(x16)
	    : "cc", "memory", "x17");
	return (long)x0;
}

static void
print(long fd, const char *s)
{
	u64 len = 0;

	while (s[len]) {
		len++;
	}
	sys(SYS_write, fd, (u64)s, len, 0, 0, 0, 0);
}

/* Prints "label: number". */
static void
report(long fd, const char *label, long v)
{
	char buf[24];
	int i = sizeof(buf);
	u64 u = v < 0 ? -(u64)v : (u64)v;

	buf[--i] = 0;
	buf[--i] = '\n';
	do {
		buf[--i] = (char)('0' + u % 10);
		u /= 10;
	} while (u);
	if (v < 0) {
		buf[--i] = '-';
	}
	print(fd, label);
	print(fd, ": ");
	print(fd, buf + i);
}

static void
sleep_seconds(long s)
{
	long tv[2] = { s, 0 };

	sys(SYS_select, 0, 0, 0, 0, (u64)tv, 0, 0);
}

/* One line per check; returns 1 if it passed. */
static int
check(long fd, const char *what, long ok)
{
	print(fd, ok ? "init: ok   " : "init: FAIL ");
	print(fd, what);
	print(fd, "\n");
	return ok != 0;
}

static long
open_file(const char *path, long flags)
{
	return sys(SYS_open, (u64)path, (u64)flags, 0644, 0, 0, 0, 0);
}

/* Reads until the buffer is full or the file ends. */
static long
read_all(long f, char *buf, long size)
{
	long got = 0;

	while (got < size) {
		long n = sys(SYS_read, (u64)f, (u64)(buf + got), (u64)(size - got), 0, 0, 0, 0);

		if (n < 0) {
			return n;
		}
		if (n == 0) {
			break;
		}
		got += n;
	}
	return got;
}

static int
file_is(const char *path, const char *want, long len)
{
	char buf[128];
	long f = open_file(path, O_RDONLY);
	long n;

	if (f < 0) {
		return 0;
	}
	n = read_all(f, buf, sizeof(buf));
	sys(SYS_close, (u64)f, 0, 0, 0, 0, 0, 0);
	if (n != len) {
		return 0;
	}
	for (long i = 0; i < len; i++) {
		if (buf[i] != want[i]) {
			return 0;
		}
	}
	return 1;
}

static char
pattern(long i)
{
	return (char)(i * 7 + (i >> 8) + (i >> 16));
}

/* What a failed read looked like. */
struct mismatch {
	long result;		/* last read(): 0 at the end of the file, or -errno */
	long length;		/* bytes read */
	long first, last;	/* offsets of the first and last wrong byte */
	long wrong;		/* how many were wrong */
	long got, want;		/* the first wrong byte */
	long healed;		/* wrong bytes that were right when looked at again */
};

/* Reads the whole file even after a mismatch, to see how much is wrong. */
static int
pattern_file(const char *path, long size, struct mismatch *m)
{
	char buf[4000];		/* deliberately not a multiple of the block size */
	long f = open_file(path, O_RDONLY);
	long at = 0, n;

	m->length = m->first = m->last = m->wrong = m->got = m->want = m->healed = 0;
	m->result = f;
	if (f < 0) {
		return 0;
	}
	while ((n = read_all(f, buf, sizeof(buf))) > 0) {
		for (long i = 0; i < n; i++, at++) {
			char c = buf[i];

			if (c == pattern(at)) {
				continue;
			}
			if (m->wrong++ == 0) {
				m->first = at;
				m->got = (unsigned char)c;
				m->want = (unsigned char)pattern(at);
			}
			m->last = at;
			m->healed += *(volatile char *)&buf[i] == pattern(at);
		}
	}
	sys(SYS_close, (u64)f, 0, 0, 0, 0, 0, 0);
	m->result = n;
	m->length = at;
	return n == 0 && at == size && m->wrong == 0;
}

static int
pattern_file_ok(const char *path, long size)
{
	struct mismatch m;

	return pattern_file(path, size, &m);
}

/* check() for a pattern file; explains a failure and how often it repeats. */
static void
check_pattern_file(long fd, const char *what, const char *path, long size)
{
	struct mismatch m, again;
	int bad = 0;

	if (check(fd, what, pattern_file(path, size, &m))) {
		return;
	}
	report(fd, "init:   last read()", m.result);
	report(fd, "init:   length", m.length);
	report(fd, "init:   wrong bytes", m.wrong);
	report(fd, "init:   first at", m.first);
	report(fd, "init:   last at", m.last);
	report(fd, "init:   got", m.got);
	report(fd, "init:   want", m.want);
	report(fd, "init:   right on second look", m.healed);
	for (int i = 0; i < 20; i++) {
		bad += !pattern_file(path, size, &again);
	}
	report(fd, "init:   bad in 20 more reads", bad);
}

static void
many_name(char *path, char *text, int i)
{
	const char *p = "/many/file000";
	int j;

	for (j = 0; p[j]; j++) {
		path[j] = p[j];
	}
	path[j] = 0;
	path[j - 1] = (char)('0' + i % 10);
	path[j - 2] = (char)('0' + i / 10 % 10);
	path[j - 3] = (char)('0' + i / 100);
	for (j = 0; j < 7; j++) {
		text[j] = path[6 + j];
	}
	text[7] = '\n';
}

/* Runs only on a real root filesystem; mockfs has no /etc. */
static void
filesystem_tests(long fd)
{
	static const char motd[] = "hello from HFS+\n";
	char path[24], text[8], link[32];
	long f, n, args[16];
	int bad = 0, ok;

	if (!file_is("/etc/motd", motd, sizeof(motd) - 1)) {
		f = open_file("/etc/motd", O_RDONLY);
		if (f == -2) {
			print(fd, "init: no files on this root, skipping filesystem tests\n");
			return;
		}
		report(fd, "init: open /etc/motd", f);
	}
	check(fd, "read a small file", file_is("/etc/motd", motd, sizeof(motd) - 1));
	check(fd, "read a file in nested directories", file_is("/a/b/c/d/deep", "deep\n", 5));
	n = sys(SYS_readlink, (u64)"/link", (u64)link, sizeof(link), 0, 0, 0, 0);
	check(fd, "read a symbolic link", n == 9 && link[0] == '/' && link[8] == 'd');
	check(fd, "open through the symbolic link", file_is("/link", motd, sizeof(motd) - 1));
	check(fd, "missing file gives ENOENT", open_file("/nothing", O_RDONLY) == -2);
	check_pattern_file(fd, "read a 1 MiB file", "/big.bin", BIG_SIZE);
	bad = 0;
	for (int i = 0; i < 50; i++) {
		bad += !pattern_file_ok("/big.bin", BIG_SIZE);
	}
	check(fd, "read it 50 more times", bad == 0);
	bad = 0;
	for (int i = 0; i < MANY_FILES; i++) {
		many_name(path, text, i);
		bad += !file_is(path, text, sizeof(text));
	}
	check(fd, "read 300 files in one directory", bad == 0);
	if (bad) {
		report(fd, "init: files that failed", bad);
	}
	check(fd, "root starts read-only", open_file("/new", O_RDWR | O_CREAT) == -30);

	for (int i = 0; i < 16; i++) {
		args[i] = 0;
	}
	n = sys(SYS_mount, (u64)"hfs", (u64)"/", MNT_UPDATE, (u64)args, 0, 0, 0);
	if (!check(fd, "remount read-write", n == 0)) {
		report(fd, "init: mount", n);
		return;
	}
	f = open_file("/new", O_RDWR | O_CREAT | O_TRUNC);
	ok = f >= 0;
	for (long at = 0; ok && at < 200000;) {
		char buf[3000];
		long len = 200000 - at < (long)sizeof(buf) ? 200000 - at : (long)sizeof(buf);

		for (long i = 0; i < len; i++) {
			buf[i] = pattern(at + i);
		}
		ok = sys(SYS_write, (u64)f, (u64)buf, (u64)len, 0, 0, 0, 0) == len;
		at += len;
	}
	check(fd, "create and write a file", ok);
	check(fd, "fsync", sys(SYS_fsync, (u64)f, 0, 0, 0, 0, 0, 0) == 0);
	sys(SYS_close, (u64)f, 0, 0, 0, 0, 0, 0);
	check(fd, "read the new file back", pattern_file_ok("/new", 200000));
	check(fd, "make a directory", sys(SYS_mkdir, (u64)"/newdir", 0755, 0, 0, 0, 0, 0) == 0);
	check(fd, "remove the directory", sys(SYS_rmdir, (u64)"/newdir", 0, 0, 0, 0, 0, 0) == 0);
	check(fd, "delete the file", sys(SYS_unlink, (u64)"/new", 0, 0, 0, 0, 0, 0) == 0 &&
	    open_file("/new", O_RDONLY) == -2);
	check_pattern_file(fd, "old files still read correctly", "/big.bin", BIG_SIZE);
}

struct shared {
	long fd;
	volatile u32 done;
};

/* Entered by the kernel with (pthread, port, func, arg, stack, flags). */
__attribute__((noreturn)) static void
thread_start(void *self, u32 port, void *func, struct shared *sh, void *stack, u32 flags)
{
	(void)self; (void)port; (void)func; (void)stack; (void)flags;
	report(sh->fd, "init: second thread, id", sys(SYS_thread_selfid, 0, 0, 0, 0, 0, 0, 0));
	sh->done = 1;
	for (;;) {
		sys(SYS_bsdthread_terminate, 0, 0, 0, 0, 0, 0, 0);
	}
}

__attribute__((noreturn, used)) void
init_main(void)
{
	/* The kernel requires 16-byte stack alignment for the new thread. */
	__attribute__((aligned(16))) char stack[8192];
	__attribute__((aligned(16))) char pthread[4096];
	struct shared sh = { 0, 0 };
	long rc;

	sh.fd = sys(SYS_open, (u64)"/dev/console", 2, 0, 0, 0, 0, 0);
	print(sh.fd, "\ninit: hello from user space\n");
	report(sh.fd, "init: pid", sys(SYS_getpid, 0, 0, 0, 0, 0, 0, 0));
	report(sh.fd, "init: main thread, id", sys(SYS_thread_selfid, 0, 0, 0, 0, 0, 0, 0));

	rc = sys(SYS_bsdthread_register, (u64)thread_start, 0, sizeof(pthread), 0, 0, 0, 0);
	report(sh.fd, "init: bsdthread_register", rc);
	rc = sys(SYS_bsdthread_create, 0, (u64)&sh, (u64)(stack + sizeof(stack)), (u64)pthread,
	    PTHREAD_START_CUSTOM, 0, 0);
	print(sh.fd, rc == (long)pthread ? "init: bsdthread_create ok\n" : "init: bsdthread_create FAILED\n");

	for (int i = 0; i < 5 && !sh.done; i++) {
		sleep_seconds(1);
	}
	print(sh.fd, sh.done ? "init: second thread finished\n" : "init: second thread did not run\n");

	for (int i = 1; i <= 3; i++) {
		sleep_seconds(1);
		report(sh.fd, "init: slept, seconds", i);
	}
	filesystem_tests(sh.fd);
	print(sh.fd, "init: all done, idling\n");
	/* The kernel panics if process 1 exits. */
	for (;;) {
		sleep_seconds(3600);
	}
}

__attribute__((naked, section(".text.start"))) void
_start(void)
{
	__asm__("mov x29, xzr\n\tmov x30, xzr\n\tb init_main");
}
