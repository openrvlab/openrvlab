"""Unit and CLI tests for `openrv.runtime.diff` (`rvkit runtime diff`)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openrv.cli.main import main
from openrv.core.models import EXIT_ERROR, EXIT_SUCCESS, STATUS_ERROR, STATUS_SUCCESS
from openrv.reporting.summary_formatter import format_summary
from openrv.reporting.text_formatter import format_text
from openrv.runtime.diff import diff_static_dynamic

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _fake_isa(path, search_path=None):
    return {
        "schema_version": "1.0",
        "command": "isa",
        "status": STATUS_SUCCESS,
        "data": {
            "observed_disassembly": {
                "available": True,
                "total_decoded_instructions": 20,
                "unique_mnemonic_count": 2,
                "compressed_16bit_count": 5,
                "uncompressed_32bit_count": 15,
                "vector_summary": {"total_vector_instructions": 4},
                "mnemonics": [
                    {"mnemonic": "addi", "count": 12},
                    {"mnemonic": "vadd.vv", "count": 4},
                ],
            }
        },
        "diagnostics": [],
    }


def test_diff_static_dynamic_native_perf(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("openrv.runtime.diff.analyze_isa", _fake_isa)
    monkeypatch.setattr(
        "openrv.runtime.diff.profile_binary",
        lambda path, mode="auto", target_args=None, search_path=None, timeout=30.0: {
            "schema_version": "1.0",
            "command": "runtime",
            "status": STATUS_SUCCESS,
            "data": {
                "subcommand": "profile",
                "dynamic": {
                    "source": "dynamic_native",
                    "available": True,
                    "tool": "perf",
                    "metrics": {"cycles": 100, "instructions": 200},
                },
            },
            "diagnostics": [],
        },
    )

    env = diff_static_dynamic(FIXTURES / "rv64gc.elf", mode="native")
    assert env["schema_version"] == "1.0"
    assert env["command"] == "runtime"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["static"]["source"] == "static_disassembly"
    assert env["data"]["dynamic"]["source"] == "dynamic_native"
    assert env["data"]["comparison"]["dynamic_to_static_ratio"] == 10.0
    assert env["data"]["comparison"]["ipc"] == 2.0
    assert env["data"]["static"]["top_mnemonics"][0]["static_share_pct"] == 60.0
    assert env["data"]["static"]["top_mnemonics"][0]["dynamic_share_pct"] is None

    text_out = format_text(env)
    assert "Static vs. Dynamic Comparison:" in text_out
    assert "dynamic_native" in text_out
    assert "static_share=60.0%" in text_out

    md_out = format_summary(env)
    assert "### `rvkit runtime diff` — SUCCESS" in md_out
    assert "NOT runtime execution counts" in md_out


def test_diff_static_dynamic_emulated_qemu(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("openrv.runtime.diff.analyze_isa", _fake_isa)
    monkeypatch.setattr(
        "openrv.runtime.diff.profile_binary",
        lambda path, mode="auto", target_args=None, search_path=None, timeout=30.0: {
            "schema_version": "1.0",
            "command": "runtime",
            "status": STATUS_SUCCESS,
            "data": {
                "subcommand": "profile",
                "dynamic": {
                    "source": "dynamic_emulated",
                    "available": True,
                    "tool": "qemu-riscv64",
                    "metrics": {"translated_blocks": 3, "traced_instruction_lines": 40},
                },
            },
            "diagnostics": [],
        },
    )

    env = diff_static_dynamic(FIXTURES / "rv64gc.elf", mode="emulated")
    assert env["data"]["dynamic"]["source"] == "dynamic_emulated"
    assert env["data"]["comparison"]["dynamic_to_static_ratio"] is None
    assert env["data"]["comparison"]["ipc"] is None


def test_diff_static_dynamic_missing_profiler_and_cli(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = diff_static_dynamic(FIXTURES / "rv64gc.elf", search_path="")
    assert env["schema_version"] == "1.0"
    assert env["status"] == STATUS_ERROR
    assert env["data"]["status"] == "missing_tool"
    assert env["diagnostics"][0]["code"] == "missing_tool"

    monkeypatch.setattr("openrv.runtime.diff.analyze_isa", _fake_isa)
    monkeypatch.setattr(
        "openrv.runtime.diff.profile_binary",
        lambda path, mode="auto", target_args=None, search_path=None, timeout=30.0: {
            "schema_version": "1.0",
            "command": "runtime",
            "status": STATUS_SUCCESS,
            "data": {
                "subcommand": "profile",
                "dynamic": {
                    "source": "dynamic_emulated",
                    "available": True,
                    "tool": "qemu-riscv64",
                    "metrics": {"translated_blocks": 2, "traced_instruction_lines": 30},
                },
            },
            "diagnostics": [],
        },
    )

    rc_json = main(["runtime", "diff", str(FIXTURES / "rv64gc.elf"), "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert rc_json == EXIT_SUCCESS
    assert payload["schema_version"] == "1.0"
    assert payload["data"]["subcommand"] == "diff"

    rc_sum = main(["runtime", "diff", str(FIXTURES / "rv64gc.elf"), "--format", "summary"])
    assert rc_sum == EXIT_SUCCESS
    assert "### `rvkit runtime diff`" in capsys.readouterr().out

    assert main(["runtime", "diff", "/nonexistent/binary"]) == EXIT_ERROR
    capsys.readouterr()
