"""Unit tests for openrv.bench.runner."""

import stat
import sys
from pathlib import Path

from openrv.bench.runner import (
    collect_environment,
    compute_stats,
    detect_execution_mode,
    run_bench,
)
from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, STATUS_VALIDATION_FAILED


def _make_script(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_detect_execution_mode() -> None:
    assert detect_execution_mode(None) == "native"
    assert detect_execution_mode("") == "native"
    assert detect_execution_mode("qemu-riscv64") == "emulated"
    assert detect_execution_mode("/usr/bin/qemu-riscv64 -L /usr/riscv64-linux-gnu") == "emulated"
    assert detect_execution_mode("spike pk") == "emulated"
    assert detect_execution_mode(sys.executable) == "native"


def test_compute_stats_multiple_and_single() -> None:
    stats = compute_stats([10.0, 20.0, 30.0])
    assert stats["min_ms"] == 10.0
    assert stats["median_ms"] == 20.0
    assert stats["mean_ms"] == 20.0
    assert stats["max_ms"] == 30.0
    assert stats["stdev_ms"] == 10.0

    single = compute_stats([5.5])
    assert single["min_ms"] == 5.5
    assert single["stdev_ms"] is None

    empty = compute_stats([])
    assert empty["mean_ms"] is None


def test_collect_environment_fields() -> None:
    env = collect_environment(runner=None)
    assert env["os"] is not None
    assert env["kernel"] is not None
    assert env["arch"] is not None
    assert env["execution_mode"] == "native"
    assert env["runner"] is None


def test_run_bench_success_and_passthrough_args(tmp_path: Path) -> None:
    script = _make_script(
        tmp_path / "ok.py",
        "import sys; sys.stdout.write('hi:' + ':'.join(sys.argv[1:]))",
    )
    env = run_bench(script, warmup=1, runs=3, target_args=["a", "b"])
    assert env["schema_version"] == "1.0"
    assert env["command"] == "bench"
    assert env["status"] == STATUS_SUCCESS
    data = env["data"]
    assert data["all_runs_succeeded"] is True
    assert len(data["samples"]) == 3
    assert data["samples"][0]["stdout_bytes"] == len(b"hi:a:b")
    assert data["stats"]["min_ms"] is not None
    assert data["stats"]["stdev_ms"] is not None
    assert data["environment"]["execution_mode"] == "native"


def test_run_bench_emulated_runner_emits_caveat(tmp_path: Path) -> None:
    # Use a fake executable named qemu-fake to verify emulation detection and caveat.
    fake_emu = tmp_path / "qemu-fake"
    fake_emu.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    fake_emu.chmod(fake_emu.stat().st_mode | stat.S_IXUSR)

    target = tmp_path / "dummy.bin"
    target.write_bytes(b"dummy")

    env = run_bench(target, warmup=0, runs=2, runner=str(fake_emu))
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["environment"]["execution_mode"] == "emulated"
    assert any(d["code"] == "emulated_execution" for d in env["diagnostics"])
    assert any("emulator" in c.lower() for c in env["data"]["caveats"])


def test_run_bench_nonzero_exit_returns_validation_failed(tmp_path: Path) -> None:
    script = _make_script(tmp_path / "fail.py", "import sys; sys.exit(4)")
    env = run_bench(script, warmup=0, runs=2)
    assert env["status"] == STATUS_VALIDATION_FAILED
    assert env["data"]["all_runs_succeeded"] is False
    assert any(d["code"] == "nonzero_exit" for d in env["diagnostics"])


def test_run_bench_error_cases(tmp_path: Path) -> None:
    missing = run_bench(tmp_path / "nope.bin")
    assert missing["status"] == STATUS_ERROR
    assert missing["diagnostics"][0]["code"] == "file_not_found"

    script = _make_script(tmp_path / "ok.py", "pass")
    assert run_bench(script, warmup=-1)["status"] == STATUS_ERROR
    assert run_bench(script, runs=0)["status"] == STATUS_ERROR
    assert run_bench(script, timeout=0)["status"] == STATUS_ERROR

    bad_runner = run_bench(script, runner="no-such-runner-openrv-xyz")
    assert bad_runner["status"] == STATUS_ERROR
    assert bad_runner["diagnostics"][0]["code"] == "runner_not_found"

    slow = _make_script(tmp_path / "slow.py", "import time; time.sleep(5)")
    timed = run_bench(slow, warmup=0, runs=1, timeout=0.1)
    assert timed["status"] == STATUS_ERROR
    assert timed["diagnostics"][0]["code"] == "timeout"
