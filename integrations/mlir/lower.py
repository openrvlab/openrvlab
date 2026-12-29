#!/usr/bin/env python3
"""Optional MLIR-to-RISC-V lowering helper for OpenRV Lab.

Runs the three-stage lowering pipeline strictly via argument arrays
(``shell=False``) with zero mandatory C++ dependencies in core ``rvkit``:

  1. ``mlir-opt``        — linalg/affine/vector/scf/func -> LLVM dialect
  2. ``mlir-translate``  — LLVM dialect -> LLVM IR (``.ll``)
  3. ``llc``             — LLVM IR -> RISC-V assembly (``.s``) or object (``.o``)

If any required tool is absent, returns a structured ``status: "missing_tool"``
dictionary instead of crashing.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REQUIRED_TOOLS: tuple[str, ...] = ("mlir-opt", "mlir-translate", "llc")

DEFAULT_PASS_PIPELINE: tuple[str, ...] = (
    "--convert-linalg-to-loops",
    "--lower-affine",
    "--convert-vector-to-llvm",
    "--convert-scf-to-cf",
    "--convert-math-to-llvm",
    "--convert-arith-to-llvm",
    "--convert-func-to-llvm",
    "--finalize-memref-to-llvm",
    "--convert-cf-to-llvm",
    "--reconcile-unrealized-casts",
)

VECTOR_PASS_PIPELINE: tuple[str, ...] = (
    "--convert-linalg-to-affine-loops",
    "--affine-super-vectorize=virtual-vector-size=4",
    "--lower-affine",
    "--convert-vector-to-scf",
    "--convert-vector-to-llvm",
    "--convert-scf-to-cf",
    "--convert-math-to-llvm",
    "--convert-arith-to-llvm",
    "--convert-func-to-llvm",
    "--finalize-memref-to-llvm",
    "--convert-cf-to-llvm",
    "--reconcile-unrealized-casts",
)


def _extract_version(text: str) -> str | None:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    for line in lines:
        low = line.lower()
        if "version" in low:
            return line
    return lines[0]


def _run_stage(argv: list[str], *, timeout: float) -> dict[str, Any]:
    start_ns = time.perf_counter_ns()
    try:
        completed = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
        elapsed_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000.0, 4)
        return {
            "argv": argv,
            "returncode": completed.returncode,
            "stdout": completed.stdout,
            "stderr": completed.stderr,
            "timed_out": False,
            "error": None,
            "elapsed_ms": elapsed_ms,
        }
    except subprocess.TimeoutExpired:
        elapsed_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000.0, 4)
        return {
            "argv": argv,
            "returncode": None,
            "stdout": "",
            "stderr": "",
            "timed_out": True,
            "error": f"command timed out after {timeout}s",
            "elapsed_ms": elapsed_ms,
        }
    except OSError as exc:
        elapsed_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000.0, 4)
        return {
            "argv": argv,
            "returncode": None,
            "stdout": "",
            "stderr": "",
            "timed_out": False,
            "error": exc.strerror or str(exc),
            "elapsed_ms": elapsed_ms,
        }


def probe_mlir_tools(
    *,
    search_path: str | None = None,
    timeout: float = 5.0,
) -> dict[str, dict[str, Any]]:
    """Probe ``mlir-opt``, ``mlir-translate``, and ``llc`` safely."""
    tools: dict[str, dict[str, Any]] = {}
    for name in REQUIRED_TOOLS:
        resolved = (
            None
            if (search_path is not None and search_path == "")
            else shutil.which(name, path=search_path)
        )
        if resolved is None:
            tools[name] = {"found": False, "path": None, "version": None}
            continue
        ver_res = _run_stage([resolved, "--version"], timeout=timeout)
        version = (
            _extract_version(ver_res["stdout"] or ver_res["stderr"])
            if ver_res["returncode"] == 0 and ver_res["error"] is None
            else None
        )
        tools[name] = {"found": True, "path": resolved, "version": version}
    return tools


def build_stage_commands(
    tools: dict[str, dict[str, Any]],
    *,
    input_path: Path,
    llvm_dialect_path: Path,
    llvm_ir_path: Path,
    output_path: Path,
    arch: str = "riscv64",
    mattr: str = "+v",
    emit: str = "asm",
    pass_pipeline: tuple[str, ...] | list[str] = DEFAULT_PASS_PIPELINE,
) -> list[tuple[str, list[str]]]:
    """Construct the three ``shell=False`` subprocess argument arrays."""
    filetype = "obj" if emit == "obj" else "asm"
    return [
        (
            "mlir-opt",
            [tools["mlir-opt"]["path"], *pass_pipeline, str(input_path), "-o", str(llvm_dialect_path)],
        ),
        (
            "mlir-translate",
            [
                tools["mlir-translate"]["path"],
                "--mlir-to-llvmir",
                str(llvm_dialect_path),
                "-o",
                str(llvm_ir_path),
            ],
        ),
        (
            "llc",
            [
                tools["llc"]["path"],
                f"-march={arch}",
                f"-mattr={mattr}",
                f"-filetype={filetype}",
                str(llvm_ir_path),
                "-o",
                str(output_path),
            ],
        ),
    ]


def lower_mlir(
    input_path: str | Path,
    output_path: str | Path,
    *,
    arch: str = "riscv64",
    mattr: str = "+v",
    emit: str = "asm",
    enable_vector: bool = False,
    pipeline_name: str | None = None,
    pass_pipeline: tuple[str, ...] | list[str] | None = None,
    search_path: str | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Lower an MLIR input file to RISC-V assembly or an ELF object file."""
    src = Path(input_path)
    dst = Path(output_path)

    if emit not in ("asm", "obj"):
        return {
            "status": "error",
            "error": f"Unsupported emit mode '{emit}' (expected 'asm' or 'obj').",
            "missing_tools": [],
            "tools": {},
            "stages": [],
            "output_path": None,
        }

    use_vector = enable_vector or (pipeline_name == "linalg-to-vector")
    resolved_pipeline_name = "linalg-to-vector" if use_vector else "scalar"
    if pipeline_name is not None and pipeline_name not in ("scalar", "linalg-to-vector"):
        return {
            "status": "error",
            "error": f"Unsupported pipeline '{pipeline_name}' (expected 'scalar' or 'linalg-to-vector').",
            "missing_tools": [],
            "tools": {},
            "stages": [],
            "output_path": None,
        }

    tools = probe_mlir_tools(search_path=search_path)
    missing = [name for name in REQUIRED_TOOLS if not tools[name]["found"]]
    if missing:
        return {
            "status": "missing_tool",
            "error": f"Missing required MLIR/LLVM tool(s): {', '.join(missing)}.",
            "hint": "Install LLVM/MLIR (`mlir-opt`, `mlir-translate`, `llc`) with RISC-V target support and ensure they are on PATH.",
            "missing_tools": missing,
            "tools": tools,
            "stages": [],
            "output_path": None,
        }

    if not src.is_file():
        return {
            "status": "error",
            "error": f"Input MLIR file does not exist: {src}",
            "missing_tools": [],
            "tools": tools,
            "stages": [],
            "output_path": None,
        }

    if pass_pipeline is not None:
        pipeline = tuple(pass_pipeline)
    elif use_vector:
        pipeline = VECTOR_PASS_PIPELINE
    else:
        pipeline = DEFAULT_PASS_PIPELINE
    stages: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="openrv-mlir-") as tmp:
        tmp_dir = Path(tmp)
        llvm_dialect = tmp_dir / "module.llvm.mlir"
        llvm_ir = tmp_dir / "module.ll"

        commands = build_stage_commands(
            tools,
            input_path=src,
            llvm_dialect_path=llvm_dialect,
            llvm_ir_path=llvm_ir,
            output_path=dst,
            arch=arch,
            mattr=mattr,
            emit=emit,
            pass_pipeline=pipeline,
        )

        for stage_name, argv in commands:
            res = _run_stage(argv, timeout=timeout)
            stage_record = {"stage": stage_name, **res}
            stages.append(stage_record)
            if res["error"] is not None or res["timed_out"] or res["returncode"] != 0:
                detail = res["error"] or res["stderr"].strip() or f"exit code {res['returncode']}"
                return {
                    "status": "error",
                    "error": f"Stage '{stage_name}' failed: {detail}",
                    "missing_tools": [],
                    "tools": tools,
                    "stages": stages,
                    "output_path": None,
                    "arch": arch,
                    "mattr": mattr,
                    "emit": emit,
                }

    return {
        "status": "success",
        "error": None,
        "missing_tools": [],
        "tools": tools,
        "stages": stages,
        "output_path": str(dst),
        "arch": arch,
        "mattr": mattr,
        "emit": emit,
        "pipeline": resolved_pipeline_name,
        "enable_vector": use_vector,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lower.py",
        description="Optional MLIR-to-RISC-V lowering helper (mlir-opt -> mlir-translate -> llc).",
    )
    parser.add_argument("input", help="Path to the input .mlir file.")
    parser.add_argument("-o", "--output", required=True, help="Output .s or .o path.")
    parser.add_argument("--arch", default="riscv64", help="Target arch for llc (default: riscv64).")
    parser.add_argument("--mattr", default="+v", help="Target feature attributes for llc (default: +v).")
    parser.add_argument("--emit", choices=("asm", "obj"), default="asm", help="Output format (default: asm).")
    parser.add_argument(
        "--enable-vector",
        action="store_true",
        help="Use the vectorizing linalg-to-vector pass pipeline (affine-super-vectorize).",
    )
    parser.add_argument(
        "--pipeline",
        choices=("scalar", "linalg-to-vector"),
        default=None,
        help="Lowering pipeline preset (default: scalar).",
    )
    parser.add_argument("--timeout", type=float, default=60.0, help="Per-stage timeout in seconds.")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="Output format.")
    args = parser.parse_args(argv)

    result = lower_mlir(
        args.input,
        args.output,
        arch=args.arch,
        mattr=args.mattr,
        emit=args.emit,
        enable_vector=args.enable_vector,
        pipeline_name=args.pipeline,
        timeout=args.timeout,
    )

    if args.format == "json":
        sys.stdout.write(json.dumps(result, indent=2) + "\n")
    else:
        print(f"Status: {result['status']}")
        if result.get("error"):
            print(f"Error: {result['error']}")
        if result.get("output_path"):
            print(f"Output: {result['output_path']}")
        for stage in result.get("stages") or []:
            print(f"  - {stage['stage']}: rc={stage['returncode']} ({stage['elapsed_ms']} ms)")

    return 0 if result["status"] == "success" else 2


if __name__ == "__main__":
    raise SystemExit(main())
