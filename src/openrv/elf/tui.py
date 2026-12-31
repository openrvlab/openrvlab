"""Interactive stdlib `curses` ELF section and symbol browser for `rvkit inspect`.

Reuses the structured ``rvkit inspect`` report payload directly (never re-runs
``readelf`` inside ``curses``) and exposes a pure-Python tab/search state
controller testable independently of ``curses``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, Diagnostic, build_envelope

INSPECT_TABS: tuple[str, ...] = (
    "Header",
    "Sections",
    "Program Headers",
    "Notes / Build ID",
    "DWARF / Producer",
    "Symbols",
)


def _fmt_hex(val: Any) -> str:
    if isinstance(val, int):
        return f"0x{val:x}"
    if val is None or val == "":
        return "-"
    return str(val)


def _build_header_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    hdr = data.get("header") or {}
    sizes = data.get("size_summary") or {}
    backend = ((data.get("backend") or {}).get("readelf")) or {}
    rows: list[tuple[str, str]] = [
        ("ELF Header", "header"),
        (f"  Class / Endian: {hdr.get('elf_class') or '-'} / {hdr.get('endianness') or '-'}", "normal"),
        (f"  Machine:        {hdr.get('machine') or '-'}", "normal"),
        (f"  Type:           {hdr.get('elf_type') or '-'}", "normal"),
        (f"  OS / ABI:       {hdr.get('os_abi') or '-'} (v{hdr.get('abi_version') or '0'})", "normal"),
        (f"  RISC-V ABI:     {hdr.get('abi') or '-'} (float: {hdr.get('float_abi') or '-'})", "normal"),
        (f"  Entry point:    {hdr.get('entry_point') or '-'}", "normal"),
        (f"  e_flags:        {hdr.get('flags_raw') or '-'}", "normal"),
        ("", "normal"),
        ("Size Summary", "header"),
        (f"  File bytes:     {sizes.get('file_size_bytes') if sizes.get('file_size_bytes') is not None else '-'}", "normal"),
        (f"  Section count:  {sizes.get('section_count') if sizes.get('section_count') is not None else '-'}", "normal"),
        (f"  .text:          {sizes.get('text_bytes') if sizes.get('text_bytes') is not None else '-'} B", "normal"),
        (f"  .rodata:        {sizes.get('rodata_bytes') if sizes.get('rodata_bytes') is not None else '-'} B", "normal"),
        (f"  .data:          {sizes.get('data_bytes') if sizes.get('data_bytes') is not None else '-'} B", "normal"),
        (f"  .bss:           {sizes.get('bss_bytes') if sizes.get('bss_bytes') is not None else '-'} B", "normal"),
        (f"  Alloc total:    {sizes.get('alloc_bytes') if sizes.get('alloc_bytes') is not None else '-'} B", "normal"),
        ("", "normal"),
        ("Backend", "header"),
        (f"  readelf:        {backend.get('name') or '-'} ({backend.get('version') or 'unknown'})", "normal"),
    ]
    return rows


def _build_sections_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    sections = data.get("sections")
    if sections is None:
        return [("[UNAVAILABLE] Section headers could not be read from readelf.", "warn")]
    if not sections:
        return [("[EMPTY] No section headers present in this ELF.", "warn")]

    rows: list[tuple[str, str]] = [
        (f"{'Idx':>3}  {'Name':<24} {'Type':<14} {'Address':>12} {'Offset':>8} {'Size':>8} {'Flg':<5} {'Aln':>3}", "header"),
    ]
    sec_names: set[str] = set()
    for sec in sections:
        name = str(sec.get("name") or "")
        sec_names.add(name)
        idx = sec.get("index")
        stype = str(sec.get("type") or "")
        addr = _fmt_hex(sec.get("address"))
        off = _fmt_hex(sec.get("offset"))
        size = str(sec.get("size") if sec.get("size") is not None else "-")
        flags = str(sec.get("flags") or "")
        align = str(sec.get("align") if sec.get("align") is not None else "-")
        style = "normal" if name else "dim"
        rows.append((f"{str(idx):>3}  {name:<24} {stype:<14} {addr:>12} {off:>8} {size:>8} {flags:<5} {align:>3}", style))

    missing_notes: list[str] = []
    if ".symtab" not in sec_names:
        missing_notes.append(".symtab missing (binary may be stripped)")
    if ".debug_info" not in sec_names:
        missing_notes.append(".debug_info missing (stripped or built without -g)")
    if missing_notes:
        rows.append(("", "normal"))
        for note in missing_notes:
            rows.append((f"[STRIPPED/ABSENT] {note}", "warn"))
    return rows


def _build_segments_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    segments = data.get("segments")
    if segments is None:
        return [("[UNAVAILABLE] Program headers could not be read from readelf.", "warn")]
    if not segments:
        return [("[NONE] No program headers (typical for relocatable .o objects).", "warn")]

    rows: list[tuple[str, str]] = [
        (f"{'Type':<16} {'Offset':>8} {'VirtAddr':>12} {'PhysAddr':>12} {'FileSiz':>8} {'MemSiz':>8} {'Flg':<5} {'Aln':>4}", "header"),
    ]
    for seg in segments:
        rows.append(
            (
                f"{str(seg.get('type') or ''):<16} {_fmt_hex(seg.get('offset')):>8} "
                f"{_fmt_hex(seg.get('virt_addr')):>12} {_fmt_hex(seg.get('phys_addr')):>12} "
                f"{str(seg.get('file_size') if seg.get('file_size') is not None else '-'):>8} "
                f"{str(seg.get('mem_size') if seg.get('mem_size') is not None else '-'):>8} "
                f"{str(seg.get('flags') or ''):<5} {_fmt_hex(seg.get('align')):>4}",
                "normal",
            )
        )
    return rows


def _build_notes_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    notes = data.get("notes") or {}
    linker_hints = data.get("linker_hints") or []
    rows: list[tuple[str, str]] = [
        ("ELF Notes & Build ID", "header"),
        (f"  Build ID:       {notes.get('build_id') or '(absent)'}", "normal" if notes.get("build_id") else "warn"),
        (
            f"  ABI Tag:        {json.dumps(notes['abi_tag']) if notes.get('abi_tag') is not None else '(absent)'}",
            "normal" if notes.get("abi_tag") is not None else "dim",
        ),
        (f"  Linker hints:   {', '.join(str(h) for h in linker_hints) if linker_hints else '(none detected)'}", "normal"),
        ("", "normal"),
    ]
    note_sections = notes.get("sections")
    if notes.get("present") is False or not note_sections:
        rows.append(("[ABSENT] No ELF note entries found (.note.gnu.build-id / .note.ABI-tag).", "warn"))
        return rows
    if note_sections is None:
        rows.append(("[UNAVAILABLE] Failed to parse ELF notes.", "warn"))
        return rows
    rows.append((f"{'Section':<24} {'Owner':<12} {'Type':<24} {'Size':<10} Description", "header"))
    for entry in note_sections:
        if not isinstance(entry, dict):
            rows.append((str(entry), "normal"))
            continue
        desc = entry.get("description") or entry.get("build_id") or ""
        rows.append(
            (
                f"{str(entry.get('section') or ''):<24} {str(entry.get('owner') or ''):<12} "
                f"{str(entry.get('type') or ''):<24} {str(entry.get('data_size') or ''):<10} {desc}",
                "normal",
            )
        )
    return rows


def _build_dwarf_producer_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    producer = data.get("producer") or {}
    dwarf = data.get("dwarf_producer") or {}
    linker_hints = data.get("linker_hints") or []
    rows: list[tuple[str, str]] = [
        ("Producer (.comment)", "header"),
    ]
    raw_strings = producer.get("raw_strings")
    if producer.get("present") is False or not raw_strings:
        rows.append(("  [ABSENT] No .comment producer strings found.", "warn"))
    elif raw_strings is None:
        rows.append(("  [UNAVAILABLE] Failed to read .comment section.", "warn"))
    else:
        for s in raw_strings:
            rows.append((f"  {s}", "normal"))

    rows.extend(
        [
            ("", "normal"),
            (f"Linker Hints: {', '.join(str(h) for h in linker_hints) if linker_hints else '(none detected)'}", "normal"),
            ("", "normal"),
            ("DWARF DW_AT_producer", "header"),
        ]
    )
    dwarf_status = str(dwarf.get("status") or "not_checked")
    if not dwarf.get("present") or dwarf_status == "not_checked":
        reason = dwarf.get("reason") or "No .debug_info section present (binary may be stripped or compiled without -g)."
        rows.append((f"  [STRIPPED/NOT CHECKED] status={dwarf_status}: {reason}", "warn"))
    else:
        for prod in dwarf.get("producers") or []:
            rows.append((f"  {prod}", "normal"))
        pflags = dwarf.get("producer_flags")
        if pflags:
            rows.append(("", "normal"))
            rows.append(("  Extracted producer flags:", "header"))
            if isinstance(pflags, dict):
                for key, val in pflags.items():
                    if val is not None and val != [] and val != "":
                        rows.append((f"    {key}: {val}", "normal"))
            else:
                rows.append((f"    {pflags}", "normal"))
    return rows


def _build_symbols_rows(data: dict[str, Any]) -> list[tuple[str, str]]:
    sym_block = data.get("symbols") or {}
    entries = sym_block.get("entries")
    if entries is None:
        return [("[UNAVAILABLE] Symbol tables could not be read from readelf.", "warn")]
    if not entries:
        return [("[STRIPPED/ABSENT] No symbols found (.symtab/.dynsym absent or stripped).", "warn")]

    tables = {str(s.get("table") or "") for s in entries}
    rows: list[tuple[str, str]] = []
    if ".symtab" not in tables:
        rows.append(("[STRIPPED] .symtab is absent; showing dynamic symbols only.", "warn"))
        rows.append(("", "normal"))
    rows.append((f"{'Table':<8} {'Value':>12} {'Size':>6} {'Type':<8} {'Bind':<7} {'Ndx':>4}  Name", "header"))
    for sym in entries:
        name = str(sym.get("name") or "")
        rows.append(
            (
                f"{str(sym.get('table') or ''):<8} {_fmt_hex(sym.get('value')):>12} "
                f"{str(sym.get('size') if sym.get('size') is not None else '-'):>6} "
                f"{str(sym.get('type') or ''):<8} {str(sym.get('bind') or ''):<7} "
                f"{str(sym.get('ndx') or ''):>4}  {name}",
                "normal" if name else "dim",
            )
        )
    return rows


class InspectBrowserState:
    """Curses-independent state controller for ``rvkit inspect -i``."""

    def __init__(self, elf_path: str, report: dict[str, Any]) -> None:
        self.elf_path = elf_path
        self.report = report
        data = report.get("data") or {}
        hdr = data.get("header") or {}
        self.summary_label = (
            f"{hdr.get('elf_class') or '-'} / {hdr.get('endianness') or '-'} / {hdr.get('abi') or '-'}"
        )
        self.tabs: tuple[str, ...] = INSPECT_TABS
        self.tab_rows: dict[str, list[tuple[str, str]]] = {
            "Header": _build_header_rows(data),
            "Sections": _build_sections_rows(data),
            "Program Headers": _build_segments_rows(data),
            "Notes / Build ID": _build_notes_rows(data),
            "DWARF / Producer": _build_dwarf_producer_rows(data),
            "Symbols": _build_symbols_rows(data),
        }
        self.active_tab_index: int = 0
        self.search_query: str = ""
        self.scroll_offset: int = 0

    @property
    def active_tab(self) -> str:
        return self.tabs[self.active_tab_index]

    @property
    def filtered_rows(self) -> list[tuple[str, str]]:
        raw_rows = self.tab_rows.get(self.active_tab) or []
        query = self.search_query.strip().lower()
        if not query:
            return raw_rows
        matched: list[tuple[str, str]] = []
        for text, style in raw_rows:
            if style == "header":
                # Keep table column headers if following lines match, or include if header itself matches.
                continue
            if query in text.lower():
                matched.append((text, style))
        if not matched:
            return [(f"(no rows matching '/{self.search_query}/' in {self.active_tab})", "warn")]
        # Preserve a leading table header when tab uses one (Sections / Program Headers / Symbols).
        if raw_rows and raw_rows[0][1] == "header" and self.active_tab in ("Sections", "Program Headers", "Symbols"):
            return [raw_rows[0], *matched]
        return matched

    def set_tab(self, index: int) -> None:
        clamped = max(0, min(len(self.tabs) - 1, index))
        if clamped != self.active_tab_index:
            self.active_tab_index = clamped
            self.scroll_offset = 0

    def step_tab(self, delta: int) -> None:
        self.set_tab((self.active_tab_index + delta) % len(self.tabs))

    def set_search_query(self, query: str) -> None:
        self.search_query = query
        self.scroll_offset = 0

    def scroll(self, delta: int, visible_rows: int = 20) -> None:
        rows = self.filtered_rows
        max_scroll = max(0, len(rows) - max(1, visible_rows))
        self.scroll_offset = max(0, min(max_scroll, self.scroll_offset + delta))


def _interactive_error(
    elf_path: str,
    code: str,
    message: str,
    hint: str | None = None,
) -> dict[str, Any]:
    return build_envelope(
        command="inspect",
        input_path=elf_path,
        status=STATUS_ERROR,
        data={"interactive": True},
        diagnostics=[Diagnostic(level="error", code=code, message=message, hint=hint)],
    )


def _render_screen(
    stdscr: Any,
    curses_mod: Any,
    state: InspectBrowserState,
    attr_accent: int,
    attr_warn: int,
    attr_dim: int,
    prompt_text: str | None = None,
) -> int:
    stdscr.erase()
    height, width = stdscr.getmaxyx()
    if height < 6 or width < 32:
        stdscr.addnstr(0, 0, "Resize terminal larger to view ELF browser (q to quit).", max(1, width - 1))
        stdscr.refresh()
        return 1

    max_w = max(1, width - 1)
    filename = Path(state.elf_path).name
    top_bar = f"rvkit inspect | {filename} | {state.summary_label}"
    stdscr.addnstr(0, 0, top_bar, max_w, curses_mod.A_BOLD | attr_accent)

    # Tab strip
    x = 0
    for idx, tab_name in enumerate(state.tabs):
        token = f"[{idx + 1}] {tab_name}"
        if idx < len(state.tabs) - 1:
            sep = " · "
        else:
            sep = ""
        if x >= max_w:
            break
        attr = (curses_mod.A_REVERSE | curses_mod.A_BOLD) if idx == state.active_tab_index else curses_mod.A_NORMAL
        stdscr.addnstr(1, x, token, max(1, max_w - x), attr)
        x += len(token)
        if sep and x < max_w:
            stdscr.addnstr(1, x, sep, max(1, max_w - x), attr_dim)
            x += len(sep)

    stdscr.hline(2, 0, ord("-"), max_w)

    body_top = 3
    body_bottom = height - 1
    visible_rows = max(1, body_bottom - body_top)

    rows = state.filtered_rows
    max_scroll = max(0, len(rows) - visible_rows)
    state.scroll_offset = max(0, min(state.scroll_offset, max_scroll))
    start = state.scroll_offset
    end = min(len(rows), start + visible_rows)

    style_map = {
        "header": curses_mod.A_BOLD | attr_accent,
        "warn": attr_warn,
        "dim": attr_dim,
        "normal": curses_mod.A_NORMAL,
    }
    for offset, (text, style) in enumerate(rows[start:end]):
        stdscr.addnstr(body_top + offset, 0, text, max_w, style_map.get(style, curses_mod.A_NORMAL))

    if prompt_text is not None:
        bottom = f"/{prompt_text}  (Enter apply · Esc cancel/clear)"
    else:
        q_note = f"  [/{state.search_query}/]" if state.search_query else ""
        range_note = f"  ({start + 1}-{end}/{len(rows)})" if len(rows) > visible_rows else ""
        bottom = f"1-6 or ←/→ Switch tab  ·  ↑/↓ Scroll  ·  / Search rows  ·  q Quit{q_note}{range_note}"
    stdscr.addnstr(height - 1, 0, bottom, max_w, curses_mod.A_REVERSE)
    stdscr.refresh()
    return visible_rows


def _prompt_search(
    stdscr: Any,
    curses_mod: Any,
    state: InspectBrowserState,
    attr_accent: int,
    attr_warn: int,
    attr_dim: int,
) -> None:
    buf = state.search_query
    while True:
        _render_screen(stdscr, curses_mod, state, attr_accent, attr_warn, attr_dim, prompt_text=buf)
        key = stdscr.getch()
        if key in (10, 13, curses_mod.KEY_ENTER):
            state.set_search_query(buf)
            return
        if key == 27:
            state.set_search_query("")
            return
        if key in (curses_mod.KEY_BACKSPACE, 127, 8):
            buf = buf[:-1]
            state.set_search_query(buf)
        elif key == curses_mod.KEY_RESIZE:
            continue
        elif 32 <= key <= 126:
            buf += chr(key)
            state.set_search_query(buf)


def run_interactive_inspect(
    elf_path: str | Path,
    report: dict[str, Any],
) -> dict[str, Any]:
    """Launch the stdlib ``curses`` interactive ELF section and symbol browser."""
    path_str = str(elf_path)
    hint = "Run non-interactively instead: rvkit inspect <file.elf>"

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return _interactive_error(
            path_str,
            "interactive_unavailable",
            "Interactive ELF browser TUI requires an interactive TTY (stdin/stdout).",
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

    state = InspectBrowserState(path_str, report)

    def _main_loop(stdscr: Any) -> None:
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        stdscr.keypad(True)

        attr_accent = curses.A_BOLD
        attr_warn = curses.A_BOLD | curses.A_UNDERLINE
        attr_dim = curses.A_DIM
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

        while True:
            visible_rows = _render_screen(stdscr, curses, state, attr_accent, attr_warn, attr_dim)
            try:
                key = stdscr.getch()
            except KeyboardInterrupt:
                break
            if key in (ord("q"), ord("Q"), 27):
                break
            if ord("1") <= key <= ord("6"):
                state.set_tab(key - ord("1"))
            elif key == curses.KEY_LEFT:
                state.step_tab(-1)
            elif key == curses.KEY_RIGHT:
                state.step_tab(1)
            elif key in (curses.KEY_UP, ord("k")):
                state.scroll(-1, visible_rows=visible_rows)
            elif key in (curses.KEY_DOWN, ord("j")):
                state.scroll(1, visible_rows=visible_rows)
            elif key == curses.KEY_PPAGE:
                state.scroll(-max(1, visible_rows), visible_rows=visible_rows)
            elif key == curses.KEY_NPAGE:
                state.scroll(max(1, visible_rows), visible_rows=visible_rows)
            elif key == ord("/"):
                _prompt_search(stdscr, curses, state, attr_accent, attr_warn, attr_dim)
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
        command="inspect",
        input_path=path_str,
        status=STATUS_SUCCESS,
        data={"interactive": True, "active_tab": state.active_tab},
        diagnostics=[],
    )
