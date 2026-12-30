"""Side-by-side comparison of static ISA disassembly vs. dynamic profile counts."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, Diagnostic, build_envelope
from openrv.isa.analyzer import analyze_isa
from openrv.runtime.profiler import profile_binary


def diff_static_dynamic(
    binary: str | Path,
    *,
    mode: str = "auto",
    target_args: Sequence[str] | None = None,
    search_path: str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Compare ``rvkit isa`` static counts against ``rvkit runtime profile`` dynamic counts."""
    input_str = str(binary)
    bin_path = Path(binary)

    if not bin_path.is_file():
        return build_envelope(
            command="runtime",
            input_path=input_str,
            status=STATUS_ERROR,
            data={"subcommand": "diff", "experimental": True},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="file_not_found",
                    message=f"Target binary does not exist: {bin_path}",
                )
            ],
        )

    isa_env = analyze_isa(bin_path, search_path=search_path)
    obs = (isa_env.get("data") or {}).get("observed_disassembly") or {}
    static_total = obs.get("total_decoded_instructions")
    static_vec = (obs.get("vector_summary") or {}).get("total_vector_instructions")
    raw_mnemonics = obs.get("mnemonics") or []

    static_shares: list[dict[str, Any]] = []
    if isinstance(static_total, int) and static_total > 0:
        for entry in raw_mnemonics[:10]:
            count = int(entry.get("count", 0))
            static_shares.append(
                {
                    "mnemonic": entry.get("mnemonic"),
                    "static_count": count,
                    "static_share_pct": round((count / static_total) * 100.0, 2),
                    "dynamic_count": None,
                    "dynamic_share_pct": None,
                }
            )

    static_block = {
        "source": "static_disassembly",
        "available": bool(obs.get("available")),
        "total_decoded_instructions": static_total,
        "unique_mnemonic_count": obs.get("unique_mnemonic_count"),
        "compressed_16bit_count": obs.get("compressed_16bit_count"),
        "uncompressed_32bit_count": obs.get("uncompressed_32bit_count"),
        "vector_instructions": static_vec,
        "top_mnemonics": static_shares,
    }

    prof_env = profile_binary(
        bin_path,
        mode=mode,
        target_args=target_args,
        search_path=search_path,
        timeout=timeout,
    )
    prof_data = prof_env.get("data") or {}
    if prof_env.get("status") == STATUS_ERROR:
        return build_envelope(
            command="runtime",
            input_path=input_str,
            status=STATUS_ERROR,
            data={
                "subcommand": "diff",
                "experimental": True,
                "status": prof_data.get("status", "error"),
                "static": static_block,
                "dynamic": prof_data.get("dynamic") or {"source": None, "available": False},
                "comparison": None,
            },
            diagnostics=[
                Diagnostic(
                    level=d.get("level", "error"),
                    code=d.get("code", "profile_error"),
                    message=d.get("message", ""),
                    hint=d.get("hint"),
                )
                for d in (prof_env.get("diagnostics") or [])
            ],
        )

    dyn_block = prof_data.get("dynamic") or {}
    dyn_source = dyn_block.get("source")
    metrics = dyn_block.get("metrics") or {}

    dyn_insns: int | None = None
    dyn_metric_label: str | None = None
    if dyn_source == "dynamic_native" and isinstance(metrics.get("instructions"), int):
        dyn_insns = metrics["instructions"]
        dyn_metric_label = "retired_instructions"
    elif dyn_source == "dynamic_emulated" and isinstance(metrics.get("traced_instruction_lines"), int):
        dyn_insns = metrics["traced_instruction_lines"]
        dyn_metric_label = "traced_instruction_lines"

    cycles = metrics.get("cycles") if isinstance(metrics.get("cycles"), int) else None
    ipc = (
        round(dyn_insns / cycles, 3)
        if (dyn_source == "dynamic_native" and dyn_insns is not None and cycles and cycles > 0)
        else None
    )
    ratio = (
        round(dyn_insns / static_total, 2)
        if (
            dyn_source == "dynamic_native"
            and dyn_insns is not None
            and isinstance(static_total, int)
            and static_total > 0
        )
        else None
    )

    rows = [
        {
            "metric": "instruction_count",
            "static_source": "static_disassembly",
            "static_value": static_total,
            "dynamic_source": dyn_source,
            "dynamic_label": dyn_metric_label,
            "dynamic_value": dyn_insns,
            "dynamic_to_static_ratio": ratio,
        }
    ]
    if cycles is not None:
        rows.append(
            {
                "metric": "cycles",
                "static_source": "static_disassembly",
                "static_value": None,
                "dynamic_source": dyn_source,
                "dynamic_label": "cycles",
                "dynamic_value": cycles,
                "dynamic_to_static_ratio": None,
            }
        )

    return build_envelope(
        command="runtime",
        input_path=input_str,
        status=STATUS_SUCCESS,
        data={
            "subcommand": "diff",
            "experimental": True,
            "status": "ok",
            "static": static_block,
            "dynamic": dyn_block,
            "comparison": {
                "rows": rows,
                "dynamic_to_static_ratio": ratio,
                "ipc": ipc,
                "note": (
                    "Static disassembly counts reflect code size in the binary, NOT runtime "
                    "execution frequency. Dynamic shares per mnemonic are reported as null "
                    "when the profiling backend provides aggregate counters only."
                ),
            },
            "caveats": [
                "Experimental feature: static_disassembly, dynamic_native, and dynamic_emulated measure fundamentally different quantities."
            ],
        },
        diagnostics=[
            Diagnostic(
                level=d.get("level", "warning"),
                code=d.get("code", "profile_note"),
                message=d.get("message", ""),
                hint=d.get("hint"),
            )
            for d in (prof_env.get("diagnostics") or [])
        ],
    )
