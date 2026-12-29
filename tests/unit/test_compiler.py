"""Unit and CLI tests for `openrv.compiler` and `rvkit compiler`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openrv.cli.main import main
from openrv.compiler.detect import COMPILER_TOOL_NAMES, detect_toolchains
from openrv.compiler.flags import derive_compiler_flags
from openrv.compiler.runner import build_source, run_matrix
from openrv.core.models import (
    EXIT_ERROR,
    EXIT_SUCCESS,
    EXIT_VALIDATION_FAILED,
    STATUS_ERROR,
    STATUS_SUCCESS,
    STATUS_VALIDATION_FAILED,
)
from openrv.core.runner import CommandResult
from openrv.reporting.summary_formatter import format_summary
from openrv.reporting.text_formatter import format_text
from openrv.validation.loader import load_profile


def test_detect_toolchains_empty_path() -> None:
    env = detect_toolchains(search_path="")
    assert env["schema_version"] == "1.0"
    assert env["command"] == "compiler"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["subcommand"] == "detect"
    assert env["data"]["summary"] == {
        "total": len(COMPILER_TOOL_NAMES),
        "found": 0,
        "missing": len(COMPILER_TOOL_NAMES),
    }
    assert all(t["found"] is False and t["path"] is None and t["version"] is None for t in env["data"]["tools"])


def test_detect_toolchains_mocked_mixed(monkeypatch: pytest.MonkeyPatch) -> None:
    found_map = {
        "riscv64-linux-gnu-gcc": "/usr/bin/riscv64-linux-gnu-gcc",
        "clang": "/usr/bin/clang",
    }
    monkeypatch.setattr("openrv.compiler.detect.shutil.which", lambda name, path=None: found_map.get(name))
    monkeypatch.setattr(
        "openrv.compiler.detect.probe_tool_version",
        lambda p, timeout=5.0: "gcc 13.3.0" if "gcc" in p else "clang 18.1.3",
    )

    env = detect_toolchains()
    assert env["schema_version"] == "1.0"
    assert env["data"]["summary"]["found"] == 2
    assert env["data"]["summary"]["missing"] == len(COMPILER_TOOL_NAMES) - 2
    by_name = {t["name"]: t for t in env["data"]["tools"]}
    assert by_name["riscv64-linux-gnu-gcc"]["found"] is True
    assert by_name["riscv64-linux-gnu-gcc"]["version"] == "gcc 13.3.0"
    assert by_name["mlir-opt"]["found"] is False


def test_derive_compiler_flags_across_profiles() -> None:
    for profile_name, expected_march, expected_mabi in (
        ("rv64gc", "rv64imafdc_zicsr_zifencei", "lp64d"),
        ("rv64gcv", "rv64imafdcv_zicsr_zifencei", "lp64d"),
        ("banana-pi-f3", "rv64imafdcv_zba_zbb_zicsr_zifencei", "lp64d"),
        ("visionfive2", "rv64imafdc_zba_zbb_zicsr_zifencei", "lp64d"),
        ("rva23-baseline", "rv64imafdcvh_zba_zbb_zbs_zicsr_zifencei", "lp64d"),
        ("rv32imac", "rv32imac", "ilp32"),
    ):
        profile, _, err = load_profile(profile_name)
        assert err is None and profile is not None
        gcc_flags = derive_compiler_flags(profile, toolchain="gcc", opt_level="O2", debug=True)
        assert f"-march={expected_march}" in gcc_flags
        assert f"-mabi={expected_mabi}" in gcc_flags
        assert "-O2" in gcc_flags
        assert "-g" in gcc_flags
        assert not any(f.startswith("--target=") for f in gcc_flags)

        clang_flags = derive_compiler_flags(profile, toolchain="clang", opt_level="-O3", debug=False)
        expected_target = "riscv32-linux-gnu" if profile_name == "rv32imac" else "riscv64-linux-gnu"
        assert f"--target={expected_target}" in clang_flags
        assert f"-march={expected_march}" in clang_flags
        assert "-O3" in clang_flags
        assert "-g" not in clang_flags


def test_build_source_error_cases(tmp_path: Path) -> None:
    missing = build_source(tmp_path / "nope.c", toolchain="gcc", profile_ref="rv64gc")
    assert missing["status"] == STATUS_ERROR
    assert missing["diagnostics"][0]["code"] == "file_not_found"

    src = tmp_path / "a.c"
    src.write_text("int main(void) { return 0; }\n", encoding="utf-8")
    no_tool = build_source(src, toolchain="clang", profile_ref="rv64gc", search_path="")
    assert no_tool["status"] == STATUS_ERROR
    assert no_tool["diagnostics"][0]["code"] == "tool_not_found"
    assert "clang" in no_tool["diagnostics"][0]["message"]


def test_build_source_success_and_post_build_wiring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "k.c"
    src.write_text("int f(int x) { return x + 1; }\n", encoding="utf-8")
    out_elf = tmp_path / "k.elf"

    seen_argv: list[list[str]] = []

    def fake_which(name: str, path: str | None = None) -> str | None:
        return "/usr/bin/riscv64-linux-gnu-gcc" if name == "riscv64-linux-gnu-gcc" else None

    def fake_run_tool(args, timeout=60.0):
        seen_argv.append(list(args))
        out_elf.write_bytes(b"\x7fELF" + b"\x00" * 60)
        return CommandResult(command=list(args), returncode=0, stdout="", stderr="")

    monkeypatch.setattr("openrv.compiler.runner.shutil.which", fake_which)
    monkeypatch.setattr("openrv.compiler.runner.probe_tool_version", lambda p, timeout=5.0: "gcc 13.3.0")
    monkeypatch.setattr("openrv.compiler.runner.run_tool", fake_run_tool)
    monkeypatch.setattr(
        "openrv.compiler.runner.analyze_isa",
        lambda path, search_path=None: {
            "schema_version": "1.0",
            "command": "isa",
            "status": STATUS_SUCCESS,
            "data": {"declared_attributes": {"parsed_arch": {"extension_names": ["i", "m", "a", "f", "d", "c"]}}},
            "diagnostics": [],
        },
    )
    monkeypatch.setattr(
        "openrv.compiler.runner.validate_elf",
        lambda path, profile_ref, search_path=None, strict=False: {
            "schema_version": "1.0",
            "command": "validate",
            "status": STATUS_SUCCESS,
            "data": {"result": "pass", "strict": strict, "summary": {"total": 10, "pass": 10, "fail": 0, "unknown": 0, "not_checked": 0}},
            "diagnostics": [],
        },
    )

    env = build_source(src, toolchain="gcc", profile_ref="rv64gc", output_path=out_elf)
    assert env["schema_version"] == "1.0"
    assert env["command"] == "compiler"
    assert env["status"] == STATUS_SUCCESS
    assert seen_argv
    assert seen_argv[0][0] == "/usr/bin/riscv64-linux-gnu-gcc"
    assert "-march=rv64imafdc_zicsr_zifencei" in seen_argv[0]
    assert env["data"]["build"]["compiler_version"] == "gcc 13.3.0"
    assert env["data"]["build"]["compiled"] is True
    assert env["data"]["post_build"]["validate_result"] == "pass"
    assert env["data"]["post_build"]["validate"]["data"]["strict"] is True

    text_out = format_text(env)
    assert "compiler build" in text_out
    assert "Validate:    pass (strict)" in text_out
    summary_out = format_summary(env)
    assert "### `rvkit compiler build` — SUCCESS" in summary_out


def test_build_source_compile_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "bad.c"
    src.write_text("int bad(\n", encoding="utf-8")
    monkeypatch.setattr("openrv.compiler.runner.shutil.which", lambda name, path=None: "/usr/bin/clang")
    monkeypatch.setattr("openrv.compiler.runner.probe_tool_version", lambda p, timeout=5.0: "clang 18.1.3")
    monkeypatch.setattr(
        "openrv.compiler.runner.run_tool",
        lambda args, timeout=60.0: CommandResult(command=list(args), returncode=1, stdout="", stderr="syntax error"),
    )

    env = build_source(src, toolchain="clang", profile_ref="rv64gc")
    assert env["status"] == STATUS_VALIDATION_FAILED
    assert env["data"]["build"]["compiled"] is False
    assert env["diagnostics"][0]["code"] == "compile_failed"


def test_run_matrix_and_cli_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "m.c"
    src.write_text("int m(void) { return 42; }\n", encoding="utf-8")

    monkeypatch.setattr("openrv.compiler.runner.shutil.which", lambda name, path=None: f"/usr/bin/{name}")
    monkeypatch.setattr("openrv.compiler.runner.probe_tool_version", lambda p, timeout=5.0: "mock 1.0")
    monkeypatch.setattr(
        "openrv.compiler.runner.run_tool",
        lambda args, timeout=60.0: CommandResult(command=list(args), returncode=0, stdout="", stderr=""),
    )

    def fake_isa(path: Path, search_path: str | None = None):
        is_vec = "rv64gcv" in str(path)
        exts = ["i", "m", "a", "f", "d", "c", "v"] if is_vec else ["i", "m", "a", "f", "d", "c"]
        return {
            "schema_version": "1.0",
            "openrv_version": "0.4.0",
            "command": "isa",
            "input": {"path": str(path)},
            "status": STATUS_SUCCESS,
            "data": {
                "declared_attributes": {
                    "available": True,
                    "present": True,
                    "parsed_arch": {"base_isa": "rv64i", "extension_names": exts},
                    "vector_attributes": {"declared_vector_present": is_vec, "has_v_extension": is_vec},
                },
                "observed_disassembly": {"available": True, "inferred_extension_names": []},
            },
            "diagnostics": [],
        }

    monkeypatch.setattr("openrv.compiler.runner.analyze_isa", fake_isa)
    monkeypatch.setattr(
        "openrv.compiler.runner.validate_elf",
        lambda path, profile_ref, search_path=None, strict=False: {
            "schema_version": "1.0",
            "command": "validate",
            "status": STATUS_SUCCESS,
            "data": {"result": "pass", "strict": strict, "summary": {"total": 5, "pass": 5, "fail": 0, "unknown": 0, "not_checked": 0}},
            "diagnostics": [],
        },
    )

    env = run_matrix(src, profiles=["rv64gc", "rv64gcv"], toolchains=["gcc"])
    assert env["schema_version"] == "1.0"
    assert env["status"] == STATUS_SUCCESS
    assert len(env["data"]["cells"]) == 2
    assert len(env["data"]["comparisons"]) == 1
    assert env["data"]["comparisons"][0]["report"]["data"]["has_differences"] is True

    code = main(
        ["compiler", "matrix", str(src), "--profiles", "rv64gc,rv64gcv", "--toolchains", "gcc", "--format", "summary"]
    )
    out = capsys.readouterr().out
    assert code == EXIT_SUCCESS
    assert "### `rvkit compiler matrix` — SUCCESS" in out
    assert "gcc-rv64gc" in out
    assert "gcc-rv64gcv" in out
    assert "ISA Comparisons" in out

    # CLI detect JSON
    code_det = main(["compiler", "detect", "--format", "json"])
    payload_det = json.loads(capsys.readouterr().out)
    assert code_det == EXIT_SUCCESS
    assert payload_det["schema_version"] == "1.0"
    assert payload_det["data"]["subcommand"] == "detect"

    # CLI missing source returns exit 2
    code_err = main(["compiler", "build", str(tmp_path / "missing.c"), "--toolchain", "gcc", "--profile", "rv64gc"])
    capsys.readouterr()
    assert code_err == EXIT_ERROR
