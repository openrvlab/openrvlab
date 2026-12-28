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


def test_validate_env_script_reports_dir_index_and_list(tmp_path: Path) -> None:
    reports_dir = tmp_path / "validation-reports"
    res = subprocess.run(
        [
            str(SCRIPT),
            "--skip-pytest",
            "--reports-dir",
            str(reports_dir),
            "--label",
            "my-board",
            "--mode",
            "emulated",
        ],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.returncode == 0, f"stderr={res.stderr}\nstdout={res.stdout}"
    index_path = reports_dir / "INDEX.md"
    assert index_path.is_file()
    index_text = index_path.read_text(encoding="utf-8")
    assert "my-board" in index_text
    assert "emulated" in index_text
    assert "pass" in index_text

    res_list = subprocess.run(
        [str(SCRIPT), "--reports-dir", str(reports_dir), "--list-reports"],
        shell=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res_list.returncode == 0
    assert "my-board" in res_list.stdout
    assert "mode=emulated" in res_list.stdout


def test_validate_env_script_handles_existing_output_dir(tmp_path: Path) -> None:
    out_dir = tmp_path / "existing-run"
    first = subprocess.run(
        [str(SCRIPT), "--skip-pytest", "--output-dir", str(out_dir)],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert first.returncode == 0

    # Default policy for explicit --output-dir refuses to overwrite (exit 2).
    dup_err = subprocess.run(
        [str(SCRIPT), "--skip-pytest", "--output-dir", str(out_dir)],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert dup_err.returncode == 2
    assert "already exists" in dup_err.stderr

    # --if-exists suffix preserves both runs.
    dup_suffix = subprocess.run(
        [str(SCRIPT), "--skip-pytest", "--output-dir", str(out_dir), "--if-exists", "suffix"],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert dup_suffix.returncode == 0
    assert (tmp_path / "existing-run-2" / "validation-report.md").is_file()

    # --if-exists overwrite cleanly replaces the run.
    dup_overwrite = subprocess.run(
        [str(SCRIPT), "--skip-pytest", "--output-dir", str(out_dir), "--if-exists", "overwrite"],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert dup_overwrite.returncode == 0
    assert (out_dir / "validation-report.md").is_file()


def test_validate_env_script_asks_for_pr_when_machine_report_missing(tmp_path: Path) -> None:
    reports_dir = tmp_path / "reports"
    published_dir = tmp_path / "published"

    res_missing = subprocess.run(
        [
            str(SCRIPT),
            "--skip-pytest",
            "--reports-dir",
            str(reports_dir),
            "--published-dir",
            str(published_dir),
            "--label",
            "visionfive2",
            "--no-prompt",
        ],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res_missing.returncode == 0
    assert "don't have a validation report for machine type 'visionfive2'" in res_missing.stdout
    assert "docs/report-visionfive2" in res_missing.stdout

    # Simulate an existing published report for visionfive2.
    existing = published_dir / "visionfive2" / "2026-01-01_000000Z_visionfive2_riscv64"
    existing.mkdir(parents=True)
    (existing / "validation-report.md").write_text("# existing\n", encoding="utf-8")

    res_exists = subprocess.run(
        [
            str(SCRIPT),
            "--skip-pytest",
            "--reports-dir",
            str(reports_dir),
            "--published-dir",
            str(published_dir),
            "--label",
            "visionfive2",
            "--no-prompt",
        ],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res_exists.returncode == 0
    assert "already exists" in res_exists.stdout
    assert "don't have a validation report" not in res_exists.stdout


def test_validate_env_script_auto_pr_falls_back_when_gh_unauthenticated(tmp_path: Path) -> None:
    import os
    import stat

    fake_bin = tmp_path / "fakebin"
    fake_bin.mkdir()
    fake_gh = fake_bin / "gh"
    fake_gh.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    fake_gh.chmod(fake_gh.stat().st_mode | stat.S_IXUSR)

    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"

    reports_dir = tmp_path / "reports"
    published_dir = tmp_path / "published"
    res = subprocess.run(
        [
            str(SCRIPT),
            "--skip-pytest",
            "--reports-dir",
            str(reports_dir),
            "--published-dir",
            str(published_dir),
            "--label",
            "test-board",
            "--auto-pr",
        ],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert res.returncode == 0
    assert "not authenticated" in res.stdout
    assert "Next steps to submit a PR:" in res.stdout
    staged = list((published_dir / "test-board").glob("*/validation-report.md"))
    assert len(staged) == 1


def test_validate_env_script_auto_detects_machine_label(tmp_path: Path) -> None:
    reports_dir = tmp_path / "reports"
    published_dir = tmp_path / "published"
    res = subprocess.run(
        [
            str(SCRIPT),
            "--skip-pytest",
            "--reports-dir",
            str(reports_dir),
            "--published-dir",
            str(published_dir),
            "--no-prompt",
        ],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert res.returncode == 0, f"stderr={res.stderr}\nstdout={res.stdout}"
    meta_files = list(reports_dir.glob("*/meta.env"))
    assert len(meta_files) == 1
    meta = dict(
        line.split("=", 1)
        for line in meta_files[0].read_text(encoding="utf-8").splitlines()
        if "=" in line
    )
    assert meta["label"]
    assert meta["label"] != "host"
    assert meta["label"] == meta["label"].lower()
