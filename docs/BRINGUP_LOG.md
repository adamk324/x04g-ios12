# XNU 4903 build bring-up log

Goal: get `kernel.development.bcm2837` (later `mt8167`) building from the
public XNU 4903 sources with a modern Xcode toolchain.

| # | Symptom | Cause | Fix |
|---|---|---|---|
| 1 | Job cancelled in 6 s, no steps | `macos-14` runner label unavailable/retired | `runs-on: macos-latest` |
| 2 | `sh -d: invalid option`, CTF noise | Xcode 26 removed `ctfconvert`/`ctfmerge`; XNU 4903 expands empty CTF vars into a broken command | `CTFCONVERT/CTFMERGE/CTFINSERT=/usr/bin/true` |
| 3 | `makekdebugevents.py: /usr/bin/python: bad interpreter` | Python 2-era shebang and syntax | patch 0001: convert to Python 3 |
| 4 | `patches/xnu-4903: No such file` in CI | `.gitignore` pattern `xnu-4903/` matched `patches/xnu-4903/` too | anchor ignores with `/xnu-4903/` |
| 5 | `can't open patch '../patches/...'` | glob expanded from workspace root while `git -C xnu` | `cd xnu` before `git apply` |
| 6 | `-d: invalid option` at `build_setup` | Xcode no longer ships `bison`; `HOST_BISON` empty in `SETUP/config/Makefile` | `brew install bison`, export `HOST_BISON` |
| 7 | same `-d` error from device map | `embedded_device_map` absent; `$(shell -db ...)` starts with `-db` | `EMBEDDED_DEVICE_MAP=/usr/bin/true`, `ARCH_STRING_FOR_CURRENT_MACHINE_CONFIG=arm64` |
| 8 | `-Wmissing-include-dirs` promoted to error | `-Werror` + `-Weverything` on 2018 code | `BUILD_WERROR=0` (and `BUILD_LTO=0` for now) |
| 9 | `CORE_NCTRS` undeclared (52×) | BCM2837 block in `board_config.h` has no KPC counter counts | patch 0002: define `CORE_NCTRS`/`UNCORE_NCTRS` |
| 10 | duplicate `DEFINITION__define__*` labels | `assym.s` sed assumed a strict `.ascii` two-line format; clang emits `.byte`/`.short` and one-line forms | patch 0003: awk extractor, de-duplicated, handles all forms |
| 11 | `mach_msg_destroy_from_kernel` undeclared | helper comes from an Apple-internal component, missing from public XNU | patch 0004: no-op macro in `mach/message.h` (port-right leak accepted for bring-up) |
| 12 | `os/firehose_buffer_private.h` not found | `os_log`/firehose support is closed; KDK contains neither the header nor `libfirehose_kernel` | patch 0005: vendor libdispatch's kernel header, stub the closed functions, drop `-lfirehose_kernel` |
| 13 | `AST_URGENT` invalid logical immediate | clang renders `.ascii "4"` as `.byte 52` (ASCII code); the text parser assigned 52 | patch 0006: genassym emits the numeric value with `.quad` |
| 14 | `__Block_copy` etc. undefined at link | Blocks runtime is `optional config_blocks`, not selected in this config | patch 0007: build `libclosure` unconditionally |
| 15 | duplicate `__firehose_*` globals | `subr_log.c` already defines them | patch 0005: remove the `log.c` copies |
| 16 | `print helpdoc` in LLDB macros | Python 2 scripts | patch 0008: syntax checker to Python 3 |
| 17 | LLDB macro syntax gate | remaining macros are Python 2; they are debugger aids | patch 0009: checker failure is non-fatal |

Environment: macOS runner with Xcode 26.6, SDK MacOSX 26.5. XNU 4903 is from
2018, so the remaining work is mostly modern-toolchain and closed-component
compatibility, not architecture.

## Result (2026-12-21)

First green build, GitHub Actions run `50888610541`:

- `kernel.development.bcm2837` - 9,570,424 bytes (stripped executable)
- `kernel.development.bcm2837.unstripped` - 11,696,584 bytes
- `kernel.development.bcm2837.a` - 73,311,544 bytes
- dSYM produced; artifact upload blocked by the account's Actions storage quota

The patches in `patches/xnu-4903/` are applied in order by the CI workflow.

## QEMU bring-up (2026-12-21, later)

Local QEMU on the user's Windows PC: QEMU 11.2, LLVM 23.1, make 4.4, Zig 0.17
(all via winget). `qemu-system-aarch64 -M raspi3b` runs our loader.

What works:

- `tools/stub/stub.S`: AArch64 loader stub. It prints on the PL011
  (`0x3F201000`, the UART QEMU captures), drops EL3 -> EL2 -> EL1
  (`SCR_EL3`, `HCR_EL2.RW`), then jumps to XNU with `x0 = boot_args`.
- `tools/xnu4903_image.py`: parses the XNU Mach-O, places segments at a 2 MiB
  congruent physical base, builds the ADT (`/arm-io` with `bcm2837-io`,
  interrupt-controller, timer, cpus, `/chosen/random-seed`) and the XNU 4903
  `boot_args` (256-byte command line).
- XNU reaches EL1h and executes deep into `arm_vm_init` / early kernel init.

Kernel fixes found this way:

| Patch | Problem |
|---|---|
| 0010 | BCM2837 console only had the mini-UART; add a PL011 option (`pl011=1`) |
| 0011 | no `-mcpu`; clang emitted ARMv8.x instructions the Cortex-A53 cannot execute |
| 0012 | early DRBG state buffer (264 B) too small; assert in `early_random` |

Panics fixed during bring-up (found by breaking on `_panic` with the QEMU
gdbstub, `tools/qemu_gdb.py`, and reading x0-x3):

| Missing ADT/kernel input | Assert |
|---|---|
| `/chosen/random-seed` (64 bytes) | `EntropyData needed ... but got ...` in `early_random` |
| DRBG state buffer 264 B | `erandom.drbg_info.size <= ...` |
| `/chosen/memory-map` node | `arm_vm_prot_init`, `DTLookupEntry` |
| `/defaults` node | `osfmk/arm/pmap.c:2774`, `err == kSuccess` |

Platform expert: **solved for bring-up**. Patch 0013 adds
`X04GPlatformExpert : IODTPlatformExpert` and replaces the panic fallback in
the built-in config table. It matches on `IOProviderClass` alone and the base
`configure()` creates the device-tree nubs. Serial output now shows
`X04GPlatformExpert: started`.

PRNG ordering: `register_and_init_prng()` is another closed-platform
function and is never called in the public tree, so `read_random()` locked a
NULL mutex during `IOPMrootDomain::start`. Patch 0014 falls back to the early
DRBG until the platform PRNG is registered.

Interrupt-masked watchdog: under TCG the scheduler maintenance path exceeded
the ~1 s limit. `cpu-factor=100` (existing boot arg) suppresses it for QEMU
testing; this is a harness tuning, not a hardware fix.

Hang after the platform expert: **cause found 2026-12-23**. It was first
logged as a timebase/`thread_terminate` spin, which was wrong: CPU 0 was in
`processor_idle`. The boot thread was blocked in `ml_get_max_cpus()`, called
from `commpage_populate()`, because nothing in the public tree calls
`ml_init_max_cpus()` on this platform. Patch 0016 does. With that call made
from the debugger, boot reaches `bsd_init` and panics in `pthread_init`
(`pthread kernel extension not loaded`). See HANDOFF.md section 11.

Fixed along the way: BCM2837 hardcoded the timebase to 1 MHz (the system
timer) while `ml_get_hwclock()` reads `CNTPCT_EL0`. Patch 0015 reads
`CNTFRQ_EL0` instead. `cpu-factor=100` suppresses the interrupt-masked
watchdog under TCG.

Tools: `tools/qemu_gdb.py` (gdbstub breakpoint and register dump),
`tools/qmp_regs.py` (QMP register/memory read), `tools/ci_errors.py`
(group CI compiler errors), `tools/run_qemu_visible.ps1` (visible console).

First boot on the clock: **2026-12-23**. `fastboot boot` of the MT8167 kernel
reaches `init: all done, idling`. Two problems appeared only there: console text
with alpha 0 (invisible on this display) and a test program built without
`-ffixed-x18`. See HANDOFF.md section 11.
