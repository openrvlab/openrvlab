"""Experimental profiling wrapper around `perf stat` and `qemu-riscv64`."""

from __future__ import annotations

import platform
import re
import shutil
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, Diagnostic, build_envelope
from openrv.core.runner import run_tool
from openrv.core.tools import probe_tool_version
from openrv.isa.analyzer import analyze_isa

# Human-readable `perf stat` lines:
#   "         1,234,567      cycles"
#   "   <not supported>      cycles"
_PERF_HUMAN_RE = re.compile(r"^\s*([0-9,]+|<not supported>|<not counted>)\s+(\S+)", re.IGNORECASE)
# QEMU `-d in_asm` instruction line: "0x0000000000010158:  00000513  li  a0,0"
_QEMU_ASM_RE = re.compile(r"^\s*0x[0-9a-fA-F]+:\s+")
_QEMU_TB_RE = re.compile(r"^IN:\s+")


def _base_perf_event_name(event_name: str) -> str:
    """Normalize a perf event name (strip PMU wrapper and :u/:k modifiers)."""
    token = event_name.strip().lower()
    if "/" in token:
        parts = [p for p in token.split("/") if p]
        if parts:
            token = parts[-1]
    return token.split(":", 1)[0]


def parse_perf_stat_output(text: str) -> dict[str, int | str | None]:
    """Parse ``perf stat`` CSV (``-x ,``) or human-readable output conservatively."""
    cycles: int | str | None = None
    instructions: int | str | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("Performance counter"):
            continue
        if "," in line and line.count(",") >= 2:
            parts = [p.strip() for p in line.split(",")]
            val_str, event_name = parts[0], parts[2].lower() if len(parts) > 2 else ""
        else:
            match = _PERF_HUMAN_RE.match(line)
            if not match:
                continue
            val_str, event_name = match.group(1), match.group(2).lower()

        val: int | str | None
        low_val = val_str.lower()
        if low_val in ("<not supported>", "<not counted>"):
            val = low_val
        else:
            digits = val_str.replace(",", "")
            if not digits.isdigit():
                continue
            val = int(digits)

        base_event = _base_perf_event_name(event_name)
        if base_event == "cycles" and cycles is None:
            cycles = val
        elif base_event == "instructions" and instructions is None:
            instructions = val

    return {"cycles": cycles, "instructions": instructions}


def parse_qemu_trace_summary(text: str) -> dict[str, int]:
    """Summarize instruction/block counts from QEMU ``-d in_asm`` trace output."""
    tb_count = 0
    insn_lines = 0
    for line in text.splitlines():
        if _QEMU_TB_RE.match(line):
            tb_count += 1
        elif _QEMU_ASM_RE.match(line):
            insn_lines += 1
    return {"translated_blocks": tb_count, "traced_instruction_lines": insn_lines}


def _select_backend(
    mode: str,
    *,
    search_path: str | None,
) -> tuple[str | None, str | None, str | None]:
    """Return ``(backend_name, resolved_path, source_label)``."""
    empty_path = search_path is not None and search_path == ""
    perf_path = None if empty_path else shutil.which("perf", path=search_path)
    qemu_path = None if empty_path else shutil.which("qemu-riscv64", path=search_path)

    if mode == "native":
        if perf_path:
            return "perf", perf_path, "dynamic_native"
        return "perf", None, None
    if mode == "emulated":
        if qemu_path:
            return "qemu-riscv64", qemu_path, "dynamic_emulated"
        return "qemu-riscv64", None, None

    # Auto: prefer native `perf` on riscv Linux, else require QEMU (never mislabel host perf as dynamic_native).
    if platform.machine().lower() in ("riscv64", "riscv32") and perf_path:
        return "perf", perf_path, "dynamic_native"
    if qemu_path:
        return "qemu-riscv64", qemu_path, "dynamic_emulated"
    if platform.machine().lower() in ("riscv64", "riscv32"):
        return "perf/qemu-riscv64", None, None
    return "qemu-riscv64", None, None


def profile_binary(
    binary: str | Path,
    *,
    mode: str = "auto",
    target_args: Sequence[str] | None = None,
    search_path: str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Profile a binary with `perf stat` or `qemu-riscv64`, separated from static counts."""
    input_str = str(binary)
    bin_path = Path(binary)
    extra_args = list(target_args) if target_args else []

    if mode not in ("auto", "native", "emulated"):
        return build_envelope(
            command="runtime",
            input_path=input_str,
            status=STATUS_ERROR,
            data={"subcommand": "profile", "experimental": True},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="invalid_mode",
                    message=f"Unsupported profile mode '{mode}' (expected auto, native, or emulated).",
                )
            ],
        )

    if not bin_path.is_file():
        return build_envelope(
            command="runtime",
            input_path=input_str,
            status=STATUS_ERROR,
            data={"subcommand": "profile", "experimental": True},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="file_not_found",
                    message=f"Target binary does not exist: {bin_path}",
                )
            ],
        )

    backend_name, backend_path, source_label = _select_backend(mode, search_path=search_path)
    if backend_path is None or source_label is None:
        return build_envelope(
            command="runtime",
            input_path=input_str,
            status=STATUS_ERROR,
            data={
                "subcommand": "profile",
                "experimental": True,
                "status": "missing_tool",
                "dynamic": {"source": None, "available": False},
                "static": {"source": "static_disassembly", "available": False},
            },
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="missing_tool",
                    message=f"Required profiling tool '{backend_name}' was not found on PATH.",
                    hint="Install `linux-tools-generic` (perf) on native RISC-V Linux or `qemu-user` (qemu-riscv64).",
                )
            ],
        )

    tool_version = probe_tool_version(backend_path, timeout=5.0)
    resolved_bin = str(bin_path.resolve())
    trace_text = ""
    if backend_name == "perf":
        argv = [
            backend_path,
            "stat",
            "-x",
            ",",
            "-e",
            "cycles,instructions",
            "--",
            resolved_bin,
            *extra_args,
        ]
        start_ns = time.perf_counter_ns()
        res = run_tool(argv, timeout=timeout)
        elapsed_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000.0, 4)
    else:
        with tempfile.TemporaryDirectory(prefix="rvkit-qemu-trace-") as trace_dir:
            trace_path = Path(trace_dir) / "qemu.log"
            argv = [
                backend_path,
                "-D",
                str(trace_path),
                "-d",
                "in_asm",
                "--",
                resolved_bin,
                *extra_args,
            ]
            start_ns = time.perf_counter_ns()
            res = run_tool(argv, timeout=timeout)
            elapsed_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000.0, 4)
            if trace_path.is_file():
                trace_text = trace_path.read_text(encoding="utf-8", errors="replace")

    diagnostics: list[Diagnostic] = []
    fatal_error = bool(res.timed_out or res.error is not None)
    if not res.ok:
        if res.error:
            detail = res.error
        elif backend_name == "qemu-riscv64" and (
            "IN:" in res.stderr or _QEMU_ASM_RE.search(res.stderr)
        ):
            detail = f"exit code {res.returncode} (raw QEMU disassembly trace omitted; see dynamic metrics)"
        else:
            raw_err = " ".join(res.stderr.strip().splitlines())
            if len(raw_err) > 240:
                raw_err = raw_err[:237] + "..."
            detail = raw_err or f"exit code {res.returncode}"
        diagnostics.append(
            Diagnostic(
                level="error" if fatal_error else "warning",
                code="profiler_timeout" if res.timed_out else ("profiler_error" if fatal_error else "profiler_nonzero_exit"),
                message=f"'{backend_name}' {'failed' if fatal_error else 'returned non-zero status'}: {detail}",
            )
        )

    if backend_name == "perf":
        metrics = parse_perf_stat_output(res.stderr or res.stdout)
        caveat = "Dynamic hardware counters captured via perf stat; values vary with CPU scaling and system load."
    else:
        metrics = parse_qemu_trace_summary(trace_text)
        caveat = (
            "QEMU `-d in_asm` reports translated-block counts, NOT physical silicon "
            "instruction retirement or cycle counts."
        )

    isa_env = analyze_isa(bin_path, search_path=search_path)
    obs = (isa_env.get("data") or {}).get("observed_disassembly") or {}
    static_summary = {
        "source": "static_disassembly",
        "available": bool(obs.get("available")),
        "total_decoded_instructions": obs.get("total_decoded_instructions"),
        "unique_mnemonic_count": obs.get("unique_mnemonic_count"),
    }

    return build_envelope(
        command="runtime",
        input_path=input_str,
        status=STATUS_ERROR if fatal_error else STATUS_SUCCESS,
        data={
            "subcommand": "profile",
            "experimental": True,
            "status": "error" if fatal_error else "ok",
            "dynamic": {
                "source": source_label,
                "available": True,
                "tool": backend_name,
                "tool_path": backend_path,
                "tool_version": tool_version,
                "argv": argv,
                "returncode": res.returncode,
                "elapsed_ms": elapsed_ms,
                "metrics": metrics,
            },
            "static": static_summary,
            "caveats": [
                caveat,
                "Experimental feature: dynamic counts are strictly separate from static disassembly counts.",
            ],
        },
        diagnostics=diagnostics,
    )
