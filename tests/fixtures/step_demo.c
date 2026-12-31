/* Tiny integer loop + branch kernel for live stepping in rvkit runtime step -i.
 * Uses 64-bit RV64I + common RV64C ops (c.sdsp/c.ldsp/c.add/c.addi/bge) with no
 * floating point, atomics, or syscalls. Volatile limit keeps the loop intact at -O2.
 */

long _start(void) {
    volatile long limit = 5;
    long acc = 0;
    for (long i = 1; i <= limit; ++i) {
        acc += i;
    }
    return acc;
}
