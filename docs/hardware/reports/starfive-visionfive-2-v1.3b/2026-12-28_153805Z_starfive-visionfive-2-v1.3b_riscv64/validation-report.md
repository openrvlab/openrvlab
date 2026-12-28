# OpenRV Lab Environment Validation Report

- **Timestamp (UTC):** `2026-12-28T15:38:05Z`
- **Label:** `starfive-visionfive-2-v1.3b`
- **Execution mode:** `unspecified`
- **Repository:** `/home/runner/_work/openrvlab/openrvlab`
- **Fixture:** `/home/runner/_work/openrvlab/openrvlab/tests/fixtures/rv64gc.elf`
- **Profile:** `rv64gc`
- **Bench target:** `/bin/true`
- **Overall result:** `pass`

## System Information

```text
Linux sf2-3 7.0.0-31-generic #31.1~24.04.1-Ubuntu SMP PREEMPT_DYNAMIC Tue Aug 25 15:43:59 UTC riscv64 riscv64 riscv64 GNU/Linux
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
Architecture:                            riscv64
Byte Order:                              Little Endian
CPU(s):                                  4
On-line CPU(s) list:                     0-3
NUMA node(s):                            1
NUMA node0 CPU(s):                       0-3
Vulnerability Gather data sampling:      Not affected
Vulnerability Ghostwrite:                Not affected
Vulnerability Indirect target selection: Not affected
Vulnerability Itlb multihit:             Not affected
Vulnerability L1tf:                      Not affected
Vulnerability Mds:                       Not affected
Vulnerability Meltdown:                  Not affected
Vulnerability Mmio stale data:           Not affected
Vulnerability Old microcode:             Not affected
Vulnerability Reg file data sampling:    Not affected
Vulnerability Retbleed:                  Not affected
Vulnerability Spec rstack overflow:      Not affected
Vulnerability Spec store bypass:         Not affected
Vulnerability Spectre v1:                Not affected
Vulnerability Spectre v2:                Not affected
Vulnerability Srbds:                     Not affected
Vulnerability Tsa:                       Not affected
Vulnerability Tsx async abort:           Not affected
Vulnerability Vmscape:                   Not affected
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
- **Summary:** 166 passed in 54.99s

## Smoke Workflow Results

| Command | Exit code | JSON report |
| --- | --- | --- |
| `rvkit inspect` | `0` | `inspect.json` |
| `rvkit isa` | `0` | `isa.json` |
| `rvkit validate --profile rv64gc` | `0` | `validate.json` |
| `rvkit bench` | `0` | `bench.json` |

> Note: Confirm whether this run was executed on native RISC-V hardware, an emulated QEMU guest, or an `x86_64` host before publishing results. Do not treat static or emulated checks as proof of physical silicon behavior.
