// Minimal FP32 SAXPY kernel: y[i] = a * x[i] + y[i].
// Lower scalar:
//   python3 integrations/mlir/lower.py tests/fixtures/mlir/saxpy.mlir -o /tmp/saxpy.o
// Lower vectorized (affine-super-vectorize=virtual-vector-size=4):
//   mlir-opt tests/fixtures/mlir/saxpy.mlir \
//     --affine-super-vectorize=virtual-vector-size=4 --lower-affine \
//     --convert-vector-to-scf --convert-vector-to-llvm --convert-scf-to-cf \
//     --convert-arith-to-llvm --convert-func-to-llvm --finalize-memref-to-llvm \
//     --convert-cf-to-llvm --reconcile-unrealized-casts \
//     | mlir-translate --mlir-to-llvmir \
//     | llc -march=riscv64 -mattr=+v -filetype=obj -o /tmp/saxpy_vec.o
func.func @saxpy(%a: f32, %x: memref<16xf32>, %y: memref<16xf32>) {
  affine.for %i = 0 to 16 {
    %xi = affine.load %x[%i] : memref<16xf32>
    %yi = affine.load %y[%i] : memref<16xf32>
    %prod = arith.mulf %a, %xi : f32
    %res = arith.addf %prod, %yi : f32
    affine.store %res, %y[%i] : memref<16xf32>
  }
  return
}
