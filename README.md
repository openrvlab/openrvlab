# OpenRV Lab

**OpenRV Lab — Understand. Validate. Optimize. RISC-V.**

*An open-source engineering toolkit for inspecting RISC-V binaries, understanding compiler output, validating target compatibility, and reproducing performance experiments — from ELF files to real RISC-V hardware.*

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Dependencies: Python stdlib only](https://img.shields.io/badge/deps-0%20third--party%20(stdlib)-brightgreen.svg)](pyproject.toml)
[![Tests: 368 passing](https://img.shields.io/badge/tests-368%20passing-brightgreen.svg)](#running-tests)
[![Profiles: 26 built-in](https://img.shields.io/badge/board%20profiles-26%20built--in-informational.svg)](#26-built-in-board-and-isa-profiles)
[![JSON Schema: 1.0](https://img.shields.io/badge/schema__version-1.0-orange.svg)](docs/architecture/json-schema.md)

**OpenRV Lab (`rvkit`)** bridges the gap between what a RISC-V binary *declares* in `.riscv.attributes`, what the compiler actually *emits* in `.text`, and what target hardware or an emulator can *execute* — with zero third-party Python dependencies.

---

## Why OpenRV Lab?

1. **Five strictly separated evidence layers under one `schema_version: "1.0"` JSON contract** — never conflates (1) declared ELF metadata (`.riscv.attributes`, DWARF `DW_AT_producer`, `.comment`, ELF notes), (2) static disassembly observations, (3) simulated step interpretation *(experimental)*, (4) emulated execution (`qemu-riscv64`), and (5) native physical hardware measurements (`perf stat` / Cloud-V CI).
2. **Interactive `curses` suite & profile-driven builds** — six stdlib `curses` TUIs (`build`, `inspect`, `isa`, `validate`, `runtime step`, `compiler matrix`) work right over SSH with zero browser/X11 dependencies, including `--nostdlib` freestanding `_start()` auto-detection, live `rvkit validate --strict`, and simulated extension-gating traps.
3. **Zero bloat, safe execution, real hardware CI** — pure Python standard library (`dependencies = []`), `shell=False` subprocess arrays with timeouts, ANSI-free JSON, offline HTML comparison matrices, and native Cloud-V self-hosted GitHub Actions CI on physical RISC-V boards.

---

## 60-Second Quickstart

Install (`Python >= 3.10`, plus `binutils-riscv64-linux-gnu` or `llvm` on `PATH` — see [docs/getting-started/install.md](docs/getting-started/install.md)):

```bash
git clone https://github.com/openrvlab/openrvlab.git
cd openrvlab
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

Run an end-to-end check right now:

```bash
# 1. Check host readiness and installed ELF / compiler / MLIR / QEMU / perf tools
rvkit doctor

# 2. Build a freestanding demo kernel for VisionFive 2 (prints exact compiler command + validates strictly)
rvkit build tests/fixtures/step_demo.c --profile visionfive2 --nostdlib -o step.elf

# 3. Validate explicitly in CI-strict mode (fails on fail, unknown, or not_checked)
rvkit validate step.elf --profile visionfive2 --strict

# 4. [experimental] Step through the loop live in the stdlib curses TUI (TTY required)
rvkit runtime step step.elf --profile visionfive2 --interactive

# 5. Compare GCC vs. Clang across profiles and export a self-contained offline HTML matrix
rvkit compiler matrix tests/fixtures/hosted_axpy_main.c \
  --profiles rv64gcv,banana-pi-f3 --toolchains gcc,clang \
  --baseline rv64gcv --format html > matrix.html
```

> **No cross-compiler installed?** Steps `inspect`, `isa`, `validate`, and `compare` work immediately on the pre-built ELFs in [`tests/fixtures/`](tests/fixtures/README.md) with only `readelf` + `objdump` on `PATH`.

---

## Interactive Terminal Suite (Zero-Dependency `curses` TUIs)

All six interactive explorers run on Python's stdlib `curses` module — **zero third-party dependencies, no browser or X11 required**, and safe directly over SSH onto physical RISC-V boards. In non-TTY or CI environments they fail cleanly with exit `2` (never crashing with a traceback), and `--format json` (`schema_version: "1.0"`) remains completely unchanged.

| Command | Flags | Interactive Feature |
| :--- | :--- | :--- |
| `rvkit build <src> -i` | `-i`, `--interactive` | Profile picker, `-nostdlib` auto-detect, live command preview |
| `rvkit inspect <elf> -i` | `-i`, `--interactive`, `--tui` | 6-tab ELF/DWARF/symbol browser (highlights stripped sections) |
| `rvkit isa <elf> -i` | `-i`, `--interactive`, `--tui` | Disassembly explorer with extension filters (`RVV`, `C`, `Zba/Zbb`, anomalies) |
| `rvkit validate <elf> -i` | `-i`, `--interactive`, `--tui` | 26-board compatibility matrix (`PASS`/`FAIL`) with scrollable rule breakdown |
| `rvkit runtime step <elf> -i` | `-i`, `--interactive`, `--tui` | *[experimental]* Step-forward/back debugger with live register deltas & simulated traps |
| `rvkit compiler matrix <src> -i` | `-i`, `--interactive`, `--tui` | Checkbox matrix builder + pairwise diff viewer (`.text`, `rvv_density`, `vset*`) |

### Interactive Terminal Suite in Action

**`rvkit build -i` — Profile picker, `--nostdlib` auto-detect & live command preview**  
![rvkit build interactive TUI](docs/media/build-tui.gif)

**`rvkit validate -i` — 26-board compatibility matrix with scrollable rule breakdown**  
![rvkit validate 26-board compatibility matrix](docs/media/validate-tui.gif)

**`rvkit runtime step -i` — *[experimental]* Step-forward/back debugger with register deltas & simulated traps**  
![rvkit runtime step interactive debugger](docs/media/step-tui.gif)

---

## 3 Outcome-First Use Cases

1. **Will my RISC-V binary work on this board?**
   ```bash
   rvkit validate application.elf --profile visionfive2
   rvkit validate application.elf -i   # check all 26 profiles side by side
   ```
   Flags incompatible ABIs, missing required extensions, and disallowed features (such as RVV 1.0 on `visionfive2`) — with `--strict` CI gating and honest `validated` vs. `provisional` tags.
2. **What did my compiler actually generate?**
   ```bash
   rvkit isa application.elf
   rvkit isa application.elf -i        # filter RVV, C, F/D, Zba/Zbb, and anomalies
   ```
   Strictly separates declared `.riscv.attributes` from statically observed disassembly so you immediately catch `rvv_declared_not_observed` or draft `XTheadVector` 0.7.1 vs. ratified RVV 1.0 mismatches.
3. **Which compiler produces better output?**
   ```bash
   rvkit compiler matrix program.c --profiles rv64gcv,banana-pi-f3 --toolchains gcc,clang
   rvkit compiler matrix program.c -i  # interactive builder + pairwise diff viewer
   ```
   Compares `.text` bytes, `rvv_density`, `vset*` counts, compile time, and validation outcomes across GCC and Clang — exportable as offline HTML (`--format html > matrix.html`) or JSON (`schema_version: "1.0"`).

---

## Command Overview (`rvkit 0.5.0`)

| Command | Purpose | Formats |
| --- | --- | --- |
| `rvkit inspect <elf>` | Headers, ABI/flags, sections, segments, symbols, relocations, `.comment`, DWARF `DW_AT_producer`, ELF notes, linker hints (`-i/--tui`) | `text`, `json` |
| `rvkit isa <elf>` | Strictly separates declared `.riscv.attributes` (RVV 1.0 & draft `XTheadVector` 0.7.1) from static disassembly counts & hints (`-i/--tui`) | `text`, `json` |
| `rvkit validate <elf> --profile <p>` | Checks ELF/ISA/ABI/tool rules with `--strict` CI gating (`--list-profiles` lists all 26 built-ins; `-i/--tui` checks all 26) | `text`, `json`, `summary` |
| `rvkit compare <base.json> <cand.json>` | Deterministic diffs for `inspect`, `isa`, or `bench` JSON reports (offline HTML export included) | `text`, `json`, `summary`, `html` |
| `rvkit build [src] --profile <p>` | Derives `-march`/`-mabi`, prints exact compiler `argv`, compiles (`shell=False`), runs `validate --strict`; `-i` launches `curses` wizard; `--nostdlib` for `_start()` | `text`, `json` |
| `rvkit compiler {detect,build,matrix}` | Probes toolchains, runs profile-driven builds (`isa` + `validate --strict`), and builds/gates GCC vs. Clang matrices (`matrix -i/--tui`) | `text`, `json`, `summary`, `html` |
| `rvkit bench <bin>` | Repeatable `shell=False` timing benchmarks (`min`/`median`/`mean`/`max`/`stdev`) with explicit `native` vs. `emulated` metadata | `text`, `json` |
| `rvkit runtime {profile,step,diff}` | *[experimental]* `perf stat` / `qemu-riscv64` profiling wrappers, static-vs-dynamic diff, and RV64I/M+C step interpreter (`--profile`, `-i/--tui`) | `text`, `json`, `jsonl`, `summary` |
| `rvkit doctor` | Diagnoses host OS/Python, capability readiness, tool paths/versions, and copy-paste install hints | `text`, `json`, `summary` |

Exit codes: `0` = success · `1` = validation/regression failure · `2` = operational/input error.  
See [docs/cli-reference/commands.md](docs/cli-reference/commands.md) for every flag and [docs/architecture/json-schema.md](docs/architecture/json-schema.md) for the `schema_version: "1.0"` envelope.

Optional MLIR → LLVM IR → RISC-V lowering (`mlir-opt`, `mlir-translate`, `llc`) lives in [`integrations/mlir/`](integrations/mlir/README.md) with zero mandatory C++/LLVM/MLIR dependencies in core `rvkit`.

---

## 26 Built-In Board and ISA Profiles

List them live with `rvkit validate --list-profiles [--format text|json|summary]`, browse the full [Hardware Compatibility Matrix](docs/hardware/compatibility-matrix.md), or author your own using [docs/guides/custom-profiles.md](docs/guides/custom-profiles.md).

### Validated on Cloud-V CI (physical `riscv64` runners)

Native `pytest` and smoke-check reports are archived in [docs/hardware/cloud-v-validation.md](docs/hardware/cloud-v-validation.md).

| Profile | Target / SoC | ELF / ABI | Required / Disallowed |
| --- | --- | --- | --- |
| `banana-pi-f3` | Banana Pi BPI-F3 (SpacemiT K1 / X60, RVA22) | `ELF64` / `lp64d` | `rv64gcv` + `zba, zbb` |
| `visionfive2` | StarFive VisionFive 2 (JH7110 / SiFive U74-MC) | `ELF64` / `lp64d` | `rv64gc` + `zba, zbb`; disallows `v` |

### Provisional / Architecture & Emulator Profiles

> **Honesty note:** Every board marked **`provisional`** below is derived from documented SoC/ISA specs and has **not** yet been verified on physical silicon in OpenRV Lab CI. A validation `pass` means no static rule conflict was found — it does **not** prove physical CPU execution.

| Group | Profile | Status | ELF / ABI | Key ISA / Extensions |
| --- | --- | --- | --- | --- |
| **Architecture / Emulator** | `rv64gc` | baseline | `ELF64` / `lp64d` | `rv64gc` (`i,m,a,f,d,c,zicsr,zifencei`) |
| | `rv64gcv` | baseline | `ELF64` / `lp64d` | `rv64gc` + `v` (RVV 1.0) |
| | `rv64gc_zba_zbb` | baseline | `ELF64` / `lp64d` | `rv64gc` + `zba, zbb` |
| | `rva23-baseline` | baseline | `ELF64` / `lp64d` | RVA23U64 (`rv64gcv` + `zba, zbb, zbs`) |
| | `qemu-riscv64-virt` | emulated | `ELF64` / `lp64d` | QEMU `virt` (`rv64gc`) |
| | `rv32imac` | baseline | `ELF32` / `ilp32` | `rv32imac`; disallows `f, d, v` |
| **RV64 / RVA23 / RVV 1.0** | `orange-pi-rv2` | provisional ([#6](https://github.com/openrvlab/openrvlab/issues/6)) | `ELF64` / `lp64d` | SpacemiT K1/X1-class (`rv64gcv` + `zba, zbb`) |
| | `milkv-jupiter2` | provisional (CI configured, report pending) | `ELF64` / `lp64d` | SpacemiT K3 / X100 (RVA23, `v, h, zba, zbb, zbs`) |
| | `milkv-jupiter` | provisional | `ELF64` / `lp64d` | SpacemiT K1/M1 (RVA22, `v, zba, zbb, zbs`) |
| | `canmv-k230` | provisional | `ELF64` / `lp64d` | Kendryte K230 / C908 (`rv64gcv`, RVV 1.0 `VLEN=128`) |
| | `hifive-premier-p550` | provisional | `ELF64` / `lp64d` | ESWIN EIC7700X (`rv64gc` + `zba, zbb`); disallows `v` |
| | `milkv-megrez` | provisional | `ELF64` / `lp64d` | ESWIN EIC7700X, 4x P550 (`rv64gc` + `zba, zbb`); disallows `v` |
| | `milkv-mars` | provisional | `ELF64` / `lp64d` | StarFive JH7110 (`rv64gc` + `zba, zbb`); disallows `v` |
| | `milkv-duo` | provisional | `ELF64` / `lp64d` | Cvitek CV1800B (`rv64gc`); disallows `v` |
| **Draft `XTheadVector` 0.7.1** | `licheepi-4a` | provisional | `ELF64` / `lp64d` | T-Head TH1520 / C910 (`rv64gc`); disallows ratified `v` |
| | `milkv-meles` | provisional | `ELF64` / `lp64d` | T-Head TH1520, 4x C910 (`rv64gc`); disallows ratified `v` |
| | `milkv-pioneer` | provisional | `ELF64` / `lp64d` | Sophgo SG2042 / 64x C920 (`rv64gc`); disallows ratified `v` |
| **RV32 / RV32E MCUs** | `esp32-p4` | provisional | `ELF32` / `ilp32f` | `rv32imafc`; disallows `d, v` |
| | `esp32-c6` | provisional | `ELF32` / `ilp32` | `rv32imac`; disallows `f, d, v` |
| | `esp32-c3` | provisional | `ELF32` / `ilp32` | `rv32imc`; disallows `a, f, d, v` |
| | `rp2350-rv32` | provisional | `ELF32` / `ilp32` | Hazard3 (`rv32imac` + `zba, zbb, zbs, zbkb, zcb`); disallows `f, d, v` |
| | `ch32v307` | provisional | `ELF32` / `ilp32f` | `rv32imafc`; disallows `d, v` |
| | `xiao-ch32x035` | provisional | `ELF32` / `ilp32` | `rv32imac`; disallows `f, d, v` |
| | `ch32v003` | provisional | `ELF32` / `ilp32e` | `rv32ec`; disallows `m, a, f, d, v` |

---

## Sample C & MLIR Fixtures

Explore ready-to-run artifacts without writing boilerplate:

| Directory | Contents | Highlights |
| --- | --- | --- |
| [`tests/fixtures/`](tests/fixtures/README.md) | Pre-built ELFs (`rv64gc.elf`, `rv64gc.o`, `rv64gcv.elf`, `rv32imac.elf`) & 5 curated C sources | `step_demo.c` (`runtime step -i`), `dot_product.c` (RVV reductions), `bitmanip_crc.c` (`Zba`/`Zbb`), `rv32_gpio_blink.c` (RV32E/I MMIO), `hosted_axpy_main.c` (hosted `main()` vs. `--nostdlib`) |
| [`tests/fixtures/compiler/`](tests/fixtures/compiler/README.md) | GCC vs. Clang `-c` regression kernels | `scalar_loop.c`, `vec_axpy.c`, `bitmanip.c` (no libc required) |
| [`tests/fixtures/mlir/`](tests/fixtures/mlir/README.md) | 3 LLVM/MLIR lowering examples | `saxpy.mlir`, `reduction_sum.mlir`, `matmul_tile.mlir` (scalar vs. `--enable-vector` via [`integrations/mlir/lower.py`](integrations/mlir/lower.py)) |

---

## Running Tests

```bash
.venv/bin/pytest -q          # 368 passed (zero third-party runtime deps)
```

Capture a reproducible host, emulator, or board snapshot (saved to gitignored `./validation-reports/` and indexed in `./validation-reports/INDEX.md`):

```bash
./scripts/validate_env.sh --label my-host --mode host
./scripts/validate_env.sh --list-reports
```

---

## Contributing & Good First PRs

OpenRV Lab is built to be easy to jump into — pick a **30-minute**, **2-hour**, or **weekend** task across our [5 Contribution Tracks](docs/contributing/tracks.md):

- **Hardware Contributors** — Run `./scripts/validate_env.sh --label <board> --mode native` on real silicon (especially Orange Pi RV2 ([#6](https://github.com/openrvlab/openrvlab/issues/6)) or other provisional boards) and share `validation-report.md`.
- **Python Developers** — Polish CLI hints, unit tests, any of the 6 stdlib `curses` TUIs, or the experimental `RV64IMInterpreter` (`src/openrv/runtime/`).
- **Compiler Enthusiasts** — Add GCC vs. Clang or MLIR lowering fixtures (`tests/fixtures/mlir/`) and compare `vsetvli`/LMUL codegen.
- **Students & Educators** — Turn `step_demo.c`, `bitmanip_crc.c`, or `dot_product.c` into short classroom worksheets.
- **Docs & Community** — Add documented board profiles (~20 lines of JSON) or keep the [Hardware Compatibility Matrix](docs/hardware/compatibility-matrix.md) current.

Read [CONTRIBUTING.md](CONTRIBUTING.md), [GOVERNANCE.md](GOVERNANCE.md), and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md); browse [`good first issue`](https://github.com/openrvlab/openrvlab/labels/good%20first%20issue) / [`help wanted`](https://github.com/openrvlab/openrvlab/labels/help%20wanted); and report security issues via [SECURITY.md](SECURITY.md).

---

## Limitations

- ELF attributes record toolchain declarations — they do not prove a physical CPU supports every listed extension.
- Disassembly-derived instruction usage is **static evidence**, not a runtime instruction trace.
- `rvkit runtime step` is an **experimental** educational RV64I/M + common RV64C subset interpreter (no cycle counts, no full Linux syscall emulation, not silicon execution).
- Physical validation on the Orange Pi RV2 remains **pending**; see [docs/hardware/orange-pi-rv2.md](docs/hardware/orange-pi-rv2.md).

## Documentation

[Install](docs/getting-started/install.md) · [CLI Reference](docs/cli-reference/commands.md) · [JSON Schema (`1.0`)](docs/architecture/json-schema.md) · [Custom Profiles](docs/guides/custom-profiles.md) · [Validation Guide](docs/guides/validation-testing.md) · [Compatibility Matrix](docs/hardware/compatibility-matrix.md) · [Contribution Tracks](docs/contributing/tracks.md) · [Governance](GOVERNANCE.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Cloud-V CI](docs/hardware/cloud-v-validation.md) · [QEMU Validation](docs/hardware/qemu-riscv64-validation.md) · [Orange Pi RV2](docs/hardware/orange-pi-rv2.md) · [MLIR Study](docs/research/mlir-llvm-codegen.md) · [Native JIT Study](docs/research/native-riscv-jit.md) · [Changelog](CHANGELOG.md) · [Release 0.5.0](docs/releases/0.5.0/0.5.0.md)
