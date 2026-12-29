/* Matching C reference kernel for integrations/mlir/examples/vec_add.mlir. */

void vec_add(
    const float *__restrict a,
    const float *__restrict b,
    float *__restrict out
) {
    for (int i = 0; i < 16; ++i) {
        out[i] = a[i] + b[i];
    }
}
