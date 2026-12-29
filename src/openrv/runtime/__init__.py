"""Experimental runtime profiling wrapper and minimal RV64I/RV64IM interpreter.

Kept strictly isolated from the stable `rvkit` core (`inspect`, `isa`,
`validate`, `bench`, `compare`, `compiler`).
"""

from openrv.runtime.diff import diff_static_dynamic
from openrv.runtime.interpreter import RV64IMInterpreter, step_elf
from openrv.runtime.profiler import (
    parse_perf_stat_output,
    parse_qemu_trace_summary,
    profile_binary,
)

__all__ = [
    "RV64IMInterpreter",
    "diff_static_dynamic",
    "parse_perf_stat_output",
    "parse_qemu_trace_summary",
    "profile_binary",
    "step_elf",
]
