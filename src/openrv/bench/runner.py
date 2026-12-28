"""Safe benchmark runner using argument arrays and monotonic wall-clock timing."""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import statistics
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from openrv.core.models import (
    STATUS_ERROR,
    STATUS_SUCCESS,
    STATUS_VALIDATION_FAILED,
    Diagnostic,
    build_envelope,
)
from openrv.core.tools import probe_tool_version

EMULATOR_TOKENS = ("qemu", "spike", "gem5", "whisper")

NOISE_CAVEAT = (
    "Wall-clock timing varies with CPU frequency scaling, thermal state, background load, "
    "caches, and memory pressure. Do not draw performance conclusions from noisy single runs."
)
EMULATION_CAVEAT = (
    "Executed under an emulator (not physical RISC-V silicon). Emulated timing reflects "
    "host translation overhead and does not represent native hardware performance."
)


def detect_execution_mode(runner: str | None) -> str:
    """Classify execution mode as ``'emulated'`` or ``'native'`` from the runner command."""
    if not runner or not runner.strip():
        return "native"
    try:
        tokens = shlex.split(runner)
    except ValueError:
        tokens = runner.split()
    if not tokens:
        return "native"
    exe_name = Path(tokens[0]).name.lower()
    if any(tok in exe_name for tok in EMULATOR_TOKENS):
        return "emulated"
    return "native"


def read_cpu_model() -> str | None:
    """Read host CPU model conservatively from ``/proc/cpuinfo`` or ``platform.processor()``."""
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        try:
            for line in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
                if ":" not in line:
                    continue
                key, value = line.split(":", 1)
                key_low = key.strip().lower()
                val = value.strip()
                if key_low in ("model name", "uarch") and val and val != "-":
                    return val
        except OSError:
            pass
    proc = platform.processor().strip()
    return proc if proc else None


def collect_environment(
    *,
    runner: str | None = None,
    runner_executable: str | None = None,
) -> dict[str, Any]:
    """Capture host and execution-mode metadata without inventing unknown values."""
    runner_version = probe_tool_version(runner_executable) if runner_executable else None
    return {
        "os": platform.system() or None,
        "kernel": platform.release() or None,
        "arch": platform.machine() or None,
        "cpu_model": read_cpu_model(),
        "python_version": platform.python_version(),
        "runner": runner if runner else None,
        "runner_version": runner_version,
        "execution_mode": detect_execution_mode(runner),
    }


def compute_stats(samples_ms: Sequence[float]) -> dict[str, float | None]:
    """Compute deterministic timing summary statistics in milliseconds."""
    if not samples_ms:
        return {
            "min_ms": None,
            "median_ms": None,
            "mean_ms": None,
            "max_ms": None,
            "stdev_ms": None,
        }
    stdev = statistics.stdev(samples_ms) if len(samples_ms) >= 2 else None
    return {
        "min_ms": round(min(samples_ms), 4),
        "median_ms": round(statistics.median(samples_ms), 4),
        "mean_ms": round(statistics.fmean(samples_ms), 4),
        "max_ms": round(max(samples_ms), 4),
        "stdev_ms": round(stdev, 4) if stdev is not None else None,
    }


def _run_once(argv: list[str], timeout: float) -> tuple[dict[str, Any] | None, Diagnostic | None]:
    """Execute one workload invocation safely via argument array and time it."""
    start_ns = time.perf_counter_ns()
    try:
        completed = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=False,
            timeout=timeout,
        )
        elapsed_ms = (time.perf_counter_ns() - start_ns) / 1_000_000.0
        return {
            "elapsed_ms": round(elapsed_ms, 4),
            "returncode": completed.returncode,
            "stdout_bytes": len(completed.stdout or b""),
            "stderr_bytes": len(completed.stderr or b""),
        }, None
    except subprocess.TimeoutExpired:
        return None, Diagnostic(
            level="error",
            code="timeout",
            message=f"Workload timed out after {timeout}s.",
            hint="Increase --timeout or verify the workload terminates cleanly.",
        )
    except FileNotFoundError:
        return None, Diagnostic(
            level="error",
            code="file_not_found",
            message=f"Executable not found: {argv[0]}",
        )
    except PermissionError:
        return None, Diagnostic(
            level="error",
            code="permission_denied",
            message=f"Permission denied executing: {argv[0]}",
            hint="Ensure the target binary has execute permissions or specify --runner.",
        )
    except OSError as exc:
        return None, Diagnostic(
            level="error",
            code="exec_error",
            message=f"Failed to execute {argv[0]}: {exc.strerror or exc}",
        )


def run_bench(
    target: str | Path,
    *,
    warmup: int = 1,
    runs: int = 5,
    runner: str | None = None,
    target_args: Sequence[str] | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Benchmark ``target`` with warmups, summary stats, and environment metadata."""
    target_str = str(target)
    diagnostics: list[Diagnostic] = []

    if warmup < 0:
        return build_envelope(
            command="bench",
            input_path=target_str,
            status=STATUS_ERROR,
            data={},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="invalid_argument",
                    message=f"--warmup must be >= 0 (got {warmup}).",
                )
            ],
        )

    if runs < 1:
        return build_envelope(
            command="bench",
            input_path=target_str,
            status=STATUS_ERROR,
            data={},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="invalid_argument",
                    message=f"--runs must be >= 1 (got {runs}).",
                )
            ],
        )

    if timeout <= 0:
        return build_envelope(
            command="bench",
            input_path=target_str,
            status=STATUS_ERROR,
            data={},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="invalid_argument",
                    message=f"--timeout must be > 0 (got {timeout}).",
                )
            ],
        )

    target_path = Path(target)
    if not target_path.exists():
        return build_envelope(
            command="bench",
            input_path=target_str,
            status=STATUS_ERROR,
            data={},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="file_not_found",
                    message=f"Benchmark target does not exist: {target_path}",
                )
            ],
        )
    if not target_path.is_file():
        return build_envelope(
            command="bench",
            input_path=target_str,
            status=STATUS_ERROR,
            data={},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="not_a_file",
                    message=f"Benchmark target is not a regular file: {target_path}",
                )
            ],
        )

    runner_argv: list[str] = []
    runner_exe_path: str | None = None
    if runner is not None and runner.strip():
        try:
            runner_argv = shlex.split(runner)
        except ValueError as exc:
            return build_envelope(
                command="bench",
                input_path=target_str,
                status=STATUS_ERROR,
                data={},
                diagnostics=[
                    Diagnostic(
                        level="error",
                        code="invalid_argument",
                        message=f"Invalid --runner command syntax: {exc}",
                    )
                ],
            )
        resolved = shutil.which(runner_argv[0])
        if resolved is None:
            return build_envelope(
                command="bench",
                input_path=target_str,
                status=STATUS_ERROR,
                data={},
                diagnostics=[
                    Diagnostic(
                        level="error",
                        code="runner_not_found",
                        message=f"Runner executable not found on PATH: {runner_argv[0]}",
                        hint="Install the requested runner (e.g. `qemu-user` for `qemu-riscv64`) or check PATH.",
                    )
                ],
            )
        runner_exe_path = resolved
        runner_argv[0] = resolved
    elif not os.access(target_path, os.X_OK):
        return build_envelope(
            command="bench",
            input_path=target_str,
            status=STATUS_ERROR,
            data={},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="permission_denied",
                    message=f"Benchmark target is not executable: {target_path}",
                    hint="Set executable permission (`chmod +x`) or pass an explicit `--runner`.",
                )
            ],
        )

    extra_args = list(target_args) if target_args else []
    argv = [*runner_argv, str(target_path), *extra_args]
    env_info = collect_environment(runner=runner if runner and runner.strip() else None, runner_executable=runner_exe_path)

    caveats = [NOISE_CAVEAT]
    if env_info["execution_mode"] == "emulated":
        caveats.append(EMULATION_CAVEAT)
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="emulated_execution",
                message="Benchmark ran under an emulator; timings do not reflect native silicon performance.",
            )
        )

    # Warm-up runs (unmeasured in summary stats)
    for idx in range(1, warmup + 1):
        res, err = _run_once(argv, timeout=timeout)
        if err is not None or res is None:
            diagnostics.append(err or Diagnostic(level="error", code="exec_error", message="Warmup execution failed."))
            return build_envelope(
                command="bench",
                input_path=target_str,
                status=STATUS_ERROR,
                data={"environment": env_info, "config": {"warmup": warmup, "runs": runs, "timeout_seconds": timeout}},
                diagnostics=diagnostics,
            )
        if res["returncode"] != 0:
            diagnostics.append(
                Diagnostic(
                    level="error",
                    code="nonzero_exit",
                    message=f"Warmup run {idx} exited with non-zero status {res['returncode']}.",
                )
            )
            return build_envelope(
                command="bench",
                input_path=target_str,
                status=STATUS_VALIDATION_FAILED,
                data={
                    "environment": env_info,
                    "config": {
                        "warmup": warmup,
                        "runs": runs,
                        "timeout_seconds": timeout,
                        "target_args": extra_args,
                    },
                    "stats": compute_stats([]),
                    "samples": [],
                    "all_runs_succeeded": False,
                    "caveats": caveats,
                },
                diagnostics=diagnostics,
            )

    # Measured runs
    samples: list[dict[str, Any]] = []
    timings_ms: list[float] = []
    nonzero_count = 0

    for idx in range(1, runs + 1):
        res, err = _run_once(argv, timeout=timeout)
        if err is not None or res is None:
            diagnostics.append(err or Diagnostic(level="error", code="exec_error", message="Measured run failed."))
            return build_envelope(
                command="bench",
                input_path=target_str,
                status=STATUS_ERROR,
                data={
                    "environment": env_info,
                    "config": {"warmup": warmup, "runs": runs, "timeout_seconds": timeout},
                    "samples": samples,
                },
                diagnostics=diagnostics,
            )
        sample = {"run": idx, **res}
        samples.append(sample)
        timings_ms.append(res["elapsed_ms"])
        if res["returncode"] != 0:
            nonzero_count += 1

    if nonzero_count > 0:
        diagnostics.append(
            Diagnostic(
                level="error",
                code="nonzero_exit",
                message=f"{nonzero_count} of {runs} measured run(s) exited with non-zero status.",
            )
        )

    status = STATUS_VALIDATION_FAILED if nonzero_count > 0 else STATUS_SUCCESS

    return build_envelope(
        command="bench",
        input_path=target_str,
        status=status,
        data={
            "environment": env_info,
            "config": {
                "warmup": warmup,
                "runs": runs,
                "timeout_seconds": timeout,
                "target_args": extra_args,
            },
            "stats": compute_stats(timings_ms),
            "samples": samples,
            "all_runs_succeeded": nonzero_count == 0,
            "caveats": caveats,
        },
        diagnostics=diagnostics,
    )
