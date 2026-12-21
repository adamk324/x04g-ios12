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
| 12 | `os/firehose_buffer_private.h` not found | `os_log`/firehose support is closed; KDK contains neither the header nor `libfirehose_kernel` | **open**: stub header or disable os_log |

Environment: macOS runner with Xcode 26.6, SDK MacOSX 26.5. XNU 4903 is from
2018, so the remaining work is mostly modern-toolchain and closed-component
compatibility, not architecture.
