# Native RISC-V JIT Feasibility Study

**Status:** Cross-compiled and statically verified on `x86_64`; **native execution pending native RISC-V host run**  
**Proof-of-concept:** [`research/riscv-jit/jit_poc.c`](../../research/riscv-jit/jit_poc.c) & [`research/riscv-jit/Makefile`](../../research/riscv-jit/Makefile)

> **Evidence boundary:** Machine code bytes for both stubs were verified offline with `rvkit`'s `RV64IMInterpreter` and cross-compiled with `riscv64-linux-gnu-gcc`. **No native hardware execution timings or results are fabricated** — running `./jit_poc` directly on RISC-V 64-bit Linux hardware (or under `qemu-riscv64`) remains **pending native RISC-V host run**.

## 1. W^X Executable Memory Lifecycle

On Linux, emitting executable machine code should follow strict **Write XOR Execute (`W^X`)** discipline rather than mapping `PROT_READ | PROT_WRITE | PROT_EXEC` simultaneously:

1. Allocate anonymous private page(s) as `PROT_READ | PROT_WRITE` via `mmap`.
2. Copy emitted 4-byte RV64I/RV64IM instructions into the buffer (`memcpy`).
3. Transition permissions to `PROT_READ | PROT_EXEC` via `mprotect`.
4. Synchronize instruction caches (Section 2).
5. Call through a typed function pointer following `lp64d` ABI rules (Section 3).
6. Release pages via `munmap` when done.

### OS, SELinux, and seccomp caveats
- **Hardened containers / seccomp profiles** may block `mprotect(..., PROT_EXEC)` or anonymous executable mappings (`execmem`).
- **SELinux / AppArmor** enforcing modes can deny `PROT_EXEC` on anonymous mappings without explicit policy exceptions.
- **Unaligned or partial pages:** `mprotect` operates at page granularity (`sysconf(_SC_PAGESIZE)` — typically 4096 bytes on Linux `riscv64`), so emitters sharing a page across multiple stubs must manage RX/RW transitions carefully (or use dual-mapped `memfd_create` aliases in production JITs).

## 2. Multi-Core Instruction-Cache Synchronization

RISC-V does **not** guarantee hardware coherence between data writes (D-cache) and instruction fetches (I-cache):

- **`fence.i` alone is hart-local:** On multi-core RISC-V Linux systems, executing `fence.i` only synchronizes the calling hart. If the OS migrates the thread to another core (or another thread executes the emitted code), stale instructions can still be fetched.
- **`__builtin___clear_cache(start, end)`:** Recommended portable entry point in GCC and Clang. On Linux `riscv64`, it delegates to the kernel's `sys_riscv_flush_icache` syscall (`__NR_riscv_flush_icache` = `259`), which issues remote I-cache flushes / IPIs across online harts when required.
- **Flag `SYS_RISCV_FLUSH_ICACHE_LOCAL`:** Only safe when the caller guarantees execution stays pinned to the current hart.

`jit_poc.c` calls `__builtin___clear_cache((char *)buf, (char *)buf + code_bytes)` immediately after transitioning `RW -> RX`.

## 3. `lp64d` Calling Convention & Register Constraints

| Register class | Registers | `lp64d` rule |
| --- | --- | --- |
| Argument / return | `a0`–`a7` (`x10`–`x17`) | Caller-saved; first 8 integer args in `a0`–`a7`, return in `a0` (`a1` for 128-bit) |
| Temporaries | `t0`–`t6` (`x5`–`x7`, `x28`–`x31`) | Caller-saved; freely clobberable |
| Callee-saved | `s0`–`s11`, `sp` (`x2`) | Must be preserved across calls |
| Stack pointer | `sp` (`x2`) | Must remain **16-byte aligned** at every call boundary |
| Return address | `ra` (`x1`) | Preserved by leaf stubs; saved on stack if calling helpers |
| Zero register | `x0` | Hardwired to `0` |

Both PoC stubs are **leaf functions** using only caller-saved registers (`a0`–`a5`):
- `int jit_add(int a, int b)` — `addw a0, a0, a1; ret` (`8` bytes)
- `long jit_dot_i64(const long *a, const long *b, unsigned long n)` — RV64IM loop over `a0`/`a1`/`a2` using `a3`–`a5` (`48` bytes)

Note on `int` arguments in `lp64d`: 32-bit signed integers are **sign-extended to 64 bits** in registers, so `addw` guarantees correct 32-bit wrap-around and sign extension back into `a0`.

## 4. Offline Verification & Build Commands

### Stub encoding verification (`RV64IMInterpreter`)
Both instruction sequences were executed in OpenRV Lab's pure-Python `RV64IMInterpreter`:
- `jit_add(17, 25)` → `42` (`addw:1`, `jalr:1`)
- `jit_dot_i64([1, 2, 3, 4], [10, 20, 30, 40], 4)` → `300` (`addi:14`, `ld:8`, `mul:4`, `add:4`, `bne:4`, `beq:1`, `jalr:1`)
- `jit_dot_i64(a, b, 0)` → `0`

### Cross-compilation & static inspection (`x86_64` host)

```bash
make -C research/riscv-jit
rvkit inspect research/riscv-jit/jit_poc
rvkit isa research/riscv-jit/jit_poc
```

### Native execution command (`pending native RISC-V host run`)

On a physical RISC-V 64-bit Linux host (e.g., `banana-pi-f3`, `visionfive2`, `milkv-jupiter2`, or Orange Pi RV2):

```bash
make -C research/riscv-jit CC=gcc
./research/riscv-jit/jit_poc
```

Expected output:

```text
jit_add(17, 25) = 42 (expected 42)
jit_dot([1,2,3,4], [10,20,30,40]) = 300 (expected 300)
jit_dot(n=0) = 0 (expected 0)
```

## 5. Next Steps

1. **Run natively on Cloud-V runners** (`banana-pi-f3`, `visionfive2`, `milkv-jupiter2`) and record exact exit codes and kernel/CPU versions.
2. **Explore LLVM ORC JIT** on native `riscv64` Linux (consuming IR produced by `integrations/mlir/lower.py`) and compare cold-start JIT compile + run time vs. AOT GCC/Clang using `rvkit bench`.
3. **Wire optional trace export** from `rvkit runtime step` so hand-written JIT stubs can be validated statically and stepped before ever allocating `PROT_EXEC` memory.
4. **Extend stubs to RVV 1.0** (`vsetvli`, `vle32.v`, `vfadd.vv`, `vse32.v`) once native execution of the RV64IM baseline is verified.
