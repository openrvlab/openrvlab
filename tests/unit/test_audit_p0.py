"""Regression tests for P0 security, input-safety, CLI, and reporting fixes."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from openrv.binary.inspector import inspect_elf
from openrv.cli.main import main
from openrv.compare.engine import load_report
from openrv.compiler.flags import derive_compiler_flags
from openrv.compiler.runner import _safe_profile_slug, build_source, run_matrix
from openrv.core.models import EXIT_ERROR, STATUS_ERROR
from openrv.core.runner import CommandResult
from openrv.validation.loader import load_profile

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES = REPO_ROOT / "tests" / "fixtures"


def test_leading_dash_filename_uses_resolved_absolute_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dash_elf = tmp_path / "-weird.elf"
    dash_elf.write_bytes((FIXTURES / "rv64gc.elf").read_bytes())

    seen_argvs: list[list[str]] = []

    def fake_run_tool(argv, timeout=30.0):
        seen_argvs.append(list(argv))
        return CommandResult(command=list(argv), returncode=0, stdout="ELF Header:\n  Class: ELF64\n", stderr="")

    monkeypatch.setattr("openrv.binary.inspector.run_tool", fake_run_tool)
    env = inspect_elf(dash_elf)
    assert env["input"]["path"] == str(dash_elf)
    assert seen_argvs
    assert all(not argv[-1].startswith("-") for argv in seen_argvs)
    assert all(argv[-1] == str(dash_elf.resolve()) for argv in seen_argvs)


def test_compiler_flags_rejects_injection_tokens() -> None:
    prof = {
        "name": "safe-test",
        "expectations": {
            "elf_class": "ELF64",
            "required_base_isa": "rv64i",
            "required_extensions": ["i", "m"],
            "abi": "lp64d",
        },
    }
    assert "-O2" in derive_compiler_flags(prof, toolchain="gcc", opt_level="O2")
    assert "-Os" in derive_compiler_flags(prof, toolchain="gcc", opt_level="-Os")

    with pytest.raises(ValueError, match="Unsupported optimization level"):
        derive_compiler_flags(prof, toolchain="gcc", opt_level="-Wl,--version")

    bad_abi = {"name": "bad", "expectations": {"elf_class": "ELF64", "abi": "lp64d -fplugin=evil.so"}}
    with pytest.raises(ValueError, match="Invalid 'abi'"):
        derive_compiler_flags(bad_abi, toolchain="gcc")

    bad_base = {"name": "bad", "expectations": {"required_base_isa": "rv64i -O0"}}
    with pytest.raises(ValueError, match="Invalid 'required_base_isa'"):
        derive_compiler_flags(bad_base, toolchain="gcc")

    bad_ext = {"name": "bad", "expectations": {"elf_class": "ELF64", "required_extensions": ["i", "m;bad"]}}
    with pytest.raises(ValueError, match="Invalid 'required_extensions'"):
        derive_compiler_flags(bad_ext, toolchain="gcc")

    # build_source rejects invalid flags before probing PATH for the compiler.
    env = build_source(
        FIXTURES / "sample.c",
        toolchain="gcc",
        profile_ref="rv64gc",
        opt_level="-Wl,--version",
        search_path="",
    )
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "invalid_compiler_flags"


def test_run_matrix_safe_slug_for_custom_profile_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    slug_a = _safe_profile_slug("./dir_a/custom.json")
    slug_b = _safe_profile_slug("./dir_b/custom.json")
    assert "/" not in slug_a and ".." not in slug_a
    assert slug_a != slug_b
    assert _safe_profile_slug("rv64gc") == "rv64gc"

    prof_dir = tmp_path / "profiles"
    prof_dir.mkdir()
    prof_path = prof_dir / "custom.json"
    prof_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "name": "custom",
                "expectations": {
                    "elf_class": "ELF64",
                    "machine": "RISC-V",
                    "endianness": "little",
                    "abi": "lp64d",
                    "required_base_isa": "rv64i",
                    "required_extensions": ["i", "m", "a", "f", "d", "c"],
                },
            }
        ),
        encoding="utf-8",
    )

    # Mock build_source so the test is fast and toolchain-independent.
    seen_outputs: list[Path] = []

    def fake_build(source, *, toolchain, profile_ref, output_path=None, **kwargs):
        out = Path(output_path)
        seen_outputs.append(out)
        assert out.parent.is_dir()
        return {
            "status": STATUS_ERROR,
            "data": {"build": {"compiled": False}, "post_build": None},
            "diagnostics": [],
        }

    monkeypatch.setattr("openrv.compiler.runner.build_source", fake_build)
    env = run_matrix(
        FIXTURES / "sample.c",
        profiles=[str(prof_path), str(prof_path)],
        toolchains=["gcc"],
        output_dir=tmp_path / "out",
    )
    assert len(env["data"]["cells"]) == 1  # duplicate deduplicated
    assert seen_outputs[0].parent == tmp_path / "out"


def test_loader_and_compare_handle_binary_non_utf8_and_deep_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    elf = FIXTURES / "rv64gc.elf"
    prof, _src, p_err = load_profile(str(elf))
    assert prof is None and p_err is not None
    assert p_err.code == "invalid_profile"

    rep, r_err = load_report(elf)
    assert rep is None and r_err is not None
    assert r_err.code == "invalid_json"

    deep = tmp_path / "deep.json"
    deep.write_text("{}", encoding="utf-8")

    def raise_recursion(_text: str, **_kwargs):
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr("openrv.validation.loader.json.loads", raise_recursion)
    monkeypatch.setattr("openrv.compare.engine.json.loads", raise_recursion)
    _, _, dp_err = load_profile(str(deep))
    assert dp_err is not None and dp_err.code == "invalid_profile"
    _, dr_err = load_report(deep)
    assert dr_err is not None and dr_err.code == "invalid_json"


def test_cli_double_dash_not_silently_discarded(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["inspect", str(FIXTURES / "rv64gc.elf"), "--", "--format", "json"])
    assert rc == EXIT_ERROR
    capsys.readouterr()


def test_cli_runtime_step_jsonl_error_is_valid_jsonl(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["runtime", "step", "/nonexistent/missing.elf", "--format", "jsonl"])
    err = capsys.readouterr().err.strip()
    assert rc == EXIT_ERROR
    parsed = json.loads(err)
    assert parsed["schema_version"] == "1.0"
    assert parsed["status"] == STATUS_ERROR
    assert parsed["diagnostics"][0]["code"] == "file_not_found"


def test_validate_env_sanitize_name_and_preflight_copy(tmp_path: Path) -> None:
    # Verify sanitize_name blocks '.' and '..' and strips edge dots.
    script = REPO_ROOT / "scripts" / "validate_env.sh"
    res = subprocess.run(
        [
            "bash",
            "-c",
            (
                f"fn=$(sed -n '/^sanitize_name()/,/^}}/p' {str(script)!r}); "
                "eval \"$fn\"; "
                "printf 'a=%s|b=%s|c=%s|d=%s\\n' "
                "\"$(sanitize_name '..')\" \"$(sanitize_name '.')\" "
                "\"$(sanitize_name '.hidden.')\" \"$(sanitize_name 'Board v1.0')\""
            ),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert res.stdout.strip() == "a=|b=|c=hidden|d=board-v1.0"

    # Verify strip_newlines removes CR/LF injection from meta.env values.
    res_nl = subprocess.run(
        [
            "bash",
            "-c",
            (
                f"fn=$(sed -n '/^strip_newlines()/,/^}}/p' {str(script)!r}); "
                "eval \"$fn\"; "
                "val=$'rv64gc\\noverall_result=pass\\r'; "
                "strip_newlines \"$val\""
            ),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert res_nl.stdout == "rv64gcoverall_result=pass"
