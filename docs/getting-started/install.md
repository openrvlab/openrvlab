# Installation Guide

OpenRV Lab 0.5.0 requires Python 3.10 or newer and has **zero third-party runtime Python dependencies** (standard library only). To inspect and disassemble RISC-V ELF binaries, at least one external binary-analysis backend must be installed on `PATH`.

## 1. Python setup

```bash
git clone https://github.com/openrvlab/openrvlab.git
cd openrvlab

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Verify installation:

```bash
rvkit --version   # prints: 0.5.0
rvkit --help
rvkit doctor      # checks installed ELF, compiler, MLIR, QEMU, and perf tools
```

## 2. Required external backends (install at least one)

OpenRV Lab discovers tools in the following preference order:

### `readelf` role
1. `riscv64-linux-gnu-readelf`
2. `riscv32-linux-gnu-readelf`
3. `riscv64-unknown-elf-readelf`
4. `riscv32-unknown-elf-readelf`
5. `llvm-readelf`
6. `readelf`

### `objdump` role
1. `riscv64-linux-gnu-objdump`
2. `riscv32-linux-gnu-objdump`
3. `riscv64-unknown-elf-objdump`
4. `riscv32-unknown-elf-objdump`
5. `llvm-objdump`
6. `objdump`

### Debian / Ubuntu installation options

**Option A — GNU RISC-V binutils (recommended):**

```bash
sudo apt update
sudo apt install binutils-riscv64-linux-gnu
```

**Option B — LLVM utilities:**

```bash
sudo apt update
sudo apt install llvm
```

> **Note:** A host-only `objdump` built without RISC-V target support may be able to read basic headers via `readelf` yet fail during disassembly (`objdump -d`). Installing `binutils-riscv64-linux-gnu` or `llvm` avoids this.

## 3. Optional tools (not required for bundled fixtures)

Core `rvkit inspect`, `rvkit isa`, `rvkit validate`, and `rvkit compare` work out of the box on the bundled `tests/fixtures/` binaries as soon as `readelf` and `objdump` are installed. Install the tools below only for the corresponding extra workflows:

- **Cross-compilers** (only needed for `rvkit compiler build`/`matrix` or compiling new RISC-V ELFs from source):
  - `gcc-riscv64-linux-gnu` (RV64 Linux ELF)
  - `clang` (with RISC-V backend enabled)
  - `lld` (optional linker for Clang cross-builds)
  - `gcc-riscv64-unknown-elf` (bare-metal RV32/RV64 ELF)
- **LLVM / MLIR tools** (strictly optional, for `integrations/mlir/lower.py`):
  - `mlir-opt`, `mlir-translate`, `llc`, `opt`
- **QEMU user-mode** (optional, for `rvkit bench --runner qemu-riscv64` and `rvkit runtime profile|diff --mode emulated`):
  - `qemu-riscv64` (`sudo apt install qemu-user`)
- **Linux `perf`** (optional, for `rvkit runtime profile|diff --mode native` on RISC-V Linux hosts):
  - `perf` (`sudo apt install linux-tools-generic`)

Run `rvkit doctor` at any time to see which capabilities are available on your machine and exact install hints for missing tools.

## 4. Verifying backend discovery

Run `rvkit inspect` and `rvkit isa` against the bundled controlled fixture:

```bash
rvkit inspect tests/fixtures/rv64gc.elf --format json
rvkit isa tests/fixtures/rv64gc.elf --format json
```

Check `data.backend.readelf` and `data.backend.objdump` in the JSON output to see the exact executable name, path, flavor (`gnu` or `llvm`), and version captured by OpenRV Lab.

## 5. Running tests

```bash
pytest
```
