# OpenRV Lab

**OpenRV Lab 0.5.0 — RISC-V Binary Intelligence**

> Explore. Analyze. Optimize. Validate.

OpenRV Lab is a modular Python 3 CLI toolkit (`rvkit`) for inspecting RISC-V ELF binaries, analyzing declared RISC-V architecture attributes separately from static disassembly observations, benchmarking workloads with honest environment metadata, and validating artifacts against explicit target profiles.

---

## Features (v0.5.0 + unreleased `main`)

- **`rvkit inspect <file.elf> [--format text|json]`** — ELF class, endianness, machine architecture, ABI & ELF flags, type, entry point, sections & sizes, program headers/segments, symbols, relocations, size summaries, `.comment` producer metadata, DWARF `DW_AT_producer` flags (`not_checked` / `producer_flags: null` when absent), ELF notes (`.note.gnu.build-id`, `.note.ABI-tag`), explicit linker hints (`ld.bfd`, `ld.lld`, `gold`), and backend tool/version metadata.
- **`rvkit isa <file.elf> [--format text|json]`** — Strictly separates:
  - **(A) Declared RISC-V ELF attributes** (`.riscv.attributes` / `Tag_RISCV_arch`) parsed with a documented parser, including RVV 1.0 (`v`, `zve*`, `zvl*`) and vendor/draft extensions (`xthead*`, `xspacemit*`, distinguishing `XTheadVector` draft RVV 0.7.1 from RVV 1.0).
  - **(B) Statically observed disassembly usage** (instruction mnemonics, 16-bit vs 32-bit encoding counts, RVV instruction classes, decoding anomalies, and conservative extension hints).
- **`rvkit validate <file.elf> --profile <name-or-path.json> [--strict] [--format text|json|summary]`** — Checks ELF metadata, ABI, declared base ISA/extensions, disallowed features, and required external tools against bundled (`banana-pi-f3`, `orange-pi-rv2`, `qemu-riscv64-virt`, `rv32imac`, `rv64gc`, `rv64gc_zba_zbb`, `rv64gcv`, `rva23-baseline`, `visionfive2`) or custom JSON profiles. List them with `rvkit validate --list-profiles [--format text|json|summary]`. Each rule reports `pass`, `fail`, `unknown`, or `not_checked` with exact rule ID and evidence; pass `--strict` in CI to fail on `unknown`/`not_checked` rules too.
- **`rvkit compare <baseline.json> <candidate.json> [--format text|json|summary|html]`** — Deterministically diffs two saved `rvkit inspect`, `rvkit isa`, or `rvkit bench` JSON reports (header/size/section/producer deltas, declared/observed ISA deltas, or timing deltas with environment mismatch warnings), including self-contained offline HTML reports *(unreleased on `main`)*. Static comparisons do not imply runtime performance changes.
- **`rvkit compiler {detect,build,matrix}`** — Probes available host/cross toolchains (`gcc`, `clang`, `llc`, `opt`, `mlir-opt`, `mlir-translate`, `ld.lld`), runs profile-driven builds followed automatically by `rvkit isa` and `rvkit validate --strict`, and builds/compares toolchain × profile matrices (`--format text|json|summary|html`; HTML export and baseline gating *unreleased on `main`*).
- **`rvkit bench <binary> [--warmup N] [--runs M] [--runner CMD] [--timeout SEC] [--format text|json] [-- <args>...]`** — Runs repeatable timing benchmarks using argument arrays (`shell=False`), computing `min`/`median`/`mean`/`max`/`stdev` with explicit `native` vs `emulated` metadata and caveats.
- **`rvkit runtime {profile,step,diff}` *(experimental, unreleased on `main`)*** — Dynamic profiling wrapper (`perf stat` on native RISC-V Linux, `qemu-riscv64 -d in_asm` when emulated), static-vs-dynamic comparison (`diff`), and a minimal RV64I/RV64IM (+ common RV64C) step interpreter.
- **`rvkit doctor [--format text|json|summary]` *(unreleased on `main`)*** — Diagnoses host environment, capabilities, installed ELF/compiler/MLIR/QEMU/`perf` tools, and copy-paste install hints for missing dependencies.
- **Public versioned JSON envelope (`schema_version: "1.0"`)** — Clean, ANSI-free JSON output for automation and tooling.
- **Safe backend integration** — Discovers GNU binutils (`riscv64-linux-gnu-readelf`/`objdump`, etc.) or LLVM (`llvm-readelf`/`llvm-objdump`), invokes tools via argument arrays (`shell=False`) with timeouts, and never executes inspected ELF binaries.

> **Deferred:** Runtime/JIT research experiments remain deferred. For optional MLIR → LLVM IR → RV64GCV lowering (`mlir-opt`, `mlir-translate`, `llc`), see [`integrations/mlir/`](integrations/mlir/README.md) — core `rvkit` retains zero mandatory C++, LLVM, or MLIR dependencies.

---

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

rvkit --version
rvkit doctor
```

**Works out of the box** (only needs `readelf` + `objdump` on `PATH`): `inspect`, `isa`, `validate`, and `compare` on the bundled fixtures in [`tests/fixtures/`](tests/fixtures/README.md) — no RISC-V compiler or board required.

**Optional tools** (only needed for extra workflows): cross-compilers (`gcc-riscv64-linux-gnu` / `clang` / `lld`) for `compiler build|matrix`, LLVM/MLIR (`mlir-opt`, `mlir-translate`, `llc`) for `integrations/mlir/`, `qemu-riscv64` for emulated `bench`/`runtime`, and `perf` for native RISC-V hardware counters. See [docs/getting-started/install.md](docs/getting-started/install.md) for install commands.

## Demo workflow

Using the controlled RV64GC fixture included in the repository:

```bash
rvkit inspect tests/fixtures/rv64gc.elf
rvkit inspect tests/fixtures/rv64gc.elf --format json

rvkit isa tests/fixtures/rv64gc.elf
rvkit isa tests/fixtures/rv64gc.elf --format json

rvkit validate tests/fixtures/rv64gc.elf --profile rv64gc
rvkit validate tests/fixtures/rv64gc.elf --profile rv32imac --format json
```

CI gating example (fail on `fail`, `unknown`, or `not_checked` rules and post a Markdown summary to GitHub Actions):

```bash
rvkit validate build/app.elf --profile banana-pi-f3 --strict --format summary >> "$GITHUB_STEP_SUMMARY"
```

Exit codes:
- `0` — Success (all executed checks passed or no conflicts found; with `--strict`, no `unknown`/`not_checked` rules either)
- `1` — Validation failure (one or more profile rules failed, or `--strict` encountered `unknown`/`not_checked`)
- `2` — Operational or input error (missing file, non-ELF/malformed input, invalid profile, missing tools)

## Running tests

```bash
pytest
```

To capture a full reproducible environment snapshot (saved automatically under `./validation-reports/<timestamp>_<label>_<arch>/` and indexed in `./validation-reports/INDEX.md`):

```bash
./scripts/validate_env.sh --label my-host --mode host
./scripts/validate_env.sh --list-reports
```

Unit tests use captured GNU and LLVM tool outputs so they run even without a RISC-V cross-toolchain. Integration tests exercise the CLI against controlled fixtures and mocked tool environments.

---

## We'd love your help!

OpenRV Lab is actively growing, and you don't need to be a compiler or kernel expert to contribute. Whether you have a RISC-V board sitting on your desk, found a quirky ELF file, or just have an idea to make `rvkit` easier to use, contributions and feedback are very welcome.

Here is where we could use the most help right now:

- **Hardware validation & board reports** — If you have access to a physical RISC-V board (especially an Orange Pi RV2, VisionFive 2, Milk-V, or SiFive board), follow our [validation testing guide](docs/guides/validation-testing.md) to run `./scripts/validate_env.sh --label <board> --mode native` and share the generated `validation-report.md` in an issue.
- **More hardware & ISA profiles** — Add documented JSON profiles for boards, SoCs, or extension combos you care about (e.g., `rv64gc_zbc_zbs`, StarFive JH7110, Tenstorrent/SpacemiT targets, or custom MCU profiles).
- **Tests & real-world ELF fixtures** — More edge-case fixtures (stripped binaries, Clang vs GCC outputs, unusual `.riscv.attributes`, multi-extension strings, malformed ELFs) help catch parser bugs early.
- **Feature requests & ideas** — Wish `rvkit` checked a specific extension, printed a different summary, or supported a workflow you use daily? Open a feature request issue—even rough ideas are great starting points for discussion.
- **Docs & polish** — Fixing typos, clarifying error messages, or adding usage examples is always appreciated.

Check out [CONTRIBUTING.md](CONTRIBUTING.md) for our branch/PR workflow and test commands, or browse open issues tagged [`good first issue`](https://github.com/openrvlab/openrvlab/labels/good%20first%20issue) and [`help wanted`](https://github.com/openrvlab/openrvlab/labels/help%20wanted). For security reports, please follow [SECURITY.md](SECURITY.md).

---

## Limitations

- ELF architecture attributes record toolchain metadata; they do not prove a physical CPU supports every listed extension.
- Disassembly-derived instruction usage is **static evidence** only, not a runtime instruction trace.
- A validation `pass` means available static checks found no conflict with the selected profile — it does **not** prove the binary will execute on a physical CPU.
- Physical validation on the Orange Pi RV2 reference board is currently **pending**; see [docs/hardware/orange-pi-rv2.md](docs/hardware/orange-pi-rv2.md).

## Documentation

- [Installation guide](docs/getting-started/install.md)
- [CLI command reference](docs/cli-reference/commands.md)
- [Custom target profiles guide](docs/guides/custom-profiles.md)
- [Validation testing guide](docs/guides/validation-testing.md)
- [JSON output schema (`1.0`)](docs/architecture/json-schema.md)
- [Orange Pi RV2 hardware notes](docs/hardware/orange-pi-rv2.md)
- [Cloud-V physical RISC-V validation](docs/hardware/cloud-v-validation.md)
- [QEMU `riscv64` emulated validation](docs/hardware/qemu-riscv64-validation.md)
- [Changelog](CHANGELOG.md)
- [Release notes (0.5.0)](docs/releases/0.5.0/0.5.0.md)
- [Release notes (0.4.0)](docs/releases/0.4.0/0.4.0.md)
- [Release notes (0.3.1)](docs/releases/0.3.1/0.3.1.md)
- [Release notes (0.3.0)](docs/releases/0.3.0/0.3.0.md)
- [Release notes (0.2.0)](docs/releases/0.2.0/0.2.0.md)
- [Release notes (0.1.0)](docs/releases/0.1.0/0.1.0.md)
- [Release plan (0.1.0)](docs/releases/0.1.0/plan.md)
