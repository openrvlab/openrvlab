"""Environment diagnostic probe for `rvkit doctor`."""

from __future__ import annotations

import platform
import shutil
import sys
from typing import Any

from openrv import __version__
from openrv.core.models import STATUS_SUCCESS, build_envelope
from openrv.core.tools import probe_tool_version

# (name, category, install_hint)
_DOCTOR_TOOLS: tuple[tuple[str, str, str], ...] = (
    (
        "riscv64-linux-gnu-readelf",
        "elf_backend",
        "sudo apt install binutils-riscv64-linux-gnu",
    ),
    (
        "riscv64-linux-gnu-objdump",
        "elf_backend",
        "sudo apt install binutils-riscv64-linux-gnu",
    ),
    ("llvm-readelf", "elf_backend", "sudo apt install llvm"),
    ("llvm-objdump", "elf_backend", "sudo apt install llvm"),
    ("readelf", "elf_backend", "sudo apt install binutils"),
    ("objdump", "elf_backend", "sudo apt install binutils"),
    ("riscv64-linux-gnu-gcc", "compiler", "sudo apt install gcc-riscv64-linux-gnu"),
    ("clang", "compiler", "sudo apt install clang"),
    ("llc", "llvm_mlir", "Install LLVM with RISC-V target support (`sudo apt install llvm`)."),
    ("opt", "llvm_mlir", "Install LLVM (`sudo apt install llvm`)."),
    ("mlir-opt", "llvm_mlir", "Install LLVM/MLIR (`mlir-opt`) for optional integrations/mlir/."),
    (
        "mlir-translate",
        "llvm_mlir",
        "Install LLVM/MLIR (`mlir-translate`) for optional integrations/mlir/.",
    ),
    ("ld.lld", "llvm_mlir", "sudo apt install lld"),
    ("qemu-riscv64", "runtime", "sudo apt install qemu-user"),
    ("perf", "runtime", "sudo apt install linux-tools-generic"),
)


def run_doctor(
    *,
    search_path: str | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Probe host environment, core ELF backends, compilers, MLIR, and runtime tools."""
    empty_path = search_path is not None and search_path == ""
    tools: list[dict[str, Any]] = []
    found_names: set[str] = set()

    for name, category, hint in _DOCTOR_TOOLS:
        resolved = None if empty_path else shutil.which(name, path=search_path)
        if resolved is None:
            tools.append(
                {
                    "name": name,
                    "category": category,
                    "found": False,
                    "path": None,
                    "version": None,
                    "install_hint": hint,
                }
            )
            continue
        version = probe_tool_version(resolved, timeout=timeout)
        found_names.add(name)
        tools.append(
            {
                "name": name,
                "category": category,
                "found": True,
                "path": resolved,
                "version": version,
                "install_hint": None,
            }
        )

    has_readelf = any(
        n in found_names for n in ("riscv64-linux-gnu-readelf", "llvm-readelf", "readelf")
    )
    has_objdump = any(
        n in found_names for n in ("riscv64-linux-gnu-objdump", "llvm-objdump", "objdump")
    )
    capabilities = {
        "core_elf_analysis": has_readelf and has_objdump,
        "compiler_workflows": any(n in found_names for n in ("riscv64-linux-gnu-gcc", "clang")),
        "mlir_lowering": all(n in found_names for n in ("mlir-opt", "mlir-translate", "llc")),
        "emulated_execution": "qemu-riscv64" in found_names,
        "native_profiling": "perf" in found_names,
    }

    host = {
        "os": platform.system(),
        "kernel": platform.release(),
        "arch": platform.machine(),
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "openrv_version": __version__,
    }

    return build_envelope(
        command="doctor",
        input_path=None,
        status=STATUS_SUCCESS,
        data={
            "host": host,
            "capabilities": capabilities,
            "tools": tools,
            "summary": {
                "total": len(tools),
                "found": len(found_names),
                "missing": len(tools) - len(found_names),
            },
        },
        diagnostics=[],
    )
