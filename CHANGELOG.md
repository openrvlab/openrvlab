# Changelog

All notable changes to OpenRV Lab are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Experimental `rvkit runtime {profile,step,diff}` commands, debugging features (breakpoints/watchpoints/JSONL trace), RV64C decoding, and RVV awareness (#57, #69, #70).
- `rvkit doctor [--format text|json|summary]` host/toolchain diagnostic command (#70).
- Vectorizing MLIR lowering pipeline (`--enable-vector` / `linalg-to-vector`), `integrations/mlir/compare_codegen.py`, and `compiler matrix` baseline regression gating (#58, #71).
- Self-contained offline HTML reporting (`--format html`) for `compare` and `compiler matrix`, plus Cloud-V native smoke run (#59, #72).
- Student-friendly UX polish, legends, error clarity, and `0.5.0` docs (#73).

### Changed
- `rva23-baseline` now models `RVA23U64` userspace (removes supervisor-only hypervisor extension `h`).
- CI workflow adds `permissions: contents: read`, Python `3.14`, pip caching, timeouts, and strict `rvkit validate` smoke gating; `riscv-hardware.yml` validates with `--strict` and traps temp files.

### Fixed
- Security, input-safety, parser, locale (`LC_ALL=C`), LLVM DWARF (`llvm-dwarfdump`), `perf`/`qemu` trace separation, `compare` `counts_deltas` / `None` vs `0` / `NaN` rejection, `runtime step --format jsonl` error contract, POSIX `--` handling, and `summary_formatter.py` Markdown escaping/nested backticks (audit PRs P0/P1/P2).
- Fixed broken `<(...)` demo command in `tests/fixtures/README.md` and added VisionFive 2 label alias lookup in `scripts/validate_env.sh`.

## [0.5.0] - 2026-12-29

### Added
- Deeper ELF/compiler/linker metadata in `rvkit inspect` (#51 / Closes #43): DWARF `DW_AT_producer` flag parsing, `.note.gnu.build-id`, `.note.ABI-tag`, explicit linker hints (`ld.bfd`, `ld.lld`, `gold`), and `status: "not_checked"` / `producer_flags: null` when debug info is absent.
- `rvkit compiler {detect,build,matrix}` commands under `src/openrv/compiler/` (#52 / Closes #44) with profile-driven flag derivation, `shell=False` execution, post-build `isa` + `validate --strict`, and pairwise `compare` matrix summaries.
- Optional MLIR-to-RISC-V lowering helper under `integrations/mlir/` (`mlir-opt` → `mlir-translate` → `llc -march=riscv64 -mattr=+v`) with zero mandatory core dependencies and `missing_tool` handling (#53 / Closes #45).
- Self-contained GCC vs. Clang regression fixtures (`tests/fixtures/compiler/`) and matrix/parity/strip regression tests (#54 / Closes #46).
- Cloud-V CI artifact upload resilience (`continue-on-error: true` + collapsible `validation-report.md` in `$GITHUB_STEP_SUMMARY`) (#55).

## [0.4.0] - 2026-12-29

### Added
- Built-in target profiles `banana-pi-f3` (SpacemiT K1 / X60, RVA22, RVV 1.0), `visionfive2` (JH7110 / SiFive U74-MC, RV64GC + Zba/Zbb, `v` disallowed), and `rva23-baseline` (RV64GCV + H + Zba/Zbb/Zbs) (#38 / Closes #31).
- Real-hardware `rvkit compare` regression tests using archived Cloud-V `banana-pi-f3` and `starfive-visionfive-2-v1.3b` reports (#38 / Closes #33).
- Additive vendor extension tracking (`vendor_extensions`, `vendor_vector_extensions`, `draft_rvv_0p7_detected`), `draft_rvv_0p7_declared` diagnostics, and explicit distinction between `XTheadVector` (draft RVV 0.7.1) and ratified RVV 1.0 (#39 / Closes #32).
- `--format summary` compact Markdown output for `rvkit validate` and `rvkit compare` (#40 / Closes #34).
- `--strict` CI-gating mode for `rvkit validate` treating `unknown` and `not_checked` outcomes as exit `1` (#40 / Closes #35).
- Cloud-V `milkv-jupiter2` (SpacemiT K3 / X100, RVA23, RVV 1.0, H) CI runner and `$GITHUB_STEP_SUMMARY` job summary table in `.github/workflows/riscv-hardware.yml` (Closes #36).

### Fixed
- Rejected bare multi-letter extension prefixes (`z`, `s`, `x`, `x1p0`) and incomplete vendor tokens in `.riscv.attributes` parsing (#39 / Closes #32).

## [0.3.1] - 2026-12-28

### Added
- Welcoming **"We'd love your help!"** contributor section in `README.md` and step-by-step [docs/guides/validation-testing.md](docs/guides/validation-testing.md) (#21).
- Structured gitignored `validation-reports/` hub in `scripts/validate_env.sh` with `INDEX.md`, `--list-reports`, `--reports-dir`, `--published-dir`, `--mode`, safe collision handling (`--if-exists {error,suffix,overwrite}`), and optional **draft PR** creation via `gh` when no published report exists under `docs/hardware/reports/<label>/` (#21).
- Privacy-safe automatic machine-model detection for `--label` in `scripts/validate_env.sh` using `/proc/device-tree/model`, DMI vendor/product name (skipping OEM placeholders), or `uname -m` fallback (#24 / Closes #25).

### Changed
- `scripts/validate_env.sh` refuses to overwrite an existing non-empty explicit `--output-dir` by default (exit `2`; pass `--if-exists suffix` or `--if-exists overwrite`).
- Refreshed `README.md` feature summaries for `inspect`, `isa`, and `compare`.

## [0.3.0] - 2026-12-28

### Added
- Built-in `orange-pi-rv2` (provisional, physical validation pending #6) and `qemu-riscv64-virt` target profiles, plus `rvkit validate --list-profiles [--format text|json]` (#16 / Closes #12).
- `rvkit bench <binary> [--warmup N] [--runs M] [--runner CMD] [--timeout SEC] [--format text|json] [-- <args>...]` (#17 / Closes #13) with `subprocess.run(..., shell=False)`, `time.perf_counter_ns()`, `min`/`median`/`mean`/`max`/`stdev` summary stats, explicit `native` vs `emulated` metadata, and noise/emulation caveats.
- Benchmark report comparison support in `rvkit compare` (#18 / Closes #14): timing deltas with zero-baseline-safe percent change, run metadata diffs, and explicit `execution_mode_mismatch` / `environment_mismatch` warnings.
- Reproducible host/hardware validation script `scripts/validate_env.sh` (#19 / Closes #15) capturing system/toolchain metadata, running `pytest`, and executing the `inspect -> isa -> validate -> bench` smoke workflow.

### Deferred
- Physical Orange Pi RV2 hardware validation (#6, marked `blocked` pending board access).
- LLVM/MLIR/JIT compiler or runtime code.

## [0.2.0] - 2026-12-28

### Added
- RVV 1.0 support in `rvkit isa` (#7 / Closes #2): parses and normalizes declared `v`, `zve*`, and `zvl*` attributes (`declared_attributes.vector_attributes`), classifies RVV 1.0 instructions in static disassembly (`observed_disassembly.vector_summary`), emits explicit decoding/observation diagnostics (`rvv_disassembly_decode_anomalies` with `-M max` hint, `rvv_declared_not_observed`), and adds controlled `rv64gcv.elf` + GNU/LLVM fixtures.
- Compiler/producer metadata extraction in `rvkit inspect` (#8 / Closes #3): reads `.comment` via GNU/LLVM `readelf -p .comment`, surfaces verbatim `raw_strings` and normalized GCC/Clang entries additively under `data.producer`, and displays a concise `Producer (.comment):` block in text mode.
- New built-in target profiles `rv64gcv` and `rv64gc_zba_zbb`, plus [docs/guides/custom-profiles.md](docs/guides/custom-profiles.md) (#9 / Closes #4).
- `rvkit compare <baseline.json> <candidate.json> [--format text|json]` (#10 / Closes #5): deterministic diffs for saved `inspect` and `isa` v1.0 JSON reports, keeping declared and observed evidence strictly separate with an explicit non-performance disclaimer.
- Contributor workflow files (`CONTRIBUTING.md`, `SECURITY.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/ISSUE_TEMPLATE/*.yml`) (#1).

### Fixed
- Prevented hex-letter mnemonics such as `add` from matching the raw encoding group in `_INSN_LINE_RE` during disassembly parsing (#7).
- Fixed `RVV insns:` text formatting in `rvkit compare` to read `baseline_total`/`candidate_total` (#10).

### Deferred
- Physical Orange Pi RV2 hardware validation (#6, marked `blocked` pending board access).
- `rvkit bench` and LLVM/MLIR/JIT compiler or runtime code.

## [0.1.0] - 2026-12-28

### Added
- Package scaffolding (`pyproject.toml`, Python >=3.10, `rvkit` console script entry point, zero runtime dependencies beyond stdlib).
- Core layer: shared diagnostics, backend tool metadata, v1.0 JSON envelope builder, safe subprocess runner (`shell=False`, argument arrays only, timeouts), backend discovery (`riscv64-linux-gnu-*`, `riscv32-linux-gnu-*`, `riscv64-unknown-elf-*`, `riscv32-unknown-elf-*`, `llvm-*`, generic GNU binutils), and lightweight ELF header pre-validation.
- `rvkit inspect <file.elf> [--format text|json]` command reporting ELF header metadata, ABI/flags, sections, program headers/segments, symbols, relocations, size summaries, and backend version info.
- `rvkit isa <file.elf> [--format text|json]` command reporting declared `.riscv.attributes` (`Tag_RISCV_arch`) strictly separately from static disassembly observations (mnemonics, 16-bit vs 32-bit counts, decoding anomalies, conservative extension hints).
- `rvkit validate <file.elf> --profile <name-or-path.json> [--format text|json]` command with bundled `rv64gc` and `rv32imac` target profiles, custom JSON profile loading, and per-rule `pass`/`fail`/`unknown`/`not_checked` evaluation with evidence.
- Versioned JSON formatter (ANSI-free, `schema_version: "1.0"`) and human-readable terminal formatter.
- Unit, integration, and regression test suites using controlled RV64GC/RV32IMAC ELF fixtures and captured GNU/LLVM tool outputs.
- Documentation for installation, CLI reference, JSON schema, and Orange Pi RV2 hardware validation status (marked pending).
- GitHub Actions CI workflow running `pytest` on Linux.

### Deferred
- `rvkit bench` and `rvkit compare` commands.
- LLVM/MLIR compiler integrations, interpreters, and native JIT research code.
- Physical hardware validation on Orange Pi RV2 (pending board access).
