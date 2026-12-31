"""Unit and CLI tests for the interactive curses matrix builder and diff viewer."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from openrv.compiler.matrix_tui import MatrixTuiState, run_interactive_matrix
from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, STATUS_VALIDATION_FAILED

FIXTURE_SRC = Path(__file__).resolve().parent.parent / "fixtures" / "hosted_axpy_main.c"


@pytest.mark.parametrize("flag", ["-i", "--interactive", "--tui"])
def test_cli_matrix_interactive_non_tty_exits_2(flag: str) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "openrv", "compiler", "matrix", str(FIXTURE_SRC), flag],
        shell=False,
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 2
    assert "interactive_unavailable" in proc.stderr
    assert "Traceback" not in proc.stderr


@pytest.mark.parametrize("fmt", ["json", "html"])
def test_cli_matrix_interactive_conflicts_with_structured_formats(fmt: str) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "openrv",
            "compiler",
            "matrix",
            str(FIXTURE_SRC),
            "--interactive",
            "--format",
            fmt,
        ],
        shell=False,
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 2
    assert "invalid_cli_flags" in proc.stderr
    assert f"--format {fmt}" in proc.stderr


def test_cli_matrix_missing_profiles_without_interactive_exits_2() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "openrv", "compiler", "matrix", str(FIXTURE_SRC)],
        shell=False,
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 2
    assert "invalid_matrix" in proc.stderr


def test_run_interactive_matrix_missing_curses_returns_structured_error() -> None:
    with (
        patch.object(sys.stdin, "isatty", return_value=True),
        patch.object(sys.stdout, "isatty", return_value=True),
        patch.dict(sys.modules, {"curses": None}),
    ):
        env = run_interactive_matrix(str(FIXTURE_SRC))
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "interactive_unavailable"


def test_matrix_tui_state_builder_includes_all_26_profiles_and_toggles() -> None:
    state = MatrixTuiState(
        str(FIXTURE_SRC),
        toolchain_available={"gcc": True, "clang": False},
        initial_profiles=["rv64gc"],
        initial_toolchains=["gcc"],
        initial_opt_level="O2",
    )
    profile_items = [val for kind, val in state.builder_items if kind == "profile"]
    assert len(profile_items) == 26
    assert "banana-pi-f3" in profile_items
    assert "ch32v003" in profile_items
    assert state.toolchain_available["gcc"] is True
    assert state.toolchain_available["clang"] is False

    preview = state.preview_command()
    assert "rvkit compiler matrix" in preview
    assert "--profiles rv64gc" in preview
    assert "--toolchains gcc" in preview
    assert "-O O2" in preview
    assert "--baseline rv64gc" in preview
    assert state.can_run() is True

    # Toggle gcc off -> cannot run until at least one toolchain is selected.
    state.builder_cursor = 0
    state.toggle_current()
    assert state.can_run() is False
    state.toggle_current()
    assert state.can_run() is True

    # Select an extra opt level (-O3) and confirm preview chains both invocations.
    o3_idx = state.builder_items.index(("opt", "O3"))
    state.builder_cursor = o3_idx
    state.toggle_current()
    multi_preview = state.preview_command()
    assert "-O O2" in multi_preview
    assert "-O O3" in multi_preview
    assert "&&" in multi_preview

    # Scroll cleanly down to the end of the 26-profile list.
    state.move_cursor(100, visible_rows=10)
    assert state.builder_cursor == len(state.builder_items) - 1
    assert state.builder_scroll == len(state.builder_items) - 10


def test_matrix_tui_state_results_and_pairwise_diff_formatting() -> None:
    sample_env = {
        "schema_version": "1.0",
        "command": "compiler",
        "status": STATUS_VALIDATION_FAILED,
        "data": {
            "subcommand": "matrix",
            "baseline": {
                "requested": "rv64gcv",
                "resolved_id": "gcc-rv64gcv",
                "resolved_profile": "rv64gcv",
            },
            "cells": [
                {
                    "id": "gcc-rv64gcv",
                    "toolchain": "gcc",
                    "profile": "rv64gcv",
                    "status": STATUS_SUCCESS,
                    "compiled": True,
                    "elapsed_ms": 40.0,
                    "validate_result": "pass",
                    "derived_flags": ["-march=rv64gcv", "-mabi=lp64d", "-O2"],
                    "metrics": {
                        "code_size_bytes": 100,
                        "rvv_density_pct": 50.0,
                        "vset_count": 1,
                        "elapsed_ms": 40.0,
                    },
                    "diagnostics": [],
                },
                {
                    "id": "clang-rv64gcv",
                    "toolchain": "clang",
                    "profile": "rv64gcv",
                    "status": STATUS_SUCCESS,
                    "compiled": True,
                    "elapsed_ms": 55.0,
                    "validate_result": "pass",
                    "derived_flags": ["--target=riscv64-linux-gnu", "-march=rv64gcv", "-mabi=lp64d", "-O2"],
                    "metrics": {
                        "code_size_bytes": 130,
                        "rvv_density_pct": 40.0,
                        "vset_count": 2,
                        "elapsed_ms": 55.0,
                    },
                    "diagnostics": [],
                },
            ],
            "baseline_deltas": [
                {
                    "candidate_id": "clang-rv64gcv",
                    "baseline_id": "gcc-rv64gcv",
                    "code_size": {"baseline": 100, "candidate": 130, "delta": 30, "percent_change": 30.0},
                    "rvv_density_pct": {"baseline": 50.0, "candidate": 40.0, "delta": -10.0},
                    "vset_count": {"baseline": 1, "candidate": 2, "delta": 1},
                    "compile_time_ms": {"baseline": 40.0, "candidate": 55.0, "delta": 15.0, "percent_change": 37.5},
                    "regressed": True,
                    "regressions": [
                        {
                            "metric": "code_size_bytes",
                            "reason": "code size increased by 30.0% (threshold: 10.0%)",
                        }
                    ],
                }
            ],
        },
        "diagnostics": [],
    }
    state = MatrixTuiState(str(FIXTURE_SRC))
    state.load_results([("O2", sample_env)])
    assert state.view == "results"
    assert len(state.results_rows) == 2

    base_row_text = state.format_result_row(state.results_rows[0])
    assert "rv64gcv" in base_row_text
    assert "gcc" in base_row_text
    assert "100" in base_row_text
    assert "[BASE]" in base_row_text

    cand_row_text = state.format_result_row(state.results_rows[1])
    assert "clang" in cand_row_text
    assert "130" in cand_row_text
    assert "40.00%" in cand_row_text
    assert "[REGR]" in cand_row_text

    base_diff = "\n".join(state.build_diff_lines(0))
    assert "Baseline cell" in base_diff

    state.move_cursor(1, visible_rows=10)
    cand_diff = "\n".join(state.build_diff_lines())
    assert "Compared vs: gcc-rv64gcv" in cand_diff
    assert "+30 B (+30.0%)" in cand_diff
    assert "-10.0 pp" in cand_diff
    assert "vset* count: 1 -> 2 (+1)" in cand_diff
    assert "[WARN] code_size_bytes: code size increased by 30.0% (threshold: 10.0%)" in cand_diff

    state.view = "diff"
    state.go_back()
    assert state.view == "results"
    state.go_back()
    assert state.view == "builder"
