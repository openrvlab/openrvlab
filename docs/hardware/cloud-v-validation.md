# Cloud-V Physical RISC-V Validation

**Execution mode:** **Native physical RISC-V hardware** (via Cloud-V self-hosted GitHub Actions runners)

OpenRV Lab `0.3.1` (`rvkit`) was validated natively on two physical `riscv64` boards via the [`.github/workflows/riscv-hardware.yml`](../../.github/workflows/riscv-hardware.yml) workflow.

- **Workflow run:** [52326339561](https://github.com/openrvlab/openrvlab/actions/runs/52326339561)
- **Commit:** `8ce0713ed508b5919c32fa6542b3d5bf34cdf6d5` (`main`)
- **Timestamp (UTC):** `2026-12-28`
- **Orange Pi RV2 note:** `banana-pi-f3` exercises the same SpacemiT K1 / RVV 1.0 SoC class, while **physical Orange Pi RV2 board validation remains pending** (see [orange-pi-rv2.md](orange-pi-rv2.md)).
- **Additional CI runner & label note:** `milkv-jupiter2` (SpacemiT K3 / X100, RVA23, RVV 1.0) is configured in `.github/workflows/riscv-hardware.yml` (report pending). The archived VisionFive 2 folder uses the auto-detected device-tree label `starfive-visionfive-2-v1.3b`, mapped as an alias to the `visionfive2` profile/runner label in `scripts/validate_env.sh`.

## Summary

| Board | CPU model | OS / Kernel | Toolchain | `pytest` | Smoke checks (`inspect` / `isa` / `validate` / `bench`) | Raw report |
| --- | --- | --- | --- | --- | --- | --- |
| **Banana Pi BPI-F3** (`banana-pi-f3`) | `Spacemit(R) X60` (8 cores, 1.6 GHz) | Ubuntu 24.04.5 LTS / Linux `6.6.63` (`riscv64`) | Python `3.12.3`, GNU Binutils `2.42`, GCC `13.3.0` | **166 passed** in `80.00s` | All exit `0` (`validate`: `15/15` pass, `0` diagnostics) | [validation-report.md](reports/banana-pi-f3/2026-12-28_153807Z_banana-pi-f3_riscv64/validation-report.md) |
| **StarFive VisionFive 2 v1.3b** (`starfive-visionfive-2-v1.3b`) | `sifive,u74-mc` (4 cores) | Ubuntu 24.04.5 LTS / Linux `7.0.0-31-generic` (`riscv64`) | Python `3.12.3`, GNU Binutils `2.42`, GCC `13.3.0` | **166 passed** in `54.99s` | All exit `0` (`validate`: `15/15` pass, `0` diagnostics) | [validation-report.md](reports/starfive-visionfive-2-v1.3b/2026-12-28_153805Z_starfive-visionfive-2-v1.3b_riscv64/validation-report.md) |

## Key observations

- All `166` unit and integration tests passed natively on both physical boards with `GNU Binutils 2.42` (`riscv64-linux-gnu-readelf`).
- `rvkit inspect`, `rvkit isa`, `rvkit validate --profile rv64gc`, and `rvkit bench` (`/bin/true`, 1 warmup, 3 runs) all exited `0` with zero diagnostics.
- `rvkit bench` automatically recorded `execution_mode: "native"` and the detected CPU model (`Spacemit(R) X60` and `sifive,u74-mc`).
- These raw snapshots were preserved unmodified from workflow run `52326339561`, before `.github/workflows/riscv-hardware.yml` was updated to pass explicit `--label` and `--mode native` flags to `scripts/validate_env.sh` (`meta.env` in these initial snapshots therefore shows `mode=unspecified` and `label=riscv64` for `banana-pi-f3`).

## Limitations

- These runs validate `rvkit` itself and its static/smoke workflow against `tests/fixtures/rv64gc.elf` and `/bin/true`. They do not benchmark application workloads or replace physical **Orange Pi RV2** testing.
- `llvm-readelf`, `llvm-objdump`, `clang`, and `qemu-riscv64` were not installed on the Cloud-V runners; GNU binutils was used.
- `bench.json` timings measure trivial `/bin/true` process spawn overhead and should not be used to compare board performance.
