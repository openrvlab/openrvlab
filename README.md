# OpenRV Lab

**OpenRV Lab 0.3.0 — RISC-V Binary Intelligence**

> Explore. Analyze. Optimize. Validate.

OpenRV Lab is a modular Python 3 CLI toolkit (`rvkit`) for inspecting RISC-V ELF binaries, analyzing declared RISC-V architecture attributes separately from static disassembly observations, and validating artifacts against explicit target profiles.

## Features (v0.3.0)

- **`rvkit inspect <file.elf> [--format text|json]`** — ELF class, endianness, machine architecture, ABI & ELF flags, type, entry point, sections & sizes, program headers/segments, symbols, relocations, size summaries, and backend tool/version metadata.
- **`rvkit isa <file.elf> [--format text|json]`** — Strictly separates:
  - **(A) Declared RISC-V ELF attributes** (`.riscv.attributes` / `Tag_RISCV_arch`) parsed with a documented parser.
  - **(B) Statically observed disassembly usage** (instruction mnemonics, 16-bit vs 32-bit encoding counts, decoding anomalies, and conservative extension hints).
- **`rvkit validate <file.elf> --profile <name-or-path.json> [--format text|json]`** — Checks ELF metadata, ABI, declared base ISA/extensions, disallowed features, and required external tools against bundled (`orange-pi-rv2`, `qemu-riscv64-virt`, `rv64gc`, `rv64gcv`, `rv64gc_zba_zbb`, `rv32imac`) or custom JSON profiles. List them with `rvkit validate --list-profiles`. Each rule reports `pass`, `fail`, `unknown`, or `not_checked` with exact rule ID and evidence.
- **`rvkit compare <baseline.json> <candidate.json> [--format text|json]`** — Deterministically diffs two saved `rvkit inspect` or `rvkit isa` JSON reports (header/size/section/producer deltas or declared/observed ISA deltas). Static comparisons do not imply runtime performance changes.
- **`rvkit bench <binary> [--warmup N] [--runs M] [--runner CMD] [--timeout SEC] [--format text|json] [-- <args>...]`** — Runs repeatable timing benchmarks using argument arrays (`shell=False`), computing `min`/`median`/`mean`/`max`/`stdev` with explicit `native` vs `emulated` metadata and caveats.
- **Public versioned JSON envelope (`schema_version: "1.0"`)** — Clean, ANSI-free JSON output for automation and tooling.
- **Safe backend integration** — Discovers GNU binutils (`riscv64-linux-gnu-readelf`/`objdump`, etc.) or LLVM (`llvm-readelf`/`llvm-objdump`), invokes tools via argument arrays (`shell=False`) with timeouts, and never executes inspected ELF binaries.

> **Deferred:** Any LLVM/MLIR/JIT compiler or runtime code remains intentionally deferred so the core toolkit stays small, focused, and reliable.

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

rvkit --version
rvkit --help
```

See [docs/getting-started/install.md](docs/getting-started/install.md) for prerequisite external toolchains (GNU binutils or LLVM).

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

Exit codes:
- `0` — Success (all executed checks passed or no conflicts found)
- `1` — Validation failure (one or more profile rules failed)
- `2` — Operational or input error (missing file, non-ELF/malformed input, invalid profile, missing tools)

## Running tests

```bash
pytest
```

To capture a full reproducible environment snapshot (`validation-report.md` + `inspect`/`isa`/`validate`/`bench` JSON outputs + `pytest` summary) on a host or RISC-V board:

```bash
./scripts/validate_env.sh --output-dir ./validation-output
```

Unit tests use captured GNU and LLVM tool outputs so they run even without a RISC-V cross-toolchain. Integration tests exercise the CLI against controlled fixtures and mocked tool environments.

## Limitations

- ELF architecture attributes record toolchain metadata; they do not prove a physical CPU supports every listed extension.
- Disassembly-derived instruction usage is **static evidence** only, not a runtime instruction trace.
- A validation `pass` means available static checks found no conflict with the selected profile — it does **not** prove the binary will execute on a physical CPU.
- Physical validation on the Orange Pi RV2 reference board is currently **pending**; see [docs/hardware/orange-pi-rv2.md](docs/hardware/orange-pi-rv2.md).

## Documentation

- [Installation guide](docs/getting-started/install.md)
- [CLI command reference](docs/cli-reference/commands.md)
- [Custom target profiles guide](docs/guides/custom-profiles.md)
- [JSON output schema (`1.0`)](docs/architecture/json-schema.md)
- [Orange Pi RV2 hardware notes](docs/hardware/orange-pi-rv2.md)
- [QEMU `riscv64` emulated validation](docs/hardware/qemu-riscv64-validation.md)
- [Changelog](CHANGELOG.md)
- [Release notes (0.3.0)](docs/releases/0.3.0/0.3.0.md)
- [Release notes (0.2.0)](docs/releases/0.2.0/0.2.0.md)
- [Release notes (0.1.0)](docs/releases/0.1.0/0.1.0.md)
- [Release plan (0.1.0)](docs/releases/0.1.0/plan.md)
