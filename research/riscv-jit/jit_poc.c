/*
 * Sandboxed native RV64IM JIT feasibility proof-of-concept for OpenRV Lab.
 *
 * Demonstrates:
 *   1. W^X executable memory lifecycle:
 *        mmap(PROT_READ | PROT_WRITE) -> emit bytes -> mprotect(PROT_READ | PROT_EXEC)
 *   2. Instruction-cache coherency:
 *        __builtin___clear_cache(start, end) + Linux riscv_flush_icache note
 *   3. lp64d ABI compliance:
 *        args in a0-a2, return in a0, caller-saved registers only (no stack
 *        or callee-saved register clobbering, 16-byte sp invariant preserved).
 *
 * Cross-compiles cleanly on x86_64; native execution is guarded with
 *   #if defined(__riscv) && __riscv_xlen == 64
 */

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#if defined(__linux__)
#include <sys/mman.h>
#include <unistd.h>
#endif

/*
 * Stub 1: int jit_add(int a, int b)
 *   a0, a1 -> a0 (RV64I, 32-bit uncompressed encodings)
 */
static const uint32_t kAddStub[] = {
    0x00b5053bU, /* addw a0, a0, a1 */
    0x00008067U, /* ret  (jalr x0, 0(ra)) */
};

/*
 * Stub 2: long jit_dot_i64(const long *a, const long *b, unsigned long n)
 *   a0 = a, a1 = b, a2 = n -> a0 = sum_{i=0}^{n-1} a[i] * b[i] (RV64IM)
 *
 * Uses only caller-saved registers a0-a5; leaves sp and s0-s11 untouched.
 * Verified offline with OpenRV Lab's RV64IMInterpreter.
 */
static const uint32_t kDotStub[] = {
    0x00000693U, /*  0: addi a3, x0, 0        ; acc = 0 */
    0x02060263U, /*  1: beq  a2, x0, +36      ; if (n == 0) goto exit */
    0x00053703U, /*  2: ld   a4, 0(a0)        ; loop: a4 = *a */
    0x0005b783U, /*  3: ld   a5, 0(a1)        ;       a5 = *b */
    0x02f70733U, /*  4: mul  a4, a4, a5       ;       a4 = a4 * a5 */
    0x00e686b3U, /*  5: add  a3, a3, a4       ;       acc += a4 */
    0x00850513U, /*  6: addi a0, a0, 8        ;       a++ */
    0x00858593U, /*  7: addi a1, a1, 8        ;       b++ */
    0xfff60613U, /*  8: addi a2, a2, -1       ;       n-- */
    0xfe0612e3U, /*  9: bne  a2, x0, -28      ;       if (n != 0) goto loop */
    0x00068513U, /* 10: addi a0, a3, 0        ; exit: return acc */
    0x00008067U, /* 11: ret */
};

#if defined(__riscv) && __riscv_xlen == 64 && defined(__linux__)

typedef int (*add_fn_t)(int, int);
typedef long (*dot_fn_t)(const long *, const long *, unsigned long);

static void *emit_wx_stub(const uint32_t *insns, size_t count, size_t *out_map_len) {
    long page_size = sysconf(_SC_PAGESIZE);
    if (page_size <= 0) {
        page_size = 4096;
    }
    size_t code_bytes = count * sizeof(uint32_t);
    size_t map_len = (size_t)page_size;
    while (map_len < code_bytes) {
        map_len += (size_t)page_size;
    }

    /* Step 1: Allocate RW (never RWX). */
    void *buf = mmap(NULL, map_len, PROT_READ | PROT_WRITE,
                     MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (buf == MAP_FAILED) {
        perror("mmap(RW)");
        return NULL;
    }

    /* Step 2: Emit RV64IM machine code bytes. */
    memcpy(buf, insns, code_bytes);

    /* Step 3: Transition RW -> RX (W^X). */
    if (mprotect(buf, map_len, PROT_READ | PROT_EXEC) != 0) {
        perror("mprotect(RX)");
        munmap(buf, map_len);
        return NULL;
    }

    /*
     * Step 4: Flush instruction cache across [buf, buf + code_bytes).
     * On glibc/GCC/LLVM for Linux riscv64, __builtin___clear_cache invokes
     * the kernel's sys_riscv_flush_icache syscall (syscall 259) so other
     * harts observe the newly emitted instructions (fence.i alone is
     * hart-local under Linux migration).
     */
    __builtin___clear_cache((char *)buf, (char *)buf + code_bytes);

    *out_map_len = map_len;
    return buf;
}

int main(void) {
    size_t add_len = 0, dot_len = 0;
    void *add_mem = emit_wx_stub(kAddStub, sizeof(kAddStub) / sizeof(kAddStub[0]), &add_len);
    if (!add_mem) {
        return 1;
    }
    void *dot_mem = emit_wx_stub(kDotStub, sizeof(kDotStub) / sizeof(kDotStub[0]), &dot_len);
    if (!dot_mem) {
        munmap(add_mem, add_len);
        return 1;
    }

    add_fn_t jit_add = (add_fn_t)add_mem;
    dot_fn_t jit_dot = (dot_fn_t)dot_mem;

    int sum = jit_add(17, 25);
    const long a[4] = {1, 2, 3, 4};
    const long b[4] = {10, 20, 30, 40};
    long dot = jit_dot(a, b, 4);
    long dot_empty = jit_dot(a, b, 0);

    printf("jit_add(17, 25) = %d (expected 42)\n", sum);
    printf("jit_dot([1,2,3,4], [10,20,30,40]) = %ld (expected 300)\n", dot);
    printf("jit_dot(n=0) = %ld (expected 0)\n", dot_empty);

    munmap(dot_mem, dot_len);
    munmap(add_mem, add_len);

    return (sum == 42 && dot == 300 && dot_empty == 0) ? 0 : 1;
}

#else

int main(void) {
    printf("riscv-jit PoC built on non-RV64 host; native execution skipped.\n");
    printf("Stub sizes: add=%zu bytes, dot_i64=%zu bytes\n",
           sizeof(kAddStub), sizeof(kDotStub));
    return 0;
}

#endif
