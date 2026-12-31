// Tiny 4x4 FP32 matrix-multiply tile for classroom `rvkit isa` and codegen demos.
// Lower scalar:
//   python3 integrations/mlir/lower.py tests/fixtures/mlir/matmul_tile.mlir -o /tmp/mm.o
// Lower with affine-super-vectorize:
//   python3 integrations/mlir/lower.py tests/fixtures/mlir/matmul_tile.mlir \
//     --enable-vector -o /tmp/mm_vec.o
func.func @matmul_tile(%a: memref<4x4xf32>, %b: memref<4x4xf32>, %c: memref<4x4xf32>) {
  linalg.matmul ins(%a, %b : memref<4x4xf32>, memref<4x4xf32>)
                outs(%c : memref<4x4xf32>)
  return
}
