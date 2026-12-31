/* Controlled FP32 dot product kernel (freestanding _start).
 * Compare GCC vs Clang reduction vectorization (vfredusum.vs vs scalar fmadd.s):
 *   rvkit build tests/fixtures/dot_product.c --profile banana-pi-f3 --nostdlib -O3
 */

#include <stddef.h>

float dot_product_f32(const float *a, const float *b, size_t n) {
    float sum = 0.0f;
    for (size_t i = 0; i < n; ++i) {
        sum += a[i] * b[i];
    }
    return sum;
}

volatile float dot_result;

void _start(void) {
    const float a[8] = {1.0f, 2.0f, 3.0f, 4.0f, 5.0f, 6.0f, 7.0f, 8.0f};
    const float b[8] = {8.0f, 7.0f, 6.0f, 5.0f, 4.0f, 3.0f, 2.0f, 1.0f};
    dot_result = dot_product_f32(a, b, 8);
}
