"""Compact Markdown summary formatter for OpenRV Lab reports.

Supports `validate`, `compare`, `compiler`, `runtime`, and `doctor`.
Designed to drop cleanly into `$GITHUB_STEP_SUMMARY` or pull request comments
without ANSI escape codes.
"""

from __future__ import annotations

from typing import Any


def _cell(value: Any) -> str:
    if value is None:
        return "n/a"
    text = str(value).replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    text = text.replace("\\", "\\\\").replace("|", "\\|")
    text = text.replace("<", "&lt;").replace(">", "&gt;")
    return text


def _format_diagnostics_md(diagnostics: list[dict[str, Any]]) -> list[str]:
    if not diagnostics:
        return []
    lines = ["", "**Diagnostics:**"]
    for diag in diagnostics:
        level = _cell(str(diag.get("level", "info")).upper())
        code = _cell(diag.get("code", "unknown"))
        message = _cell(diag.get("message", ""))
        lines.append(f"- **{level}** (`{code}`): {message}")
        hint = diag.get("hint")
        if hint:
            lines.append(f"  - *Hint:* {_cell(hint)}")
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
        counts_deltas = diff.get("counts_deltas") or {}
        section_diff = diff.get("section_diff") or {}
        header_changes = diff.get("header_changes") or []
        lines.extend(
            [
                "",
                "| Metric | Baseline | Candidate | Delta |",
                "| --- | ---: | ---: | ---: |",
            ]
        )
        for label, source_map, key in (
            ("File size (bytes)", size_deltas, "file_size_bytes"),
            ("Symbols", counts_deltas, "symbols"),
            ("Relocations", counts_deltas, "relocations"),
        ):
            entry = source_map.get(key) or {}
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


def _format_compiler_summary(envelope: dict[str, Any]) -> str:
    data = envelope.get("data") or {}
    sub = data.get("subcommand", "unknown")
    diagnostics = envelope.get("diagnostics") or []

    if sub == "build":
        build = data.get("build") or {}
        post = data.get("post_build") or {}
        lines = [
            f"### `rvkit compiler build` — {str(envelope.get('status', 'unknown')).upper()}",
            "",
            f"- **Source:** `{_cell((envelope.get('input') or {}).get('path'))}`",
            f"- **Toolchain:** `{_cell(build.get('compiler_name'))}` ({_cell(build.get('compiler_version'))})",
            f"- **Profile:** `{_cell((build.get('profile') or {}).get('name'))}`",
            f"- **Flags:** `{_cell(' '.join(build.get('derived_flags') or []))}`",
            f"- **Compiled:** `{build.get('compiled')}` ({_cell(build.get('elapsed_ms'))} ms)",
        ]
        if post:
            lines.append(f"- **Validate (strict):** `{_cell(post.get('validate_result'))}`")
        lines.extend(_format_diagnostics_md(diagnostics))
        return "\n".join(lines)

    if sub == "matrix":
        lines = [
            f"### `rvkit compiler matrix` — {str(envelope.get('status', 'unknown')).upper()}",
            "",
            f"- **Source:** `{_cell((envelope.get('input') or {}).get('path'))}`",
            "",
            "| Cell | Toolchain | Profile | Compiled | Validate | Elapsed (ms) |",
            "| --- | --- | --- | --- | --- | ---: |",
        ]
        for cell in data.get("cells") or []:
            lines.append(
                f"| `{_cell(cell.get('id'))}` | `{_cell(cell.get('toolchain'))}` | "
                f"`{_cell(cell.get('profile'))}` | `{cell.get('compiled')}` | "
                f"`{_cell(cell.get('validate_result'))}` | {_cell(cell.get('elapsed_ms'))} |"
            )
        baseline_deltas = data.get("baseline_deltas") or []
        if baseline_deltas:
            base_meta = data.get("baseline") or {}
            lines.extend(
                [
                    "",
                    f"#### Baseline Deltas (vs `{_cell(base_meta.get('requested'))}`)",
                    "",
                    "| Candidate | Baseline | `.text` Delta (B) | RVV Density Delta | `vset*` Delta | Compile Delta (ms) | Status |",
                    "| --- | --- | ---: | ---: | ---: | ---: | :---: |",
                ]
            )
            for entry in baseline_deltas:
                cs = entry.get("code_size") or {}
                rvv = entry.get("rvv_density_pct") or {}
                vs = entry.get("vset_count") or {}
                ct = entry.get("compile_time_ms") or {}
                cs_pct = f" ({_signed(cs.get('percent_change'))}%)" if cs.get("percent_change") is not None else ""
                ct_pct = f" ({_signed(ct.get('percent_change'))}%)" if ct.get("percent_change") is not None else ""
                no_metrics = cs.get("delta") is None
                if no_metrics:
                    row_status = "N/A"
                elif entry.get("regressed"):
                    row_status = "REGRESSION"
                else:
                    row_status = "OK"
                cs_text = "n/a" if no_metrics else f"{_signed(cs.get('delta'))}{cs_pct}"
                rvv_text = "n/a" if rvv.get("delta") is None else f"{_signed(rvv.get('delta'))} pp"
                lines.append(
                    f"| `{_cell(entry.get('candidate_id'))}` | `{_cell(entry.get('baseline_id'))}` | "
                    f"{cs_text} | {rvv_text} | "
                    f"{_signed(vs.get('delta'))} | {_signed(ct.get('delta'))}{ct_pct} | {row_status} |"
                )
        comps = data.get("comparisons") or []
        if comps:
            lines.extend(["", "#### ISA Comparisons"])
            for cmp_entry in comps:
                report = cmp_entry.get("report") or {}
                rep_data = report.get("data") or {}
                diff_data = rep_data.get("diff") or {}
                decl_exts = (diff_data.get("declared_diff") or {}).get("extensions") or {}
                added = ", ".join(decl_exts.get("added") or []) or "none"
                removed = ", ".join(decl_exts.get("removed") or []) or "none"
                state = "DIFFERENCES" if rep_data.get("has_differences") else "IDENTICAL"
                lines.append(
                    f"- **`{_cell(cmp_entry.get('baseline_id'))}` vs `{_cell(cmp_entry.get('candidate_id'))}`** "
                    f"— {state} (declared exts +{added} / -{removed})"
                )
        lines.extend(_format_diagnostics_md(diagnostics))
        return "\n".join(lines)

    lines = [
        f"### `rvkit compiler {sub}` — {str(envelope.get('status', 'unknown')).upper()}",
        *_format_diagnostics_md(diagnostics),
    ]
    return "\n".join(lines)


def _format_runtime_summary(envelope: dict[str, Any]) -> str:
    data = envelope.get("data") or {}
    sub = data.get("subcommand", "unknown")
    diagnostics = envelope.get("diagnostics") or []

    if sub == "step":
        lines = [
            f"### `rvkit runtime step` [experimental] — {str(envelope.get('status', 'unknown')).upper()}",
            "",
            f"- **File:** `{_cell((envelope.get('input') or {}).get('path'))}`",
        ]
        profile = data.get("profile")
        if isinstance(profile, dict) and profile.get("name"):
            source = profile.get("source")
            suffix = f" (`{_cell(source)}`)" if source else ""
            lines.append(f"- Profile: {_cell(profile.get('name'))}{suffix}")

        if envelope.get("status") == "error":
            lines.extend(_format_diagnostics_md(diagnostics))
            return "\n".join(lines)

        entry_pc = data.get("entry_point")
        final_pc = data.get("final_pc")
        halt_reason = data.get("halt_reason")
        lines.extend(
            [
                f"- **Entry PC:** `0x{entry_pc:x}`" if isinstance(entry_pc, int) else "- **Entry PC:** unknown",
                f"- **Final PC:** `0x{final_pc:x}`" if isinstance(final_pc, int) else "- **Final PC:** unknown",
                f"- **Steps:** `{_cell(data.get('steps'))}`",
                f"- **Halt reason:** `{_cell(halt_reason)}`",
            ]
        )
        if halt_reason == "profile_extension_disallowed":
            trap = profile.get("trap") if isinstance(profile, dict) else None
            if isinstance(trap, dict) and trap.get("message"):
                lines.append("")
                lines.append(f"> **Simulated trap:** {_cell(trap['message'])}")
            trap_diag = next(
                (
                    d
                    for d in diagnostics
                    if d.get("code") == "profile_extension_disallowed" and d.get("hint")
                ),
                None,
            )
            if trap_diag is not None:
                lines.append(f"> **Hint:** {_cell(trap_diag['hint'])}")
        lines.extend(_format_diagnostics_md(diagnostics))
        lines.extend(
            [
                "",
                "> Educational experimental interpreter only (no cycle counts, no Linux syscall emulation, not silicon execution).",
            ]
        )
        return "\n".join(lines)

    if sub != "diff":
        return "\n".join(
            [
                f"### `rvkit runtime {sub}` — {str(envelope.get('status', 'unknown')).upper()}",
                *_format_diagnostics_md(diagnostics),
            ]
        )

    if envelope.get("status") == "error":
        return "\n".join(
            [
                f"### `rvkit runtime {sub}` — ERROR",
                "",
                f"- **File:** `{_cell((envelope.get('input') or {}).get('path'))}`",
                *_format_diagnostics_md(diagnostics),
            ]
        )

    static = data.get("static") or {}
    dyn = data.get("dynamic") or {}
    comp = data.get("comparison") or {}
    lines = [
        f"### `rvkit runtime diff` — {str(envelope.get('status', 'unknown')).upper()}",
        "",
        f"- **File:** `{_cell((envelope.get('input') or {}).get('path'))}`",
        f"- **Static source:** `{_cell(static.get('source'))}`",
        f"- **Dynamic source:** `{_cell(dyn.get('source'))}`",
    ]
    rows = comp.get("rows") or []
    if rows:
        lines.extend(
            [
                "",
                "| Metric | Static (`static_disassembly`) | Dynamic | Ratio |",
                "| --- | ---: | ---: | ---: |",
            ]
        )
        for row in rows:
            lines.append(
                f"| `{_cell(row.get('metric'))}` | {_cell(row.get('static_value'))} | "
                f"{_cell(row.get('dynamic_value'))} ({_cell(row.get('dynamic_label'))}) | "
                f"{_cell(row.get('dynamic_to_static_ratio'))} |"
            )
    top = static.get("top_mnemonics") or []
    if top:
        lines.extend(
            [
                "",
                "| Mnemonic | Static Count | Static Share | Dynamic Share |",
                "| --- | ---: | ---: | ---: |",
            ]
        )
        for row in top[:10]:
            lines.append(
                f"| `{_cell(row.get('mnemonic'))}` | {_cell(row.get('static_count'))} | "
                f"{_cell(row.get('static_share_pct'))}% | n/a |"
            )
        if len(top) > 10:
            lines.append(f"\n*Showing top 10 of {len(top)} static mnemonics.*")
    lines.extend(_format_diagnostics_md(diagnostics))
    lines.extend(
        [
            "",
            "> **Legend:** Static instruction counts are NOT runtime execution counts. "
            "`static_disassembly` = instructions stored in the binary (code size); "
            "`dynamic_emulated` = QEMU traced blocks/lines (not silicon cycles); "
            "`dynamic_native` = hardware `perf` counters.",
        ]
    )
    return "\n".join(lines)


def _format_doctor_summary(envelope: dict[str, Any]) -> str:
    data = envelope.get("data") or {}
    diagnostics = envelope.get("diagnostics") or []
    host = data.get("host") or {}
    caps = data.get("capabilities") or {}
    summary = data.get("summary") or {}
    lines = [
        "### `rvkit doctor`",
        "",
        (
            f"- **Host:** `{_cell(host.get('os'))} {_cell(host.get('kernel'))}` "
            f"(`{_cell(host.get('arch'))}`), Python `{_cell(host.get('python_version'))}`"
        ),
        f"- **Tools:** {summary.get('found', 0)}/{summary.get('total', 0)} found",
        "",
        "| Capability | Available |",
        "| --- | :---: |",
    ]
    for cap, ok in caps.items():
        lines.append(f"| `{_cell(cap)}` | {'yes' if ok else 'no'} |")
    lines.extend(
        [
            "",
            "| Tool | Category | Status | Version / Install Hint |",
            "| --- | --- | --- | --- |",
        ]
    )
    for tool in data.get("tools") or []:
        if tool.get("found"):
            detail = _cell(tool.get("version"))
            status = "found"
        else:
            detail = _cell(tool.get("install_hint"))
            status = "missing"
        lines.append(f"| `{_cell(tool.get('name'))}` | `{_cell(tool.get('category'))}` | {status} | {detail} |")
    lines.extend(_format_diagnostics_md(diagnostics))
    return "\n".join(lines)


def format_summary(envelope: dict[str, Any]) -> str:
    """Format a `validate`, `compare`, `compiler`, `runtime`, or `doctor` envelope as Markdown."""
    command = envelope.get("command")
    if command == "validate":
        return _format_validate_summary(envelope)
    if command == "compare":
        return _format_compare_summary(envelope)
    if command == "compiler":
        return _format_compiler_summary(envelope)
    if command == "runtime":
        return _format_runtime_summary(envelope)
    if command == "doctor":
        return _format_doctor_summary(envelope)
    raise ValueError(
        "Summary format is only supported for 'validate', 'compare', 'compiler', 'runtime', "
        f"and 'doctor', got '{command}'."
    )
