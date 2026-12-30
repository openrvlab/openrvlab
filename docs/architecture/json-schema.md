# JSON Output Schema (`schema_version: "1.0"`)

Every OpenRV Lab command supporting `--format json` emits valid UTF-8 JSON with **no ANSI escape sequences** or incidental terminal formatting — including on validation failures and operational errors.

## Common envelope

```json
{
  "schema_version": "1.0",
  "openrv_version": "0.5.0",
  "command": "inspect | isa | validate | compare | bench | compiler | runtime | doctor",
  "input": {
    "path": "<input-path>"
  },
  "status": "success | validation_failed | error",
  "data": {},
  "diagnostics": [
    {
      "level": "info | warning | error",
      "code": "<machine_readable_code>",
      "message": "<human_readable_message>",
      "hint": "<optional_remediation_hint>"
    }
  ]
}
```

### Field rules

- `schema_version` (`string`): Public JSON schema version (`"1.0"`).
- `openrv_version` (`string`): OpenRV Lab release version (`"0.5.0"`).
- `command` (`string`): One of `"inspect"`, `"isa"`, `"validate"`, `"compare"`, `"bench"`, `"compiler"`, `"runtime"`, or `"doctor"`.
- `input.path` (`string`): Exact input file path passed by the caller.
- `status` (`string`):
  - `"success"` (exit code `0`)
  - `"validation_failed"` (exit code `1`)
  - `"error"` (exit code `2`)
- `data` (`object`): Command-specific payload. Unavailable values are explicitly `null` or `"unknown"` — never invented defaults.
- `diagnostics` (`array`): Ordered list of structured diagnostics. `hint` is omitted when not applicable.

## Backend tool object

Recorded under `data.backend.readelf` and/or `data.backend.objdump`:

```json
{
  "role": "readelf",
  "name": "riscv64-linux-gnu-readelf",
  "path": "/usr/bin/riscv64-linux-gnu-readelf",
  "flavor": "gnu",
  "version": "GNU readelf (GNU Binutils for Ubuntu) 2.46"
}
```

If a tool could not be discovered, its slot is `null` (and a diagnostic describes the missing tool). If `--version` could not be probed, `version` is `null`.

## `inspect` payload (`data`)

- `backend`: `{ "readelf": BackendTool }`
- `file_size_bytes`: integer
- `header`: `elf_class`, `endianness`, `os_abi`, `abi_version`, `elf_type`, `machine`, `entry_point`, `flags_raw`, `flags_value`, `flags_decoded`, `abi`, `float_abi`, `rvc_flag`, `rve_flag`, `tso_flag`
- `size_summary`: `file_size_bytes`, `section_count`, `total_non_nobits_section_bytes`, `alloc_bytes`, `text_bytes`, `rodata_bytes`, `data_bytes`, `bss_bytes`
- `producer` *(additive)*:
  - `source`: `"elf_comment_section"`
  - `present`: boolean | null (`false` when `.comment` is absent/empty; `null` if backend failed to read it)
  - `raw_strings`: list of deduplicated verbatim `.comment` strings | null
  - `compilers`: list of `{ "name": "gcc" | "clang", "version": str | null, "raw": str }` | null
- `sections`: list of section header objects (`index`, `name`, `type`, `address`, `offset`, `size`, `entsize`, `flags`, `link`, `info`, `align`)
- `segments`: list of program header objects (`type`, `offset`, `virt_addr`, `phys_addr`, `file_size`, `mem_size`, `flags`, `align`)
- `symbols`: `{ "count": int | null, "entries": list | null }`
- `relocations`: `{ "count": int | null, "entries": list | null }`

## `isa` payload (`data`)

- `backend`: `{ "readelf": BackendTool | null, "objdump": BackendTool | null }`
- `declared_attributes`:
  - `source`: `"elf_riscv_attributes"`
  - `available`: boolean
  - `present`: boolean | null
  - `stack_align_bytes`: integer | null
  - `unaligned_access`: string | null
  - `arch_raw`: string | null
  - `parsed_arch`: object | null (`raw`, `valid`, `xlen`, `base_isa`, `base_version`, `g_shorthand`, `extensions`, `extension_names`, `warnings`, `errors`)
  - `vector_attributes` *(additive)*: object | null (`has_v_extension`, `v_version`, `zve_extensions`, `zvl_extensions`, `min_vlen_bits`, `other_vector_extensions`, `declared_vector_present`)
- `observed_disassembly`:
  - `source`: `"static_disassembly"`
  - `available`: boolean
  - `total_decoded_instructions`: integer | null
  - `unique_mnemonic_count`: integer | null
  - `compressed_16bit_count`: integer | null
  - `uncompressed_32bit_count`: integer | null
  - `decode_anomaly_count`: integer | null
  - `mnemonics`: list of `{ "mnemonic": str, "count": int }` | null
  - `inferred_extension_hints`: list of `{ "extension": str, "observed_instruction_count": int }` | null
  - `inferred_extension_names`: list of strings | null
  - `unclassified_mnemonics`: list of strings | null
  - `vector_summary` *(additive)*: object | null (`total_vector_instructions`, `by_class`, `mnemonics` where each entry has `{ "mnemonic": str, "class": str, "count": int }`; classes include `config`, `load_store`, `integer_arith`, `fp_arith`, `mask_perm_move`, `other_vector`)
- `limitations`: list of explicit scope/interpretation strings

## `validate` payload (`data`)

- `backend`: `{ "readelf": BackendTool | null, "objdump": BackendTool | null }`
- `profile`: `{ "name": str, "description": str | null, "source": str, "schema_version": str | null }`
- `result`: `"pass"` | `"fail"`
- `summary`: `{ "total": int, "pass": int, "fail": int, "unknown": int, "not_checked": int }`
- `checks`: list of:
  ```json
  {
    "id": "ext.required.m",
    "category": "declared_isa",
    "description": "Extension 'm' must be declared in ELF attributes.",
    "status": "pass | fail | unknown | not_checked",
    "expected": "present:m",
    "actual": "present",
    "evidence": "Extension 'm' found in declared Tag_RISCV_arch '...'"
  }
  ```
- `disclaimer`: explicit statement that a validation pass does not prove physical CPU execution.

## `compare` payload (`data`)

- `report_command`: `"inspect"` | `"isa"` | `"bench"`
- `baseline` / `candidate`: `{ "path": str, "input_path": str | null, "openrv_version": str | null }`
- `has_differences`: boolean
- `diff`:
  - For `inspect`: `header_changes`, `size_deltas`, `section_diff` (`added`, `removed`, `resized`), `counts_deltas` (`symbols`, `relocations`), `producer_diff`
  - For `isa`: `declared_diff` (`base_isa`, `arch_raw`, `extensions`, `vector_attributes`) and `observed_diff` (`instruction_deltas`, `extension_hints`, `vector_summary_diff`) — strictly separated
  - For `bench`: `timing_deltas` (`min_ms`, `median_ms`, `mean_ms`, `max_ms`, `stdev_ms` each with `baseline`, `candidate`, `delta`, `percent_change`), `environment_changes`, `run_metadata` (`warmup`, `runs`, `all_succeeded`) — accompanied by `execution_mode_mismatch`, `environment_mismatch`, `run_config_mismatch`, and `bench_incomplete_runs` warnings in `diagnostics` when applicable
- `disclaimer`: explicit statement that static metadata/instruction-count differences do not imply runtime performance changes (or, for `bench`, that cross-environment/noisy timing deltas are not conclusive speedup claims).

## `bench` payload (`data`)

- `environment`: `{ "os", "kernel", "arch", "cpu_model", "python_version", "runner", "runner_version", "execution_mode" }` (`execution_mode` is `"native"` or `"emulated"`)
- `config`: `{ "warmup": int, "runs": int, "timeout_seconds": float, "target_args": list[str] }`
- `stats`: `{ "min_ms": float | null, "median_ms": float | null, "mean_ms": float | null, "max_ms": float | null, "stdev_ms": float | null }`
- `samples`: list of `{ "run": int, "elapsed_ms": float, "returncode": int, "stdout_bytes": int, "stderr_bytes": int }`
- `all_runs_succeeded`: boolean
- `caveats`: list of explicit timing/emulation caveat strings
