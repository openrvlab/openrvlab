"""Profile-driven compilation (`build`) and multi-target `matrix` execution."""

from __future__ import annotations

import itertools
import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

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
    flags = derive_compiler_flags(profile, toolchain=toolchain, opt_level=opt_level, debug=debug)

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
        diagnostics.append(
            Diagnostic(
                level="error",
                code="compile_timeout" if res.timed_out else "compile_failed",
                message=f"Compilation failed with '{requested_name}': {detail}",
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


def run_matrix(
    source: str | Path,
    *,
    profiles: list[str],
    toolchains: list[str],
    opt_level: str | None = "-O2",
    debug: bool = False,
    output_dir: str | Path | None = None,
    search_path: str | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Build ``source`` across a toolchain/profile matrix and compare ``isa`` outputs."""
    source_str = str(source)
    clean_profiles = [p.strip() for p in profiles if p.strip()]
    clean_toolchains = [t.strip() for t in toolchains if t.strip()]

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
        for toolchain, profile_ref in itertools.product(clean_toolchains, clean_profiles):
            cell_id = f"{toolchain}-{profile_ref}"
            out_elf = work_dir / f"{cell_id}.elf"
            res = build_source(
                source,
                toolchain=toolchain,
                profile_ref=profile_ref,
                output_path=out_elf,
                opt_level=opt_level,
                debug=debug,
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

    overall_status = STATUS_ERROR if (any_error and not isa_report_paths) else (
        STATUS_VALIDATION_FAILED if (any_failed or any_error) else STATUS_SUCCESS
    )

    return build_envelope(
        command="compiler",
        input_path=source_str,
        status=overall_status,
        data={
            "subcommand": "matrix",
            "profiles": clean_profiles,
            "toolchains": clean_toolchains,
            "cells": cells,
            "comparisons": comparisons,
        },
        diagnostics=[],
    )
