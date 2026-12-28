# Installation Guide

OpenRV Lab 0.2.0 requires Python 3.10 or newer and has **zero third-party runtime Python dependencies** (standard library only). To inspect and disassemble RISC-V ELF binaries, at least one external binary-analysis backend must be installed on `PATH`.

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
rvkit --version   # prints: 0.2.0
rvkit --help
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

## 3. Optional tools

- **Cross-compilers** (only needed to build new RISC-V ELF binaries from source, not to inspect existing ones):
  - `gcc-riscv64-linux-gnu` (RV64 Linux ELF)
  - `gcc-riscv64-unknown-elf` (bare-metal RV32/RV64 ELF)
- **QEMU** (not invoked by `rvkit` commands; planned for future execution workflows).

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
