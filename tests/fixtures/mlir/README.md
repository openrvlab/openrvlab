# Curated MLIR Lowering Examples

Minimal, self-contained MLIR kernels verified with LLVM 23 (`mlir-opt`, `mlir-translate`, `llc`) via [`integrations/mlir/lower.py`](../../../integrations/mlir/lower.py). Core `rvkit` retains zero mandatory LLVM/MLIR dependencies.

| File | Kernel | Scalar lowering | Vector lowering (`--enable-vector`) |
| --- | --- | --- | --- |
| [`saxpy.mlir`](saxpy.mlir) | FP32 `y[i] = a * x[i] + y[i]` (`affine.for`) | `python3 integrations/mlir/lower.py tests/fixtures/mlir/saxpy.mlir -o /tmp/saxpy.o` | `python3 integrations/mlir/lower.py tests/fixtures/mlir/saxpy.mlir --enable-vector -o /tmp/saxpy_vec.o` |
| [`reduction_sum.mlir`](reduction_sum.mlir) | 1D FP32 sum reduction (`linalg.reduce`) | `python3 integrations/mlir/lower.py tests/fixtures/mlir/reduction_sum.mlir -o /tmp/red.o` | `python3 integrations/mlir/lower.py tests/fixtures/mlir/reduction_sum.mlir --enable-vector -o /tmp/red_vec.o` |
| [`matmul_tile.mlir`](matmul_tile.mlir) | Tiny `4x4` FP32 matrix multiply (`linalg.matmul`) | `python3 integrations/mlir/lower.py tests/fixtures/mlir/matmul_tile.mlir -o /tmp/mm.o` | `python3 integrations/mlir/lower.py tests/fixtures/mlir/matmul_tile.mlir --enable-vector -o /tmp/mm_vec.o` |

After lowering any example, inspect declared vs. statically observed instructions with:

```bash
rvkit isa /tmp/saxpy_vec.o
```

For `vec_add.mlir` and side-by-side MLIR vs. GCC vs. Clang comparisons, see [`integrations/mlir/README.md`](../../../integrations/mlir/README.md).
