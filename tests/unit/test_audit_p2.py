"""Regression tests for P2 reporting, escaping, HTML CSP/a11y, and docs links."""

from __future__ import annotations

import pathlib
import re

from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, Diagnostic, build_envelope
from openrv.reporting.html_formatter import format_html
from openrv.reporting.summary_formatter import _cell, format_summary
from openrv.reporting.text_formatter import format_text

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent


def test_html_includes_csp_main_landmark_and_partial_failure_na() -> None:
    env = build_envelope(
        command="compiler",
        input_path="app.c",
        status=STATUS_SUCCESS,
        data={
            "subcommand": "matrix",
            "cells": [],
            "baseline": {"requested": "rv64gc"},
            "baseline_deltas": [
                {
                    "candidate_id": "gcc-rv64gcv",
                    "baseline_id": "gcc-rv64gc",
                    "code_size": {"baseline": 100, "candidate": None, "delta": None, "percent_change": None},
                    "rvv_density_pct": {"baseline": 0.0, "candidate": None, "delta": None},
                    "vset_count": {"baseline": 0, "candidate": None, "delta": None},
                    "compile_time_ms": {"baseline": 10.0, "candidate": None, "delta": None, "percent_change": None},
                    "regressed": False,
                    "regressions": [],
                }
            ],
            "comparisons": [],
        },
        diagnostics=[],
    )
    html_out = format_html(env)
    assert 'http-equiv="Content-Security-Policy"' in html_out
    assert "<main>" in html_out and "</main>" in html_out
    assert '<div class="table-wrap">' in html_out
    assert 'scope="col"' in html_out
    assert "N/A" in html_out
    assert ">OK<" not in html_out

    text_out = format_text(env)
    assert "[N/A" in text_out
    assert "[OK" not in text_out

    md_out = format_summary(env)
    assert "| N/A |" in md_out
    assert "n/a%" not in md_out


def test_summary_escaping_and_doctor_no_nested_backticks() -> None:
    assert _cell("a|b\nc<script>\\") == "a\\|b c&lt;script&gt;\\\\"

    env_doc = build_envelope(
        command="doctor",
        input_path=None,
        status=STATUS_SUCCESS,
        data={
            "host": {"os": "Linux", "kernel": "7.0", "arch": "x86_64", "python_version": "3.14"},
            "summary": {"found": 0, "total": 1, "missing": 1},
            "capabilities": {"mlir_lowering": False},
            "tools": [
                {
                    "name": "mlir-opt",
                    "category": "llvm_mlir",
                    "found": False,
                    "path": None,
                    "version": None,
                    "install_hint": "Install MLIR (`sudo apt install mlir-tools`)",
                }
            ],
        },
        diagnostics=[Diagnostic(level="warning", code="note", message="Check <env>", hint="Run setup")],
    )
    md_doc = format_summary(env_doc)
    assert "``" not in md_doc
    assert "&lt;env&gt;" in md_doc
    assert "*Hint:* Run setup" in md_doc

    err_diff = build_envelope(
        command="runtime",
        input_path="/missing.elf",
        status=STATUS_ERROR,
        data={"subcommand": "diff"},
        diagnostics=[Diagnostic(level="error", code="file_not_found", message="missing")],
    )
    md_err = format_summary(err_diff)
    assert "### `rvkit runtime diff` — ERROR" in md_err
    assert "file_not_found" in md_err


def test_zero_broken_relative_markdown_links() -> None:
    link_re = re.compile(r"\[[^\]]*\]\(([^)#]+)(?:#[^)]*)?\)")
    broken: list[tuple[str, int, str]] = []
    for md in sorted(REPO_ROOT.rglob("*.md")):
        if any(p in md.parts for p in (".venv", ".vm", ".git", "validation-reports")):
            continue
        in_fence = False
        for lineno, line in enumerate(md.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for m in link_re.finditer(line):
                target = m.group(1).strip()
                if not target or target.startswith(("http://", "https://", "mailto:")):
                    continue
                if not (md.parent / target).resolve().exists():
                    broken.append((str(md.relative_to(REPO_ROOT)), lineno, target))
    assert broken == []
