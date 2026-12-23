# iOS 12 on X04G / MT8167 — porting plan

Status: 2026-12-23. The kernel boots on the clock to a test program on a RAM
disk; see HANDOFF.md section 11. No iOS files have been run.

## 1. Objective

Run an iOS 12 arm64 userland on the X04G with a source-built XNU 4903 kernel
and MT8167 platform support. This is an experimental Apple-derived system, not
a genuine iOS installation under Apple's security model (see
`../x04g-ios-port/FEASIBILITY_REPORT.md` for why genuine iOS is not achievable).

A valid intermediate result is a Darwin console with an HFS+ root and a
diagnostic PID 1. A GUI is a later, separate gate.

## 2. Measured facts

### 2.1 Firmware

| Item | Value | Source |
|---|---|---|
| iOS 12.5.8 IPSW (iPhone 5s) | 2877.3 MiB | ipsw.me |
| Root DMG (APFS partition) | 2730.6 MiB compressed | Apple CDN central directory |
| APFS partition size | 10,614,800 sectors = 5.06 GiB | UDIF `mish` header |
| Root filesystem format | APFS, unencrypted UDIF | `tools/dmg_preview.py` |
| iOS 10.3.3 root DMG | 2274.9 MiB | same method |
| X04G eMMC | 4 GB (~3.73 GiB raw) | hardware docs |

The root filesystem is obtainable offline from Apple's IPSW without a donor
device. It is APFS; mounting/extracting it needs apfs-fuse on Linux/macOS or
equivalent, because no APFS reader is available on this Windows host.

### 2.2 XNU baselines

| Tree | Use | Result |
|---|---|---|
| XNU 8796 (ios-sweet) | Reference implementation | 81 patches, iOS 16 userland |
| XNU 4903.221.2 | iOS 12 target | Only patch 0006 applies cleanly |

The ios-sweet patch series is tightly coupled to 8796. Its value for iOS 12 is
architectural: how to stub Apple-only pieces, bring up a platform expert, use
mockfs/HFS+, and run Apple userland with AMFI/sandbox/KeyStore reduced.

### 2.3 XNU 4903 platform state

- ARM64 machine configs: `S5L8960X T7000 T7001 S8000 S8001 T8010 T8011 BCM2837`.
- Apple platform code uses AIC (Apple Interrupt Controller) and Apple SoC
  headers (H13-style in later XNU; A7/A8/A10 headers in 4903).
- BCM2837 (Raspberry Pi 3) has a partial bring-up: mini-UART serial, timer
  routing in `start.s`, FIQ handling. It is not a complete platform port.
- `boot_args` is Apple's iBoot ABI (hardcoded 256-byte command line in 4903).
- MT8167 has GIC-400 at 0x10310000, ARMv8 generic timer, MT8516 timer,
  16550-style UART at 0x11005000, MSDC eMMC, MT6392 PMIC.

## 3. Strategy

1. **Do not rebase ios-sweet onto 4903.** Use it as a design reference only.
2. **Start from XNU 4903's BCM2837 machine config** as the non-Apple ARM64
   baseline. Add an `MT8167` machine config and platform expert.
3. **Reuse the `mouseos` MT8167 boot shim concept** for LK → shim → XNU
   (ADT serialization, boot_args, EL2→EL1). Do not copy its 8796 kernel code.
4. **Get the kernel console first**, then timers/GIC, then eMMC + HFS+ root,
   then a diagnostic PID 1, then Apple userland.
5. Keep all Apple binaries and device dumps out of git.

## 4. Milestones

Each milestone is reversible and has a measurable criterion.

| # | Milestone | Success criterion | Rollback |
|---|---|---|---|
| M0 | Firmware acquisition | Root DMG identified as unencrypted APFS; APFS prefix reconstructs | none (read-only) |
| M1 | XNU 4903 builds | `kernel.development.mt8167` builds on a macOS/clang CI runner | source only |
| M2 | XNU 4903 boots in QEMU | QEMU `virt` boot prints XNU console banner and reaches a known point | emulator |
| M3 | MT8167 boot shim | LK loads shim; shim prints UART marker; jump to XNU entry marker | RAM boot only |
| M4 | XNU platform services | GIC-400 IRQ, timer tick, read-only eMMC, HFS+ root mounted | RAM boot / userdata only |
| M5 | Diagnostic userland | PID 1 from a source-built Mach-O runs and prints a heartbeat | userdata restore |
| M6 | iOS 12 userland gate | dyld + launchd subset from the APFS image runs on a repacked HFS+ root; measured RAM/storage | discard image |

M6 is a go/no-go gate. 1 GiB RAM and 4 GB eMMC are at or below the practical
floor for a full iOS userland; the expected default is no-go for SpringBoard.

## 4b. UI-first target (2026-12-21)

The user's goal is to see the iOS UI on the X04G screen with a working
Settings app and a working browser.

Required stack, bottom-up:

1. XNU boots on MT8167 with a console.
2. HFS+ root + launchd subset.
3. Display: MT8167 MIPI-DSI (JD9161Z panel, PWM backlight) behind an
   IOMobileFramebuffer/AppleCLCD-style service.
4. Window server: backboardd + SpringBoard, with CoreAnimation on the CPU
   (no GPU driver for the PowerVR GE8300 exists).
5. Touch: CHSC6440 I²C driver delivering HID digitizer events.
6. Settings: stock Preferences app plus its daemons/frameworks.
7. Network for a browser: Wi-Fi/BT (MediaTek CONSYS) has no XNU driver, so the
   realistic path is USB networking (MUSB peripheral + ECM), then Safari
   (WebKit) as the stock browser.

Risks: 1 GiB RAM with WebKit and software rendering; 4 GB eMMC leaves almost no
data volume after a 3.3 GiB pruned root; touch and display drivers are new
XNU code. A browser may need the network path before it is useful, even
though Safari itself is part of the root.

## 4c. QEMU harness

Existing project reused: **`blueberrypieos/pieboot`** (Raspberry Pi bootloader
for XNU). It supports QEMU `-kernel`, parses the QEMU FDT, places a Mach-O XNU
kernel, builds the ADT and `boot_args`, optionally sets up a RAM disk and a
display, and enters the kernel at EL1 with `x0 = boot_args`.

Integration work for XNU 4903:

1. Build pieboot for the QEMU target in CI (its Makefile).
2. Adapt `boot_args.h` to the XNU 4903 ABI (256-byte command line, not 608).
3. Package `kernel.development.bcm2837` as a pieboot bundle / initrd.
4. Run `qemu-system-aarch64 -M raspi3b` (or raspi4b) with serial to file.
5. Success criterion: XNU console output over the QEMU serial port.

This is the next milestone before any MT8167 hardware work.

## 4d. Two bootloaders, one core

The QEMU loader and the clock loader are different front ends over the same
handoff logic (FDT parse, ADT build, `boot_args`, Mach-O placement, EL1 jump).

| | QEMU | X04G clock |
|---|---|---|
| First stage | QEMU `-kernel` (pieboot at 0x80000) | BootROM → preloader → ATF/OP-TEE → **LK** (existing) |
| Our stage | pieboot | LK-loadable shim in an Android boot image |
| Entry state | EL1/EL2, FDT in `x0` | LK is **AArch32**; switch to AArch64 via ATF SiP (`smc 0x82000115`, or `0x82000200` via the `zimage64` route) |
| Hardware description | QEMU FDT | LK-provided DTB (`r2`) |
| Common core | FDT → ADT → boot_args → place Mach-O → jump XNU at EL1 | same |

The clock does **not** need a new BootROM, preloader or LK. It needs a
second-stage shim in a boot image that LK already knows how to load.
References:

- `mouseos/xnu_bootshim_benesse_a04br3` - MT8167 LK→XNU shim (EL2→EL1, FDT
  parsing, ADT/boot_args, Mach-O jump).
- `adamk324/X04G_LINUX` - this clock's LK analysis: boot image v2, `bootopt=`,
  512 KiB kernel alignment, gzip, DTB handling, `fastboot boot` support.
- `blueberrypieos/pieboot` - reusable `fdt.c`, `adt.c`, `boot_args.h`,
  Mach-O placement.

Hardware rules: RAM-boot first with `fastboot boot`; keep stock `boot` and
`recovery`; never write LK/preloader/TEE without a verified full backup.

## 4e. Clock bootloader debugging (no UART)

The X04G has no usable UART in production, so the clock bootloader must
report through the framebuffer. Requirements (user, 2026-12-22):

1. Fill `boot_args.Video` from the bootloader so XNU can create its video
   console.
2. Write colored checkpoint blocks directly to the framebuffer *before* the
   video console starts (one color per stage: shim entered, ATF switch done,
   XNU image placed, `boot_args` ready, jumping).
3. Test the mechanism in QEMU first.
4. Take the framebuffer address and pixel format from the real device; do not
   guess.

Real-device data to confirm before use:

| Item | Documented value | Source |
|---|---|---|
| Framebuffer base | `0x7f2c0000`, 7 MiB | measured on the clock: LK's `atag,videolfb` (the DTS says `0x7f1c0000`, which is wrong) |
| Size | 800x480x4 (stride 480x4) | same DTS (`width=480`, `height=800`, `a8r8g8b8`) |
| Orientation | panel mounted rotated 270 deg | same DTS (`rotation = <270>`) |
| LK console state | 480x800 a8r8g8b8, panel left initialized by LK | X04G_LINUX BOOT_ARCHITECTURE |
| Reserved LK/framebuffer RAM | `0x7f000000` + 16 MiB | X04G_LINUX DT patch / stock iomem |

The other DTS values are documentation, not a measurement of the stock LK: they
must be verified against the full backup and the stock LK before the clock
bootloader writes to them.

Implementation order: QEMU test of colored checkpoints and `boot_args.Video`
-> clock shim (AArch32 entry) -> ATF switch -> framebuffer checkpoints ->
XNU video console.

## 5. Build environment

No macOS or clang is available on this Windows host. Options:

1. **GitHub Actions macOS runner** (`gh` is authenticated). Fastest way to get a
   real XNU build log, but XNU 4903 is from 2018 and modern Xcode may reject it;
   expect compile fixes.
2. **Linux cross-build with clang** (Ubuntu CI). Some XNU-on-QEMU projects do
   this; it needs a stub SDK and build-system patches.
3. **Local Windows clang** (not installed). Not recommended for XNU.

Recommended first step: a private repo + macOS workflow that builds XNU 4903
with the BCM2837/MT8167 machine config, and archives the log. Fix compile errors
iteratively. No device writes are involved.

## 6. Known blockers

- No APFS reader on this host (extraction needs Linux/macOS).
- XNU 4903 build with modern toolchains.
- Apple boot_args/ADT must be synthesized by the shim.
- GIC-400 platform code is not the Apple AIC path.
- eMMC, display, touch, PMIC, audio, Wi-Fi/BT drivers do not exist in XNU.
- 1 GiB RAM / 4 GB eMMC limit the userland.

## 7. Immediate next actions

1. Create the build workflow for XNU 4903 (needs repo approval).
2. Add an `MT8167` machine config skeleton modeled on BCM2837.
3. Write the shim handoff contract (boot_args + ADT) for MT8167.
4. Extract the iOS 12 APFS root on a Linux host with apfs-fuse and inventory
   `/sbin/launchd`, dyld and the shared cache sizes.
