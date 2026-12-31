// Minimal 1D FP32 sum reduction kernel.
// Demonstrates how `llc -mattr=+v` declares v1p0 in .riscv.attributes even when
// lowering produces scalar floating-point instructions (rvv_declared_not_observed).
// Lower scalar:
//   python3 integrations/mlir/lower.py tests/fixtures/mlir/reduction_sum.mlir -o /tmp/red.o
// Lower with vector pass pipeline:
//   python3 integrations/mlir/lower.py tests/fixtures/mlir/reduction_sum.mlir \
//     --enable-vector -o /tmp/red_vec.o
func.func @reduction_sum(%x: memref<16xf32>, %out: memref<f32>) {
  linalg.reduce ins(%x : memref<16xf32>) outs(%out : memref<f32>) dimensions = [0]
    (%in: f32, %acc: f32) {
      %sum = arith.addf %in, %acc : f32
      linalg.yield %sum : f32
    }
  return
}
