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
