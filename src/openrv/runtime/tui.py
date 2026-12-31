"""Interactive stdlib `curses` terminal debugger TUI for `rvkit runtime step` [experimental].

Drives ``RV64IMInterpreter`` directly (zero duplicated instruction decoding or
profile-gating logic) and adds lightweight undo snapshots for instant step-back.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, Diagnostic, build_envelope
from openrv.runtime.interpreter import RV64IMInterpreter, _MASK64, load_elf_interpreter

_ABI_NAMES: tuple[str, ...] = (
    "zero", "ra", "sp", "gp", "tp", "t0", "t1", "t2",
    "s0", "s1", "a0", "a1", "a2", "a3", "a4", "a5",
    "a6", "a7", "s2", "s3", "s4", "s5", "s6", "s7",
    "s8", "s9", "s10", "s11", "t3", "t4", "t5", "t6",
)


@dataclass(frozen=True)
class StepSnapshot:
    """Compact undo snapshot recorded before each interpreter step."""

    pc: int
    changed_reg_old_values: dict[int, int]
    changed_mem_old_values: list[tuple[int, int | None]]
    step_index: int
    halted: bool
    halt_reason: str | None
    profile_trap: dict[str, Any] | None
    prev_changed_regs: frozenset[int]


class StepSession:
    """Curses-independent state controller wrapping ``RV64IMInterpreter``."""

    def __init__(
        self,
        interp: RV64IMInterpreter,
        *,
        elf_path: str,
        entry_point: int,
        max_steps: int = 1000,
        breakpoints: set[int] | None = None,
    ) -> None:
        self.interp = interp
        self.elf_path = elf_path
        self.entry_point = entry_point
        self.max_steps = max_steps
        self.breakpoints: set[int] = set(breakpoints or ())
        self.trace: list[dict[str, Any]] = []
        self.undo_stack: list[StepSnapshot] = []
        self.last_changed_regs: set[int] = set()
        self.banner_message: str | None = self._compute_banner()

    def _compute_banner(self) -> str | None:
        reason = self.interp.halt_reason
        if not reason:
            return None
        if reason == "profile_extension_disallowed":
            trap = self.interp.profile_trap or {}
            msg = trap.get("message")
            if msg:
                return str(msg)
            prof = self.interp.profile_name or "unknown"
            return f"SIGILL (simulated on {prof}): instruction requires a disallowed extension."
        if reason == "unsupported_rvv_instruction":
            return (
                f"Stopped at 0x{self.interp.pc:x}: RVV vector instructions are not "
                "implemented in the experimental RV64I/M/C interpreter."
            )
        if reason == "breakpoint_hit":
            return f"Paused at breakpoint 0x{self.interp.pc:x}."
        if reason == "step_limit_reached":
            return f"Stopped: reached max_steps ({self.max_steps})."
        return f"Halted: {reason} at PC 0x{self.interp.pc:x}."

    def step_forward(self) -> dict[str, Any] | None:
        """Execute one instruction and push an undo snapshot."""
        if self.interp.halted:
            self.banner_message = self._compute_banner()
            return None
        if self.interp.steps >= self.max_steps:
            self.interp.halt_reason = "step_limit_reached"
            self.banner_message = self._compute_banner()
            return None

        pc_before = self.interp.pc
        step_before = self.interp.steps
        halted_before = self.interp.halted
        reason_before = self.interp.halt_reason
        trap_before = self.interp.profile_trap
        prev_changed = frozenset(self.last_changed_regs)

        if not self.interp.halted:
            self.interp.halt_reason = None

        mem_undo: list[tuple[int, int | None]] = []
        orig_write_u = self.interp.write_u

        def _recording_write_u(addr: int, size: int, val: int) -> None:
            base = addr & _MASK64
            for i in range(size):
                byte_addr = (base + i) & _MASK64
                mem_undo.append((byte_addr, self.interp.mem.get(byte_addr)))
            orig_write_u(addr, size, val)

        self.interp.write_u = _recording_write_u  # type: ignore[method-assign]
        try:
            event = self.interp.step()
        finally:
            self.interp.write_u = orig_write_u  # type: ignore[method-assign]

        reg_deltas = event.get("reg_deltas") or {}
        changed_old: dict[int, int] = {}
        changed_indices: set[int] = set()
        for reg_name, delta in reg_deltas.items():
            if reg_name.startswith("x") and reg_name[1:].isdigit():
                idx = int(reg_name[1:], 10)
                changed_old[idx] = int(delta["before"])
                changed_indices.add(idx)

        self.undo_stack.append(
            StepSnapshot(
                pc=pc_before,
                changed_reg_old_values=changed_old,
                changed_mem_old_values=mem_undo,
                step_index=step_before,
                halted=halted_before,
                halt_reason=reason_before,
                profile_trap=trap_before,
                prev_changed_regs=prev_changed,
            )
        )
        self.trace.append(event)
        self.last_changed_regs = changed_indices
        self.banner_message = self._compute_banner()
        return event

    def step_back(self) -> bool:
        """Restore the interpreter to the previous snapshot if available."""
        if not self.undo_stack:
            return False
        snap = self.undo_stack.pop()
        last_event = self.trace.pop()

        self.interp.pc = snap.pc
        for reg_idx, old_val in snap.changed_reg_old_values.items():
            self.interp.regs[reg_idx] = old_val
        for byte_addr, old_byte in reversed(snap.changed_mem_old_values):
            if old_byte is None:
                self.interp.mem.pop(byte_addr, None)
            else:
                self.interp.mem[byte_addr] = old_byte

        mnemonic = last_event.get("mnemonic")
        if mnemonic and mnemonic in self.interp.histogram:
            self.interp.histogram[mnemonic] -= 1
            if self.interp.histogram[mnemonic] <= 0:
                del self.interp.histogram[mnemonic]

        self.interp.steps = snap.step_index
        self.interp.halted = snap.halted
        self.interp.halt_reason = snap.halt_reason
        self.interp.profile_trap = snap.profile_trap
        self.last_changed_regs = set(snap.prev_changed_regs)
        self.banner_message = self._compute_banner()
        return True

    def run_to_stop(self) -> int:
        """Step forward until halted, trap, breakpoint, or ``max_steps``."""
        executed = 0
        while not self.interp.halted and self.interp.steps < self.max_steps:
            if executed > 0 and self.interp.pc in self.breakpoints:
                self.interp.halt_reason = "breakpoint_hit"
                self.banner_message = self._compute_banner()
                break
            event = self.step_forward()
            if event is None:
                break
            executed += 1
        if not self.interp.halted and self.interp.steps >= self.max_steps and self.interp.halt_reason is None:
            self.interp.halt_reason = "step_limit_reached"
            self.banner_message = self._compute_banner()
        return executed

    def to_envelope(self) -> dict[str, Any]:
        """Build a schema v1.0 envelope summarizing the current session state."""
        data: dict[str, Any] = {
            "subcommand": "step",
            "experimental": True,
            "interactive": True,
            "entry_point": self.entry_point,
            "steps": self.interp.steps,
            "final_pc": self.interp.pc,
            "halted": self.interp.halted,
            "halt_reason": self.interp.halt_reason,
            "registers": {f"x{i}": self.interp.regs[i] for i in range(32)},
            "histogram": dict(self.interp.histogram.most_common()),
            "trace": list(self.trace),
            "caveats": [
                "Experimental RV64I/RV64IM + common RV64C subset interpreter only (no RV64A/F/D/V or Linux syscalls)."
            ],
        }
        if self.interp.profile_name is not None:
            data["profile"] = self.interp._profile_summary()
            data["caveats"].append(
                "Profile-aware extension gating is a simulated educational check (no cycle counts, no Linux syscall emulation, not silicon execution)."
            )
        return build_envelope(
            command="runtime",
            input_path=self.elf_path,
            status=STATUS_SUCCESS,
            data=data,
            diagnostics=[],
        )


def _interactive_error(elf_path: str, code: str, message: str, hint: str | None = None) -> dict[str, Any]:
    return build_envelope(
        command="runtime",
        input_path=elf_path,
        status=STATUS_ERROR,
        data={"subcommand": "step", "experimental": True, "interactive": True},
        diagnostics=[Diagnostic(level="error", code=code, message=message, hint=hint)],
    )


def _render_screen(stdscr: Any, curses_mod: Any, session: StepSession, attr_accent: int, attr_changed: int, attr_trap: int) -> None:
    stdscr.erase()
    height, width = stdscr.getmaxyx()
    if height < 4 or width < 20:
        stdscr.addnstr(0, 0, "[experimental] Resize terminal larger to view debugger.", max(1, width - 1))
        stdscr.refresh()
        return

    max_w = max(1, width - 1)
    filename = Path(session.elf_path).name
    prof_label = f" | Profile: {session.interp.profile_name}" if session.interp.profile_name else ""
    status_label = session.interp.halt_reason or "ready"
    top_bar = (
        f"[experimental] {filename}{prof_label} | "
        f"PC: 0x{session.interp.pc:x} | Steps: {session.interp.steps}/{session.max_steps} | "
        f"Status: {status_label}"
    )
    stdscr.addnstr(0, 0, top_bar, max_w, curses_mod.A_BOLD | attr_accent)
    stdscr.hline(1, 0, ord("-"), max_w)

    body_top = 2
    body_bottom = height - 2
    body_height = max(0, body_bottom - body_top)

    def _draw_trace(top: int, left: int, rows: int, col_w: int) -> None:
        if rows <= 0 or col_w <= 2:
            return
        stdscr.addnstr(top, left, "Trace / Disassembly", col_w, curses_mod.A_BOLD | attr_accent)
        list_rows = max(0, rows - 1)
        if not session.trace:
            if list_rows > 0:
                stdscr.addnstr(top + 1, left, f"(ready at PC 0x{session.interp.pc:x} — press n/Space)", col_w)
            return
        visible = session.trace[-list_rows:] if list_rows > 0 else []
        for idx, entry in enumerate(visible):
            is_active = idx == len(visible) - 1
            prefix = ">" if is_active else " "
            line = f"{prefix} 0x{entry['pc']:x}: {entry.get('insn', '')}  {entry.get('mnemonic', '')}"
            attr = curses_mod.A_REVERSE if is_active else curses_mod.A_NORMAL
            stdscr.addnstr(top + 1 + idx, left, line, col_w, attr)

    def _draw_registers(top: int, left: int, rows: int, col_w: int) -> None:
        if rows <= 0 or col_w <= 2:
            return
        stdscr.addnstr(top, left, "Registers (x0-x31, changed highlighted)", col_w, curses_mod.A_BOLD | attr_accent)
        reg_rows = max(0, rows - 1)
        two_col = col_w >= 54 and reg_rows >= 16
        if two_col:
            half_w = col_w // 2
            for row in range(16):
                y = top + 1 + row
                if y >= top + rows:
                    break
                for col, base in ((0, 0), (1, 16)):
                    idx = base + row
                    text = f"x{idx:<2} {_ABI_NAMES[idx]:<4} 0x{session.interp.regs[idx]:016x}"
                    attr = attr_changed if idx in session.last_changed_regs else curses_mod.A_NORMAL
                    stdscr.addnstr(y, left + col * half_w, text, half_w - 1, attr)
        else:
            for idx in range(min(32, reg_rows)):
                y = top + 1 + idx
                text = f"x{idx:<2} {_ABI_NAMES[idx]:<4} 0x{session.interp.regs[idx]:016x}"
                attr = attr_changed if idx in session.last_changed_regs else curses_mod.A_NORMAL
                stdscr.addnstr(y, left, text, col_w, attr)

    if body_height > 0:
        if width >= 92:
            left_w = max(28, int(width * 0.40))
            right_left = left_w + 1
            right_w = max(20, max_w - right_left)
            _draw_trace(body_top, 0, body_height, left_w - 1)
            for y in range(body_top, body_bottom):
                try:
                    stdscr.addch(y, left_w, ord("|"))
                except curses_mod.error:
                    pass
            _draw_registers(body_top, right_left, body_height, right_w)
        else:
            trace_rows = max(3, body_height // 2)
            reg_rows = max(0, body_height - trace_rows)
            _draw_trace(body_top, 0, trace_rows, max_w)
            _draw_registers(body_top + trace_rows, 0, reg_rows, max_w)

    if height >= 3:
        banner = session.banner_message or ""
        if banner:
            is_trap = session.interp.halt_reason in ("profile_extension_disallowed", "unsupported_rvv_instruction", "illegal_instruction")
            attr = attr_trap if is_trap else (curses_mod.A_BOLD | attr_accent)
            stdscr.addnstr(height - 2, 0, banner, max_w, attr)

    controls = "n/Space/-> Step  ·  b/<- Back  ·  r Run to halt/trap  ·  q Quit"
    stdscr.addnstr(height - 1, 0, controls, max_w, curses_mod.A_REVERSE)
    stdscr.refresh()


def run_interactive_step(
    elf_path: str | Path,
    *,
    profile: str | dict[str, Any] | None = None,
    max_steps: int = 1000,
    breakpoints: list[str] | None = None,
    sp_init: int = 0x7FFF0000,
) -> dict[str, Any]:
    """Launch the stdlib ``curses`` interactive step debugger for an ELF64 RISC-V binary."""
    path_str = str(elf_path)
    hint = "Run non-interactively instead: rvkit runtime step <file.elf> [--profile <board>]"

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return _interactive_error(
            path_str,
            "interactive_unavailable",
            "Interactive runtime step TUI requires an interactive TTY (stdin/stdout).",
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

    loaded, err_env = load_elf_interpreter(
        elf_path,
        max_steps=max_steps,
        sp_init=sp_init,
        breakpoints=breakpoints,
        profile=profile,
    )
    if err_env is not None or loaded is None:
        return err_env or _interactive_error(path_str, "unsupported_elf", "Failed to load ELF.")

    interp, e_entry, _loaded_segments, bp_set, _watch_specs, _loaded_profile = loaded
    session = StepSession(
        interp,
        elf_path=path_str,
        entry_point=e_entry,
        max_steps=max_steps,
        breakpoints=bp_set,
    )

    def _main_loop(stdscr: Any) -> None:
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        stdscr.keypad(True)

        attr_accent = curses.A_BOLD
        attr_changed = curses.A_BOLD | curses.A_UNDERLINE
        attr_trap = curses.A_BOLD | curses.A_REVERSE
        try:
            if curses.has_colors():
                curses.start_color()
                curses.use_default_colors()
                curses.init_pair(1, curses.COLOR_CYAN, -1)
                curses.init_pair(2, curses.COLOR_YELLOW, -1)
                curses.init_pair(3, curses.COLOR_RED, -1)
                attr_accent = curses.color_pair(1)
                attr_changed = curses.A_BOLD | curses.color_pair(2)
                attr_trap = curses.A_BOLD | curses.color_pair(3)
        except curses.error:
            pass

        while True:
            _render_screen(stdscr, curses, session, attr_accent, attr_changed, attr_trap)
            try:
                key = stdscr.getch()
            except KeyboardInterrupt:
                break
            if key in (ord("q"), ord("Q"), 27):
                break
            if key in (ord("n"), ord("N"), ord(" "), curses.KEY_RIGHT):
                session.step_forward()
            elif key in (ord("b"), ord("B"), curses.KEY_LEFT):
                session.step_back()
            elif key in (ord("r"), ord("R")):
                session.run_to_stop()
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

    return session.to_envelope()
