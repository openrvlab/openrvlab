# Writing Custom Target Profiles

`rvkit validate` checks a RISC-V ELF binary against either a **built-in profile** or a **custom JSON profile file**.

> **Important disclaimer:** A validation `pass` means available static checks found no conflict with the selected profile. It does **not** prove the binary will execute on a physical CPU.

## Built-in profiles (26)

Boards validated natively on Cloud-V CI are `banana-pi-f3` and `visionfive2` (see [cloud-v-validation.md](../hardware/cloud-v-validation.md)). All board profiles marked **`provisional`** are derived from documented SoC/ISA specs and have not yet been verified on physical silicon in OpenRV Lab CI.

| Name | Status | ELF / ABI | Base ISA | Key expectations |
|---|---|---|---|---|
| `banana-pi-f3` | Cloud-V CI | `ELF64`, little, `lp64d` | `rv64i` | SpacemiT K1 / X60 (RVA22): requires `GCV` + `zba, zbb` |
| `visionfive2` | Cloud-V CI | `ELF64`, little, `lp64d` | `rv64i` | JH7110 / SiFive U74-MC: requires `GC` + `zba, zbb`; disallows `v` |
| `rv64gc` | baseline | `ELF64`, little, `lp64d` | `rv64i` | Requires `i, m, a, f, d, c, zicsr, zifencei` |
| `rv64gcv` | baseline | `ELF64`, little, `lp64d` | `rv64i` | Requires `i, m, a, f, d, c, v, zicsr, zifencei` |
| `rv64gc_zba_zbb` | baseline | `ELF64`, little, `lp64d` | `rv64i` | Requires `i, m, a, f, d, c, zicsr, zifencei, zba, zbb` |
| `rva23-baseline` | baseline | `ELF64`, little, `lp64d` | `rv64i` | Conservative RVA23U64 userspace: requires `GCV` + `zba, zbb, zbs` (excludes supervisor-only `h`) |
| `qemu-riscv64-virt` | emulated | `ELF64`, little, `lp64d` | `rv64i` | Emulated QEMU `virt` baseline: requires `i, m, a, f, d, c, zicsr, zifencei` |
| `rv32imac` | baseline | `ELF32`, little, `ilp32` | `rv32i` | Requires `i, m, a, c`; disallows `f, d, v` |
| `orange-pi-rv2` | provisional | `ELF64`, little, `lp64d` | `rv64i` | SpacemiT K1/X1-class: requires `GCV` + `zba, zbb` (physical validation pending — #6) |
| `milkv-jupiter2` | provisional | `ELF64`, little, `lp64d` | `rv64i` | SpacemiT K3 / X100 (RVA23): requires `GCV` + `h, zba, zbb, zbs` (CI configured, report pending) |
| `milkv-jupiter` | provisional | `ELF64`, little, `lp64d` | `rv64i` | SpacemiT K1/M1 (RVA22): requires `GCV` + `zba, zbb, zbs` |
| `canmv-k230` | provisional | `ELF64`, little, `lp64d` | `rv64i` | Kendryte K230 / C908: requires `GCV` (RVV 1.0 `VLEN=128`) |
| `hifive-premier-p550` | provisional | `ELF64`, little, `lp64d` | `rv64i` | ESWIN EIC7700X: requires `GC` + `zba, zbb`; disallows `v` |
| `milkv-megrez` | provisional | `ELF64`, little, `lp64d` | `rv64i` | ESWIN EIC7700X, 4x P550: requires `GC` + `zba, zbb`; disallows `v` |
| `milkv-mars` | provisional | `ELF64`, little, `lp64d` | `rv64i` | StarFive JH7110: requires `GC` + `zba, zbb`; disallows `v` |
| `milkv-duo` | provisional | `ELF64`, little, `lp64d` | `rv64i` | Cvitek CV1800B: requires `GC`; disallows `v` |
| `licheepi-4a` | provisional | `ELF64`, little, `lp64d` | `rv64i` | T-Head TH1520 / C910 (draft `XTheadVector` 0.7.1): requires `GC`; disallows ratified `v` |
| `milkv-meles` | provisional | `ELF64`, little, `lp64d` | `rv64i` | T-Head TH1520, 4x C910 (draft `XTheadVector` 0.7.1): requires `GC`; disallows ratified `v` |
| `milkv-pioneer` | provisional | `ELF64`, little, `lp64d` | `rv64i` | Sophgo SG2042 / 64x C920 (draft `XTheadVector` 0.7.1): requires `GC`; disallows ratified `v` |
| `esp32-p4` | provisional | `ELF32`, little, `ilp32f` | `rv32i` | Requires `i, m, a, f, c`; disallows `d, v` |
| `esp32-c6` | provisional | `ELF32`, little, `ilp32` | `rv32i` | Requires `i, m, a, c`; disallows `f, d, v` |
| `esp32-c3` | provisional | `ELF32`, little, `ilp32` | `rv32i` | Requires `i, m, c`; disallows `a, f, d, v` |
| `rp2350-rv32` | provisional | `ELF32`, little, `ilp32` | `rv32i` | Hazard3: requires `i, m, a, c, zba, zbb, zbs, zbkb, zcb`; disallows `f, d, v` |
| `ch32v307` | provisional | `ELF32`, little, `ilp32f` | `rv32i` | Requires `i, m, a, f, c`; disallows `d, v` |
| `xiao-ch32x035` | provisional | `ELF32`, little, `ilp32` | `rv32i` | Requires `i, m, a, c`; disallows `f, d, v` |
| `ch32v003` | provisional | `ELF32`, little, `ilp32e` | `rv32e` | Requires `e, c`; disallows `m, a, f, d, v` |

List all bundled profiles directly from the CLI:

```bash
rvkit validate --list-profiles
rvkit validate --list-profiles --format json
rvkit validate --list-profiles --format summary
```

Run a built-in profile by name:

```bash
rvkit validate program.elf --profile rv64gcv
```

## Custom profile JSON format

Save a `.json` file and pass its path to `--profile`:

```bash
rvkit validate program.elf --profile ./my-board-profile.json
```

### Top-level fields

- `schema_version` *(string, optional)*: `"1.0"`.
- `name` *(string, required)*: non-empty profile identifier.
- `description` *(string, optional)*: human-readable summary.
- `expectations` *(object, required)*: map of validation rules (see below). Unknown keys are rejected with exit code `2`.
- `notes` *(string, optional)*: free-form guidance or provenance notes.

### Supported `expectations` fields

| Key | Type | Rule ID(s) | Description |
|---|---|---|---|
| `elf_class` | `string` | `elf.class` | Expected ELF class (`"ELF64"` or `"ELF32"`). |
| `machine` | `string` | `elf.machine` | Expected machine string (e.g., `"RISC-V"`). |
| `endianness` | `string` | `elf.endianness` | Expected byte order (`"little"` or `"big"`). |
| `abi` | `string` or `string[]` | `elf.abi` | Allowed ABI name(s) derived from `e_flags` (e.g., `"lp64d"`, `"ilp32"`, `"ilp32f"`, `"ilp32e"`, or `["lp64", "lp64d"]`). |
| `required_base_isa` | `string` | `isa.base` | Expected declared base ISA from `.riscv.attributes` (e.g., `"rv64i"`, `"rv32i"`, `"rv32e"`). |
| `required_extensions` | `string[]` | `ext.required.<ext>` | Extensions that must appear in declared `Tag_RISCV_arch`. |
| `disallowed_extensions` | `string[]` | `ext.disallowed.<ext>` | Extensions that must **not** appear in declared `Tag_RISCV_arch`. |
| `disallowed_observed_extensions` | `string[]` | `ext.disallowed_observed.<ext>` | Extension hints that must **not** appear in static disassembly (e.g., `["V"]`, `["M"]`). |
| `required_tools` | `string[]` | `tool.required.<role>` | Backend tool roles that must be discovered (`"readelf"`, `"objdump"`). |

## Check statuses & exit codes

Every rule produces one of four statuses along with exact evidence:

- **`pass`** — available evidence satisfied the rule.
- **`fail`** — available evidence contradicted the rule (overall exit code `1`, `status: "validation_failed"`).
- **`unknown`** — evidence was absent or unparseable (e.g., missing `.riscv.attributes` or zero decoded instructions). Never treated as a silent pass or a false failure.
- **`not_checked`** — required backend tool or input source was unavailable for that rule.

Overall exit codes:
- `0` — no rules reported `fail` (with `--strict`, no rules reported `unknown` or `not_checked` either).
- `1` — one or more rules reported `fail`, or `--strict` encountered `unknown`/`not_checked`.
- `2` — operational/input error (missing file, malformed/non-ELF input, invalid profile JSON, unknown expectation key, or no backend tools found).

Pass `--format summary` for compact GitHub-Flavored Markdown output suitable for `$GITHUB_STEP_SUMMARY`.

## Example custom board profile

```json
{
  "schema_version": "1.0",
  "name": "example-rv64-no-vector",
  "description": "Custom 64-bit Linux profile disallowing declared or observed vector usage.",
  "expectations": {
    "elf_class": "ELF64",
    "machine": "RISC-V",
    "endianness": "little",
    "abi": ["lp64", "lp64d"],
    "required_base_isa": "rv64i",
    "required_extensions": ["i", "m", "a", "c"],
    "disallowed_extensions": ["v"],
    "disallowed_observed_extensions": ["V"],
    "required_tools": ["readelf", "objdump"]
  },
  "notes": "Example only — confirm real silicon extensions from authoritative board/kernel documentation."
}
```
