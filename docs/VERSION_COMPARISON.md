# iOS version comparison for the X04G (4 GB eMMC, 1 GiB RAM)

Measured from iPhone 5s (`iPhone6,1`) IPSWs on 2026-12-21. The 4 GB eMMC is
about 3.73 GiB raw.

| iOS | IPSW | Largest root DMG | APFS container | XNU line | Public ARM64 build system |
|---|---|---|---|---|---|
| 7.1.2 | 1470.3 MiB | 1397.4 MiB | n/a | 2422 (Darwin 13) | no |
| 8.4.1 | 1831.2 MiB | 1739.2 MiB | n/a | 2782 (Darwin 14) | no |
| 9.3.5 | 1893.1 MiB | 1807.6 MiB | n/a | 3248 (Darwin 15) | no |
| 10.3.3 | 2423.6 MiB | 2274.9 MiB | n/a (not read) | 3789 (Darwin 16) | no |
| 11.4.1 | 2598.9 MiB | 2420.4 MiB | **3.56 GiB** (7,469,032 sectors) | 4570 (Darwin 17) | **no** |
| 12.5.8 | 2877.3 MiB | 2730.6 MiB | **5.06 GiB** (10,614,800 sectors) | 4903 (Darwin 18) | **yes** |

## Measured iOS 12.5.8 root payload (hdiutil, CI run 50892903071)

The root DMG was downloaded from Apple and mounted on a macOS runner:

- Mounted volume: **5.1 GiB, 4.1 GiB used**, 943 MiB free
- `System`: 3.5 GiB, including `dyld_shared_cache_arm64` = **1.2 GiB**
- `usr`: 235 MiB; `private`: 166 MiB
- `sbin/launchd` 304 KiB; `usr/lib/dyld` 554 KiB

The 4 GB eMMC is ~3.73 GiB raw, so **the iOS 12 root alone is larger than the
whole clock storage**. Fitting iOS 12 requires pruning at least ~0.4 GiB just to
match the eMMC, and far more to leave a data volume and app space. A full
genuine iOS 12 installation cannot fit.

### Pruning budget (measured, CI run 50895271733)

| Path | Size | Prunable? |
|---|---|---|
| `System/Library/Caches` (dyld shared cache) | 1.2 GiB | **No** - `libSystem.B.dylib` does not exist standalone; dyld needs the cache |
| `System/Library/PrivateFrameworks` | 931 MiB | Partly - many are needed by SpringBoard/daemons |
| `System/Library/Frameworks` | 237 MiB | Mostly needed |
| `System/Library/LinguisticData` | 380 MiB | Yes (keep English) |
| `System/Library/Fonts` | 261 MiB | Mostly (keep UI fonts) |
| `System/Library/PreinstalledAssets` | 178 MiB | Yes |
| `*.lproj` language resources (51,906 dirs) | 546 MiB | Yes - keep `en`/`Base` |
| `Applications` | 92 MiB | Yes |

Keeping the shared cache and pruning the above gives a rough floor near
**2.9 GiB**. Against the 3.73 GiB eMMC that leaves ~0.8 GiB before boot-chain
partitions and the data volume: tight, but potentially enough for a minimal
root.

**Measured result** (CI run 50899738580, `tools/prune_ios12.sh`): the pruned
root is **3.3 GiB** (`System` 2.8 GiB, `usr` 329 MiB, `private` 183 MiB). That
fits the eMMC with only ~0.4 GiB to spare for the boot chain, data volume and
apps - not "some left for apps". Meaningful app space would require either
much more aggressive framework pruning (reducing functionality) or an
external root.

Notes:

- The APFS container can be larger than the used data; it is a partition
  size, not a measurement of copied files.
- iOS 11.4.1 and 12.5.8 root filesystems are unencrypted APFS and can be read
  offline from the IPSW (apfs-fuse on Linux/macOS).
- XNU 4570's public makefiles only list `X86_64 X86_64H`; the arm64 sources
  exist but there is no ARM64 build path. XNU 4903 is the first public
  generation with one (`BCM2837` machine config).
- Older iOS leaves more room for apps, but uses an older XNU with no public
  ARM64 build path and an app ecosystem that no longer serves it.

## Assessment of iOS 11.4.1

Storage: better. Its APFS partition fits the 4 GB eMMC, unlike iOS 12's.
Kernel: worse for us. Building XNU 4570 would first require backporting the
ARM64 build machinery that XNU 4903 introduced.

iOS 12.5.8 remains the recommended kernel target. If the goal becomes "iOS
with app space", the realistic alternatives are iOS 9/10 on a larger device,
not this 4 GB clock.
