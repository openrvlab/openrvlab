// Minimal MLIR vector-add kernel for optional OpenRV Lab lowering checks.
// Lowers via linalg -> loops/scf -> LLVM dialect -> LLVM IR -> RV64GCV.
func.func @vec_add(%a: memref<16xf32>, %b: memref<16xf32>, %out: memref<16xf32>) {
  linalg.add ins(%a, %b : memref<16xf32>, memref<16xf32>)
             outs(%out : memref<16xf32>)
  return
}
