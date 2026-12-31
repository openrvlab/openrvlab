# OpenRV Lab (`rvkit`)

[![CI](https://github.com/openrvlab/openrvlab/actions/workflows/ci.yml/badge.svg)](https://github.com/openrvlab/openrvlab/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Dependencies: zero 3rd-party](https://img.shields.io/badge/deps-0%20third--party%20%28stdlib%29-brightgreen.svg)](pyproject.toml)
[![JSON Schema: 1.0](https://img.shields.io/badge/schema__version-1.0-orange.svg)](docs/architecture/json-schema.md)

**Will this binary run on my RISC-V board? Find out before copying it over.**

*Inspect ELFs, separate declared `.riscv.attributes` from emitted `.text`, compare GCC vs. Clang, validate 26 board profiles, and step through code in zero-dependency terminal TUIs.*

![rvkit validate 26-board compatibility matrix](docs/media/validate-tui.gif)

---

## Install

Requires **Python 3.10+** (zero third-party Python dependencies).

```bash
# Quick global CLI install
pipx install git+https://github.com/openrvlab/openrvlab.git

# Or editable local install (includes bundled fixtures & pytest)
git clone https://github.com/openrvlab/openrvlab.git
cd openrvlab
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

> **Package note:** Publishing to PyPI under **`rvkit`** (to avoid the unrelated `openrv` package on PyPI) is tracked separately; install from Git for now.
>
> **External backends:** `rvkit inspect` reads headers via `readelf`, while **RISC-V disassembly** (`isa`, `validate`, `build`) requires a RISC-V-capable `objdump` (e.g., `riscv64-linux-gnu-objdump` or `llvm-objdump` — stock x86 `objdump` cannot disassemble RISC-V). Run `rvkit doctor` to check what your host has installed; see [docs/getting-started/install.md](docs/getting-started/install.md).

---

## Quickstart — One Real Example (No Cross-Compiler Needed)

Try it immediately on a bundled RVV 1.0 fixture against the VisionFive 2 profile (which has no RVV 1.0):

```bash
rvkit validate tests/fixtures/rv64gcv.elf --profile visionfive2 --strict
```

Exact output:

```text
OpenRV Lab 0.5.0 — validate
File: tests/fixtures/rv64gcv.elf
Status: validation_failed
Profile: visionfive2 (builtin:visionfive2)

Backend:
  readelf: riscv64-linux-gnu-readelf (GNU readelf (GNU Binutils for Ubuntu) 2.46)
  objdump: riscv64-linux-gnu-objdump (GNU objdump (GNU Binutils for Ubuntu) 2.46)

Declared arch: rv64i2p1_m2p0_a2p1_f2p2_d2p2_c2p0_v1p0_zicsr2p0_zifencei2p0_zmmul1p0_zaamo1p0_zalrsc1p0_zca1p0_zcd1p0_zve32f1p0_zve32x1p0_zve64d1p0_zve64f1p0_zve64x1p0_zvl128b1p0_zvl32b1p0_zvl64b1p0

Result: FAIL (15 pass, 3 fail, 0 unknown, 0 not_checked)

Checks:
  [PASS       ] tool.required.readelf: Discovered riscv64-linux-gnu-readelf (GNU readelf (GNU Binutils for Ubuntu) 2.46).
  [PASS       ] tool.required.objdump: Discovered riscv64-linux-gnu-objdump (GNU objdump (GNU Binutils for Ubuntu) 2.46).
  [PASS       ] elf.class: ELF header reports ELF class = 'ELF64'.
  [PASS       ] elf.machine: ELF header reports ELF machine architecture = 'RISC-V'.
  [PASS       ] elf.endianness: ELF header reports ELF endianness = 'little'.
  [PASS       ] elf.abi: Derived ABI 'lp64d' from ELF class 'ELF64' and e_flags '0x5, RVC, double-float ABI'.
  [PASS       ] isa.base: Declared attributes declare base ISA 'rv64i'.
  [PASS       ] ext.required.i: Extension 'i' found in declared attributes.
  [PASS       ] ext.required.m: Extension 'm' found in declared attributes.
  [PASS       ] ext.required.a: Extension 'a' found in declared attributes.
  [PASS       ] ext.required.f: Extension 'f' found in declared attributes.
  [PASS       ] ext.required.d: Extension 'd' found in declared attributes.
  [PASS       ] ext.required.c: Extension 'c' found in declared attributes.
  [PASS       ] ext.required.zicsr: Extension 'zicsr' found in declared attributes.
  [PASS       ] ext.required.zifencei: Extension 'zifencei' found in declared attributes.
  [FAIL       ] ext.required.zba: Extension 'zba' not found in declared attributes.
  [FAIL       ] ext.required.zbb: Extension 'zbb' not found in declared attributes.
  [FAIL       ] ext.disallowed.v: Extension 'v' found (disallowed) in declared attributes.

Note: A validation pass means the available checks found no conflict with the selected profile. It does not prove that the binary will execute on a physical CPU.
```

Exit codes: `0` = success · `1` = validation/regression failure · `2` = operational/input error.

Next steps (check your host first, or compile from C if you have a RISC-V cross-compiler):

```bash
# Check installed ELF, compiler, MLIR, QEMU, and perf tools
rvkit doctor

# Optional (requires gcc-riscv64-linux-gnu or clang): build + validate a freestanding fixture
rvkit build tests/fixtures/step_demo.c --profile visionfive2 --nostdlib -o step.elf
rvkit runtime step step.elf --profile visionfive2 --interactive   # [experimental]
```

---

## 3 Outcome-First Use Cases

1. **Will my binary run on this board?**
   Run `rvkit validate application.elf --profile visionfive2 --strict` (or `rvkit validate application.elf -i` to scan all 26 profiles side by side) to catch ABI mismatches, missing extensions, and disallowed features like RVV 1.0 before flashing or deploying.
2. **What did my compiler actually generate?**
   Run `rvkit isa application.elf` (or `-i` to filter `RVV`, `C`, `F/D`, `Zba/Zbb`, and anomalies). Declared `.riscv.attributes` and statically observed disassembly are kept strictly separate so `rvv_declared_not_observed` and draft `XTheadVector` 0.7.1 mismatches jump straight out.
3. **Which compiler produces better output?**
   Run `rvkit compiler matrix program.c --profiles rv64gcv,banana-pi-f3 --toolchains gcc,clang` (add `--nostdlib` for freestanding `_start()` sources, `--format html > matrix.html` for an offline report, or `-i` for the interactive builder & pairwise diff viewer) to compare `.text` size, `rvv_density`, and `vset*` counts.

---

## Interactive Terminal Suite (Zero-Dependency `curses` TUIs)

All six interactive explorers use Python's stdlib `curses` module — **no browser or X11 needed**, safe over SSH onto physical RISC-V boards, clean exit `2` in non-TTY/CI environments, and `--format json` (`schema_version: "1.0"`) stays untouched.

| Command | Flags | Interactive Feature |
| :--- | :--- | :--- |
| `rvkit build <src> -i` | `-i`, `--interactive` | Profile picker, `--nostdlib` auto-detect, live command preview |
| `rvkit inspect <elf> -i` | `-i`, `--interactive`, `--tui` | 6-tab ELF/DWARF/symbol browser (highlights stripped sections) |
| `rvkit isa <elf> -i` | `-i`, `--interactive`, `--tui` | Disassembly explorer with extension filters (`RVV`, `C`, `Zba/Zbb`, anomalies) |
| `rvkit validate <elf> -i` | `-i`, `--interactive`, `--tui` | 26-board compatibility matrix (`PASS`/`FAIL`) with scrollable rule breakdown |
| `rvkit runtime step <elf> -i` | `-i`, `--interactive`, `--tui` | *[experimental]* Step-forward/back debugger with live register deltas & simulated traps |
| `rvkit compiler matrix <src> -i` | `-i`, `--interactive`, `--tui` | Checkbox matrix builder + pairwise diff viewer (`.text`, `rvv_density`, `vset*`) |

**`rvkit build -i` — Profile picker, `--nostdlib` auto-detect & live command preview**  
![rvkit build interactive TUI](docs/media/build-tui.gif)

**`rvkit runtime step -i` — *[experimental]* Step-forward/back debugger with register deltas & simulated traps**  
![rvkit runtime step interactive debugger](docs/media/step-tui.gif)

---

## Hardware Profiles

Only the **2 boards verified natively on Cloud-V physical CI** are listed here (see [docs/hardware/cloud-v-validation.md](docs/hardware/cloud-v-validation.md)):

| Profile | Target / SoC | ELF / ABI | Required / Disallowed |
| --- | --- | --- | --- |
| `banana-pi-f3` | Banana Pi BPI-F3 (SpacemiT K1 / X60, RVA22) | `ELF64` / `lp64d` | `rv64gcv` + `zba, zbb` |
| `visionfive2` | StarFive VisionFive 2 (JH7110 / SiFive U74-MC) | `ELF64` / `lp64d` | `rv64gc` + `zba, zbb`; disallows `v` |

For the other **24 profiles** (`1` CI configured/pending, `17` provisional SBC/MCU targets across RVA23, draft `XTheadVector` 0.7.1, and RV32/RV32E, plus `6` architecture/emulator baselines), see the full [**Hardware Compatibility Matrix**](docs/hardware/compatibility-matrix.md) or run `rvkit validate --list-profiles`.

---

## Contribute

**Have a RISC-V board? Run one script and send the report.**

```bash
./scripts/validate_env.sh --label <your-board> --mode native
```

- Share your native report on [#6](https://github.com/openrvlab/openrvlab/issues/6) (Orange Pi RV2) or open a draft PR via [docs/guides/validation-testing.md](docs/guides/validation-testing.md).
- Pick a scoped task from our [`good first issue` list (`#108`–`#122`)](https://github.com/openrvlab/openrvlab/issues?q=is%3Aopen+is%3Aissue+label%3A%22good+first+issue%22) or browse the [5 Contribution Tracks](docs/contributing/tracks.md) (30 min / 2 hrs / weekend).

---

## Limitations

- ELF attributes record toolchain declarations — they do not prove a physical CPU supports every listed extension.
- Disassembly-derived instruction usage is **static evidence**, not a runtime instruction trace.
- A validation `pass` means available static checks found no conflict with the selected profile — it does **not** prove the binary will execute on a physical CPU.
- `rvkit runtime step` is an **experimental** educational RV64I/M + common RV64C subset interpreter (no cycle counts, no full Linux syscall emulation, not silicon execution).
- Physical validation on the Orange Pi RV2 remains **pending**; see [docs/hardware/orange-pi-rv2.md](docs/hardware/orange-pi-rv2.md).

## Documentation

[CLI Reference](docs/cli-reference/commands.md) · [Install](docs/getting-started/install.md) · [JSON Schema (`1.0`)](docs/architecture/json-schema.md) · [Compatibility Matrix](docs/hardware/compatibility-matrix.md) · [Custom Profiles](docs/guides/custom-profiles.md) · [Validation Guide](docs/guides/validation-testing.md) · [Contribution Tracks](docs/contributing/tracks.md) · [Contributing](CONTRIBUTING.md) · [Governance](GOVERNANCE.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Security](SECURITY.md) · [Fixtures](tests/fixtures/README.md) · [MLIR Integration](integrations/mlir/README.md) · [Cloud-V CI](docs/hardware/cloud-v-validation.md) · [QEMU Validation](docs/hardware/qemu-riscv64-validation.md) · [Changelog](CHANGELOG.md)
