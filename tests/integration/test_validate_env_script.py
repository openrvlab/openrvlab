"""Integration tests for scripts/validate_env.sh."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT = REPO_ROOT / "scripts" / "validate_env.sh"


def test_validate_env_script_skip_pytest_generates_report_and_json(tmp_path: Path) -> None:
    out_dir = tmp_path / "env-report"
    res = subprocess.run(
        [str(SCRIPT), "--skip-pytest", "--output-dir", str(out_dir)],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.returncode == 0, f"stderr={res.stderr}\nstdout={res.stdout}"
    report = out_dir / "validation-report.md"
    assert report.is_file()
    report_text = report.read_text(encoding="utf-8")
    assert "OpenRV Lab Environment Validation Report" in report_text
    assert "## Toolchain Versions" in report_text
    assert "## Smoke Workflow Results" in report_text

    expected_commands = {
        "inspect.json": "inspect",
        "isa.json": "isa",
        "validate.json": "validate",
        "bench.json": "bench",
    }
    for filename, expected_cmd in expected_commands.items():
        path = out_dir / filename
        assert path.is_file(), f"missing {filename}"
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["schema_version"] == "1.0"
        assert payload["command"] == expected_cmd
        assert payload["status"] == "success"


def test_validate_env_script_propagates_failure_exit_code(tmp_path: Path) -> None:
    out_dir = tmp_path / "fail-report"
    res = subprocess.run(
        [
            str(SCRIPT),
            "--skip-pytest",
            "--profile",
            "rv32imac",
            "--output-dir",
            str(out_dir),
        ],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.returncode != 0
    report_text = (out_dir / "validation-report.md").read_text(encoding="utf-8")
    assert "Overall result:** `fail`" in report_text
