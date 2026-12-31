# Orange Pi RV2 — Hardware Validation Status

**Physical validation status:** **Pending** (not yet tested on physical hardware)

No Orange Pi RV2 board output or native execution logs were available when OpenRV Lab was tested (through `0.5.0`). In accordance with OpenRV Lab's engineering principles (*evidence over claims*), this repository does **not** claim physical validation or hardware ISA support on the Orange Pi RV2.

## Related Cloud-V physical RISC-V CI

The repository includes a least-privilege GitHub Actions workflow (`.github/workflows/riscv-hardware.yml`) targeting Cloud-V self-hosted physical RISC-V runners:

- `banana-pi-f3` — Banana Pi BPI-F3 (SpacemiT K1, RVA22, RVV 1.0)
- `visionfive2` — StarFive VisionFive 2 (JH7110, RV64GC, Zba, Zbb)
- `milkv-jupiter2` — Milk-V Jupiter 2 (SpacemiT K3 / X100, RVA23, RVV 1.0, H) *(configured; archived report pending)*

`banana-pi-f3` exercises the same SpacemiT K1 / RVV 1.0 SoC class, while **physical Orange Pi RV2 board validation remains pending**. See [cloud-v-validation.md](cloud-v-validation.md) for verified native results from both Cloud-V boards.

## Reproducible validation command

Once physical Orange Pi RV2 hardware is available, clone this repository, install `rvkit` in a virtual environment, and run:

```bash
./scripts/validate_env.sh --output-dir ./orange-pi-rv2-report
```

This generates `validation-report.md` alongside `inspect.json`, `isa.json`, `validate.json`, `bench.json`, and `pytest.txt` with exact system, CPU, and toolchain versions without modifying tracked repository files.

## Planned validation checklist

Before publishing Orange Pi RV2 results, capture and record from the physical unit:

- [ ] Exact board revision and CPU identification (e.g. `lscpu`, `/proc/cpuinfo`, `uname -a`).
- [ ] Operating system distribution, release, and Linux kernel version.
- [ ] Installed toolchain and backend utility versions (`gcc --version`, `readelf --version`, `objdump --version`, LLVM versions if used).
- [ ] Compiler flags and target triple used to build test binaries.
- [ ] `rvkit inspect`, `rvkit isa`, and `rvkit validate` JSON reports captured directly on the board.
- [ ] Authoritative method used to observe CPU extensions (e.g. kernel `isa` string / `hwprobe` output).
- [ ] Clear label distinguishing **native execution** from cross-compilation or QEMU emulation.

Do not infer optional RISC-V extensions from the board name or marketing materials alone.
