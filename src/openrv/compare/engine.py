"""Deterministic diff engine for saved `rvkit` inspect, isa, and bench JSON reports."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from openrv.core.models import (
    SCHEMA_VERSION,
    STATUS_ERROR,
    STATUS_SUCCESS,
    Diagnostic,
    build_envelope,
)

SUPPORTED_COMPARE_COMMANDS = ("inspect", "isa", "bench")

COMPARE_DISCLAIMER = (
    "This comparison reflects static ELF metadata and disassembly observations only. "
    "Differences in sizes, extensions, or static instruction counts do not imply "
    "runtime performance improvements or speedups."
)
BENCH_COMPARE_DISCLAIMER = (
    "Timing deltas reflect wall-clock measurements from the recorded runs only. "
    "Do not treat noisy or cross-environment differences as conclusive speedup claims."
)


def _reject_non_finite(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant is not allowed: {token}")


def _float_delta(a: Any, b: Any) -> dict[str, float | None]:
    a_val = float(a) if isinstance(a, (int, float)) and not isinstance(a, bool) and math.isfinite(a) else None
    b_val = float(b) if isinstance(b, (int, float)) and not isinstance(b, bool) and math.isfinite(b) else None
    delta = round(b_val - a_val, 4) if (a_val is not None and b_val is not None) else None
    pct = (
        round(((b_val - a_val) / a_val) * 100.0, 2)
        if (a_val is not None and b_val is not None and a_val > 0)
        else None
    )
    return {
        "baseline": round(a_val, 4) if a_val is not None else None,
        "candidate": round(b_val, 4) if b_val is not None else None,
        "delta": delta,
        "percent_change": pct,
    }


def _num_delta(a: Any, b: Any) -> dict[str, int | None]:
    a_val = a if isinstance(a, int) and not isinstance(a, bool) else None
    b_val = b if isinstance(b, int) and not isinstance(b, bool) else None
    delta = (b_val - a_val) if (a_val is not None and b_val is not None) else None
    return {"baseline": a_val, "candidate": b_val, "delta": delta}


def _set_diff(a: list[str] | set[str], b: list[str] | set[str]) -> dict[str, list[str]]:
    set_a = set(a)
    set_b = set(b)
    return {
        "added": sorted(set_b - set_a),
        "removed": sorted(set_a - set_b),
    }


_MAX_REPORT_BYTES = 64 * 1024 * 1024  # 64 MiB ceiling for saved JSON reports


def load_report(path: str | Path) -> tuple[dict[str, Any] | None, Diagnostic | None]:
    """Load and validate a saved `rvkit` v1.0 JSON report envelope."""
    report_path = Path(path)
    if not report_path.exists():
        return None, Diagnostic(
            level="error",
            code="file_not_found",
            message=f"Report file does not exist: {report_path}",
            hint="Verify the JSON report path and try again.",
        )
    if not report_path.is_file():
        return None, Diagnostic(
            level="error",
            code="not_a_file",
            message=f"Report path is not a regular file: {report_path}",
        )

    try:
        file_size = report_path.stat().st_size
        if file_size > _MAX_REPORT_BYTES:
            return None, Diagnostic(
                level="error",
                code="invalid_report",
                message=(
                    f"Report file '{report_path}' exceeds maximum supported size "
                    f"({file_size} bytes > {_MAX_REPORT_BYTES} bytes)."
                ),
            )
        raw_text = report_path.read_text(encoding="utf-8")
    except PermissionError:
        return None, Diagnostic(
            level="error",
            code="permission_denied",
            message=f"Permission denied reading report file: {report_path}",
        )
    except UnicodeDecodeError as exc:
        return None, Diagnostic(
            level="error",
            code="invalid_json",
            message=f"Report file '{report_path}' is not valid UTF-8 text: {exc}",
            hint="Ensure the file was generated with `--format json`.",
        )
    except OSError as exc:
        return None, Diagnostic(
            level="error",
            code="io_error",
            message=f"Failed to read report file {report_path}: {exc.strerror or exc}",
        )

    try:
        payload = json.loads(raw_text, parse_constant=_reject_non_finite)
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        return None, Diagnostic(
            level="error",
            code="invalid_json",
            message=f"Report file '{report_path}' is not valid JSON: {exc}",
            hint="Ensure the file was generated with `--format json`.",
        )

    if not isinstance(payload, dict):
        return None, Diagnostic(
            level="error",
            code="invalid_report",
            message=f"Report file '{report_path}' must contain a JSON object envelope.",
        )

    schema_ver = payload.get("schema_version")
    if schema_ver != SCHEMA_VERSION:
        return None, Diagnostic(
            level="error",
            code="unsupported_schema_version",
            message=(
                f"Report file '{report_path}' has unsupported schema_version "
                f"'{schema_ver}' (expected '{SCHEMA_VERSION}')."
            ),
        )

    command = payload.get("command")
    if command not in SUPPORTED_COMPARE_COMMANDS:
        return None, Diagnostic(
            level="error",
            code="unsupported_command",
            message=(
                f"Report file '{report_path}' has unsupported command '{command}' "
                f"(supported: {', '.join(SUPPORTED_COMPARE_COMMANDS)})."
            ),
            hint="Generate reports using `rvkit inspect --format json` or `rvkit isa --format json`.",
        )

    if not isinstance(payload.get("data"), dict):
        return None, Diagnostic(
            level="error",
            code="invalid_report",
            message=f"Report file '{report_path}' is missing a 'data' object.",
        )

    if payload.get("status") == STATUS_ERROR:
        return None, Diagnostic(
            level="error",
            code="error_report",
            message=f"Report file '{report_path}' represents a failed command run (status='error') and cannot be compared.",
        )

    return payload, None


def _diff_inspect(base_data: dict[str, Any], cand_data: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    base_hdr = base_data.get("header") or {}
    cand_hdr = cand_data.get("header") or {}

    header_changes: list[dict[str, Any]] = []
    for field in (
        "elf_class",
        "endianness",
        "machine",
        "elf_type",
        "os_abi",
        "abi",
        "float_abi",
        "flags_raw",
    ):
        a_val = base_hdr.get(field)
        b_val = cand_hdr.get(field)
        if a_val != b_val:
            header_changes.append({"field": field, "baseline": a_val, "candidate": b_val})

    base_sizes = base_data.get("size_summary") or {}
    cand_sizes = cand_data.get("size_summary") or {}
    size_deltas: dict[str, dict[str, int | None]] = {}
    for key in (
        "file_size_bytes",
        "text_bytes",
        "rodata_bytes",
        "data_bytes",
        "bss_bytes",
        "alloc_bytes",
        "section_count",
    ):
        size_deltas[key] = _num_delta(base_sizes.get(key), cand_sizes.get(key))

    def _section_sizes(data: dict[str, Any]) -> dict[str, int]:
        out: dict[str, int] = {}
        for sec in data.get("sections") or []:
            name = sec.get("name") or ""
            if not name:
                continue
            size = sec.get("size")
            if isinstance(size, int):
                out[name] = out.get(name, 0) + size
        return out

    base_sec = _section_sizes(base_data)
    cand_sec = _section_sizes(cand_data)
    sec_added = sorted(set(cand_sec) - set(base_sec))
    sec_removed = sorted(set(base_sec) - set(cand_sec))
    sec_resized = [
        {
            "name": name,
            "baseline_size": base_sec[name],
            "candidate_size": cand_sec[name],
            "delta": cand_sec[name] - base_sec[name],
        }
        for name in sorted(set(base_sec) & set(cand_sec))
        if base_sec[name] != cand_sec[name]
    ]

    counts_deltas = {
        "symbols": _num_delta(
            (base_data.get("symbols") or {}).get("count"),
            (cand_data.get("symbols") or {}).get("count"),
        ),
        "relocations": _num_delta(
            (base_data.get("relocations") or {}).get("count"),
            (cand_data.get("relocations") or {}).get("count"),
        ),
    }

    base_prod = (base_data.get("producer") or {}).get("raw_strings")
    cand_prod = (cand_data.get("producer") or {}).get("raw_strings")
    base_raw = list(base_prod) if isinstance(base_prod, list) else []
    cand_raw = list(cand_prod) if isinstance(cand_prod, list) else []
    prod_set_diff = _set_diff(base_raw, cand_raw)
    producer_diff = {
        "baseline_raw": base_raw if base_prod is not None else None,
        "candidate_raw": cand_raw if cand_prod is not None else None,
        "added_raw": prod_set_diff["added"],
        "removed_raw": prod_set_diff["removed"],
        "changed": base_prod != cand_prod,
    }

    has_diff = bool(
        header_changes
        or any(v["baseline"] != v["candidate"] for v in size_deltas.values())
        or sec_added
        or sec_removed
        or sec_resized
        or any(v["baseline"] != v["candidate"] for v in counts_deltas.values())
        or producer_diff["changed"]
    )

    return {
        "header_changes": header_changes,
        "size_deltas": size_deltas,
        "section_diff": {
            "added": sec_added,
            "removed": sec_removed,
            "resized": sec_resized,
        },
        "counts_deltas": counts_deltas,
        "producer_diff": producer_diff,
    }, has_diff


def _diff_isa(base_data: dict[str, Any], cand_data: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    base_decl = base_data.get("declared_attributes") or {}
    cand_decl = cand_data.get("declared_attributes") or {}
    base_arch = base_decl.get("parsed_arch") or {}
    cand_arch = cand_decl.get("parsed_arch") or {}

    base_isa_val = base_arch.get("base_isa")
    cand_isa_val = cand_arch.get("base_isa")
    base_raw_val = base_decl.get("arch_raw")
    cand_raw_val = cand_decl.get("arch_raw")
    ext_diff = _set_diff(
        base_arch.get("extension_names") or [],
        cand_arch.get("extension_names") or [],
    )

    base_vec_attr = base_decl.get("vector_attributes") or {}
    cand_vec_attr = cand_decl.get("vector_attributes") or {}
    zve_diff = _set_diff(
        base_vec_attr.get("zve_extensions") or [],
        cand_vec_attr.get("zve_extensions") or [],
    )
    zvl_diff = _set_diff(
        base_vec_attr.get("zvl_extensions") or [],
        cand_vec_attr.get("zvl_extensions") or [],
    )
    other_vec_diff = _set_diff(
        base_vec_attr.get("other_vector_extensions") or [],
        cand_vec_attr.get("other_vector_extensions") or [],
    )
    vendor_vec_diff = _set_diff(
        base_vec_attr.get("vendor_vector_extensions") or [],
        cand_vec_attr.get("vendor_vector_extensions") or [],
    )
    vec_attr_changed = bool(
        bool(base_vec_attr.get("declared_vector_present")) != bool(cand_vec_attr.get("declared_vector_present"))
        or bool(base_vec_attr.get("has_v_extension")) != bool(cand_vec_attr.get("has_v_extension"))
        or bool(base_vec_attr.get("draft_rvv_0p7_detected")) != bool(cand_vec_attr.get("draft_rvv_0p7_detected"))
        or base_vec_attr.get("min_vlen_bits") != cand_vec_attr.get("min_vlen_bits")
        or zve_diff["added"] or zve_diff["removed"]
        or zvl_diff["added"] or zvl_diff["removed"]
        or other_vec_diff["added"] or other_vec_diff["removed"]
        or vendor_vec_diff["added"] or vendor_vec_diff["removed"]
    )

    declared_diff = {
        "base_isa": {
            "baseline": base_isa_val,
            "candidate": cand_isa_val,
            "changed": base_isa_val != cand_isa_val,
        },
        "arch_raw": {
            "baseline": base_raw_val,
            "candidate": cand_raw_val,
            "changed": base_raw_val != cand_raw_val,
        },
        "extensions": ext_diff,
        "vector_attributes": {
            "baseline_present": bool(base_vec_attr.get("declared_vector_present")),
            "candidate_present": bool(cand_vec_attr.get("declared_vector_present")),
            "baseline_has_v": bool(base_vec_attr.get("has_v_extension")),
            "candidate_has_v": bool(cand_vec_attr.get("has_v_extension")),
            "baseline_draft_rvv_0p7": bool(base_vec_attr.get("draft_rvv_0p7_detected")),
            "candidate_draft_rvv_0p7": bool(cand_vec_attr.get("draft_rvv_0p7_detected")),
            "baseline_min_vlen_bits": base_vec_attr.get("min_vlen_bits"),
            "candidate_min_vlen_bits": cand_vec_attr.get("min_vlen_bits"),
            "added_zve": zve_diff["added"],
            "removed_zve": zve_diff["removed"],
            "added_zvl": zvl_diff["added"],
            "removed_zvl": zvl_diff["removed"],
            "added_other_vector": other_vec_diff["added"],
            "removed_other_vector": other_vec_diff["removed"],
            "added_vendor_vector": vendor_vec_diff["added"],
            "removed_vendor_vector": vendor_vec_diff["removed"],
            "changed": vec_attr_changed,
        },
    }

    base_obs = base_data.get("observed_disassembly") or {}
    cand_obs = cand_data.get("observed_disassembly") or {}
    instruction_deltas = {
        key: _num_delta(base_obs.get(key), cand_obs.get(key))
        for key in (
            "total_decoded_instructions",
            "unique_mnemonic_count",
            "compressed_16bit_count",
            "uncompressed_32bit_count",
            "decode_anomaly_count",
        )
    }
    hint_diff = _set_diff(
        base_obs.get("inferred_extension_names") or [],
        cand_obs.get("inferred_extension_names") or [],
    )

    base_vec_raw = base_obs.get("vector_summary")
    cand_vec_raw = cand_obs.get("vector_summary")
    base_has_vec = isinstance(base_vec_raw, dict)
    cand_has_vec = isinstance(cand_vec_raw, dict)
    base_vec_obs = base_vec_raw if base_has_vec else {}
    cand_vec_obs = cand_vec_raw if cand_has_vec else {}
    base_cls = (base_vec_obs.get("by_class") or {}) if base_has_vec else {}
    cand_cls = (cand_vec_obs.get("by_class") or {}) if cand_has_vec else {}
    all_classes = sorted(set(base_cls) | set(cand_cls))
    by_class_deltas = {
        cls: _num_delta(
            base_cls.get(cls, 0) if base_has_vec else None,
            cand_cls.get(cls, 0) if cand_has_vec else None,
        )
        for cls in all_classes
    }
    vec_mnem_diff = _set_diff(
        [m["mnemonic"] for m in (base_vec_obs.get("mnemonics") or [])],
        [m["mnemonic"] for m in (cand_vec_obs.get("mnemonics") or [])],
    )
    vec_total_delta = _num_delta(
        base_vec_obs.get("total_vector_instructions") if base_has_vec else None,
        cand_vec_obs.get("total_vector_instructions") if cand_has_vec else None,
    )

    observed_diff = {
        "instruction_deltas": instruction_deltas,
        "extension_hints": hint_diff,
        "vector_summary_diff": {
            "baseline_total": vec_total_delta["baseline"],
            "candidate_total": vec_total_delta["candidate"],
            "delta": vec_total_delta["delta"],
            "by_class_deltas": by_class_deltas,
            "added_mnemonics": vec_mnem_diff["added"],
            "removed_mnemonics": vec_mnem_diff["removed"],
        },
    }

    has_diff = bool(
        declared_diff["base_isa"]["changed"]
        or declared_diff["arch_raw"]["changed"]
        or ext_diff["added"]
        or ext_diff["removed"]
        or vec_attr_changed
        or any(v["baseline"] != v["candidate"] for v in instruction_deltas.values())
        or hint_diff["added"]
        or hint_diff["removed"]
        or (vec_total_delta["baseline"] != vec_total_delta["candidate"])
        or vec_mnem_diff["added"]
        or vec_mnem_diff["removed"]
    )

    return {
        "declared_diff": declared_diff,
        "observed_diff": observed_diff,
    }, has_diff


def _diff_bench(
    base_data: dict[str, Any], cand_data: dict[str, Any]
) -> tuple[dict[str, Any], bool, list[Diagnostic]]:
    diagnostics: list[Diagnostic] = []

    base_stats = base_data.get("stats") or {}
    cand_stats = cand_data.get("stats") or {}
    timing_deltas = {
        key: _float_delta(base_stats.get(key), cand_stats.get(key))
        for key in ("min_ms", "median_ms", "mean_ms", "max_ms", "stdev_ms")
    }

    base_env = base_data.get("environment") or {}
    cand_env = cand_data.get("environment") or {}
    environment_changes: list[dict[str, Any]] = []
    other_env_fields: list[str] = []
    exec_mode_mismatch = False

    for field in ("os", "kernel", "arch", "cpu_model", "runner", "execution_mode"):
        a_val = base_env.get(field)
        b_val = cand_env.get(field)
        if a_val != b_val:
            environment_changes.append({"field": field, "baseline": a_val, "candidate": b_val})
            if field == "execution_mode":
                exec_mode_mismatch = True
            else:
                other_env_fields.append(field)

    if exec_mode_mismatch:
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="execution_mode_mismatch",
                message=(
                    f"Execution mode differs between baseline ('{base_env.get('execution_mode')}') "
                    f"and candidate ('{cand_env.get('execution_mode')}')."
                ),
                hint="Do not compare native and emulated (QEMU) timings as equivalent performance measurements.",
            )
        )
    if other_env_fields:
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="environment_mismatch",
                message=(
                    "Benchmark environment metadata differs on field(s): "
                    f"{', '.join(other_env_fields)}."
                ),
                hint="Verify host, kernel, CPU, and runner parity before interpreting timing deltas.",
            )
        )

    base_cfg = base_data.get("config") or {}
    cand_cfg = cand_data.get("config") or {}
    base_ok = base_data.get("all_runs_succeeded")
    cand_ok = cand_data.get("all_runs_succeeded")
    run_metadata = {
        "warmup": {
            "baseline": base_cfg.get("warmup"),
            "candidate": cand_cfg.get("warmup"),
            "changed": base_cfg.get("warmup") != cand_cfg.get("warmup"),
        },
        "runs": {
            "baseline": base_cfg.get("runs"),
            "candidate": cand_cfg.get("runs"),
            "changed": base_cfg.get("runs") != cand_cfg.get("runs"),
        },
        "all_succeeded": {
            "baseline": base_ok,
            "candidate": cand_ok,
            "changed": base_ok != cand_ok,
        },
    }

    if run_metadata["warmup"]["changed"] or run_metadata["runs"]["changed"]:
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="run_config_mismatch",
                message="Benchmark warmup or run count differs between baseline and candidate reports.",
            )
        )
    if base_ok is False or cand_ok is False:
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="bench_incomplete_runs",
                message="One or both benchmark reports contain non-zero exit runs.",
            )
        )

    has_diff = bool(
        any(v["baseline"] != v["candidate"] for v in timing_deltas.values())
        or environment_changes
        or any(entry["changed"] for entry in run_metadata.values())
    )

    return {
        "timing_deltas": timing_deltas,
        "environment_changes": environment_changes,
        "run_metadata": run_metadata,
    }, has_diff, diagnostics


def compare_reports(baseline_path: str | Path, candidate_path: str | Path) -> dict[str, Any]:
    """Compare two saved `rvkit` v1.0 JSON reports deterministically."""
    base_str = str(baseline_path)
    cand_str = str(candidate_path)

    base_env, base_err = load_report(baseline_path)
    if base_err is not None or base_env is None:
        return build_envelope(
            command="compare",
            input_path=base_str,
            status=STATUS_ERROR,
            data={"baseline": {"path": base_str}, "candidate": {"path": cand_str}},
            diagnostics=[base_err] if base_err is not None else [],
        )

    cand_env, cand_err = load_report(candidate_path)
    if cand_err is not None or cand_env is None:
        return build_envelope(
            command="compare",
            input_path=base_str,
            status=STATUS_ERROR,
            data={"baseline": {"path": base_str}, "candidate": {"path": cand_str}},
            diagnostics=[cand_err] if cand_err is not None else [],
        )

    base_cmd = base_env["command"]
    cand_cmd = cand_env["command"]
    if base_cmd != cand_cmd:
        return build_envelope(
            command="compare",
            input_path=base_str,
            status=STATUS_ERROR,
            data={
                "baseline": {"path": base_str, "command": base_cmd},
                "candidate": {"path": cand_str, "command": cand_cmd},
            },
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="command_mismatch",
                    message=(
                        f"Cannot compare '{base_cmd}' report ({base_str}) with "
                        f"'{cand_cmd}' report ({cand_str})."
                    ),
                    hint="Both reports must be produced by the same command (`inspect`, `isa`, or `bench`).",
                )
            ],
        )

    diagnostics: list[Diagnostic] = []
    if base_cmd == "inspect":
        diff, has_diff = _diff_inspect(base_env["data"], cand_env["data"])
        disclaimer = COMPARE_DISCLAIMER
    elif base_cmd == "isa":
        diff, has_diff = _diff_isa(base_env["data"], cand_env["data"])
        disclaimer = COMPARE_DISCLAIMER
    else:
        diff, has_diff, diagnostics = _diff_bench(base_env["data"], cand_env["data"])
        disclaimer = BENCH_COMPARE_DISCLAIMER

    return build_envelope(
        command="compare",
        input_path=base_str,
        status=STATUS_SUCCESS,
        data={
            "report_command": base_cmd,
            "baseline": {
                "path": base_str,
                "input_path": (base_env.get("input") or {}).get("path"),
                "openrv_version": base_env.get("openrv_version"),
            },
            "candidate": {
                "path": cand_str,
                "input_path": (cand_env.get("input") or {}).get("path"),
                "openrv_version": cand_env.get("openrv_version"),
            },
            "has_differences": has_diff,
            "diff": diff,
            "disclaimer": disclaimer,
        },
        diagnostics=diagnostics,
    )
