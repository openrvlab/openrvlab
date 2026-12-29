/* Self-contained deterministic integer loop kernel (no external headers). */

long scalar_loop_sum(const int *values, unsigned long count) {
    long acc = 0;
    for (unsigned long i = 0; i < count; ++i) {
        acc += (long)values[i] * 3L + (long)(i & 7UL);
    }
    return acc;
}
