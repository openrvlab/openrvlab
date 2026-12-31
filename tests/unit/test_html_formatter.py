"""Unit and CLI tests for zero-dependency single-file HTML reporting (`--format html`)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from openrv.cli.main import main
from openrv.core.models import (
    EXIT_ERROR,
    EXIT_SUCCESS,
    EXIT_VALIDATION_FAILED,
    STATUS_SUCCESS,
    build_envelope,
)
from openrv.core.runner import CommandResult
from openrv.reporting.html_formatter import format_html


def _assert_self_contained_html(output: str) -> None:
    assert output.startswith("<!DOCTYPE html>")
    assert '<html lang="en">' in output
    assert "</html>" in output
    assert "<style>" in output and "</style>" in output
    assert re.search(r"<script\b", output, flags=re.IGNORECASE) is None
    assert re.search(r"<link\b", output, flags=re.IGNORECASE) is None
    assert re.search(r"https?://", output, flags=re.IGNORECASE) is None
    assert "@import" not in output.lower()


def test_format_html_compare_inspect_isa_bench_and_escaping() -> None:
    inspect_env = build_envelope(
        command="compare",
        input_path=None,
        status=STATUS_SUCCESS,
        data={
            "report_command": "inspect",
            "has_differences": True,
            "baseline": {"path": "/tmp/<base>&1.json"},
            "candidate": {"path": "/tmp/cand\"2.json"},
            "diff": {
                "header_changes": [
                    {"field": "abi", "baseline": "lp64", "candidate": "lp64d"}
                ],
                "size_deltas": {
                    "file_size_bytes": {"baseline": 1000, "candidate": 1200, "delta": 200}
                },
                "counts_deltas": {
                    "symbols": {"baseline": 10, "candidate": 12, "delta": 2},
                    "relocations": {"baseline": 0, "candidate": 1, "delta": 1},
                },
                "section_diff": {
                    "added": [".custom<sec>"],
                    "removed": [],
                    "resized": [
                        {"name": ".text", "baseline_size": 400, "candidate_size": 520, "delta": 120}
                    ],
                },
                "producer_diff": {
                    "changed": True,
                    "removed_raw": ["GCC: 14.0"],
                    "added_raw": ["GCC: 15.2 <script>alert(1)</script>"],
                },
            },
            "disclaimer": "Static comparison only.",
        },
        diagnostics=[],
    )
    out = format_html(inspect_env)
    _assert_self_contained_html(out)
    assert "&lt;base&gt;&amp;1.json" in out
    assert "cand&quot;2.json" in out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out
    assert "<script>alert(1)</script>" not in out
    assert "DIFFERENCES FOUND" in out
    assert "+200" in out
    assert "Static comparison only." in out

    isa_env = build_envelope(
        command="compare",
        input_path=None,
        status=STATUS_SUCCESS,
        data={
            "report_command": "isa",
            "has_differences": True,
            "baseline": {"path": "a.json"},
            "candidate": {"path": "b.json"},
            "diff": {
                "declared_diff": {
                    "base_isa": {"changed": False, "baseline": "rv64i", "candidate": "rv64i"},
                    "extensions": {"added": ["v"], "removed": []},
                },
                "observed_diff": {
                    "instruction_deltas": {
                        "total_decoded_instructions": {"baseline": 20, "candidate": 25, "delta": 5}
                    },
                    "extension_hints": {"added": ["rvv"], "removed": []},
                    "vector_summary_diff": {"baseline_total": 0, "candidate_total": 5, "delta": 5},
                },
            },
        },
        diagnostics=[],
    )
    isa_out = format_html(isa_env)
    _assert_self_contained_html(isa_out)
    assert "RVV observed instructions:" in isa_out
    assert "+5" in isa_out

    bench_env = build_envelope(
        command="compare",
        input_path=None,
        status=STATUS_SUCCESS,
        data={
            "report_command": "bench",
            "has_differences": True,
            "baseline": {"path": "b1.json"},
            "candidate": {"path": "b2.json"},
            "diff": {
                "timing_deltas": {
                    "median_ms": {"baseline": 10.0, "candidate": 12.0, "delta": 2.0, "percent_change": 20.0}
                },
                "environment_changes": [
                    {"field": "execution_mode", "baseline": "native", "candidate": "emulated"}
                ],
            },
        },
        diagnostics=[],
    )
    bench_out = format_html(bench_env)
    _assert_self_contained_html(bench_out)
    assert "median_ms" in bench_out
    assert "+20.0%" in bench_out
    assert "Environment differences detected:" in bench_out


def test_format_html_rejects_unsupported_command() -> None:
    env = build_envelope(command="inspect", input_path="a.elf", status=STATUS_SUCCESS, data={}, diagnostics=[])
    with pytest.raises(ValueError, match="HTML format is only supported"):
        format_html(env)


def test_cli_compare_format_html(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    fix_a = Path("tests/fixtures/rv64gc.elf")
    fix_b = Path("tests/fixtures/rv64gcv.elf")
    rep_a = tmp_path / "a.json"
    rep_b = tmp_path / "b.json"

    assert main(["isa", str(fix_a), "--format", "json"]) == EXIT_SUCCESS
    rep_a.write_text(capsys.readouterr().out, encoding="utf-8")
    assert main(["isa", str(fix_b), "--format", "json"]) == EXIT_SUCCESS
    rep_b.write_text(capsys.readouterr().out, encoding="utf-8")

    rc = main(["compare", str(rep_a), str(rep_b), "--format", "html"])
    out = capsys.readouterr().out
    assert rc == EXIT_SUCCESS
    _assert_self_contained_html(out)
    assert "OpenRV Lab — Compare (isa)" in out
    assert "Declared extensions" in out

    # Missing file returns exit 2 and writes error HTML to stderr
    rc_err = main(["compare", str(tmp_path / "missing.json"), str(rep_b), "--format", "html"])
    err_out = capsys.readouterr().err
    assert rc_err == EXIT_ERROR
    _assert_self_contained_html(err_out)
    assert "ERROR" in err_out


def test_cli_compiler_matrix_format_html_with_baseline_deltas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "k.c"
    src.write_text("int k(void) { return 0; }\n", encoding="utf-8")

    monkeypatch.setattr("openrv.compiler.runner.shutil.which", lambda name, path=None: f"/usr/bin/{name}")
    monkeypatch.setattr("openrv.compiler.runner.probe_tool_version", lambda p, timeout=5.0: "mock 1.0")

    def fake_run_tool(args, timeout=60.0):
        Path(args[-1]).write_bytes(b"\x7fELF" + b"\x00" * 60)
        return CommandResult(command=list(args), returncode=0, stdout="", stderr="")

    def fake_inspect(path: Path, search_path: str | None = None):
        is_vec = "rv64gcv." in Path(path).name
        return {
            "schema_version": "1.0",
            "command": "inspect",
            "status": STATUS_SUCCESS,
            "data": {"size_summary": {"text_bytes": 160 if is_vec else 100}},
            "diagnostics": [],
        }

    def fake_isa(path: Path, search_path: str | None = None):
        is_vec = "rv64gcv." in Path(path).name
        return {
            "schema_version": "1.0",
            "openrv_version": "0.5.0",
            "command": "isa",
            "input": {"path": str(path)},
            "status": STATUS_SUCCESS,
            "data": {
                "declared_attributes": {
                    "available": True,
                    "present": True,
                    "parsed_arch": {
                        "base_isa": "rv64i",
                        "extension_names": ["i", "m", "a", "f", "d", "c", "v"] if is_vec else ["i", "m", "a", "f", "d", "c"],
                    },
                    "vector_attributes": {"declared_vector_present": is_vec, "has_v_extension": is_vec},
                },
                "observed_disassembly": {
                    "available": True,
                    "total_decoded_instructions": 20,
                    "vector_summary": {
                        "total_vector_instructions": 2 if is_vec else 0,
                        "mnemonics": [{"mnemonic": "vsetivli", "count": 1}] if is_vec else [],
                    },
                    "inferred_extension_names": [],
                },
            },
            "diagnostics": [],
        }

    monkeypatch.setattr("openrv.compiler.runner.run_tool", fake_run_tool)
    monkeypatch.setattr("openrv.compiler.runner.inspect_elf", fake_inspect)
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

    rc = main(
        [
            "compiler",
            "matrix",
            str(src),
            "--profiles",
            "rv64gc,rv64gcv",
            "--toolchains",
            "gcc",
            "--baseline",
            "rv64gc",
            "--fail-on-regression",
            "--format",
            "html",
        ]
    )
    out = capsys.readouterr().out
    assert rc == EXIT_VALIDATION_FAILED
    _assert_self_contained_html(out)
    assert "OpenRV Lab — Compiler Matrix" in out
    assert "Matrix Cells" in out
    assert "Baseline Deltas (vs <code>rv64gc</code>)" in out
    assert "REGRESSION" in out
    assert "Pairwise ISA Comparisons" in out
    assert "Detected Regressions" in out
