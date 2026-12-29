"""Unit and CLI tests for `openrv.core.doctor` (`rvkit doctor`)."""

from __future__ import annotations

import json

import pytest

from openrv.cli.main import main
from openrv.core.doctor import run_doctor
from openrv.core.models import EXIT_SUCCESS, STATUS_SUCCESS
from openrv.reporting.summary_formatter import format_summary
from openrv.reporting.text_formatter import format_text


def test_doctor_empty_path_reports_all_missing_with_hints() -> None:
    env = run_doctor(search_path="")
    assert env["schema_version"] == "1.0"
    assert env["command"] == "doctor"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["summary"]["found"] == 0
    assert env["data"]["summary"]["missing"] == env["data"]["summary"]["total"]
    assert all(cap is False for cap in env["data"]["capabilities"].values())
    assert all(t["found"] is False and t["install_hint"] for t in env["data"]["tools"])


def test_doctor_mocked_mixed_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    present = {
        "riscv64-linux-gnu-readelf": "/usr/bin/riscv64-linux-gnu-readelf",
        "riscv64-linux-gnu-objdump": "/usr/bin/riscv64-linux-gnu-objdump",
        "riscv64-linux-gnu-gcc": "/usr/bin/riscv64-linux-gnu-gcc",
        "qemu-riscv64": "/usr/bin/qemu-riscv64",
    }
    monkeypatch.setattr("openrv.core.doctor.shutil.which", lambda name, path=None: present.get(name))
    monkeypatch.setattr("openrv.core.doctor.probe_tool_version", lambda p, timeout=5.0: "mock 1.0")

    env = run_doctor()
    assert env["schema_version"] == "1.0"
    assert env["data"]["summary"]["found"] == 4
    caps = env["data"]["capabilities"]
    assert caps["core_elf_analysis"] is True
    assert caps["compiler_workflows"] is True
    assert caps["emulated_execution"] is True
    assert caps["mlir_lowering"] is False
    assert caps["native_profiling"] is False

    text_out = format_text(env)
    assert "[OK] core_elf_analysis" in text_out
    assert "[NO] mlir_lowering" in text_out
    assert "[FOUND]   riscv64-linux-gnu-gcc" in text_out
    assert "[MISSING] perf" in text_out

    md_out = format_summary(env)
    assert "### `rvkit doctor`" in md_out
    assert "| `core_elf_analysis` | yes |" in md_out
    assert "| `mlir_lowering` | no |" in md_out


def test_cli_doctor_formats(capsys: pytest.CaptureFixture[str]) -> None:
    rc_json = main(["doctor", "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert rc_json == EXIT_SUCCESS
    assert payload["schema_version"] == "1.0"
    assert payload["command"] == "doctor"
    assert "host" in payload["data"]
    assert "capabilities" in payload["data"]

    rc_sum = main(["doctor", "--format", "summary"])
    assert rc_sum == EXIT_SUCCESS
    assert "### `rvkit doctor`" in capsys.readouterr().out

    rc_txt = main(["doctor"])
    assert rc_txt == EXIT_SUCCESS
    assert "Capabilities:" in capsys.readouterr().out
