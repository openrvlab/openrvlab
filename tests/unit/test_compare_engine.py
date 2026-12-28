"""Unit tests for openrv.compare.engine."""

import json
from pathlib import Path

from openrv.binary.inspector import inspect_elf
from openrv.compare.engine import compare_reports, load_report
from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS
from openrv.isa.analyzer import analyze_isa

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _write_json(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_compare_inspect_identical_reports_has_no_differences(tmp_path: Path) -> None:
    report = inspect_elf(FIXTURES / "rv64gc.elf")
    p1 = _write_json(tmp_path / "a.json", report)
    p2 = _write_json(tmp_path / "b.json", report)

    env = compare_reports(p1, p2)
    assert env["schema_version"] == "1.0"
    assert env["command"] == "compare"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["report_command"] == "inspect"
    assert env["data"]["has_differences"] is False
    assert env["data"]["diff"]["header_changes"] == []
    assert env["data"]["diff"]["section_diff"] == {"added": [], "removed": [], "resized": []}


def test_compare_inspect_rv64gc_vs_rv64gcv(tmp_path: Path) -> None:
    p1 = _write_json(tmp_path / "gc.json", inspect_elf(FIXTURES / "rv64gc.elf"))
    p2 = _write_json(tmp_path / "gcv.json", inspect_elf(FIXTURES / "rv64gcv.elf"))

    env = compare_reports(p1, p2)
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["has_differences"] is True
    assert env["data"]["diff"]["size_deltas"]["file_size_bytes"]["delta"] != 0
    assert "performance" in env["data"]["disclaimer"]


def test_compare_isa_rv64gc_vs_rv64gcv(tmp_path: Path) -> None:
    p1 = _write_json(tmp_path / "isa_gc.json", analyze_isa(FIXTURES / "rv64gc.elf"))
    p2 = _write_json(tmp_path / "isa_gcv.json", analyze_isa(FIXTURES / "rv64gcv.elf"))

    env = compare_reports(p1, p2)
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["report_command"] == "isa"
    assert env["data"]["has_differences"] is True

    decl = env["data"]["diff"]["declared_diff"]
    assert "v" in decl["extensions"]["added"]
    assert "zve64d" in decl["vector_attributes"]["added_zve"]
    assert "zvl128b" in decl["vector_attributes"]["added_zvl"]

    obs = env["data"]["diff"]["observed_diff"]
    assert "V" in obs["extension_hints"]["added"]
    assert obs["vector_summary_diff"]["delta"] == 5
    assert "vsetvli" in obs["vector_summary_diff"]["added_mnemonics"]


def test_compare_command_mismatch_returns_error(tmp_path: Path) -> None:
    p1 = _write_json(tmp_path / "inspect.json", inspect_elf(FIXTURES / "rv64gc.elf"))
    p2 = _write_json(tmp_path / "isa.json", analyze_isa(FIXTURES / "rv64gc.elf"))

    env = compare_reports(p1, p2)
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "command_mismatch"


def test_load_report_errors(tmp_path: Path) -> None:
    _, err_missing = load_report(tmp_path / "missing.json")
    assert err_missing is not None and err_missing.code == "file_not_found"

    bad = tmp_path / "bad.json"
    bad.write_text("{oops", encoding="utf-8")
    _, err_json = load_report(bad)
    assert err_json is not None and err_json.code == "invalid_json"

    wrong_schema = _write_json(tmp_path / "v2.json", {"schema_version": "2.0", "command": "inspect", "data": {}})
    _, err_schema = load_report(wrong_schema)
    assert err_schema is not None and err_schema.code == "unsupported_schema_version"

    wrong_cmd = _write_json(tmp_path / "val.json", {"schema_version": "1.0", "command": "validate", "data": {}})
    _, err_cmd = load_report(wrong_cmd)
    assert err_cmd is not None and err_cmd.code == "unsupported_command"


def _make_bench_report(
    *,
    median_ms: float = 10.0,
    mean_ms: float = 10.0,
    min_ms: float = 9.0,
    max_ms: float = 11.0,
    stdev_ms: float | None = 1.0,
    arch: str = "x86_64",
    execution_mode: str = "native",
    runner: str | None = None,
    warmup: int = 1,
    runs: int = 5,
    all_succeeded: bool = True,
) -> dict:
    return {
        "schema_version": "1.0",
        "openrv_version": "0.2.0",
        "command": "bench",
        "input": {"path": "./workload"},
        "status": "success" if all_succeeded else "validation_failed",
        "data": {
            "environment": {
                "os": "Linux",
                "kernel": "7.0",
                "arch": arch,
                "cpu_model": "Test CPU",
                "runner": runner,
                "execution_mode": execution_mode,
            },
            "config": {"warmup": warmup, "runs": runs, "timeout_seconds": 30.0},
            "stats": {
                "min_ms": min_ms,
                "median_ms": median_ms,
                "mean_ms": mean_ms,
                "max_ms": max_ms,
                "stdev_ms": stdev_ms,
            },
            "all_runs_succeeded": all_succeeded,
        },
        "diagnostics": [],
    }


def test_compare_bench_identical_reports(tmp_path: Path) -> None:
    report = _make_bench_report()
    p1 = _write_json(tmp_path / "b1.json", report)
    p2 = _write_json(tmp_path / "b2.json", report)
    env = compare_reports(p1, p2)
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["report_command"] == "bench"
    assert env["data"]["has_differences"] is False
    assert env["diagnostics"] == []


def test_compare_bench_timing_deltas_and_zero_baseline_safety(tmp_path: Path) -> None:
    p1 = _write_json(
        tmp_path / "b1.json",
        _make_bench_report(min_ms=0.0, median_ms=10.0, mean_ms=10.0, max_ms=20.0, stdev_ms=2.0),
    )
    p2 = _write_json(
        tmp_path / "b2.json",
        _make_bench_report(min_ms=5.0, median_ms=12.5, mean_ms=12.0, max_ms=25.0, stdev_ms=1.5),
    )
    env = compare_reports(p1, p2)
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["has_differences"] is True
    deltas = env["data"]["diff"]["timing_deltas"]
    assert deltas["median_ms"]["delta"] == 2.5
    assert deltas["median_ms"]["percent_change"] == 25.0
    assert deltas["min_ms"]["delta"] == 5.0
    assert deltas["min_ms"]["percent_change"] is None  # zero baseline safe


def test_compare_bench_warns_on_env_and_execution_mode_mismatch(tmp_path: Path) -> None:
    p1 = _write_json(
        tmp_path / "native.json",
        _make_bench_report(arch="riscv64", execution_mode="native", runner=None, runs=5),
    )
    p2 = _write_json(
        tmp_path / "emu.json",
        _make_bench_report(
            arch="x86_64",
            execution_mode="emulated",
            runner="qemu-riscv64",
            runs=3,
            all_succeeded=False,
        ),
    )
    env = compare_reports(p1, p2)
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["has_differences"] is True
    codes = {d["code"] for d in env["diagnostics"]}
    assert "execution_mode_mismatch" in codes
    assert "environment_mismatch" in codes
    assert "run_config_mismatch" in codes
    assert "bench_incomplete_runs" in codes


def test_compare_bench_vs_inspect_mismatch_errors(tmp_path: Path) -> None:
    p1 = _write_json(tmp_path / "bench.json", _make_bench_report())
    p2 = _write_json(tmp_path / "inspect.json", inspect_elf(FIXTURES / "rv64gc.elf"))
    env = compare_reports(p1, p2)
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "command_mismatch"
