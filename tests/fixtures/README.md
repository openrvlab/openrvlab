# Bundled ELF Fixtures

Small, pre-built RISC-V ELF binaries so students can try `rvkit` immediately without installing a cross-compiler.

| Binary | Source | ISA / ABI | Suggested demo command |
| --- | --- | --- | --- |
| `rv64gc.elf` | `sample.c` | RV64GC / `lp64d` (exec) | `rvkit inspect tests/fixtures/rv64gc.elf` |
| `rv64gc.o` | `sample.c` | RV64GC / `lp64d` (object) | `rvkit inspect tests/fixtures/rv64gc.o` |
| `rv64gcv.elf` | `vector_add.c` | RV64GCV / `lp64d` (RVV 1.0) | `rvkit isa tests/fixtures/rv64gcv.elf` |
| `rv32imac.elf` | `sample.c` | RV32IMAC / `ilp32` | `rvkit validate tests/fixtures/rv32imac.elf --profile rv32imac` |

## Try these right away

```bash
rvkit isa tests/fixtures/rv64gcv.elf
rvkit validate tests/fixtures/rv64gc.elf --profile rv32imac
rvkit isa tests/fixtures/rv64gc.elf --format json > /tmp/isa-gc.json
rvkit isa tests/fixtures/rv64gcv.elf --format json > /tmp/isa-gcv.json
rvkit compare /tmp/isa-gc.json /tmp/isa-gcv.json
```

For compiler-matrix C kernels (no libc/headers required), see [`compiler/README.md`](compiler/README.md).
For curated MLIR lowering examples (`saxpy.mlir`, `reduction_sum.mlir`, `matmul_tile.mlir`), see [`mlir/README.md`](mlir/README.md).
For captured GNU/LLVM tool text used by unit tests, see `outputs/`.

## Curated C source fixtures

| Source | Entry | Purpose | Example command |
| --- | --- | --- | --- |
| `dot_product.c` | `_start()` | FP32 dot product reduction loop (RVV vs. scalar) | `rvkit build tests/fixtures/dot_product.c --profile banana-pi-f3 --nostdlib -O3` |
| `bitmanip_crc.c` | `_start()` | `clz`/`ctz`/`ror`/`popcount` patterns (`Zba`/`Zbb`) | `rvkit build tests/fixtures/bitmanip_crc.c --profile visionfive2 --nostdlib -O2` |
| `rv32_gpio_blink.c` | `_start()` | Integer-only MMIO toggle + delay loop (RV32E/I) | `rvkit build tests/fixtures/rv32_gpio_blink.c --profile esp32-c3 --nostdlib` *(requires RV32/multilib compiler; use `--profile rv64gc` on RV64-only hosts)* |
| `hosted_axpy_main.c` | `main()` | Hosted FP32 AXPY (compare vs. `--nostdlib`) | `rvkit build tests/fixtures/hosted_axpy_main.c --profile banana-pi-f3 -O3` |
| `step_demo.c` | `_start()` | Compact RV64I/M+C loop for live stepping | `rvkit build tests/fixtures/step_demo.c --profile visionfive2 --nostdlib -o /tmp/step.elf && rvkit runtime step /tmp/step.elf --profile visionfive2 -i` |
