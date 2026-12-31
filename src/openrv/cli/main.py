"""Command-line entry point for OpenRV Lab (`rvkit`)."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from typing import Any

from openrv import __version__
from openrv.bench.runner import run_bench
from openrv.binary.inspector import inspect_elf
from openrv.elf.tui import run_interactive_inspect
from openrv.compare.engine import compare_reports
from openrv.compiler.builder import (
    ALLOWED_BUILD_OPT_LEVELS,
    ALLOWED_TOOLCHAINS,
    build_with_profile,
    run_interactive_build,
)
from openrv.compiler.detect import detect_toolchains
from openrv.compiler.matrix_tui import run_interactive_matrix
from openrv.compiler.runner import build_source, run_matrix
from openrv.runtime.diff import diff_static_dynamic
from openrv.runtime.interpreter import step_elf
from openrv.runtime.profiler import profile_binary
from openrv.runtime.tui import run_interactive_step
from openrv.core.doctor import run_doctor
from openrv.core.models import (
    EXIT_ERROR,
    EXIT_SUCCESS,
    EXIT_VALIDATION_FAILED,
    STATUS_ERROR,
    STATUS_SUCCESS,
    STATUS_VALIDATION_FAILED,
    Diagnostic,
    build_envelope,
)
from openrv.isa.analyzer import analyze_isa, analyze_isa_with_entries
from openrv.isa.tui import run_interactive_isa
from openrv.reporting.html_formatter import format_html
from openrv.reporting.json_formatter import format_json
from openrv.reporting.summary_formatter import format_summary
from openrv.reporting.text_formatter import format_text
from openrv.validation.loader import list_builtin_profile_details, list_builtin_profiles
from openrv.validation.tui import run_interactive_validate
from openrv.validation.validator import validate_elf


def _exit_code_for_status(status: str) -> int:
    if status == STATUS_ERROR:
        return EXIT_ERROR
    if status == STATUS_VALIDATION_FAILED:
        return EXIT_VALIDATION_FAILED
    return EXIT_SUCCESS


def _emit(envelope: dict[str, Any], output_format: str) -> None:
    if output_format == "json":
        sys.stdout.write(format_json(envelope) + "\n")
    elif output_format == "html":
        stream = sys.stderr if envelope.get("status") == STATUS_ERROR else sys.stdout
        stream.write(format_html(envelope) + "\n")
    elif output_format == "summary":
        stream = sys.stderr if envelope.get("status") == STATUS_ERROR else sys.stdout
        stream.write(format_summary(envelope) + "\n")
    else:
        stream = sys.stderr if envelope.get("status") == STATUS_ERROR else sys.stdout
        stream.write(format_text(envelope) + "\n")


def build_parser() -> argparse.ArgumentParser:
    builtins = ", ".join(list_builtin_profiles())
    parser = argparse.ArgumentParser(
        prog="rvkit",
        description=f"OpenRV Lab {__version__} — RISC-V Binary Intelligence CLI toolkit.",
        epilog=(
            "Quick demo: rvkit isa tests/fixtures/rv64gcv.elf  |  "
            "Exit codes: 0 = success, 1 = validation failure, 2 = operational/input error. "
            f"Built-in profiles: {builtins}."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=__version__,
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # inspect
    inspect_p = subparsers.add_parser(
        "inspect",
        help="Inspect ELF headers, sections, segments, symbols, relocations, and sizes.",
    )
    inspect_p.add_argument("file", help="Path to the ELF binary to inspect.")
    inspect_p.add_argument(
        "-i",
        "--interactive",
        "--tui",
        dest="interactive",
        action="store_true",
        default=False,
        help="Launch the stdlib curses interactive ELF section and symbol browser (requires a TTY).",
    )
    inspect_p.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # isa
    isa_p = subparsers.add_parser(
        "isa",
        help="Analyze declared RISC-V ELF attributes separately from static disassembly.",
    )
    isa_p.add_argument("file", help="Path to the RISC-V ELF binary to analyze.")
    isa_p.add_argument(
        "-i",
        "--interactive",
        "--tui",
        dest="interactive",
        action="store_true",
        default=False,
        help="Launch the stdlib curses interactive disassembly and extension explorer (requires a TTY).",
    )
    isa_p.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # validate
    validate_p = subparsers.add_parser(
        "validate",
        help="Validate a RISC-V ELF binary against a built-in or custom JSON target profile.",
    )
    validate_p.add_argument(
        "file",
        nargs="?",
        help="Path to the RISC-V ELF binary to validate (omitted with --list-profiles).",
    )
    validate_p.add_argument(
        "--profile",
        required=False,
        help=f"Built-in profile name ({builtins}) or path to a custom profile JSON file.",
    )
    validate_p.add_argument(
        "--list-profiles",
        action="store_true",
        help="List all built-in target profiles and exit 0.",
    )
    validate_p.add_argument(
        "--strict",
        action="store_true",
        help="Fail validation (exit 1) if any rule evaluates to 'unknown' or 'not_checked'.",
    )
    validate_p.add_argument(
        "-i",
        "--interactive",
        "--tui",
        dest="interactive",
        action="store_true",
        default=False,
        help="Launch the stdlib curses multi-board compatibility explorer across all 26 profiles (requires a TTY).",
    )
    validate_p.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "summary"),
        default="text",
        help="Output format (default: text).",
    )

    # compare
    compare_p = subparsers.add_parser(
        "compare",
        help="Deterministically diff two saved `inspect`, `isa`, or `bench` JSON reports.",
        description="Compare two saved OpenRV Lab JSON reports (inspect, isa, or bench). Supports text, json, summary, and html outputs.",
    )
    compare_p.add_argument("baseline", help="Path to the baseline JSON report.")
    compare_p.add_argument("candidate", help="Path to the candidate JSON report.")
    compare_p.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "summary", "html"),
        default="text",
        help="Output format (default: text).",
    )

    # bench
    bench_p = subparsers.add_parser(
        "bench",
        help="Benchmark an executable workload with warmups, timing stats, and host/emulation metadata.",
        epilog="Forward arguments to the target binary after `--`, e.g.: rvkit bench ./app --runs 5 -- --size 1024",
    )
    bench_p.add_argument("binary", help="Path to the target executable or binary to benchmark.")
    bench_p.add_argument(
        "--warmup",
        type=int,
        default=1,
        help="Number of unmeasured warm-up runs (default: 1).",
    )
    bench_p.add_argument(
        "--runs",
        type=int,
        default=5,
        help="Number of measured runs (default: 5).",
    )
    bench_p.add_argument(
        "--runner",
        default=None,
        help="Optional runner prefix command (e.g. 'qemu-riscv64' or 'qemu-riscv64 -L /usr/riscv64-linux-gnu').",
    )
    bench_p.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Per-run timeout in seconds (default: 30.0).",
    )
    bench_p.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # build (student-friendly top-level profile-driven compiler wrapper)
    build_p = subparsers.add_parser(
        "build",
        help="Compile a source file for a target profile, print the exact command, and run strict validation.",
        description=(
            "Derive -march/-mabi flags from a target board profile, display the exact "
            "compiler command line, compile via shell=False, and run `rvkit validate --strict` "
            "by default. Pass -i/--interactive for the stdlib curses wizard."
        ),
    )
    build_p.add_argument(
        "source",
        nargs="?",
        help="Path to the C/C++/asm source file to compile (prompted in --interactive mode).",
    )
    build_p.add_argument(
        "--profile",
        required=False,
        default=None,
        help=f"Target profile name ({builtins}) or custom JSON path (required unless --interactive).",
    )
    build_p.add_argument(
        "-o",
        "--output",
        dest="output_path",
        default=None,
        help="Optional output ELF path (defaults to a temporary file).",
    )
    build_p.add_argument(
        "--toolchain",
        choices=ALLOWED_TOOLCHAINS,
        default="gcc",
        help="Compiler toolchain to invoke (default: gcc).",
    )
    build_p.add_argument(
        "-O",
        "--opt-level",
        dest="opt_level",
        choices=ALLOWED_BUILD_OPT_LEVELS,
        default="O2",
        help="Optimization level (default: O2).",
    )
    build_p.add_argument(
        "--debug",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Include DWARF debug symbols (-g) (default: --no-debug).",
    )
    build_p.add_argument(
        "--static",
        action="store_true",
        default=False,
        help="Pass -static to the compiler/linker.",
    )
    build_p.add_argument(
        "--nostdlib",
        action="store_true",
        default=False,
        help="Pass -nostdlib for freestanding/_start sources (links without Scrt1.o/libc).",
    )
    build_p.add_argument(
        "--validate",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Run strict profile validation on the output ELF (default: --validate).",
    )
    build_p.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        default=False,
        help="Launch the stdlib curses interactive build wizard (requires a TTY).",
    )
    build_p.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Compilation and validation timeout in seconds (default: 60.0).",
    )
    build_p.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # compiler
    compiler_p = subparsers.add_parser(
        "compiler",
        help="Detect compiler toolchains, run profile-driven builds, and compare build matrices.",
    )
    compiler_sub = compiler_p.add_subparsers(dest="compiler_command", required=True)

    comp_detect = compiler_sub.add_parser(
        "detect",
        help="Probe available host/cross RISC-V compiler, LLVM, and MLIR tools.",
    )
    comp_detect.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    comp_build = compiler_sub.add_parser(
        "build",
        help="Compile a source file using flags derived from a target profile, then run isa + validate --strict.",
    )
    comp_build.add_argument("source", help="Path to the C/C++/asm source file to compile.")
    comp_build.add_argument(
        "--toolchain",
        required=True,
        choices=("gcc", "clang"),
        help="Compiler toolchain to invoke.",
    )
    comp_build.add_argument(
        "--profile",
        required=True,
        help=f"Target profile name ({builtins}) or custom JSON path.",
    )
    comp_build.add_argument(
        "-o",
        "--output",
        dest="output_path",
        default=None,
        help="Optional output ELF path (defaults to a temporary file).",
    )
    comp_build.add_argument(
        "-O",
        "--opt-level",
        dest="opt_level",
        default="O2",
        help="Optimization level without leading dash (e.g. O0, O2, O3, Os; default: O2).",
    )
    comp_build.add_argument(
        "-g",
        action="store_true",
        dest="debug",
        help="Include debug symbols (-g).",
    )
    comp_build.add_argument(
        "--nostdlib",
        action="store_true",
        default=False,
        help="Pass -nostdlib for freestanding/_start sources (links without Scrt1.o/libc).",
    )
    comp_build.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Compilation timeout in seconds (default: 60.0).",
    )
    comp_build.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "summary"),
        default="text",
        help="Output format (default: text).",
    )

    comp_matrix = compiler_sub.add_parser(
        "matrix",
        help="Build a source across multiple toolchains/profiles and compare ISA outputs.",
    )
    comp_matrix.add_argument("source", help="Path to the source file to compile.")
    comp_matrix.add_argument(
        "--profiles",
        required=False,
        default=None,
        help="Comma-separated list of target profiles (e.g. rv64gc,rv64gcv; optional with --interactive).",
    )
    comp_matrix.add_argument(
        "--toolchains",
        default="gcc,clang",
        help="Comma-separated list of toolchains (default: gcc,clang).",
    )
    comp_matrix.add_argument(
        "-O",
        "--opt-level",
        dest="opt_level",
        default="O2",
        help="Optimization level without leading dash (default: O2).",
    )
    comp_matrix.add_argument(
        "-g",
        action="store_true",
        dest="debug",
        help="Include debug symbols (-g).",
    )
    comp_matrix.add_argument(
        "--nostdlib",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Pass -nostdlib for freestanding/_start sources (auto-detected in --interactive mode when omitted).",
    )
    comp_matrix.add_argument(
        "--output-dir",
        dest="output_dir",
        default=None,
        help="Optional directory to retain compiled ELFs and ISA JSON reports.",
    )
    comp_matrix.add_argument(
        "--baseline",
        dest="baseline",
        default=None,
        help="Baseline profile name or cell ID (e.g. rv64gc or gcc-rv64gc) for delta reporting.",
    )
    comp_matrix.add_argument(
        "--fail-on-regression",
        action="store_true",
        dest="fail_on_regression",
        help="Exit with code 1 if any candidate regresses beyond thresholds relative to --baseline.",
    )
    comp_matrix.add_argument(
        "--max-code-size-regression-pct",
        type=float,
        default=10.0,
        help="Maximum allowed .text size increase percentage vs baseline (default: 10.0).",
    )
    comp_matrix.add_argument(
        "--max-compile-time-regression-pct",
        type=float,
        default=50.0,
        help="Maximum allowed compile-time increase percentage vs baseline (default: 50.0).",
    )
    comp_matrix.add_argument(
        "--max-vset-increase",
        type=int,
        default=0,
        help="Maximum allowed increase in vector config (vsetvli/vsetivli/vsetvl) instruction count vs baseline (default: 0).",
    )
    comp_matrix.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Per-build timeout in seconds (default: 60.0).",
    )
    comp_matrix.add_argument(
        "-i",
        "--interactive",
        "--tui",
        dest="interactive",
        action="store_true",
        default=False,
        help="Launch the stdlib curses interactive matrix builder and diff viewer (requires a TTY).",
    )
    comp_matrix.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "summary", "html"),
        default="text",
        help="Output format (default: text).",
    )

    # runtime (experimental)
    runtime_p = subparsers.add_parser(
        "runtime",
        help="[experimental] Dynamic profiling wrapper and minimal RV64I/RV64IM step interpreter.",
        description="[experimental] Dynamic profiling wrappers (perf stat / qemu-riscv64) and a minimal RV64I/RV64IM (+ common RV64C) step interpreter.",
    )
    runtime_sub = runtime_p.add_subparsers(dest="runtime_command", required=True)

    rt_profile = runtime_sub.add_parser(
        "profile",
        help="[experimental] Profile a binary with perf stat or qemu-riscv64 alongside static counts.",
    )
    rt_profile.add_argument("binary", help="Path to the target executable/ELF to profile.")
    rt_profile.add_argument(
        "--mode",
        choices=("auto", "native", "emulated"),
        default="auto",
        help="Profiling backend selection (default: auto).",
    )
    rt_profile.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Timeout in seconds (default: 30.0).",
    )
    rt_profile.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    rt_step = runtime_sub.add_parser(
        "step",
        help="[experimental] Step a small static/no_std RV64I/RV64IM ELF in the minimal interpreter.",
    )
    rt_step.add_argument("file", help="Path to the little-endian ELF64 RISC-V binary.")
    rt_step.add_argument(
        "--max-steps",
        type=int,
        default=100,
        help="Maximum instructions to execute (default: 100).",
    )
    rt_step.add_argument(
        "--profile",
        default=None,
        help=(
            f"Optional target profile ({builtins}) or custom JSON path for simulated "
            "extension gating (halts with simulated SIGILL when a disallowed extension executes)."
        ),
    )
    rt_step.add_argument(
        "--break",
        dest="breakpoints",
        action="append",
        default=[],
        help="Breakpoint PC address (hex or decimal; repeatable).",
    )
    rt_step.add_argument(
        "--watch",
        dest="watchpoints",
        action="append",
        default=[],
        help="Watchpoint register (e.g. x10, a0) or memory address (hex/dec; repeatable).",
    )
    rt_step.add_argument(
        "--trace",
        action="store_true",
        help="Emit per-instruction trace lines (text or JSONL with --format jsonl).",
    )
    rt_step.add_argument(
        "-i",
        "--interactive",
        "--tui",
        dest="interactive",
        action="store_true",
        default=False,
        help="[experimental] Launch the stdlib curses interactive step debugger TUI (requires a TTY).",
    )
    rt_step.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "jsonl", "summary"),
        default="text",
        help="Output format (default: text).",
    )

    rt_diff = runtime_sub.add_parser(
        "diff",
        help="[experimental] Compare static disassembly counts against dynamic profile counts.",
    )
    rt_diff.add_argument("binary", help="Path to the target executable/ELF to inspect and profile.")
    rt_diff.add_argument(
        "--mode",
        choices=("auto", "native", "emulated"),
        default="auto",
        help="Profiling backend selection (default: auto).",
    )
    rt_diff.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Timeout in seconds (default: 30.0).",
    )
    rt_diff.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "summary"),
        default="text",
        help="Output format (default: text).",
    )

    # doctor
    doctor_p = subparsers.add_parser(
        "doctor",
        help="Diagnose host environment, ELF backends, compilers, MLIR, and runtime tools.",
        description="Check host OS/Python, capability readiness, and installed ELF, compiler, MLIR, QEMU, and perf tools with install hints.",
    )
    doctor_p.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "summary"),
        default="text",
        help="Output format (default: text).",
    )

    return parser


def _extract_passthrough_args(raw_argv: list[str]) -> tuple[list[str], list[str]]:
    """Split trailing `-- <args>...` only for commands supporting passthrough target args."""
    if "--" not in raw_argv:
        return raw_argv, []
    sep_idx = raw_argv.index("--")
    prefix = raw_argv[:sep_idx]
    cmd_tokens: list[str] = []
    skip_next = False
    value_opts = {"--warmup", "--runs", "--runner", "--timeout", "--mode", "--format"}
    for tok in prefix:
        if skip_next:
            skip_next = False
            continue
        if tok in value_opts:
            skip_next = True
            continue
        if tok.startswith("-"):
            continue
        cmd_tokens.append(tok)
    if cmd_tokens and cmd_tokens[0] == "bench" and len(cmd_tokens) >= 2:
        return prefix, raw_argv[sep_idx + 1 :]
    if (
        len(cmd_tokens) >= 3
        and cmd_tokens[0] == "runtime"
        and cmd_tokens[1] in ("profile", "diff")
    ):
        return prefix, raw_argv[sep_idx + 1 :]
    return raw_argv, []


def main(argv: Sequence[str] | None = None) -> int:
    """CLI main entry point returning an explicit POSIX exit code."""
    parser = build_parser()
    raw_argv = list(argv) if argv is not None else list(sys.argv[1:])
    raw_argv, passthrough_args = _extract_passthrough_args(raw_argv)
    try:
        args = parser.parse_args(raw_argv)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return EXIT_SUCCESS
        if isinstance(code, int):
            return code
        return EXIT_ERROR

    search_path = os.environ.get("PATH", "")

    if args.command == "inspect":
        if args.interactive:
            if args.output_format == "json":
                err_env = build_envelope(
                    command="inspect",
                    input_path=args.file,
                    status=STATUS_ERROR,
                    data={"interactive": True},
                    diagnostics=[
                        Diagnostic(
                            level="error",
                            code="invalid_cli_flags",
                            message="--interactive/--tui cannot be combined with --format json.",
                            hint="Remove --format json to launch the TUI, or omit --interactive for JSON output.",
                        )
                    ],
                )
                sys.stderr.write(format_text(err_env) + "\n")
                return EXIT_ERROR
            if not (sys.stdin.isatty() and sys.stdout.isatty()):
                err_env = run_interactive_inspect(args.file, {})
                sys.stderr.write(format_text(err_env) + "\n")
                return EXIT_ERROR
            insp_report = inspect_elf(args.file, search_path=search_path)
            if insp_report.get("status") == STATUS_ERROR:
                sys.stderr.write(format_text(insp_report) + "\n")
                return EXIT_ERROR
            tui_env = run_interactive_inspect(args.file, insp_report)
            if tui_env.get("status") == STATUS_ERROR:
                sys.stderr.write(format_text(tui_env) + "\n")
                return EXIT_ERROR
            return EXIT_SUCCESS
        envelope = inspect_elf(args.file, search_path=search_path)
    elif args.command == "isa":
        if args.interactive:
            if args.output_format == "json":
                err_env = build_envelope(
                    command="isa",
                    input_path=args.file,
                    status=STATUS_ERROR,
                    data={"interactive": True},
                    diagnostics=[
                        Diagnostic(
                            level="error",
                            code="invalid_cli_flags",
                            message="--interactive/--tui cannot be combined with --format json.",
                            hint="Remove --format json to launch the TUI, or omit --interactive for JSON output.",
                        )
                    ],
                )
                sys.stderr.write(format_text(err_env) + "\n")
                return EXIT_ERROR
            if not (sys.stdin.isatty() and sys.stdout.isatty()):
                err_env = run_interactive_isa(args.file, {})
                sys.stderr.write(format_text(err_env) + "\n")
                return EXIT_ERROR
            isa_report, isa_entries = analyze_isa_with_entries(args.file, search_path=search_path)
            if isa_report.get("status") == STATUS_ERROR:
                sys.stderr.write(format_text(isa_report) + "\n")
                return EXIT_ERROR
            tui_env = run_interactive_isa(args.file, isa_report, entries=isa_entries)
            if tui_env.get("status") == STATUS_ERROR:
                sys.stderr.write(format_text(tui_env) + "\n")
                return EXIT_ERROR
            return EXIT_SUCCESS
        envelope = analyze_isa(args.file, search_path=search_path)
    elif args.command == "validate":
        if args.list_profiles:
            profiles = list_builtin_profile_details()
            envelope = build_envelope(
                command="validate",
                input_path=None,
                status=STATUS_SUCCESS,
                data={"profiles": profiles},
                diagnostics=[],
            )
        elif args.interactive:
            if args.output_format == "json":
                err_env = build_envelope(
                    command="validate",
                    input_path=args.file,
                    status=STATUS_ERROR,
                    data={"interactive": True},
                    diagnostics=[
                        Diagnostic(
                            level="error",
                            code="invalid_cli_flags",
                            message="--interactive/--tui cannot be combined with --format json.",
                            hint="Remove --format json to launch the TUI, or omit --interactive for JSON output.",
                        )
                    ],
                )
                sys.stderr.write(format_text(err_env) + "\n")
                return EXIT_ERROR
            if not args.file:
                try:
                    parser.error("the following argument is required for 'validate --interactive': file")
                except SystemExit as exc:
                    return exc.code if isinstance(exc.code, int) else EXIT_ERROR
            tui_env = run_interactive_validate(
                args.file,
                strict=args.strict,
                search_path=search_path,
            )
            if tui_env.get("status") == STATUS_ERROR:
                sys.stderr.write(format_text(tui_env) + "\n")
                return EXIT_ERROR
            return EXIT_SUCCESS
        else:
            if not args.file or not args.profile:
                try:
                    parser.error(
                        "the following arguments are required for 'validate' unless --list-profiles is set: file, --profile"
                    )
                except SystemExit as exc:
                    return exc.code if isinstance(exc.code, int) else EXIT_ERROR
            envelope = validate_elf(args.file, args.profile, search_path=search_path, strict=args.strict)
    elif args.command == "compare":
        envelope = compare_reports(args.baseline, args.candidate)
    elif args.command == "bench":
        envelope = run_bench(
            args.binary,
            warmup=args.warmup,
            runs=args.runs,
            runner=args.runner,
            target_args=passthrough_args,
            timeout=args.timeout,
        )
    elif args.command == "build":
        if args.interactive:
            interactive_env = run_interactive_build(
                initial_source=args.source or "",
                initial_profile=args.profile,
                initial_output=args.output_path or "",
                initial_toolchain=args.toolchain,
                initial_opt_level=args.opt_level,
                initial_debug=args.debug,
                initial_static=args.static,
                initial_nostdlib=args.nostdlib,
                initial_validate=args.validate,
                search_path=search_path,
                timeout=args.timeout,
            )
            if interactive_env is None:
                sys.stderr.write("Build cancelled.\n")
                return EXIT_SUCCESS
            envelope = interactive_env
        else:
            if not args.source or not args.profile:
                try:
                    parser.error(
                        "the following arguments are required for 'build' unless --interactive is set: source, --profile"
                    )
                except SystemExit as exc:
                    return exc.code if isinstance(exc.code, int) else EXIT_ERROR
            envelope = build_with_profile(
                args.source,
                args.profile,
                output_path=args.output_path,
                toolchain=args.toolchain,
                opt_level=args.opt_level,
                debug=args.debug,
                static=args.static,
                nostdlib=args.nostdlib,
                validate=args.validate,
                search_path=search_path,
                timeout=args.timeout,
            )
    elif args.command == "compiler":
        if args.compiler_command == "detect":
            envelope = detect_toolchains(search_path=search_path)
        elif args.compiler_command == "build":
            envelope = build_source(
                args.source,
                toolchain=args.toolchain,
                profile_ref=args.profile,
                output_path=args.output_path,
                opt_level=args.opt_level,
                debug=args.debug,
                nostdlib=args.nostdlib,
                search_path=search_path,
                timeout=args.timeout,
            )
        elif args.compiler_command == "matrix":
            if args.interactive:
                if args.output_format in ("json", "html"):
                    err_env = build_envelope(
                        command="compiler",
                        input_path=args.source,
                        status=STATUS_ERROR,
                        data={"subcommand": "matrix", "interactive": True},
                        diagnostics=[
                            Diagnostic(
                                level="error",
                                code="invalid_cli_flags",
                                message="--interactive/--tui cannot be combined with --format json or --format html.",
                                hint="Remove --format json/html to launch the TUI, or omit --interactive for structured output.",
                            )
                        ],
                    )
                    sys.stderr.write(format_text(err_env) + "\n")
                    return EXIT_ERROR
                initial_profiles = args.profiles.split(",") if args.profiles else None
                initial_toolchains = args.toolchains.split(",") if args.toolchains else None
                tui_env = run_interactive_matrix(
                    args.source,
                    profiles=initial_profiles,
                    toolchains=initial_toolchains,
                    opt_level=args.opt_level,
                    debug=args.debug,
                    nostdlib=args.nostdlib,
                    output_dir=args.output_dir,
                    baseline=args.baseline,
                    fail_on_regression=args.fail_on_regression,
                    max_code_size_regression_pct=args.max_code_size_regression_pct,
                    max_compile_time_regression_pct=args.max_compile_time_regression_pct,
                    max_vset_increase=args.max_vset_increase,
                    search_path=search_path,
                    timeout=args.timeout,
                )
                if tui_env.get("status") == STATUS_ERROR:
                    sys.stderr.write(format_text(tui_env) + "\n")
                    return EXIT_ERROR
                return _exit_code_for_status(str(tui_env.get("status", STATUS_SUCCESS)))
            if not args.profiles:
                err_env = build_envelope(
                    command="compiler",
                    input_path=args.source,
                    status=STATUS_ERROR,
                    data={"subcommand": "matrix"},
                    diagnostics=[
                        Diagnostic(
                            level="error",
                            code="invalid_matrix",
                            message="--profiles is required unless -i/--interactive/--tui is set.",
                            hint="Pass e.g. --profiles rv64gc,rv64gcv or pass -i for the interactive builder.",
                        )
                    ],
                )
                _emit(err_env, args.output_format)
                return EXIT_ERROR
            envelope = run_matrix(
                args.source,
                profiles=args.profiles.split(","),
                toolchains=args.toolchains.split(","),
                opt_level=args.opt_level,
                debug=args.debug,
                nostdlib=bool(args.nostdlib),
                output_dir=args.output_dir,
                baseline=args.baseline,
                fail_on_regression=args.fail_on_regression,
                max_code_size_regression_pct=args.max_code_size_regression_pct,
                max_compile_time_regression_pct=args.max_compile_time_regression_pct,
                max_vset_increase=args.max_vset_increase,
                search_path=search_path,
                timeout=args.timeout,
            )
        else:
            parser.error(f"Unknown compiler subcommand: {args.compiler_command}")
            return EXIT_ERROR
    elif args.command == "runtime":
        if args.runtime_command == "profile":
            envelope = profile_binary(
                args.binary,
                mode=args.mode,
                target_args=passthrough_args,
                search_path=search_path,
                timeout=args.timeout,
            )
        elif args.runtime_command == "step":
            if args.interactive:
                if args.output_format == "json":
                    err_env = build_envelope(
                        command="runtime",
                        input_path=args.file,
                        status=STATUS_ERROR,
                        data={"subcommand": "step", "experimental": True, "interactive": True},
                        diagnostics=[
                            Diagnostic(
                                level="error",
                                code="invalid_cli_flags",
                                message="--interactive/--tui cannot be combined with --format json.",
                                hint="Remove --format json to launch the TUI, or omit --interactive for JSON output.",
                            )
                        ],
                    )
                    sys.stderr.write(format_text(err_env) + "\n")
                    return EXIT_ERROR
                envelope = run_interactive_step(
                    args.file,
                    profile=args.profile,
                    max_steps=args.max_steps,
                    breakpoints=args.breakpoints,
                )
                if envelope.get("status") == STATUS_ERROR:
                    sys.stderr.write(format_text(envelope) + "\n")
                    return EXIT_ERROR
                return EXIT_SUCCESS
            envelope = step_elf(
                args.file,
                max_steps=args.max_steps,
                breakpoints=args.breakpoints,
                watchpoints=args.watchpoints,
                profile=args.profile,
            )
            if args.output_format == "jsonl":
                import json as _json

                if envelope.get("status") == STATUS_ERROR:
                    err_record = {
                        "schema_version": envelope.get("schema_version"),
                        "command": envelope.get("command"),
                        "status": envelope.get("status"),
                        "input": envelope.get("input"),
                        "diagnostics": envelope.get("diagnostics") or [],
                    }
                    sys.stderr.write(
                        _json.dumps(err_record, ensure_ascii=False, allow_nan=False) + "\n"
                    )
                    return _exit_code_for_status(str(envelope.get("status", STATUS_ERROR)))
                for entry in (envelope.get("data") or {}).get("trace") or []:
                    sys.stdout.write(
                        _json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n"
                    )
                return _exit_code_for_status(str(envelope.get("status", STATUS_SUCCESS)))
            if args.trace and args.output_format == "text":
                for entry in (envelope.get("data") or {}).get("trace") or []:
                    deltas = ", ".join(
                        f"{reg}:{d['before']}->{d['after']}"
                        for reg, d in (entry.get("reg_deltas") or {}).items()
                    )
                    suffix = f"  [{deltas}]" if deltas else ""
                    sys.stdout.write(
                        f"0x{entry['pc']:x}: {entry['insn']} {entry['mnemonic']}{suffix}\n"
                    )
        elif args.runtime_command == "diff":
            envelope = diff_static_dynamic(
                args.binary,
                mode=args.mode,
                target_args=passthrough_args,
                search_path=search_path,
                timeout=args.timeout,
            )
        else:
            parser.error(f"Unknown runtime subcommand: {args.runtime_command}")
            return EXIT_ERROR
    elif args.command == "doctor":
        envelope = run_doctor(search_path=search_path)
    else:
        parser.error(f"Unknown command: {args.command}")
        return EXIT_ERROR

    _emit(envelope, args.output_format)
    return _exit_code_for_status(str(envelope.get("status", STATUS_ERROR)))


if __name__ == "__main__":
    raise SystemExit(main())
