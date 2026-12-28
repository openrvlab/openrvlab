"""Unit tests for openrv.cli.main argument handling and exit codes."""

import json
from pathlib import Path

import pytest

from openrv.cli.main import main
from openrv.core.models import EXIT_ERROR, EXIT_SUCCESS, EXIT_VALIDATION_FAILED

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--version"])
    captured = capsys.readouterr()
    assert code == EXIT_SUCCESS
    assert captured.out.strip() == "0.1.0"


def test_cli_help(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--help"])
    captured = capsys.readouterr()
    assert code == EXIT_SUCCESS
    assert "usage: rvkit" in captured.out
    for token in ("inspect", "isa", "validate", "compare", "rv64gc", "rv32imac", "rv64gcv", "rv64gc_zba_zbb"):
        assert token in captured.out


def test_cli_inspect_json_exit_zero(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["inspect", str(FIXTURES / "rv64gc.elf"), "--format", "json"])
    captured = capsys.readouterr()
    assert code == EXIT_SUCCESS
    payload = json.loads(captured.out)
    assert payload["schema_version"] == "1.0"
    assert payload["status"] == "success"
    assert payload["command"] == "inspect"


def test_cli_isa_text_exit_zero(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["isa", str(FIXTURES / "rv64gc.elf")])
    captured = capsys.readouterr()
    assert code == EXIT_SUCCESS
    assert "Declared ELF RISC-V Architecture Attributes" in captured.out
    assert "Statically Observed Disassembly Usage" in captured.out


def test_cli_validate_pass_exit_zero(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["validate", str(FIXTURES / "rv64gc.elf"), "--profile", "rv64gc"])
    captured = capsys.readouterr()
    assert code == EXIT_SUCCESS
    assert "Result: PASS" in captured.out


def test_cli_validate_fail_exit_one(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(
        ["validate", str(FIXTURES / "rv64gc.elf"), "--profile", "rv32imac", "--format", "json"]
    )
    captured = capsys.readouterr()
    assert code == EXIT_VALIDATION_FAILED
    payload = json.loads(captured.out)
    assert payload["status"] == "validation_failed"
    assert payload["data"]["result"] == "fail"


def test_cli_missing_file_exit_two(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    code = main(["inspect", str(tmp_path / "missing.elf"), "--format", "json"])
    captured = capsys.readouterr()
    assert code == EXIT_ERROR
    payload = json.loads(captured.out)
    assert payload["status"] == "error"
    assert payload["diagnostics"][0]["code"] == "file_not_found"


def test_cli_invalid_argument_exit_two() -> None:
    assert main(["nonexistent-cmd"]) == EXIT_ERROR
