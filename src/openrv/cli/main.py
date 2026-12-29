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
from openrv.compare.engine import compare_reports
from openrv.core.models import (
    EXIT_ERROR,
    EXIT_SUCCESS,
    EXIT_VALIDATION_FAILED,
    STATUS_ERROR,
    STATUS_SUCCESS,
    STATUS_VALIDATION_FAILED,
    build_envelope,
)
from openrv.isa.analyzer import analyze_isa
from openrv.reporting.json_formatter import format_json
from openrv.reporting.summary_formatter import format_summary
from openrv.reporting.text_formatter import format_text
from openrv.validation.loader import list_builtin_profile_details, list_builtin_profiles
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
    )
    compare_p.add_argument("baseline", help="Path to the baseline JSON report.")
    compare_p.add_argument("candidate", help="Path to the candidate JSON report.")
    compare_p.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json", "summary"),
        default="text",
        help="Output format (default: text).",
    )

    # bench
    bench_p = subparsers.add_parser(
        "bench",
        help="Benchmark an executable workload with warmups, timing stats, and host/emulation metadata.",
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

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI main entry point returning an explicit POSIX exit code."""
    parser = build_parser()
    raw_argv = list(argv) if argv is not None else list(sys.argv[1:])
    passthrough_args: list[str] = []
    if "--" in raw_argv:
        sep_idx = raw_argv.index("--")
        passthrough_args = raw_argv[sep_idx + 1 :]
        raw_argv = raw_argv[:sep_idx]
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
        envelope = inspect_elf(args.file, search_path=search_path)
    elif args.command == "isa":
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
    else:
        parser.error(f"Unknown command: {args.command}")
        return EXIT_ERROR

    _emit(envelope, args.output_format)
    return _exit_code_for_status(str(envelope.get("status", STATUS_ERROR)))


if __name__ == "__main__":
    raise SystemExit(main())
