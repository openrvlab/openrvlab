# OpenRV Lab Hardware Compatibility Matrix

This database tracks all **26 built-in target profiles** in `src/openrv/validation/profiles/` with strict **evidence-over-claims** status labels.

> **Important:** A validation `pass` confirms only that static checks found no conflict with the selected profile — it does **not** prove physical CPU execution. Profiles remain **`Provisional`** until native validation reports are archived from real hardware or Cloud-V CI.

---

## 1. Cloud-V Validated (Physical `riscv64` CI Hardware)

Native `pytest` and `validate_env.sh` reports are archived in [cloud-v-validation.md](cloud-v-validation.md) and run on `main` via [`.github/workflows/riscv-hardware.yml`](../../.github/workflows/riscv-hardware.yml).

| Profile | Board / SoC | ELF / ABI | Base ISA | Required / Disallowed | Evidence |
| --- | --- | --- | --- | --- | --- |
| `banana-pi-f3` | Banana Pi BPI-F3 (SpacemiT K1 / X60, RVA22) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,v,zicsr,zifencei,zba,zbb` | [Archived report](reports/banana-pi-f3/2026-12-28_153807Z_banana-pi-f3_riscv64/validation-report.md) |
| `visionfive2` | StarFive VisionFive 2 v1.3b (JH7110 / SiFive U74-MC) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,zicsr,zifencei,zba,zbb`; Dis: `v` | [Archived report](reports/starfive-visionfive-2-v1.3b/2026-12-28_153805Z_starfive-visionfive-2-v1.3b_riscv64/validation-report.md) |

---

## 2. CI Configured / Report Pending

Configured as a self-hosted runner in [`.github/workflows/riscv-hardware.yml`](../../.github/workflows/riscv-hardware.yml), awaiting an archived native validation report under `docs/hardware/reports/`.

| Profile | Board / SoC | ELF / ABI | Base ISA | Required / Disallowed | Status / Notes |
| --- | --- | --- | --- | --- | --- |
| `milkv-jupiter2` | Milk-V Jupiter 2 (SpacemiT K3 / X100, RVA23) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,v,h,zicsr,zifencei,zba,zbb,zbs` | Runner configured; report pending (remains provisional until archived) |

---

## 3. Provisional Hardware Profiles (17 Boards — Physical Validation Pending)

Derived from documented SoC/ISA specifications. Help verify any board by running `./scripts/validate_env.sh --label <board> --mode native` (see [validation-testing.md](../guides/validation-testing.md)).

### RV64 / RVA23 / RVV 1.0 SBCs

| Profile | Board / SoC | ELF / ABI | Base ISA | Required / Disallowed | Notes |
| --- | --- | --- | --- | --- | --- |
| `orange-pi-rv2` | Orange Pi RV2 (SpacemiT K1/X1-class) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,v,zicsr,zifencei,zba,zbb` | Physical validation pending ([#6](https://github.com/openrvlab/openrvlab/issues/6), [notes](orange-pi-rv2.md)) |
| `milkv-jupiter` | Milk-V Jupiter (SpacemiT K1/M1, RVA22) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,v,zicsr,zifencei,zba,zbb,zbs` | Provisional |
| `canmv-k230` | Canaan CanMV K230 (Kendryte K230 / C908) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,v,zicsr,zifencei` | Provisional (RVV 1.0, `VLEN=128`) |
| `hifive-premier-p550` | SiFive HiFive Premier P550 (ESWIN EIC7700X) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,zicsr,zifencei,zba,zbb`; Dis: `v` | Provisional |
| `milkv-megrez` | Milk-V Megrez (ESWIN EIC7700X, 4x P550) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,zicsr,zifencei,zba,zbb`; Dis: `v` | Provisional |
| `milkv-mars` | Milk-V Mars (StarFive JH7110) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,zicsr,zifencei,zba,zbb`; Dis: `v` | Provisional |
| `milkv-duo` | Milk-V Duo / Duo 256M (Cvitek CV1800B) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,zicsr,zifencei`; Dis: `v` | Provisional |

### Draft `XTheadVector` 0.7.1 Boards (Disallow Ratified RVV 1.0 `v`)

| Profile | Board / SoC | ELF / ABI | Base ISA | Required / Disallowed | Notes |
| --- | --- | --- | --- | --- | --- |
| `licheepi-4a` | Sipeed LicheePi 4A (T-Head TH1520 / C910) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,zicsr,zifencei`; Dis: `v` | Provisional (draft `XTheadVector` 0.7.1) |
| `milkv-meles` | Milk-V Meles (T-Head TH1520, 4x C910) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,zicsr,zifencei`; Dis: `v` | Provisional (draft `XTheadVector` 0.7.1) |
| `milkv-pioneer` | Milk-V Pioneer Box (Sophgo SG2042 / 64x C920) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,zicsr,zifencei`; Dis: `v` | Provisional (draft `XTheadVector` 0.7.1) |

### RV32 / RV32E Microcontrollers

| Profile | Board / SoC | ELF / ABI | Base ISA | Required / Disallowed | Notes |
| --- | --- | --- | --- | --- | --- |
| `esp32-p4` | Espressif ESP32-P4 | `ELF32` / `ilp32f` | `rv32i` | Req: `i,m,a,f,c`; Dis: `d,v` | Provisional |
| `esp32-c6` | Espressif ESP32-C6 | `ELF32` / `ilp32` | `rv32i` | Req: `i,m,a,c`; Dis: `f,d,v` | Provisional |
| `esp32-c3` | Espressif ESP32-C3 | `ELF32` / `ilp32` | `rv32i` | Req: `i,m,c`; Dis: `a,f,d,v` | Provisional |
| `rp2350-rv32` | Raspberry Pi Pico 2 / RP2350 (Hazard3) | `ELF32` / `ilp32` | `rv32i` | Req: `i,m,a,c,zba,zbb,zbs,zbkb,zcb`; Dis: `f,d,v` | Provisional |
| `ch32v307` | WCH CH32V307 | `ELF32` / `ilp32f` | `rv32i` | Req: `i,m,a,f,c`; Dis: `d,v` | Provisional |
| `xiao-ch32x035` | Seeed Studio XIAO CH32X035 | `ELF32` / `ilp32` | `rv32i` | Req: `i,m,a,c`; Dis: `f,d,v` | Provisional |
| `ch32v003` | WCH CH32V003 | `ELF32` / `ilp32e` | `rv32e` | Req: `e,c`; Dis: `m,a,f,d,v` | Provisional |

---

## 4. Architecture & Emulator Baselines (6 Profiles)

Generic ISA/ABI baselines and QEMU `virt` target profiles (not physical board claims).

| Profile | Target | ELF / ABI | Base ISA | Required / Disallowed | Evidence |
| --- | --- | --- | --- | --- | --- |
| `qemu-riscv64-virt` | QEMU `riscv64` `virt` machine | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,zicsr,zifencei` | Emulated ([QEMU notes](qemu-riscv64-validation.md)) |
| `rv64gc` | Generic RV64GC Linux ABI | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,zicsr,zifencei` | Architecture baseline |
| `rv64gcv` | Generic RV64GCV (RVV 1.0) | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,v,zicsr,zifencei` | Architecture baseline |
| `rv64gc_zba_zbb` | Generic RV64GC + Zba/Zbb | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,zicsr,zifencei,zba,zbb` | Architecture baseline |
| `rva23-baseline` | Conservative RVA23U64 userspace | `ELF64` / `lp64d` | `rv64i` | Req: `i,m,a,f,d,c,v,zicsr,zifencei,zba,zbb,zbs` | Architecture baseline (excludes supervisor-only `h`) |
| `rv32imac` | Generic RV32IMAC / `ilp32` | `ELF32` / `ilp32` | `rv32i` | Req: `i,m,a,c`; Dis: `f,d,v` | Architecture baseline |
