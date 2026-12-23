# X04G iOS 12 project

Attempt to bring an Apple-derived system to the Xiaomi Mi Smart Clock X04G
(MediaTek MT8167), starting from the `ios-sweet` architecture.

**Target:** iOS 12.5.x arm64 userland on a source-built XNU 4903 kernel.
**Hardware:** MT8167A, 4× Cortex-A35, 1 GiB RAM, 4 GB eMMC, 800×480 display.

This is an experimental bring-up. It is not a finished iOS port: **the kernel
boots on the real clock, but no iOS software runs on it yet.**

## Status (2026-12-23)

### Works on the clock

- XNU 4903 boots from RAM (`fastboot boot`, nothing is written to the clock)
  into user space, and runs a small test program as its first process.
- The kernel log and crash messages appear on the clock's own screen.
- The timer and interrupt controller, a second thread, and timed sleeps.
- An HFS+ disk held in RAM: reading, creating, writing and deleting files.
- Reading the eMMC in separate test programs, not in XNU yet: the chip's ID and
  the partition table. The 35 blocks read so far match a backup.

### Works in QEMU or on a PC

- The same kernel boots in QEMU with the clock's memory layout, and a second
  build boots on QEMU's Raspberry Pi 3 machine.
- The iOS 12.5.8 root filesystem can be extracted, and pruned to 3.3 GiB.

### Does not work yet

| Missing | Notes |
|---|---|
| iOS userland | No iOS program, `launchd`, Settings, browser or home screen has been run |
| eMMC in XNU | No disk driver. Needed next: the iOS files do not fit in 1 GiB of RAM. Long and fast reads are untested, and writing is not supported on purpose |
| Display driver | XNU draws into the bootloader's screen buffer. Text is sideways, and there is no graphics acceleration |
| Touch, buttons, sound, Wi-Fi, Bluetooth | No drivers |
| More than one CPU core | Only the first of four cores is used |
| Real-time clock | The date starts at zero on every boot |
| Secure random numbers | They come from a temporary early-boot generator |
| Installing it | It only runs from RAM; a restart returns to Android |
| Long-term stability | It has only run for minutes at a time |

[HANDOFF.md](HANDOFF.md) has the details, evidence, known traps and next steps.

## Try it on a clock

Only for an unlocked X04G with a **full, verified backup** of its eMMC; read the
safety rules in section 14 of [HANDOFF.md](HANDOFF.md) first. The addresses were
measured on one clock. Section 6 explains how to get the kernel and the test
disk, and how to build the shim.

```
python tools/mk_x04g_boot.py --stock <your stock boot.img> --out out/x04g-xnu.img
fastboot boot out/x04g-xnu.img
```

Use `fastboot boot`, not `fastboot flash`. The log should end with
`init: all done, idling`. Hold the power button for about 10 seconds to return
to Android.

## Layout

```
patches/xnu-4903/ the changes to Apple's XNU source, applied in order
tools/            image builders, test programs, QEMU and IPSW tools (Python 3)
docs/             findings and the porting plan
HANDOFF.md        current state, evidence and next steps
out/              generated artifacts (gitignored)
ios-sweet/        reference clone: dipa-studio/ios-sweet (gitignored)
xnu-4903/         reference clone: apple-oss-distributions/xnu @ xnu-4903.221.2 (gitignored)
```

## Tools

Probe an IPSW without downloading it:

```
python tools/ipsw_probe.py --device iPhone6,1 --version 12.5.8
```

Reconstruct a prefix of a UDIF DMG partition (e.g. the APFS root filesystem):

```
python tools/dmg_preview.py --device iPhone6,1 --version 12.5.8 --part 5 --prefix-mb 4
```

`--prefix-mb` can be raised to extract the whole partition to `--out`; the APFS
partition in the iOS 12.5.8 image is 10,614,800 sectors (about 5.06 GiB).

## Key findings (2026-12-21)

- iOS 12.5.8 root filesystem DMG is **unencrypted APFS** (UDIF compressed).
  The APFS partition is **5.06 GiB**, compressed to 2.73 GiB in the IPSW.
- iOS 12.5.8 restore IPSW for iPhone 5s is 2877.3 MiB; iOS 10.3.3 is 2423.6 MiB.
- `ios-sweet` targets XNU 8796 (iOS 16) with 81 patches. Only **1 of 81**
  patches applies cleanly to XNU 4903 (iOS 12): this is a new bring-up, not a
  rebase.
- XNU 4903 has a partial non-Apple ARM64 machine config (**BCM2837**), plus
  Apple AIC platform code. MT8167 uses **ARM GIC-400 (GICv2)**, the ARMv8
  generic timer, a 16550-style UART and eMMC.

See [docs/IOS12_PORT_PLAN.md](docs/IOS12_PORT_PLAN.md).
