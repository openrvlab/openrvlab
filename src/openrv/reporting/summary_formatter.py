"""Compact Markdown summary formatter for `rvkit validate` and `rvkit compare`.

Designed to drop cleanly into `$GITHUB_STEP_SUMMARY` or pull request comments
without ANSI escape codes.
"""

from __future__ import annotations

from typing import Any


def _cell(value: Any) -> str:
    if value is None:
        return "n/a"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _format_diagnostics_md(diagnostics: list[dict[str, Any]]) -> list[str]:
    if not diagnostics:
        return []
    lines = ["", "**Diagnostics:**"]
    for diag in diagnostics:
        level = str(diag.get("level", "info")).upper()
        code = diag.get("code", "unknown")
        message = diag.get("message", "")
        lines.append(f"- **{level}** (`{code}`): {message}")
    return lines


def _format_validate_summary(envelope: dict[str, Any]) -> str:
    data = envelope.get("data") or {}
    diagnostics = envelope.get("diagnostics") or []

    # Handle --list-profiles output.
    if "profiles" in data:
        profiles = data.get("profiles") or []
        lines = [
            "### `rvkit validate --list-profiles`",
            "",
            "| Profile | Description |",
            "| --- | --- |",
        ]
        for p in profiles:
            lines.append(f"| `{_cell(p.get('name'))}` | {_cell(p.get('description'))} |")
        return "\n".join(lines)

    if envelope.get("status") == "error" and "summary" not in data:
        lines = [
            "### `rvkit validate` — ERROR",
            "",
            f"- **File:** `{_cell(envelope.get('input', {}).get('path'))}`",
            *_format_diagnostics_md(diagnostics),
        ]
        return "\n".join(lines)

    profile = data.get("profile") or {}
    summary = data.get("summary") or {}
    result_label = str(data.get("result", "unknown")).upper()
    strict_note = " (strict)" if data.get("strict") else ""

    lines = [
        f"### `rvkit validate` — {result_label}{strict_note}",
        "",
        f"- **File:** `{_cell(envelope.get('input', {}).get('path'))}`",
        f"- **Profile:** `{_cell(profile.get('name'))}`",
        "",
        "| Total | Pass | Fail | Unknown | Not Checked |",
        "| ---: | ---: | ---: | ---: | ---: |",
        (
            f"| {summary.get('total', 0)} | {summary.get('pass', 0)} | "
            f"{summary.get('fail', 0)} | {summary.get('unknown', 0)} | "
            f"{summary.get('not_checked', 0)} |"
        ),
    ]

    checks = data.get("checks") or []
    non_passing = [c for c in checks if c.get("status") != "pass"]
    if non_passing:
        lines.extend(
            [
                "",
                "| Rule | Status | Evidence |",
                "| --- | --- | --- |",
            ]
        )
        for chk in non_passing:
            lines.append(
                f"| `{_cell(chk.get('id'))}` | `{_cell(chk.get('status'))}` | "
                f"{_cell(chk.get('evidence'))} |"
            )

    lines.extend(_format_diagnostics_md(diagnostics))
    lines.extend(
        [
            "",
            "> Static check only — passing does not prove the binary will execute on a physical CPU.",
        ]
    )
    return "\n".join(lines)


def _signed(val: Any) -> str:
    if val is None:
        return "n/a"
    if isinstance(val, (int, float)):
        return f"+{val}" if val > 0 else str(val)
    return str(val)


def _format_compare_summary(envelope: dict[str, Any]) -> str:
    data = envelope.get("data") or {}
    diagnostics = envelope.get("diagnostics") or []

    if envelope.get("status") == "error" or "report_command" not in data:
        lines = [
            "### `rvkit compare` — ERROR",
            *_format_diagnostics_md(diagnostics),
        ]
        return "\n".join(lines)

    report_cmd = data.get("report_command", "unknown")
    has_diff = bool(data.get("has_differences"))
    status_label = "DIFFERENCES FOUND" if has_diff else "NO DIFFERENCES"
    baseline = data.get("baseline") or {}
    candidate = data.get("candidate") or {}
    diff = data.get("diff") or {}

    lines = [
        f"### `rvkit compare` ({report_cmd}) — {status_label}",
        "",
        f"- **Baseline:** `{_cell(baseline.get('path'))}`",
        f"- **Candidate:** `{_cell(candidate.get('path'))}`",
    ]

    if report_cmd == "inspect":
        size_deltas = diff.get("size_deltas") or {}
        section_diff = diff.get("section_diff") or {}
        header_changes = diff.get("header_changes") or []
        lines.extend(
            [
                "",
                "| Metric | Baseline | Candidate | Delta |",
                "| --- | ---: | ---: | ---: |",
            ]
        )
        for label, key in (
            ("File size (bytes)", "file_size_bytes"),
            ("Symbols", "symbol_count"),
            ("Relocations", "relocation_count"),
        ):
            entry = size_deltas.get(key) or {}
            if entry:
                lines.append(
                    f"| {label} | {_cell(entry.get('baseline'))} | "
                    f"{_cell(entry.get('candidate'))} | {_signed(entry.get('delta'))} |"
                )
        lines.extend(
            [
                "",
                f"- **Header changes:** {len(header_changes)}",
                (
                    f"- **Sections:** +{len(section_diff.get('added') or [])} added, "
                    f"-{len(section_diff.get('removed') or [])} removed, "
                    f"~{len(section_diff.get('resized') or [])} resized"
                ),
            ]
        )

    elif report_cmd == "isa":
        declared = diff.get("declared_diff") or {}
        decl_exts = declared.get("extensions") or {}
        observed = diff.get("observed_diff") or {}
        obs_hints = observed.get("extension_hints") or {}
        vec_diff = observed.get("vector_summary_diff") or {}
        lines.extend(
            [
                "",
                "| Category | Added | Removed |",
                "| --- | --- | --- |",
                (
                    f"| Declared extensions | {_cell(', '.join(decl_exts.get('added') or []) or 'none')} | "
                    f"{_cell(', '.join(decl_exts.get('removed') or []) or 'none')} |"
                ),
                (
                    f"| Observed extension hints | {_cell(', '.join(obs_hints.get('added') or []) or 'none')} | "
                    f"{_cell(', '.join(obs_hints.get('removed') or []) or 'none')} |"
                ),
            ]
        )
        if vec_diff:
            lines.extend(
                [
                    "",
                    (
                        f"- **RVV observed instructions:** {_cell(vec_diff.get('baseline_total'))} -> "
                        f"{_cell(vec_diff.get('candidate_total'))} ({_signed(vec_diff.get('delta'))})"
                    ),
                ]
            )

    elif report_cmd == "bench":
        timing = diff.get("timing_deltas") or {}
        env_changes = diff.get("environment_changes") or []
        lines.extend(
            [
                "",
                "| Metric | Baseline (ms) | Candidate (ms) | Delta (ms) | Change |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for metric in ("min_ms", "median_ms", "mean_ms", "max_ms", "stdev_ms"):
            entry = timing.get(metric)
            if not isinstance(entry, dict):
                continue
            pct = entry.get("percent_change")
            pct_str = f"{_signed(pct)}%" if pct is not None else "n/a"
            lines.append(
                f"| `{metric}` | {_cell(entry.get('baseline'))} | "
                f"{_cell(entry.get('candidate'))} | {_signed(entry.get('delta'))} | {pct_str} |"
            )
        if env_changes:
            lines.extend(
                [
                    "",
                    "| Environment Field | Baseline | Candidate |",
                    "| --- | --- | --- |",
                ]
            )
            for change in env_changes:
                lines.append(
                    f"| `{_cell(change.get('field'))}` | {_cell(change.get('baseline'))} | "
                    f"{_cell(change.get('candidate'))} |"
                )

    lines.extend(_format_diagnostics_md(diagnostics))
    return "\n".join(lines)


def format_summary(envelope: dict[str, Any]) -> str:
    """Format a `validate` or `compare` envelope as a compact Markdown summary."""
    command = envelope.get("command")
    if command == "validate":
        return _format_validate_summary(envelope)
    if command == "compare":
        return _format_compare_summary(envelope)
    raise ValueError(f"Summary format is only supported for 'validate' and 'compare', got '{command}'.")
