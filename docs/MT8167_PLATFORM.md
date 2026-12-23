# MT8167 platform bring-up for XNU 4903

Status: patch 0028 implements the machine config, GICv2, timer and console.
Sections 3 and 5 are the original design note; the patch differs in places (the
timer needs no change in `start.s`, and secondary CPUs are not started yet).

## 1. Why BCM2837 is the baseline

XNU 4903 lists `BCM2837` among its ARM64 machine configs
(`makedefs/MakeInc.def`). It is a non-Apple ARM64 SoC and the only such
machine config in this XNU generation. Its support is partial (mini-UART
serial, timer routing in `osfmk/arm64/start.s`, FIQ bootstrap), but it proves
the build system and platform expert can be pointed at a non-Apple board.

MT8167 is a better fit for XNU than BCM2837 in one important way: it uses an
ARM GIC-400 interrupt controller (GICv2), a standard ARMv8 generic timer and a
16550-style UART. None of those are Apple blocks.

## 2. MT8167 platform facts

From the X04G device tree (`lscorcia/linux`, branch `x04g-7.3`):

| Block | MMIO | IRQ | Notes |
|---|---|---|---|
| UART0 | 0x11005000, 0x1000 | GIC SPI 84, level-low | 8250/16550-compatible (`mediatek,mt6577-uart`), 921600 8N1, 1.8 V |
| GIC-400 distributor | 0x10310000, 0x1000 | — | GICv2 |
| GIC-400 CPU interface | 0x1032f000, 0x2000 | PPI 9 (maintenance) | GICv2 |
| GIC virtual interface | 0x10340000, 0x2000 | — | unused without virtualization |
| GIC virtual CPU interface | 0x10360000, 0x2000 | — | unused |
| ARMv8 generic timer | ARCH_TIMER block | PPI 27/30 etc. | `arm,armv8-timer` |
| MT8516 timer | 0x10008000 | — | `mediatek,mt8516-timer` |
| eMMC (MSDC0) | 0x11120000 | GIC SPI | HS200, 4 GB |
| PMIC MT6392 | PWRAP | — | regulators, RTC, keys |

The CPU is 4× Cortex-A35 (ARMv8-A). XNU can be built without pointer
authentication, LSE atomics or PAN for this core, as the `mouseos` A04BR3
config shows.

## 3. Files to touch in XNU 4903

Modeled on the BCM2837 path:

1. `makedefs/MakeInc.def`
   - add `MT8167` to `SUPPORTED_ARM64_MACHINE_CONFIGS`
   - add `MACHINE_FLAGS_ARM64_MT8167 = -DARM64_BOARD_CONFIG_MT8167`
2. `pexpert/pexpert/arm64/board_config.h`
   - `#ifdef ARM64_BOARD_CONFIG_MT8167`
   - define `MT8167`, `ARM_ARCH_TIMER`, include `MT8167.h`,
     `ARM_BOARD_CLASS_MT8167`, `CPU_COUNT 4`
3. `pexpert/pexpert/arm64/Makefile`
   - add `MT8167.h` to `DATAFILES`
4. `pexpert/pexpert/arm64/MT8167.h` (new)
   - UART base/size, GIC base/size, timer base, panic-log region
5. `pexpert/arm/pe_serial.c`
   - add an 8250-compatible serial driver (`mt8167_uart_*`) and select it
     when `MT8167` is defined
6. `pexpert/arm/pe_identify_machine.c`
   - add `mt8167_funcs` and match `"mt8167-io"` (the value our shim puts in
     the ADT `/soc` device-type)
7. `pexpert/arm/pe_init.c`
   - board class init, `gPicBase`/`gTimerBase` assignment
8. `osfmk/arm64/start.s`
   - CPU startup: GIC CPU-interface init, timer PPI configuration
9. New GICv2 driver (e.g. `osfmk/arm64/gic.c` + header)
   - distributor init, CPU interface init, enable/disable, acknowledge/EOI,
     IPI (SGI) for SMP. XNU 4903 has no GIC driver (grep finds none).
10. `osfmk/arm64/machine_routines.c`
    - timer interrupt handling, FIQ/IRQ ops for GIC instead of Apple AIC.

## 4. Boot handoff

The LK shim must synthesize:

- an Apple `boot_args` structure: memory base/size, top of kernel data,
  video info, flattened ADT pointer/length, command line, boot flags;
- a minimal ADT with `/soc` (`device-type = "mt8167-io"`), CPU nodes,
  memory, `/chosen`, UART, interrupt controller and timer nodes;
- an initrd/RAM disk entry if the root is loaded in memory.

The `mouseos` boot shim is the closest working reference for ADT/boot_args
creation on MT8167 (XNU 8796). Its serialization logic is version-independent
enough to study, while its kernel ABI is not.

Source-level detail from XNU 4903: `pe_arm_map_interrupt_controller()`
(`pexpert/arm/pe_identify_machine.c`) locates a node whose
`interrupt-controller` property is `"master"` and maps its `reg` property as
`gPicBase`; it does the same for a node with `device_type = "timer"` into
`gTimerBase`. The board type is selected by comparing `gPESoCDeviceType`
against strings such as `"bcm2837-io"`. This means the MT8167 GIC-400 and
timer windows can be supplied by the shim's ADT (`"mt8167-io"`), instead of
hardcoding them in the kernel.

## 5. Risks

- GICv2 driver is new code; XNU's interrupt model assumes AIC-style semantics.
- Generic timer PPI routing and FIQ/IRQ split differ from Apple platforms.
- SMP startup on MT8167 uses PSCI (present in the DTS), which XNU supports
  through `arm_psci` paths; needs verification.
- eMMC, display, touch and PMIC drivers are separate, larger projects.
- 1 GiB RAM limits the userland; 4 GB eMMC limits the root filesystem.
