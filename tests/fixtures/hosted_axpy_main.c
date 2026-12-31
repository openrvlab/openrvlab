/* Standard hosted FP32 AXPY kernel with int main(void).
 * Compare hosted linking (no --nostdlib) against freestanding --nostdlib builds:
 *   rvkit build tests/fixtures/hosted_axpy_main.c --profile banana-pi-f3 -O3
 */

#include <stddef.h>

static void axpy_f32(float a, const float *x, float *y, size_t n) {
    for (size_t i = 0; i < n; ++i) {
        y[i] = a * x[i] + y[i];
    }
}

int main(void) {
    const float x[4] = {1.0f, 2.0f, 3.0f, 4.0f};
    float y[4] = {10.0f, 20.0f, 30.0f, 40.0f};
    axpy_f32(2.0f, x, y, 4);
    /* Expected y = {12, 24, 36, 48}, sum = 120. */
    float sum = y[0] + y[1] + y[2] + y[3];
    return (sum > 119.5f && sum < 120.5f) ? 0 : 1;
}
