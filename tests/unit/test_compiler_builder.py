"""Unit and CLI tests for `rvkit build` and the interactive curses wizard guard."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from openrv.cli.main import main
from openrv.compiler.builder import (
    build_with_profile,
    preview_build_command,
    run_interactive_build,
    source_defines_custom_start,
)
from openrv.core.models import EXIT_ERROR, EXIT_SUCCESS, EXIT_VALIDATION_FAILED, STATUS_ERROR, STATUS_SUCCESS
from openrv.validation.loader import load_profile

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.mark.parametrize(
    "profile_name,toolchain,expected_tokens",
    [
        (
            "banana-pi-f3",
            "gcc",
            ["-march=rv64imafdcv_zba_zbb_zicsr_zifencei", "-mabi=lp64d", "-O2"],
        ),
        (
            "visionfive2",
            "gcc",
            ["-march=rv64imafdc_zba_zbb_zicsr_zifencei", "-mabi=lp64d", "-O2"],
        ),
        (
            "esp32-c6",
            "gcc",
            ["-march=rv32imac", "-mabi=ilp32", "-O2"],
        ),
        (
            "rp2350-rv32",
            "gcc",
            ["-march=rv32imac_zba_zbb_zbkb_zbs_zcb", "-mabi=ilp32", "-O2"],
        ),
        (
            "rp2350-rv32",
            "clang",
            [
                "--target=riscv32-linux-gnu",
                "-march=rv32imac_zba_zbb_zbkb_zbs_zcb",
                "-mabi=ilp32",
                "-O3",
                "-g",
                "-static",
            ],
        ),
    ],
)
def test_preview_build_command_flag_derivation(
    profile_name: str,
    toolchain: str,
    expected_tokens: list[str],
) -> None:
    profile, _, err = load_profile(profile_name)
    assert err is None and profile is not None
    opt = "O3" if toolchain == "clang" else "O2"
    debug = toolchain == "clang"
    static = toolchain == "clang"
    argv, cmd_line = preview_build_command(
        source="app.c",
        profile=profile,
        toolchain=toolchain,
        output_path="out.elf",
        opt_level=opt,
        debug=debug,
        static=static,
        search_path="",
    )
    for token in expected_tokens:
        assert token in argv
        assert token in cmd_line
    assert argv[-3:] == ["app.c", "-o", "out.elf"]


def test_build_with_profile_end_to_end_and_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    if not shutil.which("riscv64-linux-gnu-gcc"):
        pytest.skip("riscv64-linux-gnu-gcc not installed")

    src = tmp_path / "hello.c"
    src.write_text("int main(void) { volatile int x = 40; return x + 2 - 42; }\n", encoding="utf-8")
    out_elf = tmp_path / "sample_bpi.elf"
    rc_json = main(
        [
            "build",
            str(src),
            "--profile",
            "banana-pi-f3",
            "-o",
            str(out_elf),
            "-O",
            "O2",
            "--debug",
            "--format",
            "json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)
    assert rc_json == EXIT_SUCCESS
    assert payload["schema_version"] == "1.0"
    assert payload["command"] == "compiler"
    assert payload["status"] == STATUS_SUCCESS
    assert out_elf.is_file()
    build = payload["data"]["build"]
    assert build["compiled"] is True
    assert "-march=rv64imafdcv_zba_zbb_zicsr_zifencei" in build["argv"]
    assert "-mabi=lp64d" in build["argv"]
    assert "-g" in build["argv"]
    assert payload["data"]["command_line"] == build["command_line"]
    assert payload["data"]["post_build"]["validate_result"] == "pass"

    # Text output prints exact compiler command and strict validation result.
    out_elf_noval = tmp_path / "sample_noval.elf"
    rc_text = main(
        [
            "build",
            str(src),
            "--profile",
            "rv64gc",
            "-o",
            str(out_elf_noval),
            "--no-validate",
        ]
    )
    text_out = capsys.readouterr().out
    assert rc_text == EXIT_SUCCESS
    assert "Command:" in text_out
    assert "-march=rv64imafdc_zicsr_zifencei" in text_out
    assert "skipped (--no-validate)" in text_out


def test_build_reports_validation_failure_exit_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not shutil.which("riscv64-linux-gnu-gcc"):
        pytest.skip("riscv64-linux-gnu-gcc not installed")

    monkeypatch.setattr(
        "openrv.compiler.builder.validate_elf",
        lambda *args, **kwargs: {
            "schema_version": "1.0",
            "command": "validate",
            "status": "validation_failed",
            "data": {"result": "fail", "summary": {"total": 1, "pass": 0, "fail": 1, "unknown": 0, "not_checked": 0}},
            "diagnostics": [{"level": "error", "code": "validation_failed", "message": "mock fail"}],
        },
    )
    src = tmp_path / "hello.c"
    src.write_text("int main(void) { return 0; }\n", encoding="utf-8")
    env = build_with_profile(
        src,
        "rv64gc",
        output_path=tmp_path / "fail.elf",
        validate=True,
    )
    assert env["status"] == "validation_failed"
    assert env["data"]["post_build"]["validate_result"] == "fail"
    assert env["data"]["command_line"]


def test_build_interactive_non_tty_guard_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("openrv.compiler.builder.sys.stdin.isatty", lambda: False)
    monkeypatch.setattr("openrv.compiler.builder.sys.stdout.isatty", lambda: False)

    env = run_interactive_build(initial_source=str(FIXTURES / "sample.c"), initial_profile="rv64gc")
    assert env is not None
    assert env["schema_version"] == "1.0"
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "interactive_unavailable"

    rc_i = main(["build", "-i"])
    err_i = capsys.readouterr().err
    assert rc_i == EXIT_ERROR
    assert "interactive_unavailable" in err_i

    # Missing source / --profile without --interactive exits 2.
    rc_missing = main(["build"])
    assert rc_missing == EXIT_ERROR
    capsys.readouterr()

    # Invalid profile exits 2 with profile_not_found.
    rc_bad_prof = main(["build", str(FIXTURES / "sample.c"), "--profile", "no-such-board"])
    err_bad = capsys.readouterr().err
    assert rc_bad_prof == EXIT_ERROR
    assert "profile_not_found" in err_bad


def test_nostdlib_detection_build_and_linker_hint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert source_defines_custom_start(FIXTURES / "vector_add.c") is True
    assert source_defines_custom_start(FIXTURES / "sample.c") is True
    main_c = tmp_path / "main.c"
    main_c.write_text("int main(void) { return 0; }\n", encoding="utf-8")
    assert source_defines_custom_start(main_c) is False

    prof, _, err = load_profile("banana-pi-f3")
    assert err is None and prof is not None
    argv, cmd = preview_build_command(
        source=str(FIXTURES / "vector_add.c"),
        profile=prof,
        toolchain="gcc",
        nostdlib=True,
        search_path="",
    )
    assert "-nostdlib" in argv and "-nostdlib" in cmd

    if not shutil.which("riscv64-linux-gnu-gcc"):
        pytest.skip("riscv64-linux-gnu-gcc not installed")

    # Without --nostdlib, vector_add.c fails linking with an actionable --nostdlib hint.
    rc_fail = main(["build", str(FIXTURES / "vector_add.c"), "--profile", "banana-pi-f3"])
    fail_out = capsys.readouterr().out
    assert rc_fail == EXIT_VALIDATION_FAILED
    assert "--nostdlib" in fail_out

    # With --nostdlib, both vector_add.c (banana-pi-f3) and sample.c (visionfive2) pass strict validation.
    va_elf = tmp_path / "va.elf"
    rc_va = main(
        ["build", str(FIXTURES / "vector_add.c"), "--profile", "banana-pi-f3", "--nostdlib", "-o", str(va_elf)]
    )
    va_out = capsys.readouterr().out
    assert rc_va == EXIT_SUCCESS
    assert "-nostdlib" in va_out
    assert "pass (strict)" in va_out

    sample_elf = tmp_path / "sample_vf2.elf"
    rc_s = main(
        ["build", str(FIXTURES / "sample.c"), "--profile", "visionfive2", "--nostdlib", "-o", str(sample_elf)]
    )
    capsys.readouterr()
    assert rc_s == EXIT_SUCCESS
