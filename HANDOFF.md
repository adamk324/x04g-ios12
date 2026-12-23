# HANDOFF — X04G iOS 12 bring-up

Date: 2026-12-23
Repo: https://github.com/adamk324/x04g-ios12 (public)
Local: `C:\Users\adamk\tests\x04g-ios12`

## 1. Goal

Bring an Apple-derived system up on the Xiaomi Mi Smart Clock X04G
(MediaTek MT8167, 4× Cortex-A35, 1 GiB RAM, 4 GB eMMC, 800×480 panel).

- Target userland: iOS 12.5.x arm64 (last iOS supporting 1 GiB devices).
- Target kernel: source-built XNU 4903 (Darwin 18 / iOS 12 generation),
  not an Apple kernelcache.
- Target UI (user's stated goal): iOS UI on the panel, working Settings and
  a working browser.
- The clock is the target. QEMU is only the bring-up/validation harness.

This is not a UI recreation and not a genuine iOS install under Apple's
security model; see `x04g-ios-port/FEASIBILITY_REPORT.md` in the previous
project directory for the feasibility analysis.

## 2. What works now (tested)

| Item | State | Evidence |
|---|---|---|
| XNU 4903 ARM64 build | **Works** | CI green; `kernel.development.bcm2837` 9,570,424 B stripped |
| Kernel boots in QEMU raspi3b | **Partially** | Boots to user space in about 10 s: mounts an HFS+ root from a RAM disk and runs our test program as process 1 (section 11) |
| PL011 console in XNU | **Works** | `pl011=1` boot arg; kernel text visible on QEMU serial |
| Platform expert | **Starts** | `X04GPlatformExpert: started` |
| iOS 12 root extraction | **Works** | Root DMG is unencrypted APFS; mounted on macOS runner; 4.1 GiB used |
| Root pruning | **Works** | Pruned copy measured at 3.3 GiB |
| Local QEMU on the user's PC | **Works** | QEMU 11.2; bare-metal PL011 test prints `PL011 HELLO` |
| GDB stub debugging | **Works** | Hardware breakpoint at `_panic` VA returns x0–x3; `tools/qemu_threads.py` backtraces blocked threads |
| MT8167 kernel on the clock | **Boots to user space** | 2026-12-23: `fastboot boot`, HFS+ root from a RAM disk, every `init.c` check passes; log on the panel (section 11) |
| LK boot chain facts | Documented | From `X04G_LINUX` analysis of this unit's LK |

## 3. What is not working

- XNU boots only to our own test program, not to iOS userland. The hang after the platform expert is
  fixed (patch 0016), and so is the `pthread_init` panic (0017, 0018)
  and the missing crypto (0019, 0020). HFS+ works from
  a RAM disk, but there is no storage driver, so iOS files are out of reach.
- On the clock the root is a RAM disk: there is no eMMC driver yet.
- No iOS userland has been run, only `tools/init/init.c`.

## 4. Repository layout

```
.github/workflows/xnu-build.yml         build XNU 4903 + optional QEMU test
.github/workflows/ios12-inventory.yml   mount/measure/prune the iOS 12 root
patches/xnu-4903/                       30 patches applied to XNU 4903 in order
tools/                                  IPSW, QEMU, loader and debugging tools
docs/                                   plan, platform notes, measurements, log
HANDOFF.md                              this file
```

Reference clones (gitignored, not part of the repo): `ios-sweet/`,
`xnu-4903/`, `xnu-4570/`, `pieboot/`.

## 5. How to build the kernel

CI does it; there is no local macOS toolchain on this PC.

Workflow: `.github/workflows/xnu-build.yml`, dispatched with:

```
gh workflow run xnu-build.yml \
  -f xnu_ref=xnu-4903.221.2 \
  -f patch_dir=patches/xnu-4903 \
  -f machine_config=BCM2837 \
  -f kernel_config=DEVELOPMENT \
  -f keep_going=false \
  -f qemu_test=false \
  -f runner_label=macos-26
```

The job:

1. clones `apple-oss-distributions/xnu` at the requested ref;
2. applies every patch in `patch_dir` in order with `tools/apply_patches.sh`;
   the job fails at the first patch that does not apply, or if there are none;
3. links the KDK into the SDK (`$SDKROOT/usr/local/{include,lib}/kernel`);
4. installs bison;
5. runs:

```
make BUILD_WERROR=0 BUILD_LTO=0 CWARNFLAGS=-w CXXWARNFLAGS=-w \
     ARCH_CONFIGS=ARM64 KERNEL_CONFIGS=DEVELOPMENT \
     MACHINE_CONFIGS=BCM2837 SDKROOT=$(xcrun --show-sdk-path) \
     -j$(sysctl -n hw.ncpu)
```

with `CTFCONVERT/CTFMERGE/CTFINSERT=/usr/bin/true`,
`EMBEDDED_DEVICE_MAP=/usr/bin/true` and
`ARCH_STRING_FOR_CURRENT_MACHINE_CONFIG=arm64`.

The built kernel is published as a release asset in `xnu-4903-builds`
(Actions artifact quota on the account is exhausted).

## 6. How to run it in QEMU

### 6.1 Get the kernel

```
gh release download xnu-4903-builds -D out --clobber -p "kernel.development.bcm2837*"
```

### 6.2 Build the QEMU image

```
python tools/xnu4903_image.py \
  --kernel out/kernel.development.bcm2837.unstripped \
  --out out/qemu \
  --cmdline "debug=0x8 serial=3 keepsyms=1 -noprogress pl011=1 cpu-factor=100"
```

This parses the Mach-O, places it at phys 0x10000000, builds the ADT and the
XNU 4903 `boot_args`, and writes `out/qemu/ram.bin`, `out/qemu/stub.bin` and
`out/qemu/run.txt`.

To boot into the test program instead of waiting for a disk, add a RAM disk
(the kernel needs patches 0021 to 0027). A Mach-O file as the disk uses mockfs;
an HFS+ volume is mounted as such:

```
python tools/mk_init.py --out out/init.macho
python tools/xnu4903_image.py ... --ramdisk out/init.macho --cmdline "... rd=md0"
```

### 6.3 Run

The generated command (QEMU 11.2 on Windows):

```
qemu-system-aarch64 -M raspi3b -cpu cortex-a53 -smp 4 -m 1G -display none \
  -serial file:serial0.txt \
  -device loader,file=out/qemu/stub.bin,addr=0x80000,force-raw=on \
  -device loader,file=out/qemu/ram.bin,addr=0x10000000,force-raw=on \
  -device loader,addr=0x80000,cpu-num=0 -no-reboot
```

Visible console (PowerShell, opens a window on the user's screen):

```
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
.\tools\run_qemu_visible.ps1 -Bin out\qemu\stub.bin -RamBin out\qemu\ram.bin
```

### 6.4 Debug a hang

The gdbstub only shows running CPUs. If CPU 0 is in `processor_idle`, the
problem is a blocked thread. Add `-gdb tcp:127.0.0.1:1234` to the QEMU command
and list every thread's backtrace:

```
python tools/qemu_threads.py --kernel out/kernel.development.bcm2837.unstripped
```

Its structure offsets are for this kernel config. `lldb` can also attach with
`gdb-remote 127.0.0.1:1234`.

### 6.5 MT8167 kernels

Build with `-f machine_config=MT8167`; the kernel is `kernel.development.mt8167`.
QEMU's `virt` machine stands in for the clock: Cortex-A35, a GICv2 behind
secure firmware, and RAM at `0x40000000`. To log to a 480x800 framebuffer with
no serial port, as on the clock:

```
python tools/xnu4903_image.py --machine virt --kernel out/kernel.development.mt8167.unstripped \
  --out out/qemu-mt --ramdisk out/hfs-root.img --screen 480x800 --no-uart \
  --cmdline "debug=0x8 keepsyms=1 -noprogress cpu-factor=100 rd=md0"
```

Run the printed command with `-qmp tcp:127.0.0.1:4444,server,nowait` added, and
use `tools/qemu_screen.py` to see the screen. Leave out `--screen` and
`--no-uart` and add `serial=3` for a serial log.

### 6.6 Rebuild the loader stub (only if `tools/stub/stub.S` changes)

```
zig cc --target=aarch64-freestanding -nostdlib -o out/stub.elf tools/stub/stub.S
llvm-objcopy -O binary out/stub.elf tools/stub/stub.bin
```

The same for `stub_virt.S`, with LLVM only (the `.bin` files are not in git):

```
clang --target=aarch64-none-elf -c -x assembler-with-cpp tools/stub/stub_virt.S -o out/stub.o
ld.lld --image-base=0 -Ttext=0x40200000 -e 0 -o out/stub.elf out/stub.o
llvm-objcopy -O binary -j .text out/stub.elf tools/stub/stub_virt.bin
```

The clock's own shim, `tools/stub/stub_x04g.S` (used by `tools/mk_x04g_boot.py`):

```
clang --target=aarch64-none-elf -c tools/stub/stub_x04g.S -o out/stub.o
ld.lld --image-base=0 -Ttext=0x40080000 -e 0 -o out/stub.elf out/stub.o
llvm-objcopy -O binary -j .text out/stub.elf tools/stub/stub_x04g.bin
```

### 6.7 The X04G RAM-boot image (`tools/mk_x04g_boot.py`)

The clock's LK, on the 64N2 path, gunzips the boot image's kernel to
`0x40080000` and jumps there in AArch64. So the tool builds one blob:

```
0x40080000  shim (stub_x04g.bin): paint the panel, drop to EL1, x0 = boot_args
0x40200000  XNU Mach-O (phys_base), then HFS+ RAM disk (md0), ADT, boot_args
```

The ADT describes the clock: GIC-400 GICD `0x10310000` / GICC `0x1032f000`
(from `mt8516.dtsi`), UART `0x11005000`, framebuffer `0x7f2c0000` 480x800
a8r8g8b8 (measured over ADB). XNU-managed RAM is capped at `0x54000000`, below
`persistent_ram`/ATF, so the firmware's RAM is untouched; the framebuffer sits
above it. The blob is gzip'd and wrapped in a header v2 boot image cloned from
the stock `boot.img` (its DTB section reused, `bootopt=...,64N2`, kernel address
`0x40080000`), which the stock LK accepts for `fastboot boot`.

**Tested (QEMU):** the identical single-blob + shim handoff -- shim prepended,
started by the loader at the blob's address -- boots to `init` (all 16 file
checks, pthread) with QEMU's addresses. The boot image parses, its gzip
round-trips, and nothing lands in firmware RAM.

**Tested on the clock (2026-12-23):** LK runs the shim, the framebuffer address,
the GIC and the physical timer (IRQ 30) are right, and the kernel boots to `init`.

Three things matter on the clock that QEMU does not show:

- The display blends by alpha. XNU's 32-bit console colours have alpha 0, so its
  text was invisible; the image builder makes the palette opaque.
- The shim turns the watchdog off, or a hang resets the clock in 10 to 25 s.
- The shim cleans the caches for the image and the panel and sets `SCTLR_EL1`.
  This is a precaution: it was added together with other changes and has not
  been shown to be needed.

- LK leaves three full-screen display layers on, blended by alpha: the panel's
  picture at `0x7f2c0000`, and its own at `0x7f437000` and `0x7f849000`, which
  put its "USB Transferring" text on top of ours. The shim erases LK's two.
  Turning those layers off in `OVL_SRC_CON` instead garbled the panel.
- The display's registers need 32-bit reads: with 16-bit ones the shim erased
  nothing. `tools/mk_x04g_test.sh x04g_regs` builds an image that prints them.

LK's limits, from its disassembly: it runs at `0x56000000`, unpacks at most
200 MB, and puts its device tree at `0x54000000`.

### 6.8 Finding a hang on the clock (`tools/xnu_trace.py`)

If a kernel shows no text, this makes a copy that draws a coloured bar before
each of 37 early boot steps, and prints the first exception and panic in hex. It
patches the built kernel, so no rebuild is needed:

```
python tools/xnu_trace.py --board clock --out out/kernel.trace.clock
python tools/mk_x04g_boot.py --kernel out/kernel.trace.clock --stock <boot.bin> --out out/x04g-trace.img
```

`--board virt` makes one for QEMU, and `--stop-at N` tests the trace itself. The
panel is mounted sideways, so rows appear as columns. `stub_x04g_spin.S` is a
shim that only paints the panel green, to test the shim without a kernel.

## 7. Kernel patches (patches/xnu-4903/, applied in order)

| Patch | File(s) | Why |
|---|---|---|
| 0001 bsd-makekdebugevents-python3 | `bsd/kern/makekdebugevents.py` | XNU 4903 script has a Python 2 shebang and syntax; modern macOS has no `python` |
| 0002 bcm2837-kpc-counter-counts | `pexpert/pexpert/arm64/board_config.h` | BCM2837 block lacked `CORE_NCTRS`/`UNCORE_NCTRS`; 52 compile errors |
| 0003 assym-awk-extractor | `osfmk/conf/Makefile.template` | the 2018 `sed` assumed a strict two-line `.ascii` format; modern clang emits `.byte`/`.short` and one-line forms |
| 0004 mach-msg-destroy-stub | `osfmk/mach/message.h` | `mach_msg_destroy_from_kernel` is supplied by a closed Apple component; no-op macro for bring-up (leaks port rights) |
| 0005 open-firehose-support | `EXTERNAL_HEADERS/os/firehose_buffer_private.h`, `libkern/os/log.c`, `makedefs/MakeInc.def` | `os_log` needs libdispatch's private firehose header and closed `libfirehose_kernel`; vendor the header and stub the symbols |
| 0006 genassym-numeric-quad | `osfmk/arm64/genassym.c` | clang renders `.ascii "4"` as `.byte 52` (ASCII code); emit the numeric value with `.quad` instead |
| 0007 blocks-runtime-standard | `libkern/conf/files` | Blocks runtime was `optional config_blocks`, not selected; link failed on `__Block_copy`, `__NSConcreteStackBlock` |
| 0008 lldbmacros-python3 | `tools/lldbmacros/core/syntax_checker.py` | Python 2 syntax; `/dev/null` cfile rejected by Python 3.15; use `compile()` |
| 0009 lldbmacros-check-nonfatal | `makedefs/MakeInc.rule` | remaining LLDB macros are Python 2 debugger aids; do not gate the kernel build on them |
| 0010 bcm2837-pl011-console | `pexpert/arm/pe_serial.c` | BCM2837 console only had the mini-UART; QEMU captures the PL011. Adds `pl011=1` |
| 0011 bcm2837-cortex-a53 | `makedefs/MakeInc.def` | no `-mcpu`; clang emitted ARMv8.x instructions the Cortex-A53 cannot execute |
| 0012 early-random-state-size | `osfmk/prng/random.h` | `EARLY_RANDOM_STATE_STATIC_SIZE` 264 was too small for this corecrypto config; assert in `early_random` |
| 0013 minimal-platform-expert | `iokit/Kernel/X04GPlatformExpert.cpp` (new), `iokit/KernelConfigTables.cpp`, `iokit/conf/files` | concrete iOS platform kext is closed; `IODTPlatformExpert` is abstract. Adds a minimal subclass and replaces the panic fallback |
| 0014 read-random-early-fallback | `osfmk/prng/prng_random.c` | `register_and_init_prng()` is a closed-platform function never called in the public tree; `read_random` locked a NULL mutex |
| 0015 bcm2837-cntfrq | `pexpert/arm/pe_identify_machine.c` | hardcoded 1 MHz timebase while `CNTPCT_EL0` runs at 62.5 MHz (QEMU) / 19.2 MHz (Pi); read `CNTFRQ_EL0` |
| 0016 platform-expert-max-cpus | `iokit/Kernel/X04GPlatformExpert.cpp` | `ml_get_max_cpus()` blocks the boot thread forever unless a closed platform kext causes `ml_init_max_cpus()`; call it with 1 (boot CPU only) |
| 0017 import-libpthread-kext | `bsd/pthread/kext/` (new) | unmodified kernel files from Apple's `libpthread-330.220.2`, the release matching XNU 4903.221.2; `pthread.kext` is a separate project |
| 0018 builtin-pthread | `bsd/pthread/kext/`, `bsd/pthread/pthread_shims.c`, `bsd/conf/files` | build that code into the kernel and register it from `pthread_init()` |
| 0019 import-bearssl | `libkern/crypto/bearssl/` (new) | unmodified files from BearSSL (MIT), commit `7bea48e5` |
| 0020 bearssl-crypto-functions | `libkern/crypto/bearssl_crypto.c` (new), `libkern/conf/files`, `bsd/kern/bsd_init.c` | fill `g_crypto_funcs`, which Apple's `corecrypto.kext` normally does; registered from `bsd_early_init()` |
| 0021 enable-mockfs | `config/MASTER.arm64.bcm2837` | no arm64 config builds mockfs, XNU's minimal root filesystem that serves a RAM disk as `/sbin/launchd` |
| 0022 platform-expert-register | `iokit/Kernel/X04GPlatformExpert.cpp`, `iokit/KernelConfigTables.cpp` | `IOSecureBSDRoot()` asserted because the platform expert was not registered; also ends the 30 s waits for `IORTC` and `IOBSD` |
| 0023 mockfs-memdev-64bit | `bsd/sys/disk.h`, `bsd/miscfs/mockfs/mockfs.h` | 32-bit page numbers cut off the RAM disk's kernel address |
| 0024 bcm2837-uart-macros | `pexpert/pexpert/arm64/BCM2837.h` | unparenthesised macros scaled PL011 offsets by 4: wrong registers, endless phantom input |
| 0025 import-hfs-kext | `bsd/hfs/` (new) | unmodified kernel files from Apple's `hfs-407.30.1`; the release matching this XNU (407.200.4) was published without its kernel source |
| 0026 builtin-hfs | `bsd/hfs/hfs_builtin*`, `bsd/conf/`, `bsd/kern/bsd_init.c` | build HFS+ into the kernel and register it after `vfsinit()`; per-file encryption and the original HFS format are off |
| 0027 mockfs-require-macho | `bsd/miscfs/mockfs/mockfs_vfsops.c` | mockfs accepted any disk and is tried first, so HFS+ could never be root |
| 0028 mt8167-board | `osfmk/arm64/gic.c` (new), `pexpert/`, `config/MASTER.arm64.mt8167` (new) | MT8167 machine config: GICv2, timer as IRQ 30, 16550 console, and the log on the framebuffer from early boot |
| 0029 panic-on-screen | `osfmk/kern/printf.c`, `pexpert/arm/pe_init.c` | without a serial port, panics printed every character twice; without a panic region they faulted and looped |
| 0030 repeat-panic-message | `osfmk/kern/debug.c` | the report is longer than the clock's screen, so repeat what went wrong at the end |

## 8. Project files changed and why

| File | Purpose |
|---|---|
| `.github/workflows/xnu-build.yml` | macOS CI build of XNU 4903 with patch queue, KDK support, QEMU test switch, release-asset publishing |
| `.github/workflows/ios12-inventory.yml` | downloads the iOS 12 root DMG on a macOS runner, mounts it with `hdiutil`, measures sizes, runs the pruning script |
| `.gitignore` | keeps reference clones, `out/`, logs and serial captures out of git |
| `README.md` | project overview and key findings |
| `docs/IOS12_PORT_PLAN.md` | staged plan, UI-first target, QEMU harness, two bootloader front ends, clock framebuffer debugging requirements |
| `docs/MT8167_PLATFORM.md` | design notes for an MT8167 machine config: ADT requirements, GIC-400, timer, UART, files to touch |
| `docs/VERSION_COMPARISON.md` | measured iOS 7–12 root sizes, pruning budget, 11.4.1 assessment |
| `docs/BRINGUP_LOG.md` | running log of every build/boot fix and the current blocker |
| `tools/ipsw_probe.py` | read an IPSW ZIP directory over HTTP Range; BuildManifest; DMG/kernelcache identification |
| `tools/dmg_preview.py` | parse UDIF `koly`/`mish`, reconstruct a DMG partition prefix, identify APFS/HFS+ |
| `tools/ipsw_download.py` | stream one IPSW entry over HTTP Range |
| `tools/ci_errors.py` | summarize compiler errors from a failed Actions run; saves the raw log |
| `tools/xnu4903_image.py` | Mach-O parser, ADT builder, XNU 4903 `boot_args`, QEMU image generator |
| `tools/qemu_gdb.py` | minimal GDB-RSP client for QEMU: breakpoints, registers, memory strings |
| `tools/qemu_threads.py` | backtrace all XNU threads, including blocked ones, over the gdbstub |
| `tools/apply_patches.sh` | apply the patch queue in order; fail on the first patch that does not apply |
| `tools/qemu_screen.py` | save the guest framebuffer as a PNG |
| `tools/stub/stub_virt.S` | loader stub for the MT8167 kernel on QEMU virt: secure-world interrupt setup, EL3 to EL1 |
| `tools/qmp_regs.py` | QMP register/memory queries |
| `tools/mk_pi_image.py` | wrap a raw AArch64 binary in the Linux arm64 Image header |
| `tools/run_qemu_visible.ps1` | launch QEMU in a visible console with serial on stdio; optional RAM image |
| `tools/prune_ios12.sh` | copy the iOS root into a sparse HFS+ image, excluding languages/fonts/assets/apps; measure |
| `tools/qemu_pieboot.sh` | build pieboot, adapt `boot_args` to 256 bytes, bundle the kernel, run QEMU (not working yet) |
| `tools/stub/stub.S`, `stub.bin` | AArch64 loader stub: PL011 marker, EL3→EL2→EL1 drop, jump to XNU; last 16 bytes are patched with `boot_args`/entry |
| `tools/init/init.c`, `tools/mk_init.py` | first user program and the static Mach-O builder for it (clang and lld only) |
| `tools/mk_hfs_image.sh`, `tools/set_init.py` | make HFS+ test volumes on a Mac (CI publishes them as `hfs-test*.img`), then put our program into one |
| `tools/mk_x04g_boot.py`, `tools/stub/stub_x04g.S` | the clock's RAM-boot image and its shim (section 6.7) |
| `tools/xnu_trace.py`, `tools/stub/trace.c` | draw early boot progress and exceptions on the panel (section 6.8) |
| `tools/mk_x04g_test.sh`, `tools/stub/x04g_panel.h` | build small test programs that run on the clock in place of XNU |
| `tools/stub/x04g_regs.c` | print the display's registers on the panel (section 6.7) |
| `tools/stub/emmc_ro.h`, `tools/stub/x04g_msdc.h` | read-only eMMC access: can only send commands 7, 10, 13 and 17 (read one block) |
| `tools/stub/x04g_emmc.c` | print the eMMC chip's ID |
| `tools/stub/x04g_gpt.c`, `tools/stub/gpt_check.h` | print checksums of the eMMC's partition table |
| `tools/tests/emmc_test.c`, `tools/tests/emmc_mock.h` | test those on the PC against a pretend chip; given a full backup, prints what the clock should show |
| `tools/tests/crypto/` | build the kernel crypto code on the PC and compare it with OpenSSL (`run.sh <patched-xnu-tree>`) |
| `tools/tests/hello.s`, `hello_pl011.S` | bare-metal UART tests (AUX mini-UART and PL011) |

## 9. Code and information from other projects

| Project | License | How used |
|---|---|---|
| `apple-oss-distributions/xnu` | APSL-2.0 | Kernel source; our 30 patches are the changes |
| `swiftlang/swift-corelibs-libdispatch` | Apache-2.0 | `os/firehose_buffer_private.h` subset vendored in patch 0005 (license retained) |
| `apple-oss-distributions/libpthread` | APSL-2.0 | `kern/` from 330.220.2 (patch 0017); arm64 thread register setup from 416.100.3 (patch 0018), which 330.220.2 omits |
| BearSSL (`bearssl.org`) | MIT | AES, DES, GHASH, ChaCha20, MD5, SHA-512 and RSA code (patch 0019, licence included) |
| `apple-oss-distributions/hfs` | APSL-2.0 | `core/` and an encodings file from 407.30.1 (patch 0025) |
| `dipa-studio/ios-sweet` | MIT | Architecture reference for XNU porting; its `qemu-sweet.py`/`mkadt.py` informed our QEMU/image tools. Its patches were **not** reused (only 1/81 applies to 4903) |
| `blueberrypieos/pieboot` | BSD-2-Clause | Reference XNU bootloader; `qemu_pieboot.sh` builds it with a 256-byte `boot_args` adaptation. Not yet booting |
| `mouseos/xnu_*` (Benesse A04BR3) | MIT (`LICENSE.port`) | Design reference for an MT8167 XNU shim/ADT; no code copied |
| `lscorcia/linux` | GPL-2.0 | X04G device tree and driver facts as hardware reference; no code copied into XNU |
| `adamk324/X04G_LINUX` | user's own | Hardware and boot-chain facts from this unit |
| `Informatic/xiaomi-x04g-research`, `octathorp/x04g_tools`, `bkerler/mtkclient` | their own | Teardown, unlock and tooling documentation |

## 10. What was tried and failed

| Attempt | Result |
|---|---|
| pieboot as QEMU loader (raspi3b and virt) | No serial output; pieboot spins in its UART wait loop |
| AUX mini-UART output under QEMU raspi3b | Not connected to `-serial`; PL011 is the captured UART |
| Direct EL3→EL1 `eret` | `Illegal exception return at EL3`; EL3→EL2→EL1 works |
| XNU 4570 / iOS 11.4.1 build | Public makefiles support only X86_64/X86_64H; no ARM64 build path |
| `macos-14` runner label | Job cancelled instantly (label unavailable) |
| `macos-latest` runners | Two jobs cancelled after exactly 15 min in queue. `macos-15` works but once queued over 14 min; `macos-26` (Xcode 26.6) works too, but both sometimes queue for over 10 min. `macos-26-intel` also builds the kernel (about 4 min) and has its own queue. Queue the same commit on several and cancel the slower ones |
| Actions artifact upload | Account storage quota exhausted; release assets used instead |
| `timebase_validation=0` | Did not remove the current spin |
| Many assym extractor variants | Fixed by patch 0003 + 0006 (numeric `.quad`) |
| CTF tools (`ctfconvert`/`ctfmerge`) | Removed from modern Xcode; stubbed to `/usr/bin/true` |

## 11. Current error

### Solved: hang after `X04GPlatformExpert: started`

The old diagnosis (a timebase/`thread_terminate` spin, possibly SMP) was
wrong. CPU 0 was in the idle loop: `Call_continuation -> idle_thread ->
processor_idle`. The timer worked and scheduler maintenance kept running.

`tools/qemu_threads.py` showed the blocked boot thread:

```
kernel_bootstrap_thread -> vm_commpage_init -> commpage_populate
  -> ml_get_max_cpus -> thread_block
```

`ml_get_max_cpus()` waits with no timeout for `ml_init_max_cpus()`. The only
public caller of that is `IOCPUInterruptController::initCPUInterruptController()`,
which the closed platform kext drives. Patch 0016 calls `ml_init_max_cpus(1)`
from `X04GPlatformExpert::start()`.

Evidence:

- old kernel, untouched: `ml_init_max_cpus` is not reached in 30 s;
- old kernel, with the debugger making the patch's call at the patch's call
  site: the hang is gone and `bsd_init` runs;
- kernel built with patch 0016 (CI run `51384704176`): same result, with and
  without a debugger attached.

### Solved: pthread panic

`pthread_init` panicked with `pthread kernel extension not loaded`. Patches
0017 and 0018 build Apple's pthread kext code into the kernel. Built in CI run
`51390786419`; `pthread_init` now passes in QEMU, with and without a debugger.

### Solved: no corecrypto

`tcp_init` crashed because `g_crypto_funcs` was NULL. Patches 0019 and 0020
supply the table from BearSSL. Built in CI run `51398435469`.

### Solved: first user process

The remaining blockers were found by skipping each one in the debugger, then
fixed in patches 0021 to 0024 (CI run `51403171555`). Without a debugger the
kernel now prints:

```
BSD root: md0, major 2, minor 0
load_init_program: attempting to load /sbin/launchd
init: hello from user space
init: pid: 1
init: bsdthread_create ok
init: second thread finished
init: slept, seconds: 3
init: all done, idling
```

`launchd.development: errno 2` before that is normal: development kernels try
that name first.

### Solved: HFS+ root

Patches 0025 to 0027 worked in their first build (CI run `51409851554`). Both
test volumes, plain and journaled, were made by Apple's `hdiutil`. On each,
all 16 checks in `tools/init/init.c` pass: small, 1 MiB and nested files, a
symbolic link, 300 files in one directory, then a read-write remount and
creating, writing, syncing, reading back and deleting. Four boots each.
mockfs still boots.

### Solved: MT8167 kernel in QEMU

Patches 0028 to 0030 (last CI run `51418340746`). On QEMU `virt`, set up like
the clock, the kernel boots to the test program and passes all 16 file checks,
with a serial log and with only a 480x800 framebuffer. Two forced panics, an
error message and a bad memory access, both end with a readable
`==== What went wrong ====` on that screen.

### Solved: first boot on the clock

The first images showed a green flash and then nothing, which looked like an
early hang. `tools/xnu_trace.py` showed interrupts arriving and user space
starting: the kernel was running with transparent text (section 6.7).

With visible text, one check failed on the clock only: `read a 1 MiB file`. The
kernel was right. `init.c` was built without `-ffixed-x18`, and XNU overwrites
`x18` on every return to user space, so an interrupt at the wrong instruction
made a correct byte look wrong. **All code built for this user space needs
`-ffixed-x18`.** With it, that check and 50 more full reads pass on the clock.

### Current

No known crash or hang, in QEMU or on the clock. `vm_swap_create_file failed` in
the clock's log is expected: the test root has nowhere to put a swap file.

## 12. Next step

The clock is the target, so work goes to its hardware. QEMU stays a test
harness: no drivers for devices the clock does not have.

1. **Done.** Backup made and restore rehearsed (2026-12-23). The whole eMMC
   was read over ADB while the clock ran an Android 16 GSI (kept outside this
   repo at `E:\X04G_BACKUP\2026-12-23-android16`); every partition except
   `userdata` matches SHA-256 sums made on the clock. BootROM (download) mode
   then read `lk`/`recovery` byte-exact, and `recovery` was written back and
   read again identical -- so the backup is restorable. mtkclient needs the raw
   USB path (no `--serialport`) and a Windows reboot after installing UsbDk.
   Read one stream at a time: the clock restarted (power loss) during three
   parallel ADB reads.
2. **Done.** The kernel boots on the clock from RAM (2026-12-23):

   ```
   python tools/mk_x04g_boot.py \
       --stock E:/X04G_BACKUP/2026-12-23-android16/partitions/boot.bin \
       --out out/x04g-xnu.img
   fastboot boot out/x04g-xnu.img        # RAM boot, writes nothing
   ```

   The screen flashes green (the shim ran), then shows the XNU log sideways,
   ending at `init: all done, idling`. If it does not, use section 6.8.

3. Write a driver for the clock's eMMC (MSDC0, `0x11120000`), read-only at
   first. The pruned iOS root is 3.3 GiB and the clock has 1 GiB of RAM, so
   iOS files need it. It can only be tested on the clock.
   Steps, all without any write or erase command: read the chip's ID (**done
   2026-12-23**), read the partition table (**done 2026-12-23**), compare more
   blocks with the backup, then a disk driver in XNU.

   What the clock showed: LK leaves the controller running (eMMC mode, clock
   stable) and the chip selected and ready, at address 1. Commands and single
   block reads work by polling, with data through `MSDC_RXDATA` (PIO), and
   without interrupts, DMA, clock setup or tuning. Blocks 0 to 33 and the last
   one, `0x747fff`, match the backup's checksums with no block read twice.
   Longer and faster reads are untested.

   The ID holds the chip's serial number: do not put it in this public repo.
4. Add a real clock (RTC in the MT6392 PMIC). Patch 0022 announces `IORTC`
   without a driver, so the calendar starts at zero.
5. SMP: an `IOCPU` driver, `ml_processor_register()` and a way to release the
   secondaries. `ml_init_max_cpus(1)` must be raised then; only its first call
   takes effect.

Known crypto limits:

- AES-ECB/CTR, DES-CBC, RC4, Blowfish, CAST and XTS padding are NULL; no
  kernel source uses them.
- ChaCha20-Poly1305 `incnonce` returns an error (unused, undocumented).
- Random numbers come from `read_random()`, which patch 0014 still backs
  with the early-boot generator. It is seeded only from
  `/chosen/random-seed` and is not safe with more than one CPU.
  `register_and_init_prng()` must be solved before real use.
- AES is constant-time software, so it is slow.

## 13. Tested vs assumed

**Tested in this environment:**

- XNU 4903 builds for ARM64/BCM2837; the kernel binary exists.
- The kernel runs in QEMU, prints to the PL011 console, and starts the
  platform expert.
- The hang's cause, and that a CI-built kernel with patch 0016 boots past it.
- That `pthread_init` passes with patches 0017 and 0018, and `tcp_init` with
  0019 and 0020.
- The workflow applies all 30 patches on GitHub. The failure path was only
  tested by running the script locally.
- That HFS+ roots, plain and journaled, can be read and written (section 11).
- That the MT8167 kernel boots to `init.c` on the clock with every check
  passing, and that the framebuffer is 480x800 a8r8g8b8 at `0x7f2c0000`. The
  picture is sideways: the panel is mounted rotated.
- That the kernel boots to `tools/init/init.c` from a RAM disk without a
  debugger: console output, system calls, timed sleeps and a second thread.
- That the MT8167 kernel boots on QEMU `virt` with only a framebuffer, and that
  panics are readable there (section 11).
- That a Cortex-A35 in the normal world gets the timer as GIC interrupt 30 on
  QEMU `virt` after `stub_virt.S` (bare-metal probe).
- All 30 patches apply to a clean `xnu-4903.221.2`; `tools/apply_patches.sh`
  fails on a stale patch and on an empty directory.
- The crypto code of patch 0020 matches OpenSSL on thousands of random inputs
  per algorithm and exact arithmetic on Poly1305 edge cases, as an x86-64
  build on the PC (`tools/tests/crypto`).
- iOS 12.5.8 root DMG is unencrypted APFS; 4.1 GiB used; pruned copy 3.3 GiB.
- IPSW root sizes for iOS 7–12.
- QEMU raspi3b executes bare-metal AArch64 and captures PL011 output.

**Assumed, not yet verified:**

- The BCM2837 kernel with patches 0028 to 0030. Its changed files compile, but
  the last one built and booted has 27 patches.
- HFS+ beyond those checks: journal replay after a crash, volumes over 16 MiB,
  fragmented or compressed files, extended attributes, several users at once.
  No `fsck` has been run on a volume this kernel wrote to.
- That every algorithm in patch 0020 is right on arm64. Boot only exercises
  some of them there; the full comparison ran as an x86-64 build.
- Most of the pthread code (0017, 0018). Registering, creating and ending one
  thread works; mutexes, condition variables and workqueues are untested.
- That the pruned 3.3 GiB root leaves a usable data volume.
- That the clock kernel is stable: it has only run for minutes, on one CPU.
- The exact MT8167 variant (`MT8167A` is a teardown claim).
- The stock Android userland ABI (unmeasured; likely 32-bit).
- The true filesystem type of the mounted iOS root volume (the UDIF
  partition is APFS; the mount showed HFS+ metadata).

## 14. Safety

- Clock boot work must start with a full verified backup (all GPT partitions
  plus eMMC boot1) and a rehearsed restore through mtkclient.
- Use `fastboot boot` RAM boots first; keep stock `boot`/`recovery`.
- Never write LK, preloader or TEE without a verified backup and recovery
  path.
