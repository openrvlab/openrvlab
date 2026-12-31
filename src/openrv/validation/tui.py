"""Interactive stdlib `curses` multi-board compatibility explorer for `rvkit validate`.

Evaluates a single ELF binary once against all 26 built-in profiles using the
existing ``load_profile()``, ``collect_validation_evidence()``, and
``evaluate_profile()`` helpers, and exposes a pure-Python state controller
testable independently of ``curses``.
"""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path
from typing import Any

from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, Diagnostic, build_envelope
from openrv.validation.evaluator import evaluate_profile
from openrv.validation.loader import list_builtin_profiles, load_profile
from openrv.validation.validator import collect_validation_evidence

VALIDATED_CLOUD_V_BOARDS: frozenset[str] = frozenset({"banana-pi-f3", "visionfive2"})


def classify_profile_tier(profile: dict[str, Any]) -> str:
    """Return an honest verification tier tag for a built-in profile."""
    name = str(profile.get("name") or "")
    if name in VALIDATED_CLOUD_V_BOARDS:
        return "validated"
    if str(profile.get("status") or "").lower() == "provisional":
        return "provisional"
    desc = str(profile.get("description") or "").lower()
    if desc.startswith("provisional") or "provisional" in desc:
        return "provisional"
    if name == "qemu-riscv64-virt":
        return "emulated"
    return "baseline"


def _remediation_hint(check: dict[str, Any], *, strict: bool) -> str | None:
    status = str(check.get("status") or "")
    rule_id = str(check.get("id") or "")
    if status == "pass":
        return None
    if status in ("unknown", "not_checked"):
        if strict:
            return "Resolve missing ELF metadata/tooling or press 's' to switch to standard mode."
        return None
    if rule_id.startswith("ext.disallowed_observed."):
        ext = rule_id.split(".", 2)[2]
        return f"Disassembly observed '{ext}' instructions; inspect with `rvkit isa -i` or rebuild without '{ext}'."
    if rule_id.startswith("ext.disallowed."):
        ext = rule_id.split(".", 2)[2]
        return f"Rebuild without extension '{ext}' (or target a profile supporting '{ext}')."
    if rule_id.startswith("ext.required."):
        ext = rule_id.split(".", 2)[2]
        return f"Rebuild with '-march' including '{ext}' (e.g. via `rvkit build --profile <board>`)."
    if rule_id == "isa.base":
        return "Declared base ISA does not match this board; rebuild for the expected XLEN/base ISA."
    if rule_id.startswith("elf."):
        return "ELF header/ABI mismatch; rebuild with matching target triple, -march, and -mabi flags."
    if rule_id.startswith("tool.required."):
        role = rule_id.split(".", 2)[2]
        return f"Install a RISC-V '{role}' backend on PATH (run `rvkit doctor` for hints)."
    return "Inspect rule evidence above and rebuild with `rvkit build --profile <board>`."


def evaluate_all_builtin_profiles(
    evidence: dict[str, Any],
    *,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Evaluate cached ELF evidence against every built-in target profile."""
    results: list[dict[str, Any]] = []
    for name in list_builtin_profiles():
        profile, source, err = load_profile(name)
        if err is not None or profile is None:
            continue
        checks, summary = evaluate_profile(
            profile,
            header=evidence.get("header"),
            declared_attributes=evidence.get("declared_attributes"),
            observed_disassembly=evidence.get("observed_disassembly"),
            backends=evidence.get("backend") or {"readelf": None, "objdump": None},
        )
        incomplete = int(summary["unknown"]) + int(summary["not_checked"])
        failed = int(summary["fail"]) > 0 or (strict and incomplete > 0)
        results.append(
            {
                "name": profile["name"],
                "description": profile.get("description") or "",
                "source": source,
                "tier": classify_profile_tier(profile),
                "summary": summary,
                "checks": checks,
                "failed": failed,
                "result": "fail" if failed else "pass",
            }
        )
    return results


class ValidateExplorerState:
    """Curses-independent state controller for ``rvkit validate -i``."""

    def __init__(
        self,
        elf_path: str,
        results: list[dict[str, Any]],
        *,
        strict: bool = False,
    ) -> None:
        self.elf_path = elf_path
        self.results: list[dict[str, Any]] = list(results)
        self.strict: bool = strict
        self.failed_only: bool = False
        self.active_pane: str = "profiles"
        self.selected_index: int = 0
        self.scroll_offset: int = 0
        self.breakdown_scroll: int = 0
        self._recompute_results()

    def _recompute_results(self) -> None:
        for row in self.results:
            summary = row.get("summary") or {}
            incomplete = int(summary.get("unknown", 0)) + int(summary.get("not_checked", 0))
            failed = int(summary.get("fail", 0)) > 0 or (self.strict and incomplete > 0)
            row["failed"] = failed
            row["result"] = "fail" if failed else "pass"

    @property
    def visible_results(self) -> list[dict[str, Any]]:
        if self.failed_only:
            return [r for r in self.results if r.get("failed")]
        return self.results

    @property
    def pass_count(self) -> int:
        return sum(1 for r in self.results if not r.get("failed"))

    @property
    def fail_count(self) -> int:
        return sum(1 for r in self.results if r.get("failed"))

    @property
    def provisional_count(self) -> int:
        return sum(1 for r in self.results if r.get("tier") == "provisional")

    @property
    def selected_row(self) -> dict[str, Any] | None:
        rows = self.visible_results
        if not rows:
            return None
        self.selected_index = max(0, min(len(rows) - 1, self.selected_index))
        return rows[self.selected_index]

    def toggle_pane(self) -> None:
        self.active_pane = "breakdown" if self.active_pane == "profiles" else "profiles"

    def toggle_failed_only(self) -> None:
        self.failed_only = not self.failed_only
        self.selected_index = 0
        self.scroll_offset = 0
        self.breakdown_scroll = 0

    def toggle_strict(self) -> None:
        self.strict = not self.strict
        self._recompute_results()
        rows = self.visible_results
        if not rows:
            self.selected_index = 0
            self.scroll_offset = 0
            self.breakdown_scroll = 0
        elif self.selected_index >= len(rows):
            self.selected_index = len(rows) - 1
            self.breakdown_scroll = 0

    def move_selection(self, delta: int, visible_rows: int = 18, *, breakdown_total: int = 0) -> None:
        if self.active_pane == "breakdown":
            max_scroll = max(0, breakdown_total - max(1, visible_rows))
            self.breakdown_scroll = max(0, min(max_scroll, self.breakdown_scroll + delta))
            return
        rows = self.visible_results
        if not rows:
            self.selected_index = 0
            self.scroll_offset = 0
            self.breakdown_scroll = 0
            return
        new_idx = max(0, min(len(rows) - 1, self.selected_index + delta))
        if new_idx != self.selected_index:
            self.selected_index = new_idx
            self.breakdown_scroll = 0
        if visible_rows > 0:
            if self.selected_index < self.scroll_offset:
                self.scroll_offset = self.selected_index
            elif self.selected_index >= self.scroll_offset + visible_rows:
                self.scroll_offset = self.selected_index - visible_rows + 1

    def format_breakdown_lines(self, width: int) -> list[tuple[str, str]]:
        """Return ``(text, style)`` lines for the highlighted board's rule breakdown."""
        row = self.selected_row
        if row is None:
            return [("No profiles match the current filter.", "normal")]
        wrap_w = max(20, width)
        summary = row["summary"]
        lines: list[tuple[str, str]] = [
            (f"{row['name']}  [{row['result'].upper()}]  ({row['tier']})", "pass" if not row["failed"] else "fail"),
            (
                f"Checks: {summary['pass']} pass, {summary['fail']} fail, "
                f"{summary['unknown']} unknown, {summary['not_checked']} not_checked",
                "normal",
            ),
            ("", "normal"),
        ]
        for check in row.get("checks") or []:
            status = str(check.get("status") or "unknown")
            style = (
                "pass"
                if status == "pass"
                else ("fail" if status == "fail" or (self.strict and status in ("unknown", "not_checked")) else "warn")
            )
            header = f"[{status.upper():<11}] {check.get('id')}: {check.get('evidence')}"
            for part in textwrap.wrap(header, width=wrap_w, subsequent_indent="              ") or [header]:
                lines.append((part, style))
            hint = _remediation_hint(check, strict=self.strict)
            if hint:
                hint_txt = f"    Hint: {hint}"
                for part in textwrap.wrap(hint_txt, width=wrap_w, subsequent_indent="          ") or [hint_txt]:
                    lines.append((part, "warn"))
        return lines


def _interactive_error(
    elf_path: str,
    code: str,
    message: str,
    hint: str | None = None,
) -> dict[str, Any]:
    return build_envelope(
        command="validate",
        input_path=elf_path,
        status=STATUS_ERROR,
        data={"interactive": True},
        diagnostics=[Diagnostic(level="error", code=code, message=message, hint=hint)],
    )


def _render_screen(
    stdscr: Any,
    curses_mod: Any,
    state: ValidateExplorerState,
    attr_accent: int,
    attr_pass: int,
    attr_fail: int,
    attr_warn: int,
) -> tuple[int, int, int]:
    stdscr.erase()
    height, width = stdscr.getmaxyx()
    if height < 6 or width < 32:
        stdscr.addnstr(0, 0, "Resize terminal larger to view compatibility explorer (q to quit).", max(1, width - 1))
        stdscr.refresh()
        return 1, 1, 0

    max_w = max(1, width - 1)
    filename = Path(state.elf_path).name
    mode_label = "strict" if state.strict else "standard"
    filt_label = " | failed-only" if state.failed_only else ""
    top_bar = (
        f"rvkit validate | {filename} | mode: {mode_label}{filt_label} | "
        f"{state.pass_count} PASS / {state.fail_count} FAIL / {state.provisional_count} provisional"
    )
    stdscr.addnstr(0, 0, top_bar, max_w, curses_mod.A_BOLD | attr_accent)
    stdscr.hline(1, 0, ord("-"), max_w)

    body_top = 2
    body_bottom = height - 1
    body_height = max(0, body_bottom - body_top)

    def _draw_profiles(top: int, left: int, rows_avail: int, col_w: int) -> int:
        if rows_avail <= 0 or col_w <= 4:
            return 1
        visible = state.visible_results
        header_attr = (
            curses_mod.A_BOLD | attr_accent
            if state.active_pane == "profiles"
            else curses_mod.A_BOLD
        )
        stdscr.addnstr(top, left, f"Board Profiles ({len(visible)}/{len(state.results)})", col_w, header_attr)
        list_rows = max(1, rows_avail - 1)
        if not visible:
            stdscr.addnstr(top + 1, left, "(no matching profiles)", col_w)
            return list_rows
        start = max(0, min(state.scroll_offset, max(0, len(visible) - list_rows)))
        state.scroll_offset = start
        end = min(len(visible), start + list_rows)
        for offset, row in enumerate(visible[start:end]):
            idx = start + offset
            y = top + 1 + offset
            badge = "PASS" if not row["failed"] else "FAIL"
            is_sel = idx == state.selected_index
            prefix = ">" if is_sel else " "
            line = f"{prefix} {row['name']:<20} {badge:<4} [{row['tier']}]"
            if is_sel and state.active_pane == "profiles":
                attr = curses_mod.A_REVERSE | curses_mod.A_BOLD
            elif is_sel:
                attr = curses_mod.A_BOLD | attr_accent
            else:
                attr = attr_pass if not row["failed"] else attr_fail
            stdscr.addnstr(y, left, line, col_w, attr)
        return list_rows

    def _draw_breakdown(top: int, left: int, rows_avail: int, col_w: int) -> tuple[int, int]:
        if rows_avail <= 0 or col_w <= 4:
            return 1, 0
        all_lines = state.format_breakdown_lines(col_w)
        list_rows = max(1, rows_avail - 1)
        max_scroll = max(0, len(all_lines) - list_rows)
        state.breakdown_scroll = max(0, min(state.breakdown_scroll, max_scroll))
        start = state.breakdown_scroll
        end = min(len(all_lines), start + list_rows)
        header_attr = (
            curses_mod.A_BOLD | attr_accent
            if state.active_pane == "breakdown"
            else curses_mod.A_BOLD
        )
        range_note = f" ({start + 1}-{end}/{len(all_lines)})" if len(all_lines) > list_rows else ""
        stdscr.addnstr(top, left, f"Rule Breakdown{range_note}", col_w, header_attr)
        style_map = {
            "pass": attr_pass,
            "fail": attr_fail,
            "warn": attr_warn,
            "normal": curses_mod.A_NORMAL,
        }
        for idx, (text, style) in enumerate(all_lines[start:end]):
            stdscr.addnstr(top + 1 + idx, left, text, col_w, style_map.get(style, curses_mod.A_NORMAL))
        return list_rows, len(all_lines)

    visible_profile_rows = 1
    visible_breakdown_rows = 1
    breakdown_total = 0
    if body_height > 0:
        if width >= 92:
            left_w = max(38, min(42, int(width * 0.40)))
            right_left = left_w + 2
            right_w = max(24, max_w - right_left)
            visible_profile_rows = _draw_profiles(body_top, 0, body_height, left_w)
            for y in range(body_top, body_bottom):
                try:
                    stdscr.addch(y, left_w + 1, ord("|"))
                except curses_mod.error:
                    pass
            visible_breakdown_rows, breakdown_total = _draw_breakdown(body_top, right_left, body_height, right_w)
        else:
            prof_rows = max(4, body_height // 2)
            det_rows = max(0, body_height - prof_rows)
            visible_profile_rows = _draw_profiles(body_top, 0, prof_rows, max_w)
            visible_breakdown_rows, breakdown_total = _draw_breakdown(body_top + prof_rows, 0, det_rows, max_w)

    controls = "Tab Switch pane  ·  ↑/↓ Scroll  ·  f Failed only  ·  s Strict  ·  q Quit"
    stdscr.addnstr(height - 1, 0, controls, max_w, curses_mod.A_REVERSE)
    stdscr.refresh()
    return visible_profile_rows, visible_breakdown_rows, breakdown_total


def run_interactive_validate(
    elf_path: str | Path,
    *,
    strict: bool = False,
    search_path: str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Launch the stdlib ``curses`` multi-board compatibility explorer."""
    path_str = str(elf_path)
    hint = "Run non-interactively instead: rvkit validate <file.elf> --profile <board>"

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return _interactive_error(
            path_str,
            "interactive_unavailable",
            "Interactive validate compatibility explorer requires an interactive TTY (stdin/stdout).",
            hint=hint,
        )

    try:
        import curses
    except ImportError as exc:
        return _interactive_error(
            path_str,
            "interactive_unavailable",
            f"Python 'curses' module is not available in this environment: {exc}",
            hint=hint,
        )

    evidence, diagnostics, fatal_err = collect_validation_evidence(
        elf_path, search_path=search_path, timeout=timeout
    )
    if fatal_err is not None or evidence is None:
        return build_envelope(
            command="validate",
            input_path=path_str,
            status=STATUS_ERROR,
            data={"interactive": True},
            diagnostics=diagnostics if diagnostics else ([fatal_err] if fatal_err is not None else []),
        )

    results = evaluate_all_builtin_profiles(evidence, strict=strict)
    state = ValidateExplorerState(path_str, results, strict=strict)

    def _main_loop(stdscr: Any) -> None:
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        stdscr.keypad(True)

        attr_accent = curses.A_BOLD
        attr_pass = curses.A_BOLD
        attr_fail = curses.A_BOLD | curses.A_REVERSE
        attr_warn = curses.A_UNDERLINE
        try:
            if curses.has_colors():
                curses.start_color()
                curses.use_default_colors()
                curses.init_pair(1, curses.COLOR_CYAN, -1)
                curses.init_pair(2, curses.COLOR_GREEN, -1)
                curses.init_pair(3, curses.COLOR_RED, -1)
                curses.init_pair(4, curses.COLOR_YELLOW, -1)
                attr_accent = curses.color_pair(1)
                attr_pass = curses.color_pair(2)
                attr_fail = curses.A_BOLD | curses.color_pair(3)
                attr_warn = curses.color_pair(4)
        except curses.error:
            pass

        while True:
            visible_prof, visible_brk, brk_total = _render_screen(
                stdscr, curses, state, attr_accent, attr_pass, attr_fail, attr_warn
            )
            active_rows = visible_brk if state.active_pane == "breakdown" else visible_prof
            try:
                key = stdscr.getch()
            except KeyboardInterrupt:
                break
            if key in (ord("q"), ord("Q"), 27):
                break
            if key in (ord("\t"), 9):
                state.toggle_pane()
            elif key in (curses.KEY_UP, ord("k")):
                state.move_selection(-1, visible_rows=active_rows, breakdown_total=brk_total)
            elif key in (curses.KEY_DOWN, ord("j")):
                state.move_selection(1, visible_rows=active_rows, breakdown_total=brk_total)
            elif key == curses.KEY_PPAGE:
                state.move_selection(-max(1, active_rows), visible_rows=active_rows, breakdown_total=brk_total)
            elif key == curses.KEY_NPAGE:
                state.move_selection(max(1, active_rows), visible_rows=active_rows, breakdown_total=brk_total)
            elif key in (ord("f"), ord("F")):
                state.toggle_failed_only()
            elif key in (ord("s"), ord("S")):
                state.toggle_strict()
            elif key == curses.KEY_RESIZE:
                continue

    try:
        curses.wrapper(_main_loop)
    except KeyboardInterrupt:
        pass
    except curses.error as exc:
        return _interactive_error(
            path_str,
            "interactive_unavailable",
            f"Could not initialize curses interactive terminal: {exc}",
            hint=hint,
        )

    return build_envelope(
        command="validate",
        input_path=path_str,
        status=STATUS_SUCCESS,
        data={
            "interactive": True,
            "strict": state.strict,
            "pass_count": state.pass_count,
            "fail_count": state.fail_count,
            "provisional_count": state.provisional_count,
            "total_profiles": len(state.results),
        },
        diagnostics=[],
    )
