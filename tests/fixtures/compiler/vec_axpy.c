/* Self-contained vectorizable FP32 AXPY kernel (no external headers). */

void vec_axpy_f32(
    float a,
    const float *__restrict x,
    float *__restrict y,
    unsigned long n
) {
    for (unsigned long i = 0; i < n; ++i) {
        y[i] = a * x[i] + y[i];
    }
}
