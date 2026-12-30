"""Unit and CLI tests for `--format summary` on `rvkit validate` and `rvkit compare`."""

from __future__ import annotations

from pathlib import Path

import pytest

from openrv.binary.inspector import inspect_elf
from openrv.cli.main import main
from openrv.compare.engine import compare_reports
from openrv.core.models import EXIT_SUCCESS, EXIT_VALIDATION_FAILED
from openrv.isa.analyzer import analyze_isa
from openrv.reporting.json_formatter import format_json
from openrv.reporting.summary_formatter import format_summary
from openrv.validation.validator import validate_elf

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES = REPO_ROOT / "tests" / "fixtures"
CLOUD_V_REPORTS = REPO_ROOT / "docs" / "hardware" / "reports"
BANANA_BENCH = CLOUD_V_REPORTS / "banana-pi-f3" / "2026-12-28_153807Z_banana-pi-f3_riscv64" / "bench.json"
VF2_BENCH = (
    CLOUD_V_REPORTS / "starfive-visionfive-2-v1.3b" / "2026-12-28_153805Z_starfive-visionfive-2-v1.3b_riscv64" / "bench.json"
)


def test_format_summary_validate_pass_and_fail() -> None:
    md_pass = format_summary(validate_elf(FIXTURES / "rv64gc.elf", "rv64gc"))
    assert "### `rvkit validate` — PASS" in md_pass
    assert "| Total | Pass | Fail | Unknown | Not Checked |" in md_pass
    assert "| `rv64gc`" in md_pass or "`rv64gc`" in md_pass
    assert "physical CPU" in md_pass
    assert "\x1b[" not in md_pass

    md_fail = format_summary(validate_elf(FIXTURES / "rv64gc.elf", "rv32imac"))
    assert "### `rvkit validate` — FAIL" in md_fail
    assert "| Rule | Status | Evidence |" in md_fail
    assert "`elf.class`" in md_fail
    assert "`fail`" in md_fail


def test_format_summary_compare_inspect_isa_and_bench(tmp_path: Path) -> None:
    ins_a = tmp_path / "ins_a.json"
    ins_b = tmp_path / "ins_b.json"
    ins_a.write_text(format_json(inspect_elf(FIXTURES / "rv64gc.elf")), encoding="utf-8")
    ins_b.write_text(format_json(inspect_elf(FIXTURES / "rv64gcv.elf")), encoding="utf-8")
    md_ins = format_summary(compare_reports(ins_a, ins_b))
    assert "### `rvkit compare` (inspect) — DIFFERENCES FOUND" in md_ins
    assert "| Metric | Baseline | Candidate | Delta |" in md_ins
    assert "File size (bytes)" in md_ins
    assert "| Symbols |" in md_ins
    assert "| Relocations |" in md_ins

    isa_a = tmp_path / "isa_a.json"
    isa_b = tmp_path / "isa_b.json"
    isa_a.write_text(format_json(analyze_isa(FIXTURES / "rv64gc.elf")), encoding="utf-8")
    isa_b.write_text(format_json(analyze_isa(FIXTURES / "rv64gcv.elf")), encoding="utf-8")
    md_isa = format_summary(compare_reports(isa_a, isa_b))
    assert "### `rvkit compare` (isa) — DIFFERENCES FOUND" in md_isa
    assert "| Declared extensions |" in md_isa
    assert "RVV observed instructions:" in md_isa

    md_bench = format_summary(compare_reports(BANANA_BENCH, VF2_BENCH))
    assert "### `rvkit compare` (bench) — DIFFERENCES FOUND" in md_bench
    assert "| `median_ms` |" in md_bench
    assert "Spacemit(R) X60" in md_bench
    assert "environment_mismatch" in md_bench


def test_cli_validate_and_compare_format_summary(capsys: pytest.CaptureFixture[str]) -> None:
    code_ok = main(["validate", str(FIXTURES / "rv64gc.elf"), "--profile", "rv64gc", "--format", "summary"])
    out_ok = capsys.readouterr().out
    assert code_ok == EXIT_SUCCESS
    assert "### `rvkit validate` — PASS" in out_ok

    code_fail = main(["validate", str(FIXTURES / "rv64gc.elf"), "--profile", "rv32imac", "--format", "summary"])
    out_fail = capsys.readouterr().out
    assert code_fail == EXIT_VALIDATION_FAILED
    assert "### `rvkit validate` — FAIL" in out_fail

    code_cmp = main(["compare", str(BANANA_BENCH), str(VF2_BENCH), "--format", "summary"])
    out_cmp = capsys.readouterr().out
    assert code_cmp == EXIT_SUCCESS
    assert "### `rvkit compare` (bench) — DIFFERENCES FOUND" in out_cmp


def test_cli_validate_list_profiles_summary(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["validate", "--list-profiles", "--format", "summary"])
    out = capsys.readouterr().out
    assert code == EXIT_SUCCESS
    assert "### `rvkit validate --list-profiles`" in out
    assert "| `banana-pi-f3` |" in out
    assert "| `visionfive2` |" in out
    assert "| `rva23-baseline` |" in out


def test_format_summary_rejects_unsupported_command() -> None:
    with pytest.raises(ValueError, match="Summary format is only supported"):
        format_summary({"command": "inspect", "data": {}})
