# MLIR/LLVM vs. GCC Codegen Study (RVV 1.0)

**Status:** Static analysis complete (`x86_64` cross-host); **runtime benchmarking pending native RVV 1.0 run**  
**Kernel:** 16-element FP32 vector add (`out[i] = a[i] + b[i]`)  
**Harness:** [`integrations/mlir/compare_codegen.py`](../../integrations/mlir/compare_codegen.py)

> **Evidence boundary:** All metrics below are **compile-time and static disassembly observations** collected on an `x86_64` host. Static instruction counts and `.text` sizes do **not** prove runtime speedup on physical silicon. Runtime benchmarking via `rvkit bench` is explicitly marked **pending native RVV 1.0 run**.

## 1. Environment & Toolchains

| Component | Version / Value |
| --- | --- |
| Host architecture | `x86_64` Linux (cross-compilation only) |
| MLIR / LLVM (`mlir-opt`, `mlir-translate`, `llc`) | Homebrew LLVM `23.1.8` (`riscv64` target) |
| Clang | Homebrew `clang 23.1.8` |
| GCC | `riscv64-linux-gnu-gcc (Ubuntu 15.2.0-16ubuntu1) 15.2.0` |
| Analyzer | `rvkit 0.5.0` (`inspect --format json`, `isa --format json`) |

### Reproducing the static study

```bash
python3 integrations/mlir/compare_codegen.py
```

Inputs:
- MLIR kernel: [`integrations/mlir/examples/vec_add.mlir`](../../integrations/mlir/examples/vec_add.mlir) (`linalg.add` on `memref<16xf32>`)
- Matching C kernel: [`integrations/mlir/examples/vec_add.c`](../../integrations/mlir/examples/vec_add.c) (`__restrict` pointers, 16-element loop)

Flags / pipelines compared:
1. **MLIR (default loop lowering):** `mlir-opt` (`--convert-linalg-to-loops` → `--lower-affine` → `--convert-vector-to-llvm` → `--convert-scf-to-cf` → LLVM dialect passes → `--reconcile-unrealized-casts`) → `mlir-translate --mlir-to-llvmir` → `llc -march=riscv64 -mattr=+v -filetype=obj`
2. **GCC `-O3`:** `riscv64-linux-gnu-gcc -march=rv64gcv -mabi=lp64d -O3 -c vec_add.c`
3. **Clang `-O3`:** `clang --target=riscv64-linux-gnu -march=rv64gcv -mabi=lp64d -O3 -c vec_add.c`

## 2. Compile-Time & Static Codegen Comparison

| Pipeline | Compile time (ms) | Object size (B) | `.text` (B) | Declared `v` | Decoded insns | 16-bit (`C`) | RVV insns | `vsetivli` / `vsetvli` | Inferred hints |
| --- | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: | --- |
| **MLIR (`linalg-to-loops` + `llc -mattr=+v`)** | `66.89` | `1232` | `64` | `True` (`v 1.0`) | `16` | `0` | **`0`** | `0` | `F`, `I` |
| **GCC `-O3` (`-march=rv64gcv`)** | `66.78` | `1936` | `106` | `True` (`v 1.0`) | `27` | `1` | **`17`** (`8 vle32.v`, `4 vfadd.vv`, `4 vse32.v`, `1 vsetivli`) | `1` | `C`, `I`, `V` |
| **Clang `-O3` (`-march=rv64gcv`)** | `50.67` | `1560` | `50` | `True` (`v 1.0`) | `13` | `1` | **`9`** (`4 vle32.v`, `2 vfadd.vv`, `2 vse32.v`, `1 vsetivli`) | `1` | `C`, `I`, `V` |

*(Single-run host wall-clock compile times include process spawn overhead for each stage; MLIR runs 3 separate processes.)*

## 3. Key Static Observations

### A. Declared RVV vs. observed instructions (MLIR)
The default `lower.py` pipeline passes `-mattr=+v` to `llc`, so `.riscv.attributes` declares `v 1.0` (`zve64d`, `zvl128b`). However, because `--convert-linalg-to-loops` produces scalar loops and `llc` receives unoptimized IR (no `opt -O3` or MLIR vectorization pass), **zero RVV instructions** are emitted (`flw`, `fadd.s`, `fsw`). This underscores why `rvkit isa` keeps declared ELF attributes strictly separate from observed disassembly.

### B. `vsetvli` overhead & LMUL / vector register pressure
Both GCC and Clang hoist a single `vsetivli` outside the unrolled body (no per-iteration `vsetvli` overhead for the fixed `N=16` trip count):

- **GCC 15.2.0 (`LMUL=1`, `vl=4`):**
  ```asm
  vsetivli zero,4,e32,m1,ta,ma
  # 4x unrolled groups of vle32.v / vfadd.vv / vse32.v across v1..v8 (8 vector regs)
  ```
  - Higher instruction count (`27` insns, `106 B` `.text`) due to extra pointer `addi` offsets and 4 separate `m1` batches.
  - Exposes 4 independent vector groups with lower per-group register pressure (`v1`–`v8`).

- **Clang 23.1.8 (`LMUL=2`, `vl=8`):**
  ```asm
  vsetivli zero,8,e32,m2,ta,ma
  # 2x unrolled groups of vle32.v / vfadd.vv / vse32.v using v8, v10, v12 (3 LMUL=2 groups)
  ```
  - Compact code (`13` insns, `50 B` `.text`) using half as many vector loads/stores and arithmetic instructions.
  - Uses wider `m2` register groups (6 physical vector registers live in `v8`–`v13`).

- **MLIR (`memref` ABI overhead):**
  - Lowers `memref<16xf32>` descriptor arguments via the standard MLIR LLVM calling convention, resulting in an extra stack load (`ld a3, 24(sp)`) to fetch the output pointer.

### C. Compressed (`C`) extension mismatch
`llc -march=riscv64 -mattr=+v` does not enable `+c` by default (0 compressed instructions), whereas `-march=rv64gcv` enables `+c` (`8082 ret` in both GCC and Clang). Any apples-to-apples code-size comparison should pass `-mattr=+v,+c` (or match full `rv64gcv` attributes) to `llc`.

## 4. Runtime Benchmark Methodology (Pending)

**Runtime status:** `pending native RVV 1.0 run` (no physical RVV 1.0 board was executed during this cross-host run; **no benchmark numbers are fabricated**).

Once executed on a native RVV 1.0 Linux board (`banana-pi-f3` SpacemiT X60 or Orange Pi RV2):
1. Link each object into a tiny harness running enough iterations (e.g., `10^6` repetitions over cache-resident and DRAM-resident buffers) to rise well above timer/spawn noise floor.
2. Benchmark each binary with `rvkit bench <bin> --warmup 3 --runs 10 --format json` (confirming `execution_mode: "native"` and recording exact `cpu_model`, kernel, and CPU scaling governor).
3. Compare pairwise with `rvkit compare <gcc.json> <clang.json> --format summary` and report `median_ms`, `stdev_ms`, and noise floor alongside `rvkit runtime profile` (`perf stat` dynamic counters where available).

## 5. Limitations & Next Steps

1. **Vectorize the MLIR pipeline:** Add an optional MLIR vectorization / `affine-super-vectorize` or `opt -O3` stage before `llc`, and match `-mattr=+m,+a,+f,+d,+c,+v` so MLIR compares fairly against `rv64gcv`.
2. **Test larger / dynamic `N` kernels:** A fixed `N=16` kernel eliminates loop-carried `vsetvli` overhead; test a dynamic-trip-count `vec_axpy(n)` kernel and a small matmul kernel to measure strip-mining `vsetvli` placement and register spilling.
3. **Evaluate LLVM ORC JIT / `lli` vs. AOT on native RVV 1.0 silicon:** Capture native `rvkit bench` numbers on `banana-pi-f3` / Orange Pi RV2 once a benchmark harness is wired.
