# CLI Reference (`rvkit` 0.5.0)

Structured commands support `--format text` (default) and `--format json`. Selected commands also support `--format summary` (clean Markdown for CI/PRs) and `--format html` (self-contained offline HTML report):

| Command | Supported `--format` values |
| --- | --- |
| `inspect`, `isa`, `bench`, `compiler detect`, `runtime profile` | `text`, `json` |
| `build` | `text`, `json` |
| `validate`, `compiler build`, `runtime diff`, `doctor` | `text`, `json`, `summary` |
| `compare`, `compiler matrix` | `text`, `json`, `summary`, `html` |
| `runtime step` | `text`, `json`, `jsonl`, `summary` |

## Global options

```bash
rvkit --help
rvkit --version
rvkit doctor
```

- `--version` prints `0.5.0` and exits `0`.
- `--help` lists available subcommands, exit codes, and bundled target profiles.

## Exit codes

| Code | Meaning |
|---:|---|
| `0` | Success (for `validate`: no profile rules failed, and no `unknown`/`not_checked` rules when `--strict` is set) |
| `1` | Validation failure (`validate` rule failure or `--strict` on `unknown`/`not_checked`; `bench` non-zero target exit; `compiler build` failure or `matrix --fail-on-regression`) |
| `2` | Operational or input error (missing file, non-ELF/malformed input, invalid/missing profile, invalid compiler flags, missing required backend tools, invalid CLI usage) |

> **Stream routing:** `--format json` always writes the JSON envelope (including error envelopes) to `stdout`. `--format text`, `--format summary`, and `--format html` write error envelopes (`status: "error"`) to `stderr`. `--format jsonl` (`runtime step`) writes trace lines to `stdout` and a JSONL error record to `stderr` on error.

> **Interactive `curses` TUIs (non-TTY / CI safety):** Six commands provide stdlib `curses` interactive views (`rvkit build -i/--interactive`, and `-i/--interactive/--tui` on `inspect`, `isa`, `validate`, `runtime step`, and `compiler matrix`). Every TUI checks `curses` availability and `stdin`/`stdout` TTY status, exiting cleanly with code `2` (`interactive_unavailable`, no traceback) in non-TTY/CI environments, and rejects `--interactive` alongside `--format json` (and `--format html` on `compiler matrix`) with exit `2` (`invalid_cli_flags`).

## `rvkit inspect`

Inspect ELF headers, section table, program headers (segments), symbols, relocations, and size summaries.

```bash
rvkit inspect <file.elf> [-i|--interactive|--tui] [--format text|json]
```

- `-i`, `--interactive`, `--tui` — launch the 6-tab stdlib `curses` ELF section and symbol browser (`[1] Header` · `[2] Sections` · `[3] Program Headers` · `[4] Notes / Build ID` · `[5] DWARF / Producer` · `[6] Symbols`; highlights stripped/absent `.symtab`/`.debug_info`, `/` searches rows, `q` quits). Reuses the `inspect` report without re-running `readelf` inside `curses`. Cannot be combined with `--format json`.

**Reported fields:**
- Backend tool name, path, flavor (`gnu`/`llvm`), and version.
- File size in bytes and section size summary (`.text`, `.rodata`, `.data`, `.bss`, total allocatable).
- ELF class (`ELF32`/`ELF64`), endianness (`little`/`big`), machine architecture, ELF type, OS/ABI, derived RISC-V ABI (`lp64`, `lp64d`, `ilp32`, etc. from `e_flags`), float ABI, entry point, and raw/decoded `e_flags`.
- Sections, program headers/segments, symbol count & entries, relocation count & entries (when readable by the backend).
- Producer/compiler metadata parsed from `.comment` (`readelf -p .comment`), including verbatim `raw_strings` and normalized GCC/Clang entries when present.
- DWARF `DW_AT_producer` flags (via GNU `readelf --debug-dump=info` or `llvm-dwarfdump --debug-info`; `status: "not_checked"` when `.debug_info` is absent or unreadable), ELF notes (`.note.gnu.build-id`, `.note.ABI-tag`), and explicit linker hints (`ld.bfd`, `ld.lld`, `gold`).

**Dependencies:** Requires a `readelf` backend (`riscv64-linux-gnu-readelf`, `llvm-readelf`, or `readelf`).

## `rvkit isa`

Report declared RISC-V ELF architecture attributes **strictly separately** from statically observed disassembly usage.

```bash
rvkit isa <file.elf> [-i|--interactive|--tui] [--format text|json]
```

- `-i`, `--interactive`, `--tui` — launch the stdlib `curses` disassembly and extension explorer (`All`, `RVV`, `C (Compressed)`, `F / D (Float)`, `Zba / Zbb (Bitmanip)`, `Branches / Loads / Stores`, `Anomalies`; `Tab` switches panes, `/` filters by mnemonic, `q` quits). Reuses the `isa` report without re-running `objdump` inside `curses`. Cannot be combined with `--format json`.

**Sections reported:**
- **`declared_attributes`**: parsed from `.riscv.attributes` (`Tag_RISCV_arch`, `Tag_RISCV_stack_align`, `Tag_RISCV_unaligned_access`) via `readelf -A`, including structured RVV 1.0 metadata (`vector_attributes`: `v`, `zve*`, `zvl*`, `min_vlen_bits`) and vendor/draft extensions (`vendor_extensions`, `vendor_vector_extensions`, `draft_rvv_0p7_detected`, distinguishing `XTheadVector` draft RVV 0.7.1 from ratified RVV 1.0).
- **`observed_disassembly`**: parsed from `objdump -d`, including decoded instruction count, unique mnemonics, 16-bit compressed vs 32-bit standard instruction counts, decoding anomalies, mnemonic frequency table, conservative extension hints, and RVV 1.0 instruction-class breakdown (`vector_summary`: `config`, `load_store`, `integer_arith`, `fp_arith`, `mask_perm_move`, `other_vector`).
- **`limitations`**: explicit reminders that declared attributes do not prove physical CPU support and disassembly observations are static evidence only.

When RVV metadata is declared in the ELF and disassembly contains undecoded entries, `rvkit isa` emits an explicit `rvv_disassembly_decode_anomalies` warning noting that older GNU binutils may require `-M max` or an RVV-capable LLVM/binutils build. When RVV metadata is declared with zero observed vector instructions (and zero decode anomalies), an informational `rvv_declared_not_observed` diagnostic is emitted.

OpenRV Lab never merges these two sections into a single unqualified "supported ISA" claim.

**Dependencies:** Uses `readelf` and `objdump`. If only one is available, the available analysis runs and a `warning` diagnostic reports the missing tool. If neither is found, the command exits `2`.

## `rvkit validate`

Validate a RISC-V ELF binary against a built-in or custom JSON target profile, list bundled profiles with `--list-profiles`, or explore compatibility across all 26 profiles interactively with `-i`.

```bash
rvkit validate <file.elf> --profile <name-or-path.json> [--strict] [--format text|json|summary]
rvkit validate <file.elf> -i|--interactive|--tui [--strict]
rvkit validate --list-profiles [--format text|json|summary]
```

- `-i`, `--interactive`, `--tui` — launch the stdlib `curses` multi-board compatibility explorer evaluating all 26 built-in profiles in one `readelf`/`objdump` pass (`--profile` is optional when `-i` is used; `Tab` switches between the profile list and scrollable rule breakdown, `f` toggles failed-only filter, `s` toggles `--strict`, `q` quits). Cannot be combined with `--format json`.

**Built-in profiles (26):**

- **Validated on Cloud-V CI (physical `riscv64` runners):** `banana-pi-f3`, `visionfive2` (see [cloud-v-validation.md](../hardware/cloud-v-validation.md)).
- **Architecture & emulator baselines:** `rv64gc`, `rv64gcv`, `rv64gc_zba_zbb`, `rva23-baseline` (userspace RVA23U64), `qemu-riscv64-virt`, `rv32imac`.
- **Provisional RV64 / RVA23 / RVV 1.0 boards:** `orange-pi-rv2` (physical validation pending — #6), `milkv-jupiter2` (Cloud-V CI configured, report pending), `milkv-jupiter`, `canmv-k230`, `hifive-premier-p550`, `milkv-megrez`, `milkv-mars`, `milkv-duo`.
- **Provisional draft `XTheadVector` 0.7.1 boards (disallow ratified `v`):** `licheepi-4a`, `milkv-meles`, `milkv-pioneer`.
- **Provisional RV32 / RV32E microcontrollers:** `esp32-p4` (`ilp32f`), `esp32-c6` (`ilp32`), `esp32-c3` (`ilp32`), `rp2350-rv32` (`ilp32`), `ch32v307` (`ilp32f`), `xiao-ch32x035` (`ilp32`), `ch32v003` (`rv32ec` / `ilp32e`).

Run `rvkit validate --list-profiles` to inspect descriptions and see [docs/guides/custom-profiles.md](../guides/custom-profiles.md) for the full table and authoring guide.

**Custom profile JSON format:**

```json
{
  "schema_version": "1.0",
  "name": "custom-rv64-no-vec",
  "description": "Custom profile example",
  "expectations": {
    "elf_class": "ELF64",
    "machine": "RISC-V",
    "endianness": "little",
    "abi": ["lp64", "lp64d"],
    "required_base_isa": "rv64i",
    "required_extensions": ["i", "m"],
    "disallowed_extensions": ["v"],
    "disallowed_observed_extensions": ["V"],
    "required_tools": ["readelf", "objdump"]
  }
}
```

**Check statuses:**
- `pass` — evidence satisfied the rule.
- `fail` — evidence contradicted the rule (causes exit code `1`).
- `unknown` — evidence was missing or incomplete (including undecoded instructions in static disassembly when a disallowed extension was not observed), so the rule could not be proven true or false.
- `not_checked` — required backend/source was unavailable for that rule.

> **Disclaimer:** A validation `pass` means available checks found no conflict with the selected profile. It does **not** prove the binary will execute on a physical CPU.

## `rvkit compare`

Deterministically diff two saved `rvkit inspect`, `rvkit isa`, or `rvkit bench` JSON reports (for example, `-O2` vs `-O3`, GCC vs Clang, `rv64gc` vs `rv64gcv`, or two benchmark runs).

```bash
rvkit compare <baseline.json> <candidate.json> [--format text|json|summary|html]
```

**Reported diffs:**
- **`inspect` reports:** ELF header/ABI/flags changes, file and section size deltas, added/removed/resized sections, symbol and relocation count deltas, and `.comment` producer changes.
- **`isa` reports:** Added/removed declared extensions and vector metadata (`declared_diff`), strictly separated from static disassembly instruction deltas, extension hints, and vector summary deltas (`observed_diff`).
- **`bench` reports:** Timing deltas (`min_ms`, `median_ms`, `mean_ms`, `max_ms`, `stdev_ms` with absolute delta and percent change when baseline > 0), run metadata differences, and explicit warnings when environment metadata or `execution_mode` (`native` vs `emulated`) differ.

**Exit codes:**
- `0` — Comparison succeeded (whether or not differences were found).
- `2` — Missing/unreadable file, invalid JSON, unsupported `schema_version` or command, `status: "error"` input report, or mismatched report commands (e.g., `inspect` vs `isa`).

> **Disclaimer:** Static metadata and instruction-count differences do **not** imply runtime performance improvements or speedups.

## `rvkit bench`

Run repeatable wall-clock timing benchmarks for an executable workload (optionally under an emulator such as `qemu-riscv64`) using `subprocess.run(..., shell=False)` and monotonic `time.perf_counter_ns()`.

```bash
rvkit bench <binary> [--warmup N] [--runs M] [--runner CMD] [--timeout SEC] [--format text|json] [-- <args>...]
```

**Options:**
- `--warmup N` — unmeasured warm-up runs before timing (default: `1`).
- `--runs M` — measured repetitions (default: `5`).
- `--runner CMD` — optional runner prefix command (e.g., `--runner "qemu-riscv64 -L /usr/riscv64-linux-gnu"`). Parsed safely via `shlex.split`, never via a shell.
- `--timeout SEC` — per-run timeout in seconds (default: `30.0`).
- `-- <args>...` — optional arguments forwarded verbatim to the target executable.

**Exit codes:**
- `0` — all warm-up and measured runs exited `0`.
- `1` — a warm-up or measured run exited non-zero (`status: "validation_failed"`).
- `2` — invalid arguments, missing/non-executable target, missing runner, timeout, or execution error.

> **Emulation & noise caveats:** Reports explicitly label `execution_mode` as `native` or `emulated` and emit a `warning` diagnostic when running under an emulator (e.g., `qemu-*`). Emulated timings do not reflect physical silicon performance, and wall-clock timings vary with CPU frequency scaling, thermals, and background load.

## `rvkit build`

Compile a source file with `-march`/`-mabi` flags derived from a target profile, print the exact compiler command line, execute safely via `shell=False`, and run `rvkit validate --strict` by default.

```bash
rvkit build [source] [--profile <name-or-path.json>] [-o <output.elf>] [--toolchain gcc|clang] [-O O0|O2|O3|Os] [--debug|--no-debug] [--static] [--nostdlib] [--validate|--no-validate] [-i|--interactive] [--timeout SEC] [--format text|json]
```

**Options:**
- `--profile` — built-in profile name or custom JSON path (required unless `-i`/`--interactive` is set).
- `-o`, `--output` — optional output ELF path (defaults to a temporary file).
- `--toolchain {gcc,clang}` — compiler toolchain to invoke (default: `gcc`).
- `-O`, `--opt-level {O0,O2,O3,Os}` — optimization level (default: `O2`).
- `--debug` / `--no-debug` — include DWARF debug symbols `-g` (default: `--no-debug`).
- `--static` — pass `-static` to the compiler/linker.
- `--nostdlib` — pass `-nostdlib` for freestanding `_start()` sources (avoids duplicate `_start` / missing `main` linker errors with `Scrt1.o`).
- `--validate` / `--no-validate` — run strict profile validation on the output ELF (default: `--validate`).
- `-i`, `--interactive` — launch the stdlib `curses` interactive build wizard (profile picker across all 26 profiles, toolchain availability, `-O0`/`-O2`/`-O3`/`-Os`, `-g`, `-static`, `-nostdlib` auto-detect for custom `_start()` sources, post-build `--strict` toggle, and live command preview; requires a TTY, returns exit `2` in non-TTY environments). Note: `rvkit build` accepts `-i` / `--interactive` (not `--tui`).
- `--timeout SEC` — compilation and validation timeout in seconds (default: `60.0`).

## `rvkit compiler`

Detect installed toolchains, run profile-driven builds with automatic `isa` + `validate --strict` checks, or build/compare toolchain × profile matrices.

```bash
rvkit compiler detect [--format text|json]
rvkit compiler build <source.c> --toolchain {gcc,clang} --profile <name-or-path> [-O|--opt-level O2] [-g] [--nostdlib] [-o|--output out.elf] [--timeout SEC] [--format text|json|summary]
rvkit compiler matrix <source.c> [--profiles rv64gc,rv64gcv] [--toolchains gcc,clang] [-O|--opt-level O2] [-g] [--nostdlib|--no-nostdlib] [--output-dir DIR] [--timeout SEC] [--baseline rv64gc] [--fail-on-regression] [-i|--interactive|--tui] [--format text|json|summary|html]
```

- `--nostdlib` links freestanding `_start()` sources without `Scrt1.o`/libc (auto-detected when omitted in `compiler matrix -i`).
- `-i`, `--interactive`, `--tui` (`compiler matrix`) — launch the stdlib `curses` checkbox matrix builder (all 26 profiles, `gcc`/`clang` availability, `-O0`/`-O2`/`-O3`/`-Os`, `-nostdlib`, live command preview) and pairwise diff viewer (`.text`, `rvv_density`, `vset*`, wrapped diagnostics & hints; `Space` toggle, `Enter` run/inspect diff, `b` back, `q` quit). `--profiles` is optional when `-i` is used; cannot be combined with `--format json` or `--format html` (exit `2`).
- `--format html` writes self-contained HTML to `stdout` (redirect with `> matrix.html`). Matrix regression gating supports `--max-code-size-regression-pct`, `--max-compile-time-regression-pct`, and `--max-vset-increase` (vector config `vset*` instruction count).

## `rvkit runtime` *(experimental)*

Dynamic profiling wrappers (`perf stat` on native RISC-V Linux, `qemu-riscv64 -d in_asm` when emulated) and a minimal RV64I/RV64IM (+ common RV64C) step interpreter.

```bash
rvkit runtime profile <binary> [--mode auto|native|emulated] [--timeout SEC] [--format text|json] [-- <args>...]
rvkit runtime step <file.elf> [--max-steps N] [--profile <name-or-path.json>] [--break PC] [--watch REG|ADDR] [--trace] [-i|--interactive|--tui] [--format text|json|jsonl|summary]
rvkit runtime diff <binary> [--mode auto|native|emulated] [--timeout SEC] [--format text|json|summary] [-- <args>...]
```

- `--profile` enables simulated extension gating (halts with `profile_extension_disallowed` and a simulated `SIGILL` message if the binary executes an extension disallowed by the profile, e.g., RVV on `visionfive2`). No cycle counts or Linux syscall emulation.
- `-i` / `--interactive` / `--tui` launches the stdlib `curses` interactive step debugger TUI with step-forward (`n`/`Space`/`→`), exact step-back undo (`b`/`←`), run-to-halt (`r`), changed-register highlighting, and simulated trap banner (`--profile` extension gating supported; requires a TTY, cannot be combined with `--format json`).
- `static_disassembly` counts instructions stored in the binary (code size); `dynamic_native` reads hardware counters via `perf stat`; `dynamic_emulated` counts QEMU translated blocks/traced lines and does **not** reflect silicon performance.

## `rvkit doctor`

Diagnose host OS/Python, capability readiness (`core_elf_analysis`, `compiler_workflows`, `mlir_lowering`, `emulated_execution`, `native_profiling`), and exact tool paths/versions with install hints for missing tools.

```bash
rvkit doctor [--format text|json|summary]
```
