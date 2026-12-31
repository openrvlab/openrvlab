"""Unit and CLI tests for the interactive curses ELF section and symbol browser."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from openrv.binary.inspector import inspect_elf
from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS
from openrv.elf.tui import INSPECT_TABS, InspectBrowserState, run_interactive_inspect

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
RV64GC_ELF = FIXTURES / "rv64gc.elf"


@pytest.mark.parametrize("flag", ["-i", "--interactive", "--tui"])
def test_cli_inspect_interactive_non_tty_exits_2(flag: str) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "openrv", "inspect", str(RV64GC_ELF), flag],
        shell=False,
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 2
    assert "interactive_unavailable" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_cli_inspect_interactive_conflicts_with_json() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "openrv", "inspect", str(RV64GC_ELF), "--interactive", "--format", "json"],
        shell=False,
        input="",
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 2
    assert "invalid_cli_flags" in proc.stderr
    assert "--format json" in proc.stderr


def test_run_interactive_inspect_missing_curses_returns_structured_error() -> None:
    with (
        patch.object(sys.stdin, "isatty", return_value=True),
        patch.object(sys.stdout, "isatty", return_value=True),
        patch.dict(sys.modules, {"curses": None}),
    ):
        env = run_interactive_inspect(RV64GC_ELF, {"status": STATUS_SUCCESS, "data": {}})
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "interactive_unavailable"


def test_inspect_browser_state_tabs_search_and_stripped_highlights() -> None:
    synthetic_report = {
        "schema_version": "1.0",
        "command": "inspect",
        "status": STATUS_SUCCESS,
        "data": {
            "backend": {"readelf": {"name": "readelf", "version": "2.46"}},
            "header": {
                "elf_class": "ELF64",
                "endianness": "little",
                "machine": "RISC-V",
                "elf_type": "EXEC (Executable file)",
                "os_abi": "UNIX - System V",
                "abi_version": "0",
                "abi": "lp64d",
                "float_abi": "double",
                "entry_point": "0x10180",
                "flags_raw": "0x5, RVC, double-float ABI",
            },
            "size_summary": {
                "file_size_bytes": 4096,
                "section_count": 3,
                "text_bytes": 64,
                "rodata_bytes": 0,
                "data_bytes": 0,
                "bss_bytes": 0,
                "alloc_bytes": 64,
            },
            "producer": {"source": "elf_comment_section", "present": False, "raw_strings": [], "compilers": []},
            "dwarf_producer": {
                "source": "dwarf_debug_info",
                "status": "not_checked",
                "present": False,
                "producers": [],
                "producer_flags": None,
                "reason": "No .debug_info section present (binary may be stripped).",
            },
            "notes": {"source": "elf_notes", "present": False, "build_id": None, "abi_tag": None, "sections": []},
            "linker_hints": [],
            "sections": [
                {"index": 0, "name": "", "type": "NULL", "address": 0, "offset": 0, "size": 0, "flags": "", "align": 0},
                {"index": 1, "name": ".text", "type": "PROGBITS", "address": 0x10180, "offset": 0x180, "size": 64, "flags": "AX", "align": 2},
                {"index": 2, "name": ".shstrtab", "type": "STRTAB", "address": 0, "offset": 0x1c0, "size": 24, "flags": "", "align": 1},
            ],
            "segments": [
                {"type": "LOAD", "offset": 0, "virt_addr": 0x10000, "phys_addr": 0x10000, "file_size": 512, "mem_size": 512, "flags": "R E", "align": 0x1000},
            ],
            "symbols": {"count": 0, "entries": []},
        },
        "diagnostics": [],
    }
    state = InspectBrowserState("stripped.elf", synthetic_report)
    assert state.tabs == INSPECT_TABS
    assert state.summary_label == "ELF64 / little / lp64d"
    assert state.active_tab == "Header"
    assert any("0x10180" in line for line, _ in state.filtered_rows)

    # Tab 2: Sections highlights stripped .symtab and .debug_info.
    state.set_tab(1)
    assert state.active_tab == "Sections"
    sec_text = "\n".join(text for text, _ in state.filtered_rows)
    assert ".text" in sec_text
    assert "[STRIPPED/ABSENT]" in sec_text
    assert ".symtab missing" in sec_text
    assert ".debug_info missing" in sec_text

    # Search preserves column header row.
    state.set_search_query(".text")
    assert len(state.filtered_rows) == 2
    assert state.filtered_rows[0][1] == "header"
    assert ".text" in state.filtered_rows[1][0]

    state.set_search_query("nonexistent_xyz")
    assert len(state.filtered_rows) == 1
    assert state.filtered_rows[0][1] == "warn"
    state.set_search_query("")

    # Tab 3: Program Headers
    state.step_tab(1)
    assert state.active_tab == "Program Headers"
    assert any("LOAD" in line for line, _ in state.filtered_rows)

    # Tab 4: Notes / Build ID absent highlight
    state.step_tab(1)
    assert state.active_tab == "Notes / Build ID"
    assert any(style == "warn" and "absent" in line.lower() for line, style in state.filtered_rows)

    # Tab 5: DWARF / Producer stripped highlight
    state.step_tab(1)
    assert state.active_tab == "DWARF / Producer"
    assert any(style == "warn" and "not_checked" in line for line, style in state.filtered_rows)

    # Tab 6: Symbols stripped highlight + wrap-around step_tab
    state.step_tab(1)
    assert state.active_tab == "Symbols"
    assert any(style == "warn" and "STRIPPED" in line for line, style in state.filtered_rows)
    state.step_tab(1)
    assert state.active_tab == "Header"


@pytest.mark.skipif(
    shutil.which("riscv64-linux-gnu-readelf") is None and shutil.which("llvm-readelf") is None,
    reason="RISC-V readelf backend not installed",
)
def test_inspect_browser_state_on_real_rv64gc_fixture() -> None:
    report = inspect_elf(RV64GC_ELF)
    assert report["schema_version"] == "1.0"
    assert report["status"] == STATUS_SUCCESS

    state = InspectBrowserState(str(RV64GC_ELF), report)
    state.set_tab(1)  # Sections
    assert any(".text" in text for text, _ in state.filtered_rows)
    state.set_tab(3)  # Notes / Build ID
    assert any("Build ID:" in text for text, _ in state.filtered_rows)
    state.set_tab(5)  # Symbols
    state.set_search_query("_start")
    assert any("_start" in text for text, _ in state.filtered_rows)
    state.set_search_query("")
    state.scroll(5, visible_rows=4)
    assert state.scroll_offset >= 0
