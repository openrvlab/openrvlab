/* Self-contained bit-manipulation candidate kernel for Zba/Zbb (no external headers). */

unsigned long bitmanip_kernel(const unsigned long *table, unsigned long idx, unsigned int word) {
    unsigned long addr_val = table[idx];
    unsigned int leading = word ? (unsigned int)__builtin_clz(word) : 32U;
    unsigned int ones = (unsigned int)__builtin_popcount(word);
    return addr_val + ((unsigned long)leading << 2) + (unsigned long)ones;
}
