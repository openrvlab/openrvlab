"""Unit and CLI tests for the interactive curses ISA explorer (`rvkit isa -i`)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS
from openrv.isa.analyzer import analyze_isa, analyze_isa_with_entries
from openrv.isa.disassembly import parse_disassembly_entries
from openrv.isa.tui import FILTER_CATEGORIES, IsaExplorerState, run_interactive_isa

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
RV64GCV_ELF = FIXTURES / "rv64gcv.elf"
GNU_RV64GCV_DISASM = FIXTURES / "outputs" / "gnu_objdump_d_rv64gcv.txt"


@pytest.mark.parametrize("flag", ["-i", "--interactive", "--tui"])
def test_cli_isa_interactive_non_tty_exits_2(flag: str) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "openrv", "isa", str(RV64GCV_ELF), flag],
        shell=False,
        input=b"",
        capture_output=True,
        timeout=15,
    )
    assert proc.returncode == 2
    stderr_text = proc.stderr.decode("utf-8", errors="replace")
    assert "interactive_unavailable" in stderr_text
    assert "Traceback" not in stderr_text
    assert "curses" not in stderr_text or "TTY" in stderr_text


def test_cli_isa_interactive_conflicts_with_json() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "openrv", "isa", str(RV64GCV_ELF), "--interactive", "--format", "json"],
        shell=False,
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 2
    assert "invalid_cli_flags" in proc.stderr
    assert "--format json" in proc.stderr


def test_run_interactive_isa_missing_curses_returns_structured_error() -> None:
    with (
        patch.object(sys.stdin, "isatty", return_value=True),
        patch.object(sys.stdout, "isatty", return_value=True),
        patch.dict(sys.modules, {"curses": None}),
    ):
        env = run_interactive_isa(RV64GCV_ELF, {"status": STATUS_SUCCESS, "data": {}})
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "interactive_unavailable"


def test_filter_controller_on_real_rv64gcv_fixture_output() -> None:
    entries = parse_disassembly_entries(GNU_RV64GCV_DISASM.read_text(encoding="utf-8"))
    assert len(entries) > 0

    report = {
        "schema_version": "1.0",
        "command": "isa",
        "status": STATUS_SUCCESS,
        "data": {
            "declared_attributes": {
                "available": True,
                "arch_raw": "rv64i2p1_m2p0_a2p1_f2p2_d2p2_c2p0_v1p0",
                "parsed_arch": {"extension_names": ["i", "m", "a", "f", "d", "c", "v"]},
                "vector_attributes": {"declared_vector_present": True},
            },
            "observed_disassembly": {
                "available": True,
                "total_decoded_instructions": len(entries),
                "compressed_16bit_count": sum(1 for e in entries if e["encoding_bytes"] == 2),
                "inferred_extension_names": ["C", "I", "V"],
                "vector_summary": {"total_vector_instructions": sum(1 for e in entries if e["rvv_class"])},
            },
        },
        "diagnostics": [],
    }
    state = IsaExplorerState(report, entries=entries)
    assert state.categories == FILTER_CATEGORIES
    assert state.active_category == "All"
    assert len(state.filtered_entries) == len(entries)

    state.select_category("RVV")
    rvv_rows = state.filtered_entries
    assert len(rvv_rows) > 0
    assert all("V" in r["extension_tags"] for r in rvv_rows)

    state.select_category("C (Compressed)")
    c_rows = state.filtered_entries
    assert len(c_rows) > 0
    assert all(r["encoding_bytes"] == 2 or "C" in r["extension_tags"] for r in c_rows)

    state.select_category("Branches / Loads / Stores")
    bls_rows = state.filtered_entries
    assert len(bls_rows) > 0

    state.select_category("Anomalies")
    assert state.filtered_entries == []

    state.select_category("All")
    state.set_mnemonic_query("vle32")
    assert len(state.filtered_entries) >= 1
    assert all("vle32" in r["mnemonic"] for r in state.filtered_entries)


def test_filter_controller_bitmanip_float_anomalies_and_scrolling() -> None:
    sample_disasm = (
        "   1000:\t20b52533          \tsh1add\ta0,a0,a1\n"
        "   1004:\t60251513          \tcpop\ta0,a0\n"
        "   1008:\t00b57553          \tfadd.s\tfa0,fa0,fa1\n"
        "   100c:\t02056087          \tvle32.v\tv1,(a0)\n"
        "   1010:\t0505                \taddi\ta0,a0,1\n"
        "   1012:\t0000                \t<unknown>\n"
        "   1014:\tdeadbeef          \t.word\t0xdeadbeef\n"
    )
    entries = parse_disassembly_entries(sample_disasm)
    report = {
        "status": STATUS_SUCCESS,
        "data": {
            "declared_attributes": {
                "available": True,
                "arch_raw": "rv64i2p1_v1p0_zba1p0_zbb1p0",
                "parsed_arch": {"extension_names": ["i", "v", "zba", "zbb"]},
                "vector_attributes": {"declared_vector_present": True},
            },
            "observed_disassembly": {
                "available": True,
                "total_decoded_instructions": 5,
                "compressed_16bit_count": 1,
                "inferred_extension_names": ["C", "F", "V", "Zba", "Zbb"],
                "vector_summary": {"total_vector_instructions": 1},
            },
        },
        "diagnostics": [
            {
                "level": "info",
                "code": "rvv_declared_not_observed",
                "message": "RVV extensions are declared in ELF attributes, but no vector instructions were observed.",
            }
        ],
    }
    state = IsaExplorerState(report, entries=entries)
    assert state.anomaly_badge == "rvv_declared_not_observed"

    state.select_category("Zba / Zbb (Bitmanip)")
    assert [r["mnemonic"] for r in state.filtered_entries] == ["sh1add", "cpop"]

    state.select_category("F / D (Float)")
    assert [r["mnemonic"] for r in state.filtered_entries] == ["fadd.s"]

    state.select_category("Anomalies")
    assert [r["mnemonic"] for r in state.filtered_entries] == ["<unknown>", ".word"]

    state.select_category("All")
    state.toggle_pane()
    assert state.active_pane == "instructions"
    state.move_selection(5, visible_rows=3)
    assert state.selected_insn_index == 5
    assert state.scroll_offset == 3
    state.move_selection(-5, visible_rows=3)
    assert state.selected_insn_index == 0
    assert state.scroll_offset == 0


@pytest.mark.skipif(
    shutil.which("riscv64-linux-gnu-objdump") is None and shutil.which("llvm-objdump") is None,
    reason="RISC-V objdump backend not installed",
)
def test_analyze_isa_schema_unchanged_and_summary_fallback() -> None:
    env = analyze_isa(RV64GCV_ELF)
    assert env["schema_version"] == "1.0"
    assert env["status"] == STATUS_SUCCESS
    assert "entries" not in env["data"]["observed_disassembly"]

    # Calling IsaExplorerState without out-of-band entries falls back cleanly to summary counts.
    summary_state = IsaExplorerState(env)
    assert summary_state.is_summary_mode is True
    assert len(summary_state.filtered_entries) > 0

    env2, entries = analyze_isa_with_entries(RV64GCV_ELF)
    assert env2 == env
    assert len(entries) == env2["data"]["observed_disassembly"]["total_decoded_instructions"] + (
        env2["data"]["observed_disassembly"]["decode_anomaly_count"] or 0
    )
