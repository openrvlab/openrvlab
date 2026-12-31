"""Interactive stdlib `curses` disassembly and extension explorer for `rvkit isa`.

Reuses the structured ``rvkit isa`` report payload (never re-runs ``objdump``
inside ``curses``) and exposes a pure-Python filter controller testable
independently of ``curses``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, Diagnostic, build_envelope
from openrv.isa.disassembly import classify_mnemonic_extension, classify_rvv_instruction

FILTER_CATEGORIES: tuple[str, ...] = (
    "All",
    "RVV",
    "C (Compressed)",
    "F / D (Float)",
    "Zba / Zbb (Bitmanip)",
    "Branches / Loads / Stores",
    "Anomalies",
)

_BITMANIP_TAGS = frozenset({"Zba", "Zbb", "Zbc", "Zbs"})

_BRANCH_LOAD_STORE_MNEMONICS = frozenset(
    {
        # Branches and control-flow transfers
        "beq", "bne", "blt", "bge", "bltu", "bgeu",
        "beqz", "bnez", "blez", "bgez", "bltz", "bgtz",
        "bgt", "ble", "bgtu", "bleu",
        "jal", "jalr", "j", "jr", "ret", "call", "tail",
        "c.beqz", "c.bnez", "c.j", "c.jr", "c.jal", "c.jalr",
        # Integer and floating-point loads/stores
        "lb", "lh", "lw", "ld", "lbu", "lhu", "lwu",
        "sb", "sh", "sw", "sd",
        "flw", "fsw", "fld", "fsd",
        "c.lw", "c.ld", "c.sw", "c.sd",
        "c.lwsp", "c.ldsp", "c.swsp", "c.sdsp",
        "c.flw", "c.fld", "c.fsw", "c.fsd",
        "c.flwsp", "c.fldsp", "c.fswsp", "c.fsdsp",
    }
)

_ANOMALY_DIAGNOSTIC_CODES: tuple[str, ...] = (
    "rvv_disassembly_decode_anomalies",
    "draft_rvv_0p7_declared",
    "disassembly_decode_anomalies",
    "rvv_declared_not_observed",
    "no_instructions_decoded",
    "missing_riscv_attributes",
)


def entry_matches_category(entry: dict[str, Any], category: str) -> bool:
    """Return True if a parsed disassembly entry belongs to ``category``."""
    if category == "All":
        return True
    if category == "Anomalies":
        return bool(entry.get("is_anomaly"))
    if entry.get("is_anomaly"):
        return False

    tags = set(entry.get("extension_tags") or ())
    mnemonic = str(entry.get("mnemonic") or "").lower()
    rvv_class = entry.get("rvv_class")

    if category == "RVV":
        return "V" in tags or bool(rvv_class)
    if category == "C (Compressed)":
        return "C" in tags or entry.get("encoding_bytes") == 2 or mnemonic.startswith("c.")
    if category == "F / D (Float)":
        return "F" in tags or "D" in tags
    if category == "Zba / Zbb (Bitmanip)":
        return bool(tags & _BITMANIP_TAGS)
    if category == "Branches / Loads / Stores":
        return mnemonic in _BRANCH_LOAD_STORE_MNEMONICS or rvv_class == "load_store"
    return False


def _entries_from_report_summary(observed: dict[str, Any]) -> list[dict[str, Any]]:
    """Fallback rows built from aggregate ``mnemonics`` when per-PC entries are absent."""
    rows: list[dict[str, Any]] = []
    for item in observed.get("mnemonics") or []:
        mnemonic = str(item.get("mnemonic") or "").lower()
        count = int(item.get("count") or 0)
        if not mnemonic:
            continue
        rvv_class = classify_rvv_instruction(mnemonic)
        tags = classify_mnemonic_extension(mnemonic)
        rows.append(
            {
                "pc": "-",
                "raw_hex": f"x{count}",
                "encoding_bytes": None,
                "mnemonic": mnemonic,
                "operands": f"(summary count: {count})",
                "extension_tags": tags,
                "rvv_class": rvv_class,
                "is_anomaly": False,
            }
        )
    anomaly_count = int(observed.get("decode_anomaly_count") or 0)
    if anomaly_count > 0:
        rows.append(
            {
                "pc": "-",
                "raw_hex": f"x{anomaly_count}",
                "encoding_bytes": None,
                "mnemonic": "<anomaly>",
                "operands": f"({anomaly_count} undecoded/data entries)",
                "extension_tags": [],
                "rvv_class": None,
                "is_anomaly": True,
            }
        )
    return rows


def _extract_anomaly_badge(report: dict[str, Any]) -> str | None:
    codes = {
        str(d.get("code") or "")
        for d in (report.get("diagnostics") or [])
        if isinstance(d, dict)
    }
    for code in _ANOMALY_DIAGNOSTIC_CODES:
        if code in codes:
            return code
    return None


def _build_declared_vs_observed_badges(declared: dict[str, Any], observed: dict[str, Any]) -> list[str]:
    parsed_arch = declared.get("parsed_arch") or {}
    decl_exts = {str(e).lower() for e in (parsed_arch.get("extension_names") or [])}
    vec_attrs = declared.get("vector_attributes") or {}
    vec_summary = observed.get("vector_summary") or {}
    obs_hints = {str(e).upper() for e in (observed.get("inferred_extension_names") or [])}

    rvv_decl = "yes" if vec_attrs.get("declared_vector_present") else "no"
    rvv_obs = int(vec_summary.get("total_vector_instructions") or 0)
    badges = [f"RVV decl:{rvv_decl}/obs:{rvv_obs}"]

    if vec_attrs.get("draft_rvv_0p7_detected"):
        badges.append("XTheadVector 0.7.1:declared")

    c_decl = "yes" if "c" in decl_exts else "no"
    c_obs = int(observed.get("compressed_16bit_count") or 0)
    badges.append(f"C decl:{c_decl}/obs:{c_obs}")

    for ext in ("F", "D", "Zba", "Zbb"):
        d_flag = "yes" if ext.lower() in decl_exts else "no"
        o_flag = "yes" if ext.upper() in obs_hints else "no"
        if d_flag == "yes" or o_flag == "yes":
            badges.append(f"{ext} {d_flag}/{o_flag}")

    return badges


class IsaExplorerState:
    """Curses-independent state and filter controller for ``rvkit isa -i``."""

    def __init__(
        self,
        report: dict[str, Any],
        *,
        entries: list[dict[str, Any]] | None = None,
    ) -> None:
        self.report = report
        data = report.get("data") or {}
        self.declared: dict[str, Any] = data.get("declared_attributes") or {}
        self.observed: dict[str, Any] = data.get("observed_disassembly") or {}

        if entries is not None:
            self.entries: list[dict[str, Any]] = list(entries)
            self.is_summary_mode = False
        elif isinstance(self.observed.get("entries"), list):
            self.entries = list(self.observed["entries"])
            self.is_summary_mode = False
        else:
            self.entries = _entries_from_report_summary(self.observed)
            self.is_summary_mode = True

        self.categories: tuple[str, ...] = FILTER_CATEGORIES
        self.active_category_index: int = 0
        self.active_pane: str = "categories"
        self.mnemonic_query: str = ""
        self.selected_insn_index: int = 0
        self.scroll_offset: int = 0

        self.declared_arch_summary: str = (
            str(self.declared.get("arch_raw"))
            if self.declared.get("arch_raw")
            else ("unavailable" if not self.declared.get("available") else "none")
        )
        total_decoded = self.observed.get("total_decoded_instructions")
        self.total_instructions: int = (
            int(total_decoded) if total_decoded is not None else len(self.entries)
        )
        self.anomaly_badge: str | None = _extract_anomaly_badge(report)
        self.status_badges: list[str] = _build_declared_vs_observed_badges(
            self.declared, self.observed
        )
        self.category_counts: dict[str, int] = {
            cat: sum(1 for entry in self.entries if entry_matches_category(entry, cat))
            for cat in self.categories
        }

    @property
    def active_category(self) -> str:
        return self.categories[self.active_category_index]

    @property
    def filtered_entries(self) -> list[dict[str, Any]]:
        category = self.active_category
        query = self.mnemonic_query.strip().lower()
        out: list[dict[str, Any]] = []
        for entry in self.entries:
            if not entry_matches_category(entry, category):
                continue
            if query:
                haystack = " ".join(
                    [
                        str(entry.get("mnemonic") or ""),
                        str(entry.get("operands") or ""),
                        " ".join(entry.get("extension_tags") or ()),
                    ]
                ).lower()
                if query not in haystack:
                    continue
            out.append(entry)
        return out

    def toggle_pane(self) -> None:
        self.active_pane = "instructions" if self.active_pane == "categories" else "categories"

    def select_category(self, target: int | str) -> None:
        if isinstance(target, str):
            idx = self.categories.index(target)
        else:
            idx = max(0, min(len(self.categories) - 1, target))
        if idx != self.active_category_index:
            self.active_category_index = idx
            self.selected_insn_index = 0
            self.scroll_offset = 0

    def set_mnemonic_query(self, query: str) -> None:
        self.mnemonic_query = query
        self.selected_insn_index = 0
        self.scroll_offset = 0

    def move_selection(self, delta: int, visible_rows: int = 20) -> None:
        if self.active_pane == "categories":
            self.select_category(self.active_category_index + delta)
            return

        rows = self.filtered_entries
        if not rows:
            self.selected_insn_index = 0
            self.scroll_offset = 0
            return
        self.selected_insn_index = max(0, min(len(rows) - 1, self.selected_insn_index + delta))
        if visible_rows > 0:
            if self.selected_insn_index < self.scroll_offset:
                self.scroll_offset = self.selected_insn_index
            elif self.selected_insn_index >= self.scroll_offset + visible_rows:
                self.scroll_offset = self.selected_insn_index - visible_rows + 1


def _interactive_error(
    elf_path: str,
    code: str,
    message: str,
    hint: str | None = None,
) -> dict[str, Any]:
    return build_envelope(
        command="isa",
        input_path=elf_path,
        status=STATUS_ERROR,
        data={"interactive": True},
        diagnostics=[Diagnostic(level="error", code=code, message=message, hint=hint)],
    )


def _format_entry_row(entry: dict[str, Any]) -> str:
    pc = str(entry.get("pc") or "-")
    raw_hex = str(entry.get("raw_hex") or "")
    mnem = str(entry.get("mnemonic") or "")
    operands = str(entry.get("operands") or "")
    if entry.get("is_anomaly"):
        tag = "[ANOMALY]"
    else:
        ext_tags = entry.get("extension_tags") or []
        tag = f"[{','.join(ext_tags)}]" if ext_tags else ""
    body = f"{mnem} {operands}".rstrip()
    return f"{pc:>8}  {raw_hex:<8}  {body:<34} {tag}".rstrip()


def _render_screen(
    stdscr: Any,
    curses_mod: Any,
    state: IsaExplorerState,
    elf_path: str,
    attr_accent: int,
    attr_badge: int,
    attr_anomaly: int,
    prompt_text: str | None = None,
) -> int:
    stdscr.erase()
    height, width = stdscr.getmaxyx()
    if height < 6 or width < 30:
        stdscr.addnstr(
            0,
            0,
            "Resize terminal larger to view ISA explorer (q to quit).",
            max(1, width - 1),
        )
        stdscr.refresh()
        return 1

    max_w = max(1, width - 1)
    filename = Path(elf_path).name
    badge_str = f" | [{state.anomaly_badge}]" if state.anomaly_badge else ""
    top_bar = (
        f"rvkit isa | {filename} | arch: {state.declared_arch_summary} "
        f"| insns: {state.total_instructions}{badge_str}"
    )
    stdscr.addnstr(
        0,
        0,
        top_bar,
        max_w,
        attr_anomaly if state.anomaly_badge else (curses_mod.A_BOLD | attr_accent),
    )
    stdscr.hline(1, 0, ord("-"), max_w)

    body_top = 2
    body_bottom = height - 1
    body_height = max(0, body_bottom - body_top)

    def _draw_categories(top: int, left: int, rows: int, col_w: int) -> None:
        if rows <= 0 or col_w <= 2:
            return
        header_attr = (
            curses_mod.A_BOLD | attr_accent
            if state.active_pane == "categories"
            else curses_mod.A_BOLD
        )
        stdscr.addnstr(top, left, "Filter Categories", col_w, header_attr)
        for idx, cat in enumerate(state.categories):
            y = top + 1 + idx
            if y >= top + rows:
                break
            count = state.category_counts.get(cat, 0)
            is_sel = idx == state.active_category_index
            prefix = ">" if is_sel else " "
            label = f"{prefix} {cat} ({count})"
            if is_sel and state.active_pane == "categories":
                attr = curses_mod.A_REVERSE | curses_mod.A_BOLD
            elif is_sel:
                attr = curses_mod.A_BOLD | attr_accent
            elif cat == "Anomalies" and count > 0:
                attr = attr_anomaly
            else:
                attr = curses_mod.A_NORMAL
            stdscr.addnstr(y, left, label, col_w, attr)

    visible_insn_rows = 1

    def _draw_instructions(top: int, left: int, rows: int, col_w: int) -> int:
        if rows <= 0 or col_w <= 2:
            return 1
        header_attr = (
            curses_mod.A_BOLD | attr_accent
            if state.active_pane == "instructions"
            else curses_mod.A_BOLD
        )
        mode_note = " (summary fallback)" if state.is_summary_mode else ""
        query_note = f"  filter=/{state.mnemonic_query}/" if state.mnemonic_query else ""
        filtered = state.filtered_entries
        header = f"Instructions — {state.active_category} ({len(filtered)}){mode_note}{query_note}"
        stdscr.addnstr(top, left, header, col_w, header_attr)

        row_cursor = top + 1
        if row_cursor < top + rows:
            badges_line = "  ".join(state.status_badges)
            stdscr.addnstr(row_cursor, left, badges_line, col_w, attr_badge)
            row_cursor += 1

        list_rows = max(0, (top + rows) - row_cursor)
        if list_rows <= 0:
            return 1
        if not filtered:
            stdscr.addnstr(row_cursor, left, "(no matching instructions)", col_w)
            return list_rows

        start = max(0, min(state.scroll_offset, max(0, len(filtered) - list_rows)))
        state.scroll_offset = start
        end = min(len(filtered), start + list_rows)
        for offset, entry in enumerate(filtered[start:end]):
            idx = start + offset
            y = row_cursor + offset
            line = _format_entry_row(entry)
            is_sel = idx == state.selected_insn_index
            if is_sel and state.active_pane == "instructions":
                attr = curses_mod.A_REVERSE
            elif entry.get("is_anomaly"):
                attr = attr_anomaly
            else:
                attr = curses_mod.A_NORMAL
            stdscr.addnstr(y, left, line, col_w, attr)
        return list_rows

    if body_height > 0:
        if width >= 84:
            left_w = max(26, min(34, int(width * 0.30)))
            right_left = left_w + 2
            right_w = max(20, max_w - right_left)
            _draw_categories(body_top, 0, body_height, left_w)
            for y in range(body_top, body_bottom):
                try:
                    stdscr.addch(y, left_w + 1, ord("|"))
                except curses_mod.error:
                    pass
            visible_insn_rows = _draw_instructions(body_top, right_left, body_height, right_w)
        else:
            cat_rows = min(len(state.categories) + 1, max(4, body_height // 2))
            insn_rows = max(0, body_height - cat_rows)
            _draw_categories(body_top, 0, cat_rows, max_w)
            visible_insn_rows = _draw_instructions(body_top + cat_rows, 0, insn_rows, max_w)

    if prompt_text is not None:
        bottom = f"/{prompt_text}  (Enter apply · Esc cancel/clear)"
    else:
        bottom = "Tab Switch pane  ·  ↑/↓ Scroll  ·  / Filter by mnemonic  ·  q Quit"
    stdscr.addnstr(height - 1, 0, bottom, max_w, curses_mod.A_REVERSE)
    stdscr.refresh()
    return visible_insn_rows


def _prompt_mnemonic_filter(
    stdscr: Any,
    curses_mod: Any,
    state: IsaExplorerState,
    elf_path: str,
    attr_accent: int,
    attr_badge: int,
    attr_anomaly: int,
) -> None:
    buf = state.mnemonic_query
    while True:
        _render_screen(
            stdscr,
            curses_mod,
            state,
            elf_path,
            attr_accent,
            attr_badge,
            attr_anomaly,
            prompt_text=buf,
        )
        key = stdscr.getch()
        if key in (10, 13, curses_mod.KEY_ENTER):
            state.set_mnemonic_query(buf)
            return
        if key == 27:  # Esc cancels and clears
            state.set_mnemonic_query("")
            return
        if key in (curses_mod.KEY_BACKSPACE, 127, 8):
            buf = buf[:-1]
            state.set_mnemonic_query(buf)
        elif key == curses_mod.KEY_RESIZE:
            continue
        elif 32 <= key <= 126:
            buf += chr(key)
            state.set_mnemonic_query(buf)


def run_interactive_isa(
    elf_path: str | Path,
    report: dict[str, Any],
    *,
    entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Launch the stdlib ``curses`` interactive disassembly and extension explorer."""
    path_str = str(elf_path)
    hint = "Run non-interactively instead: rvkit isa <file.elf>"

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return _interactive_error(
            path_str,
            "interactive_unavailable",
            "Interactive ISA explorer TUI requires an interactive TTY (stdin/stdout).",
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

    if report.get("status") == STATUS_ERROR:
        return report

    state = IsaExplorerState(report, entries=entries)

    def _main_loop(stdscr: Any) -> None:
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        stdscr.keypad(True)

        attr_accent = curses.A_BOLD
        attr_badge = curses.A_NORMAL
        attr_anomaly = curses.A_BOLD | curses.A_REVERSE
        try:
            if curses.has_colors():
                curses.start_color()
                curses.use_default_colors()
                curses.init_pair(1, curses.COLOR_CYAN, -1)
                curses.init_pair(2, curses.COLOR_GREEN, -1)
                curses.init_pair(3, curses.COLOR_YELLOW, -1)
                attr_accent = curses.color_pair(1)
                attr_badge = curses.color_pair(2)
                attr_anomaly = curses.A_BOLD | curses.color_pair(3)
        except curses.error:
            pass

        while True:
            visible_rows = _render_screen(
                stdscr, curses, state, path_str, attr_accent, attr_badge, attr_anomaly
            )
            try:
                key = stdscr.getch()
            except KeyboardInterrupt:
                break
            if key in (ord("q"), ord("Q"), 27):
                break
            if key in (ord("\t"), 9):
                state.toggle_pane()
            elif key in (curses.KEY_UP, ord("k")):
                state.move_selection(-1, visible_rows=visible_rows)
            elif key in (curses.KEY_DOWN, ord("j")):
                state.move_selection(1, visible_rows=visible_rows)
            elif key == curses.KEY_PPAGE:
                state.move_selection(-max(1, visible_rows), visible_rows=visible_rows)
            elif key == curses.KEY_NPAGE:
                state.move_selection(max(1, visible_rows), visible_rows=visible_rows)
            elif key == ord("/"):
                _prompt_mnemonic_filter(
                    stdscr, curses, state, path_str, attr_accent, attr_badge, attr_anomaly
                )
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
        command="isa",
        input_path=path_str,
        status=STATUS_SUCCESS,
        data={"interactive": True, "active_category": state.active_category},
        diagnostics=[],
    )
