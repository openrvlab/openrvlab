# Compiler Regression Fixtures

Small, self-contained C kernels (no libc/header dependencies) compiled into temporary directories with `-c` during `tests/regression/test_compiler_fixtures.py` so the repository stays lean while exercising real GCC and Clang cross-compilers when installed.

> **Note:** These library kernels intentionally have no `main()` function. `rvkit compiler build` and `rvkit compiler matrix` link executables, so they require a C file that defines `main()` (for example, a small wrapper calling one of the kernels below).

## Kernels

- `scalar_loop.c` — deterministic integer accumulation loop
- `vec_axpy.c` — vectorizable FP32 AXPY kernel (`__restrict` pointers)
- `bitmanip.c` — `zba`/`zbb` candidate (`table[idx]`, `__builtin_clz`, `__builtin_popcount`)

## Manual build examples

```bash
# GCC — RV64GC, RV64GCV, RV64GC_Zba_Zbb
riscv64-linux-gnu-gcc -march=rv64gc -mabi=lp64d -O2 -g -c scalar_loop.c -o scalar_loop_gcc.o
riscv64-linux-gnu-gcc -march=rv64gcv -mabi=lp64d -O3 -c vec_axpy.c -o vec_axpy_gcc.o
riscv64-linux-gnu-gcc -march=rv64gc_zba_zbb -mabi=lp64d -O2 -c bitmanip.c -o bitmanip_gcc.o

# Clang — RV64GC, RV64GCV, RV64GC_Zba_Zbb
clang --target=riscv64-linux-gnu -march=rv64gc -mabi=lp64d -O2 -g -c scalar_loop.c -o scalar_loop_clang.o
clang --target=riscv64-linux-gnu -march=rv64gcv -mabi=lp64d -O3 -c vec_axpy.c -o vec_axpy_clang.o
clang --target=riscv64-linux-gnu -march=rv64gc_zba_zbb -mabi=lp64d -O2 -c bitmanip.c -o bitmanip_clang.o

# Strip debug info to check DW_AT_producer not_checked behavior
riscv64-linux-gnu-strip --strip-debug scalar_loop_gcc.o

# Inspect and validate
rvkit inspect scalar_loop_gcc.o --format json
rvkit isa vec_axpy_gcc.o
rvkit validate bitmanip_gcc.o --profile visionfive2 --strict
```
