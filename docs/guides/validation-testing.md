# Running a Validation Test

Anyone with a Linux host, a QEMU `riscv64` environment, or a physical RISC-V board can run a validation test and share the results with OpenRV Lab. You do not need to modify any code or commit binaries.

## Prerequisites

- **Python 3.10+**
- At least one ELF inspection/disassembly backend on `PATH`:
  - Debian / Ubuntu (GNU binutils): `sudo apt install binutils-riscv64-linux-gnu` (on native `riscv64`, `sudo apt install binutils`)
  - Or LLVM: `sudo apt install llvm`
- See [docs/getting-started/install.md](../getting-started/install.md) for full setup details.

## Option 1: One-command snapshot (recommended)

1. Clone the repository and install `rvkit` in a virtual environment:

   ```bash
   git clone https://github.com/openrvlab/openrvlab.git
   cd openrvlab
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -e ".[dev]"
   ```

2. Run the non-destructive validation script:

   ```bash
   ./scripts/validate_env.sh --label orange-pi-rv2 --mode native
   ```

   By default, every run is automatically placed in its own timestamped subfolder inside `./validation-reports/` (which is gitignored) and registered in `./validation-reports/INDEX.md`:

   ```text
   validation-reports/
   ├── INDEX.md
   └── 2026-12-28_123456Z_orange-pi-rv2_riscv64/
       ├── validation-report.md
       ├── meta.env
       ├── inspect.json
       ├── isa.json
       ├── validate.json
       ├── bench.json
       └── pytest.txt
   ```

   List all saved validation runs at any time:

   ```bash
   ./scripts/validate_env.sh --list-reports
   ```

   Optional flags:
   - `--reports-dir DIR` — root directory holding all runs and `INDEX.md` (default: `./validation-reports`).
   - `--label NAME` — short label for the machine/board (e.g., `orange-pi-rv2`, `qemu-riscv64-virt`; defaults to the auto-detected hardware model from `/proc/device-tree/model` or DMI vendor/product name, falling back to `uname -m` without leaking hostnames).
   - `--mode MODE` — explicit execution label: `host`, `emulated`, `native`, or `unspecified` (default: `unspecified`).
   - `--output-dir DIR` — write directly into a specific directory instead of auto-naming inside `--reports-dir`.
   - `--if-exists POLICY` — behavior when the target directory already exists and is non-empty:
     - `suffix` *(default for auto-named runs)* — appends `-2`, `-3`, ... so previous runs are preserved.
     - `error` *(default for explicit `--output-dir`)* — exits `2` without overwriting existing files.
     - `overwrite` — replaces the previous report files inside that folder.
   - `--fixture PATH` — test a different ELF binary (default: `tests/fixtures/rv64gc.elf`).
   - `--profile NAME` — validate against a built-in profile or custom JSON file (default: `rv64gc`). List built-ins with `rvkit validate --list-profiles`.
   - `--bench-cmd PATH` — safe native executable for the `rvkit bench` smoke check (default: `/bin/true`).
   - `--skip-pytest` — skip running `pytest` if you only want the `rvkit` smoke checks.

3. Review `./validation-reports/INDEX.md` and the latest run's files:
   - `validation-report.md` — timestamp, label, execution mode, `uname -a`, `/etc/os-release`, CPU summary, detected tool versions, `pytest` summary, and smoke-command exit codes.
   - `meta.env` — concise `key=value` metadata used to rebuild `INDEX.md` and power `--list-reports`.
   - `inspect.json`, `isa.json`, `validate.json`, `bench.json` — full `schema_version: "1.0"` JSON reports.
   - `pytest.txt` — test suite output (unless `--skip-pytest` was passed).

> **Note:** `scripts/validate_env.sh` never modifies tracked repository files, and `./validation-reports/` is gitignored so local snapshots are never accidentally committed.

## Option 2: Step-by-step manual run

If you prefer running commands individually (for example, to inspect a native system binary like `/bin/ls` on a RISC-V board):

```bash
# 1. Record environment versions
uname -a
cat /etc/os-release
cat /proc/cpuinfo
python3 --version
readelf --version | head -n 1
objdump --version | head -n 1

# 2. Run the test suite
pytest -q

# 3. Inspect, analyze, and validate the controlled fixture
rvkit inspect tests/fixtures/rv64gc.elf
rvkit isa tests/fixtures/rv64gc.elf
rvkit validate tests/fixtures/rv64gc.elf --profile rv64gc

# 4. On native RISC-V Linux, optionally check a system binary too
rvkit inspect /bin/ls --format json
rvkit isa /bin/ls --format json
rvkit validate /bin/ls --profile rv64gc
```

## Validating with QEMU vs physical hardware

Please always label your execution mode clearly:

- **Static host analysis (`x86_64` / `arm64`)** — inspecting RISC-V ELF fixtures with cross-tools.
- **Emulated execution (`qemu-riscv64` / `qemu-system-riscv64`)** — running binaries or `pytest` inside QEMU. Emulated CPU flags and timings do **not** reflect physical silicon. See [docs/hardware/qemu-riscv64-validation.md](../hardware/qemu-riscv64-validation.md).
- **Native physical hardware** — running directly on a RISC-V board (e.g., Orange Pi RV2, VisionFive 2, Milk-V). See [docs/hardware/orange-pi-rv2.md](../hardware/orange-pi-rv2.md).

A target-profile `pass` confirms only that available static checks found no conflict with the selected profile — it does **not** prove the binary will execute on a physical CPU.

## Sharing your report

After each run, `scripts/validate_env.sh` prints a summary and checks whether a published report for your `--label` already exists under `docs/hardware/reports/<label>/`.

- **If no report exists yet:** the script will invite you to contribute it via a **draft PR** (or issue).
  - Running interactively (or passing `--auto-pr`), answering `y` copies that run into `docs/hardware/reports/<label>/<run-folder>/`, creates a `docs/report-<label>` branch (only when your git tree has no other uncommitted edits), commits just the report, pushes it, and opens a **draft PR** using `gh` so you can **review it for private paths/hostnames and click "Ready for review"** before submitting.
  - If `gh` isn't installed/authenticated or your tree is dirty, it safely falls back to printing the manual steps below.
- **Privacy note:** always review `validation-report.md` and remove any private paths or hostnames you prefer not to publish. **Do not** attach proprietary or sensitive binaries.

### Submit via Pull Request (preferred for new boards / environments)

```bash
git checkout -b docs/report-<label>
git add docs/hardware/reports/<label>/<run-folder>
git commit -m "docs(hardware): add <label> validation report"
git push -u origin docs/report-<label>
```

Then open a PR on GitHub — clearly stating:
- Exact board model / revision (or `QEMU` version if emulated).
- Whether tests ran natively on hardware, inside QEMU, or on an `x86_64` host.
- Any unexpected warnings, failures, or decoding anomalies.

### Submit via GitHub Issue

Alternatively, open a new issue using the **Research / experiment** or **Bug report** template (or comment on an existing hardware issue such as [#6](https://github.com/openrvlab/openrvlab/issues/6) for Orange Pi RV2) and paste `validation-report.md`.

Every report — pass or fail — helps improve OpenRV Lab!
