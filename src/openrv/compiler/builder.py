"""Student-friendly profile-driven build command (`rvkit build`) and curses wizard.

Derives explicit RISC-V ``-march`` / ``-mabi`` flags from target profiles,
always prints the exact compiler command line, invokes compilers strictly via
``shell=False`` argument arrays, and optionally runs strict profile validation
on the generated ELF.
"""

from __future__ import annotations

import re
import shlex
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from openrv.compiler.detect import detect_toolchains
from openrv.compiler.flags import derive_compiler_flags
from openrv.compiler.runner import _install_hint, _resolve_compiler
from openrv.core.models import (
    STATUS_ERROR,
    STATUS_SUCCESS,
    STATUS_VALIDATION_FAILED,
    Diagnostic,
    build_envelope,
)
from openrv.core.runner import run_tool
from openrv.core.tools import probe_tool_version
from openrv.validation.loader import list_builtin_profile_details, load_profile
from openrv.validation.validator import validate_elf

ALLOWED_BUILD_OPT_LEVELS: tuple[str, ...] = ("O0", "O2", "O3", "Os")
ALLOWED_TOOLCHAINS: tuple[str, ...] = ("gcc", "clang")
_START_DEF_RE = re.compile(r"\b_start\s*\(")
_MAIN_DEF_RE = re.compile(r"\bmain\s*\(")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"//[^\n]*")


def source_defines_custom_start(source_path: str | Path) -> bool:
    """Return True if a small C source appears to define ``_start()`` without ``main()``."""
    path = Path(source_path)
    if not path.is_file():
        return False
    try:
        if path.stat().st_size > 256 * 1024:
            return False
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    stripped = _LINE_COMMENT_RE.sub("", _BLOCK_COMMENT_RE.sub("", text))
    return bool(_START_DEF_RE.search(stripped)) and not bool(_MAIN_DEF_RE.search(stripped))


def _compile_failure_hint(stderr: str, *, nostdlib: bool) -> str | None:
    if not stderr:
        return None
    if "multiple definition of" in stderr and "_start" in stderr:
        return (
            "This source defines its own _start entry point (bare-metal/freestanding). "
            "Re-run with --nostdlib to link without Scrt1.o/libc."
        )
    if "undefined reference to" in stderr and "`main'" in stderr and not nostdlib:
        return (
            "No main() function was found during linking. Define main(), pass --nostdlib "
            "if the source defines _start, or compile an object file with -c."
        )
    return None


def format_command_line(argv: list[str]) -> str:
    """Format an argument array into a copy-pasteable shell string for display only."""
    return shlex.join(argv)


def preview_build_command(
    *,
    source: str,
    profile: dict[str, Any],
    toolchain: str,
    output_path: str | None = None,
    opt_level: str = "O2",
    debug: bool = False,
    static: bool = False,
    nostdlib: bool = False,
    search_path: str | None = None,
) -> tuple[list[str], str]:
    """Build the preview compiler argv and display command string without executing."""
    expectations = profile.get("expectations") or {}
    elf_class = expectations.get("elf_class")
    compiler_path, requested_name = _resolve_compiler(
        toolchain, elf_class=elf_class, search_path=search_path
    )
    compiler_token = compiler_path or requested_name or toolchain
    flags = derive_compiler_flags(profile, toolchain=toolchain, opt_level=opt_level, debug=debug)
    if static:
        flags.append("-static")
    if nostdlib:
        flags.append("-nostdlib")
    src_display = source.strip() or "<source.c>"
    out_display = (
        output_path.strip()
        if (output_path and output_path.strip())
        else f"{Path(src_display).stem}.{profile['name']}.elf"
    )
    argv = [compiler_token, *flags, src_display, "-o", out_display]
    return argv, format_command_line(argv)


def build_with_profile(
    source: str | Path,
    profile_ref: str,
    *,
    output_path: str | Path | None = None,
    toolchain: str = "gcc",
    opt_level: str = "O2",
    debug: bool = False,
    static: bool = False,
    nostdlib: bool = False,
    validate: bool = True,
    search_path: str | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Compile ``source`` using flags derived from ``profile_ref`` and optionally validate."""
    source_str = str(source)
    source_path = Path(source)

    if toolchain not in ALLOWED_TOOLCHAINS:
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={"subcommand": "build"},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="invalid_toolchain",
                    message=f"Unsupported toolchain '{toolchain}' (expected 'gcc' or 'clang').",
                )
            ],
        )

    if not source_path.exists():
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={"subcommand": "build"},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="file_not_found",
                    message=f"Source file does not exist: {source_path}",
                    hint="Verify the source file path and try again.",
                )
            ],
        )

    if not source_path.is_file():
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={"subcommand": "build"},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="not_a_file",
                    message=f"Source path is not a regular file: {source_path}",
                )
            ],
        )

    profile, profile_source, profile_err = load_profile(profile_ref)
    if profile_err is not None or profile is None:
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={"subcommand": "build", "profile": {"requested": profile_ref}},
            diagnostics=[profile_err] if profile_err is not None else [],
        )

    # Validate flags before probing PATH so invalid flags fail fast everywhere.
    try:
        flags = derive_compiler_flags(profile, toolchain=toolchain, opt_level=opt_level, debug=debug)
    except ValueError as exc:
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={
                "subcommand": "build",
                "toolchain": toolchain,
                "profile": {"name": profile["name"], "source": profile_source},
            },
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="invalid_compiler_flags",
                    message=str(exc),
                )
            ],
        )
    if static:
        flags.append("-static")
    if nostdlib:
        flags.append("-nostdlib")

    elf_class = (profile.get("expectations") or {}).get("elf_class")
    compiler_path, requested_name = _resolve_compiler(
        toolchain, elf_class=elf_class, search_path=search_path
    )
    if compiler_path is None:
        return build_envelope(
            command="compiler",
            input_path=source_str,
            status=STATUS_ERROR,
            data={
                "subcommand": "build",
                "toolchain": toolchain,
                "profile": {"name": profile["name"], "source": profile_source},
                "derived_flags": flags,
            },
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="tool_not_found",
                    message=f"Required compiler '{requested_name}' was not found on PATH.",
                    hint=_install_hint(toolchain),
                )
            ],
        )

    toolchain_version = probe_tool_version(compiler_path, timeout=5.0)
    src_arg = str(source_path.resolve()) if source_path.name.startswith("-") else str(source_path)

    with tempfile.TemporaryDirectory(prefix="rvkit-build-") as tmp_dir:
        if output_path is None:
            out_elf = Path(tmp_dir) / f"{source_path.stem}.{toolchain}.{profile['name']}.elf"
        else:
            out_elf = Path(output_path)
            if out_elf.parent and not out_elf.parent.exists():
                out_elf.parent.mkdir(parents=True, exist_ok=True)
        out_arg = str(out_elf.resolve()) if out_elf.name.startswith("-") else str(out_elf)

        argv = [compiler_path, *flags, src_arg, "-o", out_arg]
        cmd_line = format_command_line(argv)

        start_ns = time.perf_counter_ns()
        res = run_tool(argv, timeout=timeout)
        elapsed_ms = round((time.perf_counter_ns() - start_ns) / 1_000_000.0, 4)

        build_record: dict[str, Any] = {
            "toolchain": toolchain,
            "compiler_name": requested_name,
            "compiler_path": compiler_path,
            "compiler_version": toolchain_version,
            "profile": {
                "name": profile["name"],
                "source": profile_source,
            },
            "derived_flags": flags,
            "argv": argv,
            "command_line": cmd_line,
            "output_path": str(out_elf) if output_path is not None else None,
            "static": static,
            "nostdlib": nostdlib,
            "validate_enabled": validate,
            "returncode": res.returncode,
            "stdout": res.stdout,
            "stderr": res.stderr,
            "timed_out": res.timed_out,
            "error": res.error,
            "elapsed_ms": elapsed_ms,
            "compiled": res.ok,
        }

        diagnostics: list[Diagnostic] = []
        if not res.ok:
            detail = res.error or res.stderr.strip() or f"exit code {res.returncode}"
            hint = _compile_failure_hint(res.stderr, nostdlib=nostdlib) if not res.timed_out else None
            diagnostics.append(
                Diagnostic(
                    level="error",
                    code="compile_timeout" if res.timed_out else "compile_failed",
                    message=f"Compilation failed with '{requested_name}': {detail}",
                    hint=hint,
                )
            )
            return build_envelope(
                command="compiler",
                input_path=source_str,
                status=STATUS_ERROR if (res.timed_out or res.error is not None) else STATUS_VALIDATION_FAILED,
                data={
                    "subcommand": "build",
                    "command_line": cmd_line,
                    "build": build_record,
                    "post_build": None,
                },
                diagnostics=diagnostics,
            )

        if not validate:
            return build_envelope(
                command="compiler",
                input_path=source_str,
                status=STATUS_SUCCESS,
                data={
                    "subcommand": "build",
                    "command_line": cmd_line,
                    "build": build_record,
                    "post_build": None,
                },
                diagnostics=diagnostics,
            )

        val_env = validate_elf(out_elf, profile_ref, search_path=search_path, strict=True, timeout=timeout)

    val_data = val_env.get("data") or {}
    val_status = val_env.get("status")
    if val_status == STATUS_SUCCESS:
        status = STATUS_SUCCESS
    elif val_status == STATUS_ERROR:
        status = STATUS_ERROR
        diagnostics.extend(
            Diagnostic(
                level=d.get("level", "error"),
                code=d.get("code", "validate_error"),
                message=d.get("message", ""),
                hint=d.get("hint"),
            )
            for d in (val_env.get("diagnostics") or [])
        )
    else:
        status = STATUS_VALIDATION_FAILED
        val_diags = val_env.get("diagnostics") or []
        if val_diags:
            diagnostics.extend(
                Diagnostic(
                    level=d.get("level", "error"),
                    code=d.get("code", "validation_failed"),
                    message=d.get("message", ""),
                    hint=d.get("hint"),
                )
                for d in val_diags
            )
        else:
            failed_ids = [
                str(c.get("id"))
                for c in (val_data.get("checks") or [])
                if c.get("status") == "fail"
            ]
            detail = ", ".join(failed_ids) if failed_ids else "one or more rules failed"
            diagnostics.append(
                Diagnostic(
                    level="error",
                    code="validation_failed",
                    message=f"Post-build strict validation failed for '{profile['name']}': {detail}.",
                    hint="Check linked CRT/library ISA attributes or run with --no-validate to skip post-build validation.",
                )
            )

    return build_envelope(
        command="compiler",
        input_path=source_str,
        status=status,
        data={
            "subcommand": "build",
            "command_line": cmd_line,
            "build": build_record,
            "post_build": {
                "validate_result": val_data.get("result"),
                "validate_summary": val_data.get("summary"),
                "validate": val_env,
            },
        },
        diagnostics=diagnostics,
    )


def _interactive_error(message: str, *, hint: str | None = None) -> dict[str, Any]:
    return build_envelope(
        command="compiler",
        input_path=None,
        status=STATUS_ERROR,
        data={"subcommand": "build", "interactive": True},
        diagnostics=[
            Diagnostic(
                level="error",
                code="interactive_unavailable",
                message=message,
                hint=hint,
            )
        ],
    )


def run_interactive_build(
    *,
    initial_source: str = "",
    initial_profile: str | None = None,
    initial_output: str = "",
    initial_toolchain: str = "gcc",
    initial_opt_level: str = "O2",
    initial_debug: bool = False,
    initial_static: bool = False,
    initial_nostdlib: bool = False,
    initial_validate: bool = True,
    search_path: str | None = None,
    timeout: float = 60.0,
) -> dict[str, Any] | None:
    """Launch a stdlib ``curses`` interactive wizard for ``rvkit build``.

    Returns a v1.0 envelope dict after running a build (or on non-TTY / curses
    initialization error), or ``None`` if the user cancelled.
    """
    hint = "Run non-interactively instead: rvkit build <source.c> --profile <board>"
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return _interactive_error(
            "Interactive build wizard requires an interactive TTY (stdin/stdout).",
            hint=hint,
        )

    try:
        import curses
    except ImportError as exc:
        return _interactive_error(
            f"Python 'curses' module is not available in this environment: {exc}",
            hint=hint,
        )

    profile_details = list_builtin_profile_details()
    if not profile_details:
        return _interactive_error("No built-in target profiles were found.", hint=hint)

    detect_env = detect_toolchains(
        tool_names=("riscv64-linux-gnu-gcc", "riscv32-linux-gnu-gcc", "clang"),
        search_path=search_path,
    )
    found_map = {
        t["name"]: bool(t.get("found"))
        for t in ((detect_env.get("data") or {}).get("tools") or [])
    }
    tc_availability = {
        "gcc": found_map.get("riscv64-linux-gnu-gcc", False) or found_map.get("riscv32-linux-gnu-gcc", False),
        "clang": found_map.get("clang", False),
    }

    profile_names = [d["name"] for d in profile_details]
    prof_idx = 0
    if initial_profile and initial_profile in profile_names:
        prof_idx = profile_names.index(initial_profile)

    auto_nostdlib = initial_nostdlib or (
        bool(initial_source) and source_defines_custom_start(initial_source)
    )
    state: dict[str, Any] = {
        "source": initial_source,
        "output": initial_output,
        "prof_idx": prof_idx,
        "tc_idx": ALLOWED_TOOLCHAINS.index(initial_toolchain) if initial_toolchain in ALLOWED_TOOLCHAINS else 0,
        "opt_idx": ALLOWED_BUILD_OPT_LEVELS.index(initial_opt_level) if initial_opt_level in ALLOWED_BUILD_OPT_LEVELS else 1,
        "debug": initial_debug,
        "static": initial_static,
        "nostdlib": auto_nostdlib,
        "validate": initial_validate,
    }

    def _prompt_text(stdscr: Any, label: str, current: str) -> str:
        height, width = stdscr.getmaxyx()
        prompt = f"{label} [{current}]: "
        row = max(0, height - 2)
        stdscr.move(row, 0)
        stdscr.clrtoeol()
        stdscr.addnstr(row, 0, prompt, max(1, width - 1))
        curses.echo()
        try:
            curses.curs_set(1)
        except curses.error:
            pass
        try:
            max_len = max(1, width - len(prompt) - 1)
            raw = stdscr.getstr(row, min(len(prompt), width - 1), max_len)
            entered = raw.decode("utf-8", errors="replace").strip()
            return entered if entered else current
        finally:
            curses.noecho()
            try:
                curses.curs_set(0)
            except curses.error:
                pass

    def _pick_profile(stdscr: Any) -> int:
        selected = int(state["prof_idx"])
        scroll = 0
        while True:
            stdscr.erase()
            height, width = stdscr.getmaxyx()
            stdscr.addnstr(0, 0, "Select Target Profile (UP/DOWN move, ENTER select, q/ESC back)", max(1, width - 1), curses.A_BOLD)
            visible_rows = max(1, height - 3)
            if selected < scroll:
                scroll = selected
            elif selected >= scroll + visible_rows:
                scroll = selected - visible_rows + 1
            for offset in range(visible_rows):
                idx = scroll + offset
                if idx >= len(profile_details):
                    break
                prof = profile_details[idx]
                desc = (prof.get("description") or "").replace("\n", " ")
                line = f"{'>' if idx == selected else ' '} {prof['name']:<20} {desc}"
                attr = curses.A_REVERSE if idx == selected else curses.A_NORMAL
                stdscr.addnstr(offset + 2, 0, line, max(1, width - 1), attr)
            stdscr.refresh()
            key = stdscr.getch()
            if key in (curses.KEY_UP, ord("k")):
                selected = (selected - 1) % len(profile_details)
            elif key in (curses.KEY_DOWN, ord("j")):
                selected = (selected + 1) % len(profile_details)
            elif key in (10, 13, curses.KEY_ENTER, ord(" ")):
                return selected
            elif key in (27, ord("q")):
                return int(state["prof_idx"])

    def _wizard(stdscr: Any) -> bool:
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        stdscr.keypad(True)
        cursor = 0
        item_count = 10

        while True:
            prof_name = profile_names[int(state["prof_idx"])]
            prof_obj, _, _ = load_profile(prof_name)
            tc = ALLOWED_TOOLCHAINS[int(state["tc_idx"])]
            opt = ALLOWED_BUILD_OPT_LEVELS[int(state["opt_idx"])]
            tc_tag = "found" if tc_availability.get(tc) else "missing"

            preview = "(profile unavailable)"
            if prof_obj is not None:
                try:
                    _, preview = preview_build_command(
                        source=str(state["source"]),
                        profile=prof_obj,
                        toolchain=tc,
                        output_path=str(state["output"]) or None,
                        opt_level=opt,
                        debug=bool(state["debug"]),
                        static=bool(state["static"]),
                        nostdlib=bool(state["nostdlib"]),
                        search_path=search_path,
                    )
                except ValueError as exc:
                    preview = f"(invalid flags: {exc})"

            rows = [
                f"Source file:            {state['source'] or '(press Enter to set)'}",
                f"Output file:            {state['output'] or '(auto / temporary)'}",
                f"Target profile:         {prof_name}  ({len(profile_details)} built-in; Enter=browse)",
                f"Toolchain:              {tc} [{tc_tag}]",
                f"Optimization:           -{opt}",
                f"Debug info (-g):        [{'x' if state['debug'] else ' '}]",
                f"Static (-static):       [{'x' if state['static'] else ' '}]",
                f"Bare-metal (-nostdlib): [{'x' if state['nostdlib'] else ' '}]",
                f"Validate (strict):      [{'x' if state['validate'] else ' '}]",
                "[ Run Build ]",
            ]

            stdscr.erase()
            height, width = stdscr.getmaxyx()
            max_w = max(1, width - 1)
            stdscr.addnstr(0, 0, "OpenRV Lab — Interactive Build Wizard (UP/DOWN, SPACE/ENTER, q=quit)", max_w, curses.A_BOLD)
            for idx, label in enumerate(rows):
                y = 2 + idx
                if y >= height - 3:
                    break
                attr = curses.A_REVERSE if idx == cursor else curses.A_NORMAL
                stdscr.addnstr(y, 0, f"{'>' if idx == cursor else ' '} {label}", max_w, attr)

            if height >= 4:
                stdscr.addnstr(height - 3, 0, "Command preview:", max_w, curses.A_BOLD)
                stdscr.addnstr(height - 2, 0, preview, max_w)
            stdscr.refresh()

            key = stdscr.getch()
            if key in (27, ord("q")):
                return False
            if key in (curses.KEY_UP, ord("k")):
                cursor = (cursor - 1) % item_count
            elif key in (curses.KEY_DOWN, ord("j")):
                cursor = (cursor + 1) % item_count
            elif key in (curses.KEY_LEFT, curses.KEY_RIGHT):
                delta = 1 if key == curses.KEY_RIGHT else -1
                if cursor == 2:
                    state["prof_idx"] = (int(state["prof_idx"]) + delta) % len(profile_details)
                elif cursor == 3:
                    state["tc_idx"] = (int(state["tc_idx"]) + delta) % len(ALLOWED_TOOLCHAINS)
                elif cursor == 4:
                    state["opt_idx"] = (int(state["opt_idx"]) + delta) % len(ALLOWED_BUILD_OPT_LEVELS)
                elif cursor == 5:
                    state["debug"] = not bool(state["debug"])
                elif cursor == 6:
                    state["static"] = not bool(state["static"])
                elif cursor == 7:
                    state["nostdlib"] = not bool(state["nostdlib"])
                elif cursor == 8:
                    state["validate"] = not bool(state["validate"])
            elif key in (10, 13, curses.KEY_ENTER, ord(" ")):
                if cursor == 0:
                    new_src = _prompt_text(stdscr, "Source file", str(state["source"]))
                    if new_src != state["source"]:
                        state["source"] = new_src
                        state["nostdlib"] = source_defines_custom_start(new_src)
                elif cursor == 1:
                    state["output"] = _prompt_text(stdscr, "Output ELF (blank for temp)", str(state["output"]))
                elif cursor == 2:
                    state["prof_idx"] = _pick_profile(stdscr)
                elif cursor == 3:
                    state["tc_idx"] = (int(state["tc_idx"]) + 1) % len(ALLOWED_TOOLCHAINS)
                elif cursor == 4:
                    state["opt_idx"] = (int(state["opt_idx"]) + 1) % len(ALLOWED_BUILD_OPT_LEVELS)
                elif cursor == 5:
                    state["debug"] = not bool(state["debug"])
                elif cursor == 6:
                    state["static"] = not bool(state["static"])
                elif cursor == 7:
                    state["nostdlib"] = not bool(state["nostdlib"])
                elif cursor == 8:
                    state["validate"] = not bool(state["validate"])
                elif cursor == 9:
                    if not str(state["source"]).strip():
                        new_src = _prompt_text(stdscr, "Source file required", "")
                        if not new_src.strip():
                            continue
                        state["source"] = new_src
                        state["nostdlib"] = source_defines_custom_start(new_src)
                    return True

    try:
        should_run = bool(curses.wrapper(_wizard))
    except curses.error as exc:
        return _interactive_error(
            f"Could not initialize curses interactive terminal: {exc}",
            hint=hint,
        )

    if not should_run:
        return None

    return build_with_profile(
        str(state["source"]),
        profile_names[int(state["prof_idx"])],
        output_path=str(state["output"]) or None,
        toolchain=ALLOWED_TOOLCHAINS[int(state["tc_idx"])],
        opt_level=ALLOWED_BUILD_OPT_LEVELS[int(state["opt_idx"])],
        debug=bool(state["debug"]),
        static=bool(state["static"]),
        nostdlib=bool(state["nostdlib"]),
        validate=bool(state["validate"]),
        search_path=search_path,
        timeout=timeout,
    )
