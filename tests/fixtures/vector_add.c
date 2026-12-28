/* Controlled RVV 1.0 sample used to generate static analysis test fixtures. */

#include <stddef.h>
#include <stdint.h>

void vector_add_i32(const int32_t *a, const int32_t *b, int32_t *out, size_t n) {
    while (n > 0) {
        size_t vl;
        asm volatile("vsetvli %0, %1, e32, m1, ta, ma" : "=r"(vl) : "r"(n));
        asm volatile(
            "vle32.v v0, (%0)\n\t"
            "vle32.v v1, (%1)\n\t"
            "vadd.vv v2, v0, v1\n\t"
            "vse32.v v2, (%2)\n\t"
            :
            : "r"(a), "r"(b), "r"(out)
            : "memory"
        );
        a += vl;
        b += vl;
        out += vl;
        n -= vl;
    }
}

void _start(void) {
    int32_t a[4] = {1, 2, 3, 4};
    int32_t b[4] = {5, 6, 7, 8};
    int32_t out[4];
    vector_add_i32(a, b, out, 4);
}
