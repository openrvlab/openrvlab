# Optional MLIR-to-RISC-V Lowering Integration

This directory provides a **strictly optional** MLIR → LLVM IR → RISC-V lowering helper (`lower.py`). Core `rvkit` has **zero** mandatory C++, LLVM, or MLIR dependencies.

## Prerequisites (optional)

Install LLVM/MLIR tools with the RISC-V target enabled and ensure they are on `PATH`:

- `mlir-opt`
- `mlir-translate`
- `llc` (built with `riscv64` target support)

If any of these tools are missing, `lower.py` exits with status `2` and emits a structured `missing_tool` result rather than crashing.

## Usage

Lower the example kernel to RISC-V assembly:

```bash
python3 integrations/mlir/lower.py \
  integrations/mlir/examples/vec_add.mlir \
  -o /tmp/vec_add.s \
  --arch riscv64 \
  --mattr +v \
  --emit asm
```

Emit an ELF object file and inspect it with `rvkit`:

```bash
python3 integrations/mlir/lower.py \
  integrations/mlir/examples/vec_add.mlir \
  -o /tmp/vec_add.o \
  --arch riscv64 \
  --mattr +v \
  --emit obj \
  --format json

# Optional: validate against rv64gcv (requires m, a, f, d, c, v, zifencei;
# lowering with only --mattr +v intentionally fails m/a/c/zifencei checks):
python3 integrations/mlir/lower.py \
  integrations/mlir/examples/vec_add.mlir \
  -o /tmp/vec_add_gcv.o \
  --arch riscv64 \
  --mattr +m,+a,+f,+d,+c,+v,+zifencei \
  --emit obj \
  --format json

rvkit isa /tmp/vec_add.o
rvkit validate /tmp/vec_add_gcv.o --profile rv64gcv
```

## Pipeline stages

All subprocesses execute strictly with argument arrays (`shell=False`) and timeouts:

1. `mlir-opt` — lowers `linalg`/`affine`/`vector`/`scf`/`math`/`arith`/`func`/`memref`/`cf` dialects to the LLVM dialect.
2. `mlir-translate --mlir-to-llvmir` — translates LLVM dialect MLIR to LLVM IR.
3. `llc -march=riscv64 -mattr=+v -filetype=asm|obj` — emits RISC-V assembly or an ELF object file.

## Notes

- Verified locally with Homebrew LLVM/MLIR `23.1.8` (`riscv64` target). Pass flag names can vary across older or newer MLIR releases; adjust `DEFAULT_PASS_PIPELINE` or pass a custom `pass_pipeline` list when calling `lower_mlir()`.
- Notice with `rvkit isa /tmp/vec_add.o` that lowering `vec_add.mlir` via `--convert-linalg-to-loops` declares RVV 1.0 (`v 1.0`) from `-mattr=+v` while emitting scalar loop instructions (`flw`, `fadd.s`, `fsw`) — demonstrating why declared attributes and observed disassembly must be evaluated separately.
- Likewise, running `rvkit validate /tmp/vec_add.o --profile rv64gcv` on the `--mattr +v`-only object intentionally reports failures for `m`, `a`, `c`, and `zifencei`; pass `--mattr +m,+a,+f,+d,+c,+v,+zifencei` to match the full `rv64gcv` profile.
