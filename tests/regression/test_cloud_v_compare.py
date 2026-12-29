"""Regression tests running `rvkit compare` on archived Cloud-V hardware reports."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
REPORTS_ROOT = REPO_ROOT / "docs" / "hardware" / "reports"
BANANA_PI_F3_DIR = REPORTS_ROOT / "banana-pi-f3" / "2026-12-28_153807Z_banana-pi-f3_riscv64"
VISIONFIVE2_DIR = (
    REPORTS_ROOT / "starfive-visionfive-2-v1.3b" / "2026-12-28_153805Z_starfive-visionfive-2-v1.3b_riscv64"
)


def _run_compare(baseline: Path, candidate: Path, *, fmt: str = "json") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "openrv", "compare", str(baseline), str(candidate), "--format", fmt],
        shell=False,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_regression_cloud_v_compare_bench_json_deterministic_and_warns() -> None:
    baseline = BANANA_PI_F3_DIR / "bench.json"
    candidate = VISIONFIVE2_DIR / "bench.json"
    assert baseline.is_file()
    assert candidate.is_file()

    run1 = _run_compare(baseline, candidate, fmt="json")
    run2 = _run_compare(baseline, candidate, fmt="json")

    assert run1.returncode == 0
    assert run2.returncode == 0
    assert run1.stderr == ""
    assert run1.stdout == run2.stdout

    payload = json.loads(run1.stdout)
    assert payload["schema_version"] == "1.0"
    assert payload["command"] == "compare"
    assert payload["status"] == "success"
    assert payload["data"]["report_command"] == "bench"
    assert payload["data"]["has_differences"] is True

    deltas = payload["data"]["diff"]["timing_deltas"]
    assert deltas["median_ms"] == {
        "baseline": 3.5087,
        "candidate": 1.9823,
        "delta": -1.5264,
        "percent_change": -43.5,
    }
    assert deltas["mean_ms"] == {
        "baseline": 3.5005,
        "candidate": 2.0128,
        "delta": -1.4877,
        "percent_change": -42.5,
    }

    env_changes = payload["data"]["diff"]["environment_changes"]
    assert env_changes == [
        {"field": "kernel", "baseline": "6.6.63", "candidate": "7.0.0-31-generic"},
        {"field": "cpu_model", "baseline": "Spacemit(R) X60", "candidate": "sifive,u74-mc"},
    ]

    warnings = [d for d in payload["diagnostics"] if d["level"] == "warning"]
    assert len(warnings) == 1
    assert warnings[0]["code"] == "environment_mismatch"
    assert "kernel" in warnings[0]["message"]
    assert "cpu_model" in warnings[0]["message"]


def test_regression_cloud_v_compare_bench_text_shows_env_warnings() -> None:
    run = _run_compare(BANANA_PI_F3_DIR / "bench.json", VISIONFIVE2_DIR / "bench.json", fmt="text")
    assert run.returncode == 0
    assert run.stderr == ""
    assert "Timing Deltas (ms):" in run.stdout
    assert "Spacemit(R) X60" in run.stdout
    assert "sifive,u74-mc" in run.stdout
    assert "environment_mismatch" in run.stdout


def test_regression_cloud_v_compare_inspect_and_isa_have_parity() -> None:
    for filename, expected_cmd in (("inspect.json", "inspect"), ("isa.json", "isa")):
        run = _run_compare(BANANA_PI_F3_DIR / filename, VISIONFIVE2_DIR / filename, fmt="json")
        assert run.returncode == 0
        assert run.stderr == ""
        payload = json.loads(run.stdout)
        assert payload["schema_version"] == "1.0"
        assert payload["command"] == "compare"
        assert payload["status"] == "success"
        assert payload["data"]["report_command"] == expected_cmd
        assert payload["data"]["has_differences"] is False
        assert payload["diagnostics"] == []
