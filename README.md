# X04G iOS 12 project

Attempt to bring an Apple-derived system to the Xiaomi Mi Smart Clock X04G
(MediaTek MT8167), starting from the `ios-sweet` architecture.

**Target:** iOS 12.5.x arm64 userland on a source-built XNU 4903 kernel.
**Hardware:** MT8167A, 4× Cortex-A35, 1 GiB RAM, 4 GB eMMC, 800×480 display.

This is an experimental bring-up. It is not a finished iOS port.

## Layout

```
tools/            IPSW analysis tools (run on Windows/Linux/macOS with Python 3)
docs/             findings and the porting plan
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

See `docs/IOS12_PORT_PLAN.md`.
