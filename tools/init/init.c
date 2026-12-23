/*
 * First user process for bring-up, served as /sbin/launchd by mockfs.
 *
 * Freestanding: raw XNU system calls, no libSystem and no writable data
 * segment. tools/mk_init.py compiles it and wraps it in a static Mach-O.
 * Every check prints a line on /dev/console, which is the serial port.
 */
typedef unsigned long u64;
typedef unsigned int u32;

enum {
	SYS_write = 4, SYS_open = 5, SYS_getpid = 20, SYS_select = 93,
	SYS_bsdthread_create = 360, SYS_bsdthread_terminate = 361,
	SYS_bsdthread_register = 366, SYS_thread_selfid = 372,
};

#define PTHREAD_START_CUSTOM 0x01000000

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
