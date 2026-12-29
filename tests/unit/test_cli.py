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
    assert captured.out.strip() == "0.5.0"


def test_cli_help(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--help"])
    captured = capsys.readouterr()
    assert code == EXIT_SUCCESS
    assert "usage: rvkit" in captured.out
    for token in ("inspect", "isa", "validate", "compare", "bench", "rv64gc", "rv32imac", "rv64gcv", "rv64gc_zba_zbb"):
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


def test_cli_validate_list_profiles_text_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    code_text = main(["validate", "--list-profiles"])
    out_text = capsys.readouterr().out
    assert code_text == EXIT_SUCCESS
    for name in (
        "banana-pi-f3",
        "orange-pi-rv2",
        "qemu-riscv64-virt",
        "rv32imac",
        "rv64gc",
        "rv64gc_zba_zbb",
        "rv64gcv",
        "rva23-baseline",
        "visionfive2",
    ):
        assert name in out_text

    code_json = main(["validate", "--list-profiles", "--format", "json"])
    out_json = capsys.readouterr().out
    assert code_json == EXIT_SUCCESS
    payload = json.loads(out_json)
    assert payload["schema_version"] == "1.0"
    assert payload["command"] == "validate"
    assert payload["input"] == {"path": None}
    assert payload["status"] == "success"
    names = {p["name"] for p in payload["data"]["profiles"]}
    assert {
        "banana-pi-f3",
        "orange-pi-rv2",
        "qemu-riscv64-virt",
        "rv64gc",
        "rv64gcv",
        "rv64gc_zba_zbb",
        "rv32imac",
        "rva23-baseline",
        "visionfive2",
    }.issubset(names)


def test_cli_validate_requires_file_and_profile_without_list_flag() -> None:
    assert main(["validate"]) == EXIT_ERROR
    assert main(["validate", str(FIXTURES / "rv64gc.elf")]) == EXIT_ERROR
    assert main(["validate", "--profile", "rv64gc"]) == EXIT_ERROR


def test_cli_bench_json_and_invalid_args(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    import stat
    import sys

    script = tmp_path / "noop.py"
    script.write_text(f"#!{sys.executable}\nprint('ok')\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)

    code = main(["bench", str(script), "--warmup", "0", "--runs", "2", "--format", "json"])
    out = capsys.readouterr().out
    assert code == EXIT_SUCCESS
    payload = json.loads(out)
    assert payload["command"] == "bench"
    assert payload["status"] == "success"
    assert len(payload["data"]["samples"]) == 2

    assert main(["bench", str(script), "--runs", "0"]) == EXIT_ERROR


def test_cli_validate_strict_exit_codes(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # All pass with --strict -> exit 0
    code_pass = main(["validate", str(FIXTURES / "rv64gc.elf"), "--profile", "rv64gc", "--strict"])
    capsys.readouterr()
    assert code_pass == EXIT_SUCCESS

    # Unknown rules without --strict -> exit 0; with --strict -> exit 1
    from openrv.core.models import BackendTool
    from openrv.core.runner import CommandResult

    fake_readelf = BackendTool(role="readelf", name="readelf", path="/bin/readelf", flavor="gnu", version="2.46")
    fake_objdump = BackendTool(role="objdump", name="objdump", path="/bin/objdump", flavor="gnu", version="2.46")

    def fake_discover(role, search_path=None):
        return fake_readelf if role == "readelf" else fake_objdump

    def fake_run(args, timeout=30.0):
        if "-h" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout=(
                    "ELF Header:\n"
                    "  Class:                             ELF64\n"
                    "  Data:                              2's complement, little endian\n"
                    "  Machine:                           RISC-V\n"
                    "  Flags:                             0x5, RVC, double-float ABI\n"
                ),
                stderr="",
            )
        if "-A" in args:
            return CommandResult(command=list(args), returncode=0, stdout="", stderr="")
        return CommandResult(command=list(args), returncode=0, stdout="   1000:\t8082\tret\n", stderr="")

    monkeypatch.setattr("openrv.validation.validator.discover_tool", fake_discover)
    monkeypatch.setattr("openrv.validation.validator.run_tool", fake_run)

    code_non_strict = main(["validate", str(FIXTURES / "rv64gc.elf"), "--profile", "rv64gc", "--format", "json"])
    payload_non_strict = json.loads(capsys.readouterr().out)
    assert code_non_strict == EXIT_SUCCESS
    assert payload_non_strict["data"]["summary"]["unknown"] > 0

    code_strict = main(
        ["validate", str(FIXTURES / "rv64gc.elf"), "--profile", "rv64gc", "--strict", "--format", "summary"]
    )
    out_strict = capsys.readouterr().out
    assert code_strict == EXIT_VALIDATION_FAILED
    assert "### `rvkit validate` — FAIL (strict)" in out_strict
