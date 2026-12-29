"""Probe available host and cross-compilation toolchains safely."""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from typing import Any

from openrv.core.models import STATUS_SUCCESS, build_envelope
from openrv.core.tools import probe_tool_version

COMPILER_TOOL_NAMES: tuple[str, ...] = (
    "riscv64-linux-gnu-gcc",
    "clang",
    "llc",
    "opt",
    "mlir-opt",
    "mlir-translate",
    "ld.lld",
)


def detect_toolchains(
    *,
    tool_names: Sequence[str] = COMPILER_TOOL_NAMES,
    search_path: str | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Probe compiler/LLVM/MLIR tools via ``shutil.which`` and ``--version``.

    If ``search_path`` is explicitly ``""`` (empty string), all tools are
    reported as missing without falling back to ``os.environ["PATH"]``.
    """
    tools: list[dict[str, Any]] = []
    found_count = 0

    for name in tool_names:
        resolved = None if (search_path is not None and search_path == "") else shutil.which(name, path=search_path)
        if resolved is None:
            tools.append(
                {
                    "name": name,
                    "found": False,
                    "path": None,
                    "version": None,
                }
            )
            continue

        version = probe_tool_version(resolved, timeout=timeout)
        found_count += 1
        tools.append(
            {
                "name": name,
                "found": True,
                "path": resolved,
                "version": version,
            }
        )

    total = len(tools)
    return build_envelope(
        command="compiler",
        input_path=None,
        status=STATUS_SUCCESS,
        data={
            "subcommand": "detect",
            "tools": tools,
            "summary": {
                "total": total,
                "found": found_count,
                "missing": total - found_count,
            },
        },
        diagnostics=[],
    )
