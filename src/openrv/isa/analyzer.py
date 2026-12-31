"""Orchestrator for `rvkit isa` keeping declared and observed evidence separate."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openrv.core.elf_check import validate_elf_file
from openrv.core.models import (
    STATUS_ERROR,
    STATUS_SUCCESS,
    Diagnostic,
    build_envelope,
)
from openrv.core.runner import run_tool
from openrv.core.tools import discover_tool, missing_tool_diagnostic
from openrv.isa.attributes import parse_readelf_arch_attributes
from openrv.isa.disassembly import parse_disassembly, parse_disassembly_entries

STATIC_DISASSEMBLY_LIMITATION = (
    "Disassembly-derived instruction usage is static evidence only. It is not a "
    "dynamic instruction trace and may omit runtime-generated code or unseen paths."
)
DECLARED_ATTR_LIMITATION = (
    "Declared RISC-V ELF attributes record metadata written by the toolchain; "
    "they do not prove that a physical CPU supports every listed extension."
)


def analyze_isa(
    path: str | Path,
    *,
    search_path: str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Analyze a RISC-V ELF binary's declared ISA attributes and static disassembly."""
    envelope, _entries = _analyze_isa_impl(
        path,
        search_path=search_path,
        timeout=timeout,
        capture_entries=False,
    )
    return envelope


def analyze_isa_with_entries(
    path: str | Path,
    *,
    search_path: str | None = None,
    timeout: float = 30.0,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Analyze an ELF and also return parsed per-instruction entries (out-of-band).

    Keeps the ``schema_version: "1.0"`` envelope identical to ``analyze_isa()``
    while giving ``rvkit isa --interactive`` the full instruction stream without
    re-running ``objdump`` inside ``curses``.
    """
    return _analyze_isa_impl(
        path,
        search_path=search_path,
        timeout=timeout,
        capture_entries=True,
    )


def _analyze_isa_impl(
    path: str | Path,
    *,
    search_path: str | None = None,
    timeout: float = 30.0,
    capture_entries: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Internal implementation shared by ``analyze_isa`` and ``analyze_isa_with_entries``."""
    input_str = str(path)
    elf_path = Path(path)
    diagnostics: list[Diagnostic] = []
    entries: list[dict[str, Any]] = []

    preview, err_diag = validate_elf_file(elf_path)
    if err_diag is not None or preview is None:
        return (
            build_envelope(
                command="isa",
                input_path=input_str,
                status=STATUS_ERROR,
                data={},
                diagnostics=[err_diag] if err_diag is not None else [],
            ),
            entries,
        )

    readelf = discover_tool("readelf", search_path=search_path)
    objdump = discover_tool("objdump", search_path=search_path)

    if readelf is None and objdump is None:
        return (
            build_envelope(
                command="isa",
                input_path=input_str,
                status=STATUS_ERROR,
                data={},
                diagnostics=[
                    missing_tool_diagnostic("readelf"),
                    missing_tool_diagnostic("objdump"),
                ],
            ),
            entries,
        )

    declared: dict[str, Any] = {
        "source": "elf_riscv_attributes",
        "available": False,
        "present": None,
        "stack_align_bytes": None,
        "unaligned_access": None,
        "arch_raw": None,
        "parsed_arch": None,
        "vector_attributes": None,
    }

    resolved_path = str(elf_path.resolve())
    if readelf is None:
        missing = missing_tool_diagnostic("readelf")
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="readelf_not_found",
                message=missing.message,
                hint=missing.hint,
            )
        )
    else:
        attr_res = run_tool([readelf.path, "-A", resolved_path], timeout=timeout)
        if attr_res.ok:
            parsed_attrs = parse_readelf_arch_attributes(attr_res.stdout)
            declared = {
                "source": "elf_riscv_attributes",
                "available": True,
                **parsed_attrs,
            }
            if not parsed_attrs["present"]:
                diagnostics.append(
                    Diagnostic(
                        level="warning",
                        code="missing_riscv_attributes",
                        message="No RISC-V architecture attributes (.riscv.attributes) were found in the ELF.",
                        hint="Some toolchains or stripped/non-RISC-V binaries omit .riscv.attributes.",
                    )
                )
            elif parsed_attrs["parsed_arch"] is not None:
                for err_msg in parsed_attrs["parsed_arch"]["errors"]:
                    diagnostics.append(
                        Diagnostic(
                            level="warning",
                            code="arch_attribute_parse_error",
                            message=err_msg,
                        )
                    )
                for warn_msg in parsed_attrs["parsed_arch"]["warnings"]:
                    diagnostics.append(
                        Diagnostic(
                            level="info",
                            code="arch_attribute_note",
                            message=warn_msg,
                        )
                    )
        else:
            detail = attr_res.error or attr_res.stderr.strip() or f"exit code {attr_res.returncode}"
            diagnostics.append(
                Diagnostic(
                    level="warning",
                    code="arch_attributes_unavailable",
                    message=f"'{readelf.name} -A' failed: {detail}",
                )
            )

    observed: dict[str, Any] = {
        "source": "static_disassembly",
        "available": False,
        "total_decoded_instructions": None,
        "unique_mnemonic_count": None,
        "compressed_16bit_count": None,
        "uncompressed_32bit_count": None,
        "decode_anomaly_count": None,
        "mnemonics": None,
        "inferred_extension_hints": None,
        "inferred_extension_names": None,
        "unclassified_mnemonics": None,
        "vector_summary": None,
    }

    if objdump is None:
        missing = missing_tool_diagnostic("objdump")
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="objdump_not_found",
                message=missing.message,
                hint=missing.hint,
            )
        )
    elif preview.machine_raw != 243:  # EM_RISCV
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="non_riscv_elf",
                message=(
                    f"ELF machine field is {preview.machine_raw} (expected EM_RISCV=243); "
                    "skipping RISC-V disassembly hints."
                ),
                hint="Inspect non-RISC-V binaries with `rvkit inspect`.",
            )
        )
    else:
        dis_res = run_tool([objdump.path, "-d", resolved_path], timeout=timeout)
        if dis_res.ok:
            parsed_dis = parse_disassembly(dis_res.stdout)
            if capture_entries:
                entries = parse_disassembly_entries(dis_res.stdout)
            observed = {
                "source": "static_disassembly",
                "available": True,
                **parsed_dis,
            }
            if parsed_dis["total_decoded_instructions"] == 0:
                diagnostics.append(
                    Diagnostic(
                        level="warning",
                        code="no_instructions_decoded",
                        message="Disassembly produced zero decoded instructions.",
                        hint="Verify the ELF contains executable sections and that objdump supports the target.",
                    )
                )
            if parsed_dis["decode_anomaly_count"] > 0:
                diagnostics.append(
                    Diagnostic(
                        level="warning",
                        code="disassembly_decode_anomalies",
                        message=(
                            f"Encountered {parsed_dis['decode_anomaly_count']} undecoded or "
                            "data-directive entries during disassembly."
                        ),
                    )
                )
        else:
            detail = dis_res.error or dis_res.stderr.strip() or f"exit code {dis_res.returncode}"
            hint = "Ensure an objdump build with RISC-V target support is installed."
            if any(tok in detail.lower() for tok in ("arch", "extension", "unknown", "unrecognized")):
                hint = (
                    "Ensure a newer binutils/LLVM build with RVV 1.0 support is installed "
                    "(GNU objdump may require `-M max` for newer extensions)."
                )
            diagnostics.append(
                Diagnostic(
                    level="warning",
                    code="disassembly_unavailable",
                    message=f"'{objdump.name} -d' failed: {detail}",
                    hint=hint,
                )
            )

    declared_vec = declared.get("vector_attributes") or {}
    declared_has_rvv = bool(declared_vec.get("declared_vector_present"))
    draft_rvv_0p7 = bool(declared_vec.get("draft_rvv_0p7_detected"))
    vendor_vec_exts = declared_vec.get("vendor_vector_extensions") or []
    observed_vec = observed.get("vector_summary") or {}
    observed_vec_count = int(observed_vec.get("total_vector_instructions") or 0)
    decode_anomalies = int(observed.get("decode_anomaly_count") or 0)

    if draft_rvv_0p7:
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="draft_rvv_0p7_declared",
                message=(
                    "Declared ELF attributes include draft RVV 0.7.1 vendor extension(s): "
                    f"{', '.join(vendor_vec_exts)}. This is distinct from ratified RVV 1.0 "
                    "('v', 'zve*', 'zvl*')."
                ),
                hint=(
                    "Standard RVV 1.0 disassemblers may not decode XTheadVector instructions; "
                    "use a vendor-aware toolchain if inspecting draft RVV 0.7.1 code."
                ),
            )
        )

    if declared_has_rvv and observed.get("available"):
        if decode_anomalies > 0:
            diagnostics.append(
                Diagnostic(
                    level="warning",
                    code="rvv_disassembly_decode_anomalies",
                    message=(
                        f"RVV extension metadata is declared in ELF attributes, and disassembly "
                        f"encountered {decode_anomalies} undecoded entries."
                    ),
                    hint=(
                        "If vector instructions failed to decode, retry with a newer GNU binutils "
                        "(e.g. `objdump -d -M max`) or LLVM build with RVV 1.0 support."
                    ),
                )
            )
        elif observed_vec_count == 0:
            diagnostics.append(
                Diagnostic(
                    level="info",
                    code="rvv_declared_not_observed",
                    message=(
                        "RVV extensions are declared in ELF attributes, but no vector instructions "
                        "were observed in static disassembly."
                    ),
                )
            )

    data: dict[str, Any] = {
        "backend": {
            "readelf": readelf.to_dict() if readelf is not None else None,
            "objdump": objdump.to_dict() if objdump is not None else None,
        },
        "declared_attributes": declared,
        "observed_disassembly": observed,
        "limitations": [
            DECLARED_ATTR_LIMITATION,
            STATIC_DISASSEMBLY_LIMITATION,
        ],
    }

    return (
        build_envelope(
            command="isa",
            input_path=input_str,
            status=STATUS_SUCCESS,
            data=data,
            diagnostics=diagnostics,
        ),
        entries,
    )
