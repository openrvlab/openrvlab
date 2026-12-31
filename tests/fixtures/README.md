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
For captured GNU/LLVM tool text used by unit tests, see `outputs/`.
