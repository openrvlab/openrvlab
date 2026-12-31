"""Profile-driven compilation (`build`) and multi-target `matrix` execution."""

from __future__ import annotations

import hashlib
import itertools
import json
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from openrv.binary.inspector import inspect_elf
from openrv.compare.engine import compare_reports
from openrv.compiler.flags import derive_compiler_flags
from openrv.core.models import (
    STATUS_ERROR,
    STATUS_SUCCESS,
    STATUS_VALIDATION_FAILED,
    Diagnostic,
    build_envelope,
)
from openrv.core.runner import run_tool
from openrv.core.tools import probe_tool_version
from openrv.isa.analyzer import analyze_isa
from openrv.validation.loader import load_profile
from openrv.validation.validator import validate_elf


def _resolve_compiler(
    toolchain: str,
    *,
    elf_class: str | None,
    search_path: str | None,
) -> tuple[str | None, str | None]:
    if toolchain == "gcc":
        candidates = (
            ("riscv32-linux-gnu-gcc", "riscv64-linux-gnu-gcc")
            if elf_class == "ELF32"
            else ("riscv64-linux-gnu-gcc", "riscv32-linux-gnu-gcc")
        )
    elif toolchain == "clang":
        candidates = ("clang",)
    else:
        return None, None

    if search_path is not None and search_path == "":
        return None, candidates[0]

    for candidate in candidates:
        found = shutil.which(candidate, path=search_path)
        if found is not None:
            return found, candidate
    return None, candidates[0]


_SAFE_PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_START_DEF_RE = re.compile(r"\b_start\s*\(")
_MAIN_DEF_RE = re.compile(r"\bmain\s*\(")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"//[^\n]*")
_SOFTFLOAT_LIBCALL_RE = re.compile(
    r"undefined reference to [`']"
    r"(__(?:add|sub|mul|div|neg|eq|ne|lt|le|gt|ge|unord)(?:sf|df)[23]"
    r"|__floatu?n?(?:si|di)(?:sf|df)"
    r"|__fixu?n?(?:sf|df)(?:si|di)"
    r"|__extendsfdf2|__truncdfsf2)[`']"
)


def source_defines_custom_start(source_path: str | Path) -> bool:
    """Return True if a small C source appears to define ``_start()`` without ``main()``."""
    path = Path(source_path)
    if not path.is_file():
        return False
    try:
        if path.stat().st_size > 256 * 1024:
            return False
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    stripped = _LINE_COMMENT_RE.sub("", _BLOCK_COMMENT_RE.sub("", text))
    return bool(_START_DEF_RE.search(stripped)) and not bool(_MAIN_DEF_RE.search(stripped))


def _compile_failure_hint(stderr: str, *, nostdlib: bool) -> str | None:
    if not stderr:
        return None
    if "multiple definition of" in stderr and "_start" in stderr:
        return (
            "This source defines its own _start entry point (bare-metal/freestanding). "
            "Re-run with --nostdlib to link without Scrt1.o/libc."
        )
    if "undefined reference to" in stderr and "`main'" in stderr and not nostdlib:
        return (
            "No main() function was found during linking. Define main(), pass --nostdlib "
            "if the source defines _start, or compile an object file with -c."
        )
    softfloat_match = _SOFTFLOAT_LIBCALL_RE.search(stderr)
    if softfloat_match is not None and nostdlib:
        sym = softfloat_match.group(1)
        return (
            f"Target profile lacks hardware F/D floating point, so the compiler lowered float "
            f"ops to soft-float helper '{sym}' (in libgcc), which --nostdlib omits. "
            "Choose a profile with F/D (e.g. rv64gc, esp32-p4, ch32v307), use an integer-only "
            "kernel (e.g. rv32_gpio_blink.c), or link with an RV32 soft-float libgcc."
        )
    return None


def _safe_profile_slug(profile_ref: str) -> str:
    """Turn a built-in profile name or path into a collision-resistant filename slug."""
    if _SAFE_PROFILE_NAME_RE.fullmatch(profile_ref) and ".." not in profile_ref:
        return profile_ref
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(profile_ref).stem).strip(".-_") or "profile"
    digest = hashlib.sha256(profile_ref.encode("utf-8")).hexdigest()[:8]
    return f"{stem}-{digest}"


def _install_hint(toolchain: str) -> str:
    if toolchain == "gcc":
        return "Install RISC-V GCC (e.g. `sudo apt install gcc-riscv64-linux-gnu`) and ensure it is on PATH."
    return "Install Clang/LLVM (e.g. `sudo apt install clang lld`) and ensure it is on PATH."


def build_source(
    source: str | Path,
    *,
    toolchain: str,
    profile_ref: str,
    output_path: str | Path | None = None,
    opt_level: str | None = "-O2",
    debug: bool = False,
    nostdlib: bool = False,
    search_path: str | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Compile ``source`` for ``profile_ref`` and run ``isa`` + ``validate --strict``."""
    source_str = str(source)
    source_path = Path(source)
    diagnostics: list[Diagnostic] = []

    if toolchain not in ("gcc", "clang"):
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={"subcommand": "build"},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="invalid_toolchain",
                    message=f"Unsupported toolchain '{toolchain}' (expected 'gcc' or 'clang').",
                )
            ],
        )

    if not source_path.exists():
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={"subcommand": "build"},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="file_not_found",
                    message=f"Source file does not exist: {source_path}",
                    hint="Verify the source file path and try again.",
                )
            ],
        )

    if not source_path.is_file():
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={"subcommand": "build"},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="not_a_file",
                    message=f"Source path is not a regular file: {source_path}",
                )
            ],
        )

    profile, profile_source, profile_err = load_profile(profile_ref)
    if profile_err is not None or profile is None:
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={"subcommand": "build", "profile": {"requested": profile_ref}},
            diagnostics=[profile_err] if profile_err is not None else [],
        )

    try:
        flags = derive_compiler_flags(profile, toolchain=toolchain, opt_level=opt_level, debug=debug)
    except ValueError as exc:
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={
                "subcommand": "build",
                "toolchain": toolchain,
                "profile": {"name": profile["name"], "source": profile_source},
            },
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="invalid_compiler_flags",
                    message=str(exc),
                )
            ],
        )
    if nostdlib:
        flags.append("-nostdlib")

    elf_class = (profile.get("expectations") or {}).get("elf_class")
    compiler_path, requested_name = _resolve_compiler(
        toolchain, elf_class=elf_class, search_path=search_path
    )
    if compiler_path is None:
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={
                "subcommand": "build",
                "toolchain": toolchain,
                "profile": {"name": profile["name"], "source": profile_source},
            },
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="tool_not_found",
                    message=f"Required compiler '{requested_name}' was not found on PATH.",
                    hint=_install_hint(toolchain),
                )
            ],
        )

    toolchain_version = probe_tool_version(compiler_path, timeout=5.0)

    temp_dir: tempfile.TemporaryDirectory[str] | None = None
    if output_path is None:
        temp_dir = tempfile.TemporaryDirectory(prefix="rvkit-build-")
        out_elf = Path(temp_dir.name) / f"{source_path.stem}.{toolchain}.{profile['name']}.elf"
    else:
        out_elf = Path(output_path)

    argv = [compiler_path, *flags, str(source_path), "-o", str(out_elf)]
    start_ns = time.perf_counter_ns()
    res = run_tool(argv, timeout=timeout)
    elapsed_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000.0, 4)

    build_record: dict[str, Any] = {
        "toolchain": toolchain,
        "compiler_name": requested_name,
        "compiler_path": compiler_path,
        "compiler_version": toolchain_version,
        "profile": {
            "name": profile["name"],
            "source": profile_source,
        },
        "derived_flags": flags,
        "argv": argv,
        "output_path": str(out_elf) if output_path is not None else None,
        "returncode": res.returncode,
        "stdout": res.stdout,
        "stderr": res.stderr,
        "timed_out": res.timed_out,
        "error": res.error,
        "elapsed_ms": elapsed_ms,
        "compiled": res.ok,
    }

    if not res.ok:
        if temp_dir is not None:
            temp_dir.cleanup()
        detail = res.error or res.stderr.strip() or f"exit code {res.returncode}"
        hint = _compile_failure_hint(res.stderr, nostdlib=nostdlib) if not res.timed_out else None
        diagnostics.append(
            Diagnostic(
                level="error",
                code="compile_timeout" if res.timed_out else "compile_failed",
                message=f"Compilation failed with '{requested_name}': {detail}",
                hint=hint,
            )
        )
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR if (res.timed_out or res.error is not None) else STATUS_VALIDATION_FAILED,
            data={"subcommand": "build", "build": build_record, "post_build": None},
            diagnostics=diagnostics,
        )

    try:
        isa_env = analyze_isa(out_elf, search_path=search_path)
        val_env = validate_elf(out_elf, profile_ref, search_path=search_path, strict=True)
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    val_data = val_env.get("data") or {}
    status = STATUS_SUCCESS if val_env.get("status") == STATUS_SUCCESS else STATUS_VALIDATION_FAILED
    if val_env.get("status") == STATUS_ERROR:
        status = STATUS_ERROR
        diagnostics.extend(
            Diagnostic(level=d.get("level", "error"), code=d.get("code", "validate_error"), message=d.get("message", ""), hint=d.get("hint"))
            for d in (val_env.get("diagnostics") or [])
        )

    return build_envelope(
        command="compiler",
        input_path=source_str,
        status=status,
        data={
            "subcommand": "build",
            "build": build_record,
            "post_build": {
                "isa": isa_env,
                "validate": val_env,
                "validate_result": val_data.get("result"),
                "validate_summary": val_data.get("summary"),
            },
        },
        diagnostics=diagnostics,
    )


_VSET_MNEMONICS = frozenset({"vsetvli", "vsetivli", "vsetvl"})


def _extract_cell_metrics(
    *,
    compiled: bool,
    out_elf: Path,
    isa_env: dict[str, Any] | None,
    elapsed_ms: float | None,
    search_path: str | None,
) -> dict[str, Any]:
    code_size_bytes: int | None = None
    if compiled and out_elf.exists():
        inspect_env = inspect_elf(out_elf, search_path=search_path)
        if inspect_env.get("status") == STATUS_SUCCESS:
            raw_text = ((inspect_env.get("data") or {}).get("size_summary") or {}).get("text_bytes")
            if isinstance(raw_text, int):
                code_size_bytes = raw_text

    decoded_insns: int | None = None
    rvv_insns: int | None = None
    rvv_density_pct: float | None = None
    vset_count: int | None = None

    if isinstance(isa_env, dict) and isa_env.get("status") == STATUS_SUCCESS:
        obs = (isa_env.get("data") or {}).get("observed_disassembly") or {}
        raw_total = obs.get("total_decoded_instructions")
        if isinstance(raw_total, int):
            decoded_insns = raw_total
        vec_summary = obs.get("vector_summary")
        if isinstance(vec_summary, dict):
            raw_vec = vec_summary.get("total_vector_instructions")
            if isinstance(raw_vec, int):
                rvv_insns = raw_vec
                if decoded_insns is not None and decoded_insns > 0:
                    rvv_density_pct = round((rvv_insns / decoded_insns) * 100.0, 2)
            vset_count = sum(
                int(item.get("count") or 0)
                for item in (vec_summary.get("mnemonics") or [])
                if isinstance(item, dict) and item.get("mnemonic") in _VSET_MNEMONICS
            )

    return {
        "code_size_bytes": code_size_bytes,
        "decoded_insns": decoded_insns,
        "rvv_insns": rvv_insns,
        "rvv_density_pct": rvv_density_pct,
        "vset_count": vset_count,
        "elapsed_ms": elapsed_ms,
    }


def _metric_delta(
    baseline_val: int | float | None,
    candidate_val: int | float | None,
    *,
    include_pct: bool = False,
) -> dict[str, Any]:
    delta: int | float | None = None
    pct: float | None = None
    if baseline_val is not None and candidate_val is not None:
        raw_delta = candidate_val - baseline_val
        delta = round(raw_delta, 4) if isinstance(raw_delta, float) else raw_delta
        if include_pct and baseline_val > 0:
            pct = round((raw_delta / baseline_val) * 100.0, 2)
    entry: dict[str, Any] = {
        "baseline": baseline_val,
        "candidate": candidate_val,
        "delta": delta,
    }
    if include_pct:
        entry["percent_change"] = pct
    return entry


def _resolve_baseline_cell(
    cells: list[dict[str, Any]],
    candidate: dict[str, Any],
    baseline: str,
) -> dict[str, Any] | None:
    by_id = [c for c in cells if c["id"] == baseline]
    if by_id:
        return by_id[0]
    same_tc = [c for c in cells if c["profile"] == baseline and c["toolchain"] == candidate["toolchain"]]
    if same_tc:
        return same_tc[0]
    by_profile = [c for c in cells if c["profile"] == baseline]
    return by_profile[0] if by_profile else None


def _compute_baseline_deltas(
    cells: list[dict[str, Any]],
    *,
    baseline: str,
    max_code_size_regression_pct: float,
    max_compile_time_regression_pct: float,
    max_vset_increase: int,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], bool]:
    primary_match = next(
        (c for c in cells if c["id"] == baseline or c["profile"] == baseline),
        None,
    )
    if primary_match is None:
        return None, [], False

    deltas: list[dict[str, Any]] = []
    has_regressions = False

    for cand in cells:
        base_cell = _resolve_baseline_cell(cells, cand, baseline)
        if base_cell is None or cand["id"] == base_cell["id"]:
            continue

        bm = base_cell.get("metrics") or {}
        cm = cand.get("metrics") or {}
        code_size = _metric_delta(bm.get("code_size_bytes"), cm.get("code_size_bytes"), include_pct=True)
        rvv_density = _metric_delta(bm.get("rvv_density_pct"), cm.get("rvv_density_pct"))
        vset = _metric_delta(bm.get("vset_count"), cm.get("vset_count"))
        compile_time = _metric_delta(bm.get("elapsed_ms"), cm.get("elapsed_ms"), include_pct=True)

        regressions: list[dict[str, Any]] = []
        if code_size["percent_change"] is not None and code_size["percent_change"] > max_code_size_regression_pct:
            regressions.append(
                {
                    "metric": "code_size_bytes",
                    "reason": (
                        f"code size increased by {code_size['percent_change']}% "
                        f"(threshold: {max_code_size_regression_pct}%)"
                    ),
                    "baseline": code_size["baseline"],
                    "candidate": code_size["candidate"],
                    "delta": code_size["delta"],
                    "threshold": max_code_size_regression_pct,
                }
            )
        if compile_time["percent_change"] is not None and compile_time["percent_change"] > max_compile_time_regression_pct:
            regressions.append(
                {
                    "metric": "compile_time_ms",
                    "reason": (
                        f"compile time increased by {compile_time['percent_change']}% "
                        f"(threshold: {max_compile_time_regression_pct}%)"
                    ),
                    "baseline": compile_time["baseline"],
                    "candidate": compile_time["candidate"],
                    "delta": compile_time["delta"],
                    "threshold": max_compile_time_regression_pct,
                }
            )
        if vset["delta"] is not None and vset["delta"] > max_vset_increase:
            regressions.append(
                {
                    "metric": "vset_count",
                    "reason": (
                        f"vset* count increased by {vset['delta']} "
                        f"(threshold: {max_vset_increase})"
                    ),
                    "baseline": vset["baseline"],
                    "candidate": vset["candidate"],
                    "delta": vset["delta"],
                    "threshold": max_vset_increase,
                }
            )
        if (
            rvv_density["baseline"] is not None
            and rvv_density["baseline"] > 0
            and rvv_density["delta"] is not None
            and rvv_density["delta"] < 0
        ):
            regressions.append(
                {
                    "metric": "rvv_density_pct",
                    "reason": f"RVV instruction density dropped by {rvv_density['delta']} percentage points",
                    "baseline": rvv_density["baseline"],
                    "candidate": rvv_density["candidate"],
                    "delta": rvv_density["delta"],
                    "threshold": 0,
                }
            )

        regressed = bool(regressions)
        if regressed:
            has_regressions = True

        deltas.append(
            {
                "candidate_id": cand["id"],
                "baseline_id": base_cell["id"],
                "code_size": code_size,
                "rvv_density_pct": rvv_density,
                "vset_count": vset,
                "compile_time_ms": compile_time,
                "regressions": regressions,
                "regressed": regressed,
            }
        )

    baseline_meta = {
        "requested": baseline,
        "resolved_id": primary_match["id"],
        "resolved_profile": primary_match["profile"],
    }
    return baseline_meta, deltas, has_regressions


def run_matrix(
    source: str | Path,
    *,
    profiles: list[str],
    toolchains: list[str],
    opt_level: str | None = "-O2",
    debug: bool = False,
    nostdlib: bool = False,
    output_dir: str | Path | None = None,
    baseline: str | None = None,
    fail_on_regression: bool = False,
    max_code_size_regression_pct: float = 10.0,
    max_compile_time_regression_pct: float = 50.0,
    max_vset_increase: int = 0,
    search_path: str | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Build ``source`` across a toolchain/profile matrix and compare ``isa`` outputs."""
    source_str = str(source)
    clean_profiles = list(dict.fromkeys(p.strip() for p in profiles if p.strip()))
    clean_toolchains = list(dict.fromkeys(t.strip() for t in toolchains if t.strip()))

    if not clean_profiles or not clean_toolchains:
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={"subcommand": "matrix"},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="invalid_matrix",
                    message="Both --profiles and --toolchains must contain at least one entry.",
                )
            ],
        )

    temp_dir: tempfile.TemporaryDirectory[str] | None = None
    if output_dir is None:
        temp_dir = tempfile.TemporaryDirectory(prefix="rvkit-matrix-")
        work_dir = Path(temp_dir.name)
    else:
        work_dir = Path(output_dir)
        work_dir.mkdir(parents=True, exist_ok=True)

    cells: list[dict[str, Any]] = []
    isa_report_paths: list[tuple[str, Path]] = []
    any_error = False
    any_failed = False

    try:
        used_ids: set[str] = set()
        for toolchain, profile_ref in itertools.product(clean_toolchains, clean_profiles):
            base_id = f"{toolchain}-{_safe_profile_slug(profile_ref)}"
            cell_id = base_id
            suffix = 2
            while cell_id in used_ids:
                cell_id = f"{base_id}-{suffix}"
                suffix += 1
            used_ids.add(cell_id)
            out_elf = work_dir / f"{cell_id}.elf"
            res = build_source(
                source,
                toolchain=toolchain,
                profile_ref=profile_ref,
                output_path=out_elf,
                opt_level=opt_level,
                debug=debug,
                nostdlib=nostdlib,
                search_path=search_path,
                timeout=timeout,
            )
            res_data = res.get("data") or {}
            build_info = res_data.get("build") or {}
            post_build = res_data.get("post_build") or {}
            cell_status = res.get("status", STATUS_ERROR)
            if cell_status == STATUS_ERROR:
                any_error = True
            elif cell_status == STATUS_VALIDATION_FAILED:
                any_failed = True

            isa_env = post_build.get("isa")
            if isinstance(isa_env, dict) and isa_env.get("status") == STATUS_SUCCESS:
                isa_path = work_dir / f"{cell_id}.isa.json"
                isa_path.write_text(json.dumps(isa_env, indent=2), encoding="utf-8")
                isa_report_paths.append((cell_id, isa_path))

            metrics = _extract_cell_metrics(
                compiled=bool(build_info.get("compiled")),
                out_elf=out_elf,
                isa_env=isa_env if isinstance(isa_env, dict) else None,
                elapsed_ms=build_info.get("elapsed_ms"),
                search_path=search_path,
            )

            cells.append(
                {
                    "id": cell_id,
                    "toolchain": toolchain,
                    "profile": profile_ref,
                    "status": cell_status,
                    "compiled": bool(build_info.get("compiled")),
                    "elapsed_ms": build_info.get("elapsed_ms"),
                    "validate_result": post_build.get("validate_result"),
                    "validate_summary": post_build.get("validate_summary"),
                    "derived_flags": build_info.get("derived_flags"),
                    "metrics": metrics,
                    "diagnostics": res.get("diagnostics") or [],
                }
            )

        comparisons: list[dict[str, Any]] = []
        for (base_id, base_path), (cand_id, cand_path) in itertools.combinations(isa_report_paths, 2):
            cmp_env = compare_reports(base_path, cand_path)
            comparisons.append(
                {
                    "baseline_id": base_id,
                    "candidate_id": cand_id,
                    "report": cmp_env,
                }
            )
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    diagnostics: list[Diagnostic] = []
    baseline_meta: dict[str, Any] | None = None
    baseline_deltas: list[dict[str, Any]] = []
    has_regressions = False
    thresholds: dict[str, Any] | None = None

    if baseline is not None:
        thresholds = {
            "max_code_size_regression_pct": max_code_size_regression_pct,
            "max_compile_time_regression_pct": max_compile_time_regression_pct,
            "max_vset_increase": max_vset_increase,
        }
        baseline_meta, baseline_deltas, has_regressions = _compute_baseline_deltas(
            cells,
            baseline=baseline,
            max_code_size_regression_pct=max_code_size_regression_pct,
            max_compile_time_regression_pct=max_compile_time_regression_pct,
            max_vset_increase=max_vset_increase,
        )
        if baseline_meta is None:
            available = ", ".join(c["id"] for c in cells)
            return build_envelope(
                command="compiler",
                input_path=source_str,
                status=STATUS_ERROR,
                data={
                    "subcommand": "matrix",
                    "profiles": clean_profiles,
                    "toolchains": clean_toolchains,
                    "cells": cells,
                    "comparisons": comparisons,
                },
                diagnostics=[
                    Diagnostic(
                        level="error",
                        code="baseline_not_found",
                        message=f"Baseline '{baseline}' did not match any matrix cell or profile (available: {available}).",
                    )
                ],
            )
        if has_regressions:
            regressed_ids = ", ".join(d["candidate_id"] for d in baseline_deltas if d["regressed"])
            if fail_on_regression:
                diagnostics.append(
                    Diagnostic(
                        level="error",
                        code="matrix_regression",
                        message=f"Matrix regression detected against baseline '{baseline}': {regressed_ids}.",
                    )
                )
            else:
                diagnostics.append(
                    Diagnostic(
                        level="warning",
                        code="matrix_regression_detected",
                        message=f"Matrix regression detected against baseline '{baseline}': {regressed_ids}.",
                        hint="Pass --fail-on-regression to exit non-zero in CI.",
                    )
                )

    overall_status = STATUS_ERROR if (any_error and not isa_report_paths) else (
        STATUS_VALIDATION_FAILED if (any_failed or any_error or (has_regressions and fail_on_regression)) else STATUS_SUCCESS
    )

    data: dict[str, Any] = {
        "subcommand": "matrix",
        "profiles": clean_profiles,
        "toolchains": clean_toolchains,
        "cells": cells,
        "comparisons": comparisons,
        "baseline": baseline_meta,
        "baseline_deltas": baseline_deltas,
        "has_regressions": has_regressions,
    }
    if thresholds is not None:
        data["thresholds"] = thresholds

    return build_envelope(
        command="compiler",
        input_path=source_str,
        status=overall_status,
        data=data,
        diagnostics=diagnostics,
    )
