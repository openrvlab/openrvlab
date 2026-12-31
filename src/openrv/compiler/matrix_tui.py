"""Interactive stdlib `curses` matrix builder and pairwise diff viewer.

Drives the existing ``run_matrix()`` runner (zero duplicated compilation or
regression logic) with a curses-independent state controller testable headless.
"""

from __future__ import annotations

import shlex
import sys
import textwrap
from typing import Any

from openrv.compiler.builder import ALLOWED_BUILD_OPT_LEVELS, ALLOWED_TOOLCHAINS
from openrv.compiler.runner import _resolve_compiler, run_matrix, source_defines_custom_start
from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, Diagnostic, build_envelope
from openrv.validation.loader import list_builtin_profile_details


def detect_matrix_toolchains(search_path: str | None = None) -> dict[str, bool]:
    """Return live availability for each matrix toolchain using runner resolution."""
    availability: dict[str, bool] = {}
    for tc in ALLOWED_TOOLCHAINS:
        path, _name = _resolve_compiler(tc, elf_class="ELF64", search_path=search_path)
        availability[tc] = path is not None
    return availability


def _normalize_opt(opt: str) -> str:
    clean = opt.strip().lstrip("-")
    return clean or "O2"


def _fmt_num(val: int | float | None, suffix: str = "") -> str:
    if val is None:
        return "-"
    if isinstance(val, float):
        return f"{val:.2f}{suffix}"
    return f"{val}{suffix}"


def _fmt_delta(entry: dict[str, Any] | None, *, include_pct: bool = False, unit: str = "") -> str:
    if not isinstance(entry, dict):
        return "n/a"
    base = entry.get("baseline")
    cand = entry.get("candidate")
    delta = entry.get("delta")
    if delta is None:
        return f"{_fmt_num(base, unit)} -> {_fmt_num(cand, unit)} (delta n/a)"
    sign = "+" if delta > 0 else ""
    pct_str = ""
    if include_pct and entry.get("percent_change") is not None:
        pct = entry["percent_change"]
        psign = "+" if pct > 0 else ""
        pct_str = f" ({psign}{pct}%)"
    return f"{_fmt_num(base, unit)} -> {_fmt_num(cand, unit)} ({sign}{delta}{unit}{pct_str})"


class MatrixTuiState:
    """Curses-independent state controller for builder, results, and diff views."""

    def __init__(
        self,
        source: str,
        *,
        profiles: list[dict[str, Any]] | None = None,
        initial_profiles: list[str] | None = None,
        initial_toolchains: list[str] | None = None,
        initial_opt_level: str = "O2",
        toolchain_available: dict[str, bool] | None = None,
        baseline: str | None = None,
        debug: bool = False,
        nostdlib: bool | None = None,
        fail_on_regression: bool = False,
    ) -> None:
        self.source = source
        self.profile_details: list[dict[str, Any]] = (
            list(profiles) if profiles is not None else list_builtin_profile_details()
        )
        builtin_names = [str(p["name"]) for p in self.profile_details]

        self.toolchains: tuple[str, ...] = ALLOWED_TOOLCHAINS
        self.toolchain_available: dict[str, bool] = (
            dict(toolchain_available)
            if toolchain_available is not None
            else {tc: True for tc in self.toolchains}
        )
        self.opt_levels: tuple[str, ...] = ALLOWED_BUILD_OPT_LEVELS
        self.debug = debug
        self.fail_on_regression = fail_on_regression
        self.requested_baseline = baseline
        self.nostdlib_auto_detected: bool = source_defines_custom_start(source)
        self.nostdlib: bool = self.nostdlib_auto_detected if nostdlib is None else bool(nostdlib)

        if initial_profiles:
            chosen_profiles = [p.strip() for p in initial_profiles if p.strip()]
            self.selected_profiles: list[str] = list(dict.fromkeys(chosen_profiles))
            for custom in self.selected_profiles:
                if custom not in builtin_names:
                    self.profile_details.append({"name": custom, "description": "Custom profile path"})
                    builtin_names.append(custom)
        else:
            defaults = [n for n in ("rv64gc", "rv64gcv", "banana-pi-f3", "visionfive2") if n in builtin_names]
            self.selected_profiles = defaults[:2] if len(defaults) >= 2 else builtin_names[:2]

        if initial_toolchains:
            self.selected_toolchains: list[str] = [
                t.strip() for t in initial_toolchains if t.strip() in self.toolchains
            ]
        else:
            avail = [tc for tc in self.toolchains if self.toolchain_available.get(tc)]
            self.selected_toolchains = avail or list(self.toolchains)

        norm_opt = _normalize_opt(initial_opt_level)
        if norm_opt not in self.opt_levels:
            norm_opt = "O2"
        self.selected_opt_levels: list[str] = [norm_opt]

        self.view: str = "builder"
        self.builder_items: list[tuple[str, str]] = (
            [("toolchain", tc) for tc in self.toolchains]
            + [("opt", opt) for opt in self.opt_levels]
            + [("flag", "nostdlib")]
            + [("profile", str(p["name"])) for p in self.profile_details]
        )
        self.builder_cursor: int = 0
        self.builder_scroll: int = 0
        self.status_message: str = ""

        self.matrix_envelope: dict[str, Any] | None = None
        self.results_rows: list[dict[str, Any]] = []
        self.result_cursor: int = 0
        self.result_scroll: int = 0
        self.diff_scroll: int = 0

    def _ordered_selected_profiles(self) -> list[str]:
        all_names = [str(p["name"]) for p in self.profile_details]
        return [n for n in all_names if n in self.selected_profiles]

    def _ordered_selected_toolchains(self) -> list[str]:
        return [tc for tc in self.toolchains if tc in self.selected_toolchains]

    def _ordered_selected_opts(self) -> list[str]:
        return [opt for opt in self.opt_levels if opt in self.selected_opt_levels]

    def effective_baseline(self) -> str | None:
        if self.requested_baseline:
            return self.requested_baseline
        profs = self._ordered_selected_profiles()
        return profs[0] if profs else None

    def can_run(self) -> bool:
        return bool(
            self._ordered_selected_profiles()
            and self._ordered_selected_toolchains()
            and self._ordered_selected_opts()
        )

    def preview_command(self) -> str:
        profs = self._ordered_selected_profiles() or ["<select-profile>"]
        tcs = self._ordered_selected_toolchains() or ["<select-toolchain>"]
        opts = self._ordered_selected_opts() or ["O2"]
        base = self.effective_baseline()
        src_q = shlex.quote(self.source)
        profs_q = ",".join(profs)
        tcs_q = ",".join(tcs)
        parts: list[str] = []
        for opt in opts:
            cmd = f"rvkit compiler matrix {src_q} --profiles {profs_q} --toolchains {tcs_q} -O {opt}"
            if self.debug:
                cmd += " -g"
            if self.nostdlib:
                cmd += " --nostdlib"
            if base:
                cmd += f" --baseline {shlex.quote(base)}"
            if self.fail_on_regression:
                cmd += " --fail-on-regression"
            parts.append(cmd)
        return " && ".join(parts)

    def is_item_selected(self, kind: str, value: str) -> bool:
        if kind == "toolchain":
            return value in self.selected_toolchains
        if kind == "opt":
            return value in self.selected_opt_levels
        if kind == "flag" and value == "nostdlib":
            return self.nostdlib
        return value in self.selected_profiles

    def toggle_current(self) -> None:
        if self.view != "builder" or not self.builder_items:
            return
        kind, value = self.builder_items[self.builder_cursor]
        if kind == "flag" and value == "nostdlib":
            self.nostdlib = not self.nostdlib
            self.status_message = ""
            return
        if kind == "toolchain":
            bucket = self.selected_toolchains
        elif kind == "opt":
            bucket = self.selected_opt_levels
        else:
            bucket = self.selected_profiles
        if value in bucket:
            bucket.remove(value)
        else:
            bucket.append(value)
        self.status_message = ""

    def move_cursor(self, delta: int, visible_rows: int = 16) -> None:
        if self.view == "builder":
            if not self.builder_items:
                return
            self.builder_cursor = max(0, min(len(self.builder_items) - 1, self.builder_cursor + delta))
            if visible_rows > 0:
                if self.builder_cursor < self.builder_scroll:
                    self.builder_scroll = self.builder_cursor
                elif self.builder_cursor >= self.builder_scroll + visible_rows:
                    self.builder_scroll = self.builder_cursor - visible_rows + 1
        elif self.view == "results":
            if not self.results_rows:
                return
            self.result_cursor = max(0, min(len(self.results_rows) - 1, self.result_cursor + delta))
            if visible_rows > 0:
                if self.result_cursor < self.result_scroll:
                    self.result_scroll = self.result_cursor
                elif self.result_cursor >= self.result_scroll + visible_rows:
                    self.result_scroll = self.result_cursor - visible_rows + 1
        elif self.view == "diff":
            self.diff_scroll = max(0, self.diff_scroll + delta)

    def load_results(self, envelopes: list[tuple[str, dict[str, Any]]]) -> None:
        """Populate View 2 rows from one or more ``run_matrix()`` envelopes."""
        rows: list[dict[str, Any]] = []
        primary_env: dict[str, Any] | None = None
        for opt_label, env in envelopes:
            if primary_env is None:
                primary_env = env
            data = env.get("data") or {}
            cells = data.get("cells") or []
            deltas = {
                str(d.get("candidate_id")): d
                for d in (data.get("baseline_deltas") or [])
                if isinstance(d, dict)
            }
            baseline_meta = data.get("baseline") or {}
            resolved_base_id = baseline_meta.get("resolved_id")
            cell_by_id = {str(c.get("id")): c for c in cells if isinstance(c, dict)}
            for cell in cells:
                if not isinstance(cell, dict):
                    continue
                cid = str(cell.get("id") or "")
                metrics = cell.get("metrics") or {}
                delta_entry = deltas.get(cid)
                base_cell = (
                    cell_by_id.get(str(delta_entry.get("baseline_id")))
                    if delta_entry
                    else cell_by_id.get(str(resolved_base_id))
                )
                rows.append(
                    {
                        "id": f"{cid}@{opt_label}" if len(envelopes) > 1 else cid,
                        "cell_id": cid,
                        "opt_level": opt_label,
                        "profile": str(cell.get("profile") or ""),
                        "toolchain": str(cell.get("toolchain") or ""),
                        "code_size_bytes": metrics.get("code_size_bytes"),
                        "rvv_density_pct": metrics.get("rvv_density_pct"),
                        "vset_count": metrics.get("vset_count"),
                        "elapsed_ms": metrics.get("elapsed_ms"),
                        "validate_result": cell.get("validate_result") or ("compiled" if cell.get("compiled") else "error"),
                        "status": str(cell.get("status") or ""),
                        "regressed": bool(delta_entry.get("regressed")) if delta_entry else False,
                        "is_baseline": delta_entry is None and cid == resolved_base_id,
                        "cell": cell,
                        "delta_entry": delta_entry,
                        "baseline_cell": base_cell,
                    }
                )
        self.matrix_envelope = primary_env
        self.results_rows = rows
        self.result_cursor = 0
        self.result_scroll = 0
        self.diff_scroll = 0
        self.view = "results"

    def format_result_row(self, row: dict[str, Any]) -> str:
        prof = str(row.get("profile") or "")
        tc = str(row.get("toolchain") or "")
        opt = str(row.get("opt_level") or "")
        text_b = _fmt_num(row.get("code_size_bytes"))
        rvv_d = _fmt_num(row.get("rvv_density_pct"), "%")
        vset = _fmt_num(row.get("vset_count"))
        val = str(row.get("validate_result") or "-")
        tag = " [BASE]" if row.get("is_baseline") else (" [REGR]" if row.get("regressed") else "")
        return f"{prof:<20} {tc:<6} -{opt:<3} {text_b:>7} {rvv_d:>8} {vset:>5}  {val}{tag}"

    def build_diff_lines(self, row_index: int | None = None) -> list[str]:
        if not self.results_rows:
            return ["(no matrix results available)"]
        idx = self.result_cursor if row_index is None else max(0, min(len(self.results_rows) - 1, row_index))
        row = self.results_rows[idx]
        cell = row.get("cell") or {}
        delta = row.get("delta_entry")

        lines = [
            f"Cell:        {row['id']}  ({row['toolchain']} / {row['profile']} / -{row['opt_level']})",
            f"Status:      {row['status']}  (validate: {row['validate_result']})",
            f"Flags:       {' '.join(cell.get('derived_flags') or []) or 'n/a'}",
            "",
        ]
        if delta:
            lines.extend(
                [
                    f"Compared vs: {delta.get('baseline_id')}",
                    f".text bytes: {_fmt_delta(delta.get('code_size'), include_pct=True, unit=' B')}",
                    f"RVV density: {_fmt_delta(delta.get('rvv_density_pct'), unit=' pp')}",
                    f"vset* count: {_fmt_delta(delta.get('vset_count'))}",
                    f"Compile ms:  {_fmt_delta(delta.get('compile_time_ms'), include_pct=True, unit=' ms')}",
                ]
            )
            regressions = delta.get("regressions") or []
            lines.append("")
            if regressions:
                lines.append("Regressions:")
                for reg in regressions:
                    lines.append(f"  [WARN] {reg.get('metric')}: {reg.get('reason')}")
            else:
                lines.append("Regressions: none")
        elif row.get("is_baseline"):
            lines.extend(
                [
                    "Role:        Baseline cell (reference for pairwise deltas)",
                    f".text bytes: {_fmt_num(row.get('code_size_bytes'), ' B')}",
                    f"RVV density: {_fmt_num(row.get('rvv_density_pct'), '%')}",
                    f"vset* count: {_fmt_num(row.get('vset_count'))}",
                    f"Compile ms:  {_fmt_num(row.get('elapsed_ms'), ' ms')}",
                ]
            )
        else:
            lines.append("Baseline diff: unavailable (no matching baseline cell in run)")

        diags = cell.get("diagnostics") or []
        if diags:
            lines.append("")
            lines.append("Diagnostics:")
            for diag in diags:
                lines.append(f"  [{str(diag.get('level') or 'info').upper()}] {diag.get('code')}: {diag.get('message')}")
                if diag.get("hint"):
                    lines.append(f"  Hint: {diag.get('hint')}")
        return lines

    def wrap_diff_lines(self, width: int, row_index: int | None = None) -> list[str]:
        """Wrap diff lines to ``width`` columns so long diagnostics remain readable."""
        wrap_w = max(20, width)
        wrapped: list[str] = []
        for raw_line in self.build_diff_lines(row_index):
            if not raw_line:
                wrapped.append("")
                continue
            for part in raw_line.splitlines() or [""]:
                if not part:
                    wrapped.append("")
                    continue
                wrapped.extend(
                    textwrap.wrap(
                        part,
                        width=wrap_w,
                        replace_whitespace=False,
                        drop_whitespace=False,
                        subsequent_indent="    ",
                    )
                    or [part]
                )
        return wrapped

    def go_back(self) -> None:
        if self.view == "diff":
            self.view = "results"
            self.diff_scroll = 0
        elif self.view == "results":
            self.view = "builder"


def _interactive_error(source: str, code: str, message: str, hint: str | None = None) -> dict[str, Any]:
    return build_envelope(
        command="compiler",
        input_path=source,
        status=STATUS_ERROR,
        data={"subcommand": "matrix", "interactive": True},
        diagnostics=[Diagnostic(level="error", code=code, message=message, hint=hint)],
    )


def _render_builder(
    stdscr: Any,
    curses_mod: Any,
    state: MatrixTuiState,
    attr_accent: int,
    attr_warn: int,
) -> int:
    height, width = stdscr.getmaxyx()
    max_w = max(1, width - 1)
    title = f"rvkit compiler matrix — Builder | Source: {state.source}"
    stdscr.addnstr(0, 0, title, max_w, curses_mod.A_BOLD | attr_accent)
    stdscr.hline(1, 0, ord("-"), max_w)

    preview = f"Preview: {state.preview_command()}"
    stdscr.addnstr(height - 2, 0, preview, max_w, attr_accent)

    list_top = 2
    list_bottom = max(list_top, height - 3 if state.status_message else height - 2)
    visible_rows = max(1, list_bottom - list_top)

    start = max(0, min(state.builder_scroll, max(0, len(state.builder_items) - visible_rows)))
    state.builder_scroll = start
    end = min(len(state.builder_items), start + visible_rows)

    profile_desc = {str(p["name"]): str(p.get("description") or "") for p in state.profile_details}
    for offset, (kind, value) in enumerate(state.builder_items[start:end]):
        idx = start + offset
        y = list_top + offset
        checked = "[x]" if state.is_item_selected(kind, value) else "[ ]"
        if kind == "toolchain":
            avail = "available" if state.toolchain_available.get(value) else "missing"
            line = f"{checked} Toolchain: {value:<8} ({avail})"
        elif kind == "opt":
            line = f"{checked} Opt level: -{value}"
        elif kind == "flag" and value == "nostdlib":
            auto_note = " (auto: custom _start() detected)" if state.nostdlib_auto_detected else ""
            line = f"{checked} Flag:      Bare-metal (-nostdlib){auto_note}"
        else:
            desc = profile_desc.get(value, "")
            line = f"{checked} Profile:   {value:<20} {desc}"
        attr = curses_mod.A_REVERSE if idx == state.builder_cursor else curses_mod.A_NORMAL
        if kind == "toolchain" and not state.toolchain_available.get(value) and idx != state.builder_cursor:
            attr = attr_warn
        stdscr.addnstr(y, 0, line, max_w, attr)

    if state.status_message and height >= 4:
        stdscr.addnstr(height - 3, 0, state.status_message, max_w, attr_warn)
    return visible_rows


def _render_results(
    stdscr: Any,
    curses_mod: Any,
    state: MatrixTuiState,
    attr_accent: int,
    attr_warn: int,
) -> int:
    height, width = stdscr.getmaxyx()
    max_w = max(1, width - 1)
    title = f"rvkit compiler matrix — Results ({len(state.results_rows)} cells) | Source: {state.source}"
    stdscr.addnstr(0, 0, title, max_w, curses_mod.A_BOLD | attr_accent)
    header = f"{'Profile':<20} {'TC':<6} {'Opt':<4} {'.text':>7} {'RVV%':>8} {'vset*':>5}  Validation"
    stdscr.addnstr(1, 0, header, max_w, curses_mod.A_BOLD)
    stdscr.hline(2, 0, ord("-"), max_w)

    list_top = 3
    list_bottom = max(list_top, height - 1)
    visible_rows = max(1, list_bottom - list_top)

    if not state.results_rows:
        stdscr.addnstr(list_top, 0, "(no cells executed)", max_w)
        return visible_rows

    start = max(0, min(state.result_scroll, max(0, len(state.results_rows) - visible_rows)))
    state.result_scroll = start
    end = min(len(state.results_rows), start + visible_rows)
    for offset, row in enumerate(state.results_rows[start:end]):
        idx = start + offset
        y = list_top + offset
        line = state.format_result_row(row)
        if idx == state.result_cursor:
            attr = curses_mod.A_REVERSE
        elif row.get("regressed") or row.get("validate_result") == "fail":
            attr = attr_warn
        else:
            attr = curses_mod.A_NORMAL
        stdscr.addnstr(y, 0, line, max_w, attr)
    return visible_rows


def _render_diff(
    stdscr: Any,
    curses_mod: Any,
    state: MatrixTuiState,
    attr_accent: int,
    attr_warn: int,
) -> int:
    height, width = stdscr.getmaxyx()
    max_w = max(1, width - 1)
    row = state.results_rows[state.result_cursor] if state.results_rows else {}
    title = f"rvkit compiler matrix — Pairwise Diff: {row.get('id', 'n/a')}"
    stdscr.addnstr(0, 0, title, max_w, curses_mod.A_BOLD | attr_accent)
    stdscr.hline(1, 0, ord("-"), max_w)

    lines = state.wrap_diff_lines(max_w)
    list_top = 2
    visible_rows = max(1, (height - 1) - list_top)
    max_scroll = max(0, len(lines) - visible_rows)
    state.diff_scroll = max(0, min(state.diff_scroll, max_scroll))
    for offset, line in enumerate(lines[state.diff_scroll : state.diff_scroll + visible_rows]):
        attr = attr_warn if ("[WARN]" in line or "[ERROR]" in line or line.lstrip().startswith("Hint:")) else curses_mod.A_NORMAL
        stdscr.addnstr(list_top + offset, 0, line, max_w, attr)
    return visible_rows


def run_interactive_matrix(
    source: str,
    *,
    profiles: list[str] | None = None,
    toolchains: list[str] | None = None,
    opt_level: str = "O2",
    debug: bool = False,
    nostdlib: bool | None = None,
    output_dir: str | None = None,
    baseline: str | None = None,
    fail_on_regression: bool = False,
    max_code_size_regression_pct: float = 10.0,
    max_compile_time_regression_pct: float = 50.0,
    max_vset_increase: int = 0,
    search_path: str | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Launch the stdlib ``curses`` interactive matrix builder and diff viewer."""
    hint = "Run non-interactively instead: rvkit compiler matrix <source> --profiles <p1,p2>"

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return _interactive_error(
            source,
            "interactive_unavailable",
            "Interactive compiler matrix TUI requires an interactive TTY (stdin/stdout).",
            hint=hint,
        )

    try:
        import curses
    except ImportError as exc:
        return _interactive_error(
            source,
            "interactive_unavailable",
            f"Python 'curses' module is not available in this environment: {exc}",
            hint=hint,
        )

    state = MatrixTuiState(
        source,
        initial_profiles=profiles,
        initial_toolchains=toolchains,
        initial_opt_level=opt_level,
        toolchain_available=detect_matrix_toolchains(search_path=search_path),
        baseline=baseline,
        debug=debug,
        nostdlib=nostdlib,
        fail_on_regression=fail_on_regression,
    )

    def _execute_selected(stdscr: Any, curses_mod: Any, attr_accent: int) -> None:
        height, width = stdscr.getmaxyx()
        stdscr.erase()
        msg = f"Running matrix: {state.preview_command()} ..."
        stdscr.addnstr(max(0, height // 2), 0, msg, max(1, width - 1), curses_mod.A_BOLD | attr_accent)
        stdscr.refresh()

        profs = state._ordered_selected_profiles()
        tcs = state._ordered_selected_toolchains()
        opts = state._ordered_selected_opts()
        eff_base = state.effective_baseline()
        envelopes: list[tuple[str, dict[str, Any]]] = []
        for opt in opts:
            env = run_matrix(
                source,
                profiles=profs,
                toolchains=tcs,
                opt_level=f"-{opt}",
                debug=debug,
                nostdlib=state.nostdlib,
                output_dir=output_dir,
                baseline=eff_base,
                fail_on_regression=fail_on_regression,
                max_code_size_regression_pct=max_code_size_regression_pct,
                max_compile_time_regression_pct=max_compile_time_regression_pct,
                max_vset_increase=max_vset_increase,
                search_path=search_path,
                timeout=timeout,
            )
            envelopes.append((opt, env))
        state.load_results(envelopes)

    def _main_loop(stdscr: Any) -> None:
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        stdscr.keypad(True)

        attr_accent = curses.A_BOLD
        attr_warn = curses.A_BOLD | curses.A_UNDERLINE
        try:
            if curses.has_colors():
                curses.start_color()
                curses.use_default_colors()
                curses.init_pair(1, curses.COLOR_CYAN, -1)
                curses.init_pair(2, curses.COLOR_YELLOW, -1)
                attr_accent = curses.color_pair(1)
                attr_warn = curses.A_BOLD | curses.color_pair(2)
        except curses.error:
            pass

        controls = "Space Toggle  ·  Enter Run / Inspect Diff  ·  b Back to builder  ·  q Quit"

        while True:
            stdscr.erase()
            height, width = stdscr.getmaxyx()
            if height < 6 or width < 32:
                stdscr.addnstr(
                    0,
                    0,
                    "Resize terminal larger to view matrix TUI (q to quit).",
                    max(1, width - 1),
                )
                stdscr.refresh()
                visible_rows = 1
            else:
                if state.view == "builder":
                    visible_rows = _render_builder(stdscr, curses, state, attr_accent, attr_warn)
                elif state.view == "results":
                    visible_rows = _render_results(stdscr, curses, state, attr_accent, attr_warn)
                else:
                    visible_rows = _render_diff(stdscr, curses, state, attr_accent, attr_warn)
                stdscr.addnstr(height - 1, 0, controls, max(1, width - 1), curses.A_REVERSE)
                stdscr.refresh()

            try:
                key = stdscr.getch()
            except KeyboardInterrupt:
                break

            if key in (ord("q"), ord("Q"), 27):
                break
            if key in (curses.KEY_UP, ord("k")):
                state.move_cursor(-1, visible_rows=visible_rows)
            elif key in (curses.KEY_DOWN, ord("j")):
                state.move_cursor(1, visible_rows=visible_rows)
            elif key == curses.KEY_PPAGE:
                state.move_cursor(-max(1, visible_rows), visible_rows=visible_rows)
            elif key == curses.KEY_NPAGE:
                state.move_cursor(max(1, visible_rows), visible_rows=visible_rows)
            elif key == ord(" ") and state.view == "builder":
                state.toggle_current()
            elif key in (10, 13, curses.KEY_ENTER):
                if state.view == "builder":
                    if not state.can_run():
                        state.status_message = "Select at least 1 toolchain, 1 opt level, and 1 profile."
                    else:
                        _execute_selected(stdscr, curses, attr_accent)
                elif state.view == "results" and state.results_rows:
                    state.diff_scroll = 0
                    state.view = "diff"
            elif key in (ord("b"), ord("B")):
                state.go_back()
            elif key == curses.KEY_RESIZE:
                continue

    try:
        curses.wrapper(_main_loop)
    except KeyboardInterrupt:
        pass
    except curses.error as exc:
        return _interactive_error(
            source,
            "interactive_unavailable",
            f"Could not initialize curses interactive terminal: {exc}",
            hint=hint,
        )

    if state.matrix_envelope is not None:
        return state.matrix_envelope
    return build_envelope(
        command="compiler",
        input_path=source,
        status=STATUS_SUCCESS,
        data={"subcommand": "matrix", "interactive": True, "cells": []},
        diagnostics=[],
    )
