#!/usr/bin/env python3
"""Optional reproducible codegen comparison: MLIR/LLVM vs GCC vs Clang (RVV 1.0).

Runs all compilers and ``rvkit`` strictly via argument arrays (``shell=False``).
Reports static ELF/disassembly metrics separately from runtime performance; on
non-RISC-V hosts, runtime benchmarks are marked ``pending native RVV 1.0 run``.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))

from lower import lower_mlir  # noqa: E402

VEC_ADD_MLIR = HERE / "examples" / "vec_add.mlir"
VEC_ADD_C = HERE / "examples" / "vec_add.c"


def _run_cmd(argv: list[str], *, timeout: float = 60.0) -> tuple[subprocess.CompletedProcess[str] | None, float, str | None]:
    t0 = time.perf_counter_ns()
    try:
        proc = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        elapsed_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 2)
        return proc, elapsed_ms, None
    except subprocess.TimeoutExpired:
        elapsed_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 2)
        return None, elapsed_ms, f"command timed out after {timeout}s"
    except OSError as exc:
        elapsed_ms = round((time.perf_counter_ns() - t0) / 1_000_000.0, 2)
        return None, elapsed_ms, f"failed to execute {argv[0]}: {exc.strerror or exc}"


def _analyze_obj(obj_path: Path, *, rvkit_bin: str) -> dict[str, Any]:
    ins_proc, _, ins_err = _run_cmd([rvkit_bin, "inspect", str(obj_path), "--format", "json"])
    isa_proc, _, isa_err = _run_cmd([rvkit_bin, "isa", str(obj_path), "--format", "json"])
    if ins_err or ins_proc is None or ins_proc.returncode != 0:
        detail = ins_err or (ins_proc.stderr.strip() if ins_proc else "unknown error")
        return {"error": f"rvkit inspect failed: {detail}"}
    if isa_err or isa_proc is None or isa_proc.returncode != 0:
        detail = isa_err or (isa_proc.stderr.strip() if isa_proc else "unknown error")
        return {"error": f"rvkit isa failed: {detail}"}
    ins = json.loads(ins_proc.stdout)
    isa = json.loads(isa_proc.stdout)

    size_sum = (ins.get("data") or {}).get("size_summary") or {}
    decl = (isa.get("data") or {}).get("declared_attributes") or {}
    vec_decl = decl.get("vector_attributes") or {}
    obs = (isa.get("data") or {}).get("observed_disassembly") or {}
    vec_obs = obs.get("vector_summary") or {}
    mnemonics = {m["mnemonic"]: m["count"] for m in (obs.get("mnemonics") or [])}

    vset_count = sum(
        mnemonics.get(m, 0) for m in ("vsetvli", "vsetivli", "vsetvl")
    )

    return {
        "file_size_bytes": size_sum.get("file_size_bytes"),
        "text_bytes": size_sum.get("text_bytes"),
        "declared_rvv": bool(vec_decl.get("has_v_extension")),
        "declared_arch": decl.get("arch_raw"),
        "total_decoded_insns": obs.get("total_decoded_instructions"),
        "compressed_16bit": obs.get("compressed_16bit_count"),
        "standard_32bit": obs.get("uncompressed_32bit_count"),
        "rvv_insns": vec_obs.get("total_vector_instructions", 0),
        "rvv_by_class": vec_obs.get("by_class") or {},
        "vset_count": vset_count,
        "inferred_hints": obs.get("inferred_extension_names") or [],
        "mnemonics": mnemonics,
    }


def _objdump_text(obj_path: Path) -> str:
    objdump = shutil.which("riscv64-linux-gnu-objdump") or shutil.which("llvm-objdump")
    if not objdump:
        return ""
    proc, _, err = _run_cmd([objdump, "-d", str(obj_path)])
    if err or proc is None or proc.returncode != 0:
        return ""
    return proc.stdout


def main() -> int:
    rvkit_bin = str(REPO_ROOT / ".venv" / "bin" / "rvkit")
    if not Path(rvkit_bin).is_file():
        rvkit_bin = shutil.which("rvkit") or "rvkit"

    gcc = shutil.which("riscv64-linux-gnu-gcc")
    clang = shutil.which("clang")
    host_arch = platform.machine()

    results: dict[str, Any] = {
        "host_arch": host_arch,
        "runtime_status": (
            "native_riscv64_available"
            if host_arch.lower() in ("riscv64", "riscv32")
            else "pending native RVV 1.0 run"
        ),
        "targets": [],
        "skipped_or_failed": [],
    }

    with tempfile.TemporaryDirectory(prefix="openrv-codegen-") as tmp:
        tmp_dir = Path(tmp)

        # 1. MLIR scalar (default linalg-to-loops -> LLVM dialect -> LLVM IR -> llc -march=riscv64 -mattr=+v)
        mlir_obj = tmp_dir / "vec_add_mlir.o"
        mlir_res = lower_mlir(VEC_ADD_MLIR, mlir_obj, arch="riscv64", mattr="+v", emit="obj")
        if mlir_res["status"] == "success":
            compile_ms = round(sum(s["elapsed_ms"] for s in mlir_res["stages"]), 2)
            results["targets"].append(
                {
                    "name": "MLIR scalar (linalg-to-loops + llc -mattr=+v)",
                    "toolchain": mlir_res["tools"]["llc"]["version"],
                    "compile_ms": compile_ms,
                    "metrics": _analyze_obj(mlir_obj, rvkit_bin=rvkit_bin),
                    "disasm": _objdump_text(mlir_obj),
                }
            )
        else:
            results["skipped_or_failed"].append(
                {"name": "MLIR scalar (linalg-to-loops + llc -mattr=+v)", "status": mlir_res.get("status")}
            )

        # 2. MLIR vectorized (linalg-to-vector -> LLVM dialect -> LLVM IR -> llc -march=riscv64 -mattr=+v)
        mlir_vec_obj = tmp_dir / "vec_add_mlir_vec.o"
        mlir_vec_res = lower_mlir(
            VEC_ADD_MLIR,
            mlir_vec_obj,
            arch="riscv64",
            mattr="+v",
            emit="obj",
            enable_vector=True,
        )
        if mlir_vec_res["status"] == "success":
            compile_ms = round(sum(s["elapsed_ms"] for s in mlir_vec_res["stages"]), 2)
            results["targets"].append(
                {
                    "name": "MLIR vectorized (linalg-to-vector + llc -mattr=+v)",
                    "toolchain": mlir_vec_res["tools"]["llc"]["version"],
                    "compile_ms": compile_ms,
                    "metrics": _analyze_obj(mlir_vec_obj, rvkit_bin=rvkit_bin),
                    "disasm": _objdump_text(mlir_vec_obj),
                }
            )
        else:
            results["skipped_or_failed"].append(
                {"name": "MLIR vectorized (linalg-to-vector + llc -mattr=+v)", "status": mlir_vec_res.get("status")}
            )

        # 3. GCC -O3 -march=rv64gcv -mabi=lp64d
        if gcc:
            gcc_obj = tmp_dir / "vec_add_gcc.o"
            ver_proc, _, _ = _run_cmd([gcc, "--version"])
            proc, ms, err = _run_cmd(
                [gcc, "-march=rv64gcv", "-mabi=lp64d", "-O3", "-c", str(VEC_ADD_C), "-o", str(gcc_obj)]
            )
            if not err and proc is not None and proc.returncode == 0:
                results["targets"].append(
                    {
                        "name": "GCC -O3 (-march=rv64gcv -mabi=lp64d)",
                        "toolchain": (
                            ver_proc.stdout.splitlines()[0].strip()
                            if (ver_proc is not None and ver_proc.returncode == 0 and ver_proc.stdout)
                            else gcc
                        ),
                        "compile_ms": ms,
                        "metrics": _analyze_obj(gcc_obj, rvkit_bin=rvkit_bin),
                        "disasm": _objdump_text(gcc_obj),
                    }
                )
            else:
                results["skipped_or_failed"].append(
                    {"name": "GCC -O3 (-march=rv64gcv -mabi=lp64d)", "status": "failed", "error": err or (proc.stderr.strip() if proc else "unknown")}
                )
        else:
            results["skipped_or_failed"].append({"name": "GCC -O3 (-march=rv64gcv -mabi=lp64d)", "status": "skipped"})

        # 4. Clang -O3 --target=riscv64-linux-gnu -march=rv64gcv -mabi=lp64d
        if clang:
            clang_obj = tmp_dir / "vec_add_clang.o"
            ver_proc, _, _ = _run_cmd([clang, "--version"])
            proc, ms, err = _run_cmd(
                [
                    clang,
                    "--target=riscv64-linux-gnu",
                    "-march=rv64gcv",
                    "-mabi=lp64d",
                    "-O3",
                    "-c",
                    str(VEC_ADD_C),
                    "-o",
                    str(clang_obj),
                ]
            )
            if not err and proc is not None and proc.returncode == 0:
                results["targets"].append(
                    {
                        "name": "Clang -O3 (-march=rv64gcv -mabi=lp64d)",
                        "toolchain": (
                            ver_proc.stdout.splitlines()[0].strip()
                            if (ver_proc is not None and ver_proc.returncode == 0 and ver_proc.stdout)
                            else clang
                        ),
                        "compile_ms": ms,
                        "metrics": _analyze_obj(clang_obj, rvkit_bin=rvkit_bin),
                        "disasm": _objdump_text(clang_obj),
                    }
                )
            else:
                results["skipped_or_failed"].append(
                    {"name": "Clang -O3 (-march=rv64gcv -mabi=lp64d)", "status": "failed", "error": err or (proc.stderr.strip() if proc else "unknown")}
                )
        else:
            results["skipped_or_failed"].append({"name": "Clang -O3 (-march=rv64gcv -mabi=lp64d)", "status": "skipped"})

    print(json.dumps(results, indent=2))
    return 0 if results["targets"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
