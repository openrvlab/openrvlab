"""Unit and CLI tests for the interactive curses multi-board validate explorer."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from openrv.core.models import STATUS_ERROR
from openrv.validation.tui import (
    ValidateExplorerState,
    evaluate_all_builtin_profiles,
    run_interactive_validate,
)
from openrv.validation.validator import collect_validation_evidence

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
RV64GCV_ELF = FIXTURES / "rv64gcv.elf"


@pytest.mark.parametrize("flag", ["-i", "--interactive", "--tui"])
def test_cli_validate_interactive_non_tty_exits_2(flag: str) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "openrv", "validate", str(RV64GCV_ELF), flag],
        shell=False,
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 2
    assert "interactive_unavailable" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_cli_validate_interactive_conflicts_with_json() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "openrv",
            "validate",
            str(RV64GCV_ELF),
            "--interactive",
            "--format",
            "json",
        ],
        shell=False,
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 2
    assert "invalid_cli_flags" in proc.stderr
    assert "--format json" in proc.stderr


def test_cli_validate_interactive_requires_file() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "openrv", "validate", "--interactive"],
        shell=False,
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 2


def test_run_interactive_validate_missing_curses_returns_structured_error() -> None:
    with (
        patch.object(sys.stdin, "isatty", return_value=True),
        patch.object(sys.stdout, "isatty", return_value=True),
        patch.dict(sys.modules, {"curses": None}),
    ):
        env = run_interactive_validate(RV64GCV_ELF)
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "interactive_unavailable"


def test_multi_profile_state_tiers_filtering_and_strict_toggle() -> None:
    synthetic_evidence = {
        "backend": {
            "readelf": {"name": "readelf", "version": "2.46"},
            "objdump": {"name": "objdump", "version": "2.46"},
        },
        "header": {
            "elf_class": "ELF64",
            "machine": "RISC-V",
            "endianness": "little",
            "abi": "lp64d",
        },
        "declared_attributes": {
            "available": True,
            "present": True,
            "arch_raw": "rv64i2p1_m2p0_a2p1_f2p2_d2p2_c2p0_v1p0_zicsr2p0_zifencei2p0_zba1p0_zbb1p0",
            "parsed_arch": {
                "valid": True,
                "base_isa": "rv64i",
                "extension_names": [
                    "i", "m", "a", "f", "d", "c", "v", "zicsr", "zifencei", "zba", "zbb",
                ],
            },
        },
        "observed_disassembly": {
            "available": True,
            "total_decoded_instructions": 10,
            "inferred_extension_names": ["I", "C", "V"],
        },
    }
    results = evaluate_all_builtin_profiles(synthetic_evidence, strict=False)
    assert len(results) == 26
    state = ValidateExplorerState("synthetic.elf", results, strict=False)

    by_name = {r["name"]: r for r in state.results}
    assert by_name["banana-pi-f3"]["tier"] == "validated"
    assert by_name["visionfive2"]["tier"] == "validated"
    assert by_name["rv64gc"]["tier"] == "baseline"
    assert by_name["qemu-riscv64-virt"]["tier"] == "emulated"
    assert by_name["orange-pi-rv2"]["tier"] == "provisional"
    assert by_name["ch32v003"]["tier"] == "provisional"
    assert state.provisional_count == 18

    assert by_name["banana-pi-f3"]["result"] == "pass"
    assert by_name["rv64gcv"]["result"] == "pass"
    assert by_name["visionfive2"]["result"] == "fail"
    assert by_name["ch32v003"]["result"] == "fail"
    assert state.pass_count + state.fail_count == 26
    assert state.pass_count > 0
    assert state.fail_count > 0

    # Toggle failed-only filter.
    state.toggle_failed_only()
    assert len(state.visible_results) == state.fail_count
    assert all(r["failed"] for r in state.visible_results)

    # Select visionfive2 and confirm breakdown shows ext.disallowed.v + remediation hint.
    vf2_idx = next(i for i, r in enumerate(state.visible_results) if r["name"] == "visionfive2")
    state.move_selection(vf2_idx, visible_rows=8)
    assert state.selected_row is not None
    assert state.selected_row["name"] == "visionfive2"
    breakdown_lines = state.format_breakdown_lines(70)
    breakdown = "\n".join(text for text, _style in breakdown_lines)
    assert "ext.disallowed.v" in breakdown
    assert "Hint:" in breakdown

    # Tab into right pane and verify independent scrolling + reset when board changes.
    assert state.active_pane == "profiles"
    state.toggle_pane()
    assert state.active_pane == "breakdown"
    state.move_selection(5, visible_rows=4, breakdown_total=len(breakdown_lines))
    assert state.breakdown_scroll == 5
    state.move_selection(100, visible_rows=4, breakdown_total=len(breakdown_lines))
    assert state.breakdown_scroll == max(0, len(breakdown_lines) - 4)
    state.toggle_pane()
    assert state.active_pane == "profiles"
    state.move_selection(1, visible_rows=8)
    assert state.breakdown_scroll == 0

    # Toggle back to all profiles and verify strict mode catches unknown/not_checked.
    state.toggle_failed_only()
    assert len(state.visible_results) == 26
    state.results[0]["summary"]["fail"] = 0
    state.results[0]["summary"]["unknown"] = 1
    state.strict = False
    state._recompute_results()
    assert state.results[0]["result"] == "pass"
    state.toggle_strict()
    assert state.strict is True
    assert state.results[0]["result"] == "fail"


@pytest.mark.skipif(
    shutil.which("riscv64-linux-gnu-readelf") is None and shutil.which("llvm-readelf") is None,
    reason="RISC-V readelf backend not installed",
)
def test_collect_validation_evidence_once_for_all_26_profiles() -> None:
    evidence, _diags, fatal_err = collect_validation_evidence(RV64GCV_ELF)
    assert fatal_err is None
    assert evidence is not None
    results = evaluate_all_builtin_profiles(evidence, strict=True)
    assert len(results) == 26
    by_name = {r["name"]: r for r in results}
    assert by_name["rv64gcv"]["result"] == "pass"
    assert by_name["visionfive2"]["result"] == "fail"
