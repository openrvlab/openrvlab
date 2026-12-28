# OpenRV Lab Environment Validation Report

- **Timestamp (UTC):** `2026-12-28T15:38:07Z`
- **Label:** `riscv64`
- **Execution mode:** `unspecified`
- **Repository:** `/home/runner/_work/openrvlab/openrvlab`
- **Fixture:** `/home/runner/_work/openrvlab/openrvlab/tests/fixtures/rv64gc.elf`
- **Profile:** `rv64gc`
- **Bench target:** `/bin/true`
- **Overall result:** `pass`

## System Information

```text
Linux BPF3-4G-1 6.6.63 #2.2.3.2 SMP PREEMPT Mon Jun 23 12:27:56 UTC 2025 riscv64 riscv64 riscv64 GNU/Linux
```

### OS release
```text
PRETTY_NAME="Ubuntu 24.04.5 LTS"
NAME="Ubuntu"
VERSION_ID="24.04"
VERSION="24.04.5 LTS (Noble Numbat)"
VERSION_CODENAME=noble
```

### CPU summary
```text
Architecture:        riscv64
Byte Order:          Little Endian
CPU(s):              8
On-line CPU(s) list: 0-7
Model name:          Spacemit(R) X60
Thread(s) per core:  1
Core(s) per socket:  8
Socket(s):           1
CPU(s) scaling MHz:  100%
CPU max MHz:         1600.0000
CPU min MHz:         614.4000
L1d cache:           256 KiB (8 instances)
L1i cache:           256 KiB (8 instances)
L2 cache:            1 MiB (2 instances)
```

## Toolchain Versions

| Tool | Version |
| --- | --- |
| `python3` | Python 3.12.3 |
| `rvkit` | 0.3.1 |
| `readelf` | GNU readelf (GNU Binutils for Ubuntu) 2.42 |
| `objdump` | GNU objdump (GNU Binutils for Ubuntu) 2.42 |
| `llvm-readelf` | not found |
| `llvm-objdump` | not found |
| `gcc` | gcc (Ubuntu 13.3.0-6ubuntu2~24.04.2) 13.3.0 |
| `clang` | not found |
| `qemu-riscv64` | not found |

## Test Suite (`pytest`)

- **Status:** `pass`
- **Summary:** 166 passed in 80.00s (0:01:20)

## Smoke Workflow Results

| Command | Exit code | JSON report |
| --- | --- | --- |
| `rvkit inspect` | `0` | `inspect.json` |
| `rvkit isa` | `0` | `isa.json` |
| `rvkit validate --profile rv64gc` | `0` | `validate.json` |
| `rvkit bench` | `0` | `bench.json` |

> Note: Confirm whether this run was executed on native RISC-V hardware, an emulated QEMU guest, or an `x86_64` host before publishing results. Do not treat static or emulated checks as proof of physical silicon behavior.
