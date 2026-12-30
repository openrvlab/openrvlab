"""High-level ELF binary inspection orchestration."""

from __future__ import annotations

from pathlib import Path
import shutil
from typing import Any

from openrv.binary.metadata import (
    detect_linker_hints,
    missing_dwarf_producer_metadata,
    parse_readelf_dwarf_producers,
    parse_readelf_notes,
)
from openrv.binary.parser import (
    parse_readelf_comment,
    parse_readelf_header,
    parse_readelf_relocations,
    parse_readelf_sections,
    parse_readelf_segments,
    parse_readelf_symbols,
    summarize_sections,
)
from openrv.core.elf_check import validate_elf_file
from openrv.core.models import (
    STATUS_ERROR,
    STATUS_SUCCESS,
    Diagnostic,
    build_envelope,
)
from openrv.core.runner import run_tool
from openrv.core.tools import discover_tool, missing_tool_diagnostic


def inspect_elf(
    path: str | Path,
    *,
    search_path: str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Inspect an ELF file and return a v1.0 JSON envelope dictionary."""
    input_str = str(path)
    elf_path = Path(path)
    diagnostics: list[Diagnostic] = []

    preview, err_diag = validate_elf_file(elf_path)
    if err_diag is not None or preview is None:
        return build_envelope(
            command="inspect",
            input_path=input_str,
            status=STATUS_ERROR,
            data={},
            diagnostics=[err_diag] if err_diag is not None else [],
        )

    readelf = discover_tool("readelf", search_path=search_path)
    if readelf is None:
        return build_envelope(
            command="inspect",
            input_path=input_str,
            status=STATUS_ERROR,
            data={},
            diagnostics=[missing_tool_diagnostic("readelf")],
        )

    resolved_path = str(elf_path.resolve())
    header_res = run_tool([readelf.path, "-h", resolved_path], timeout=timeout)
    if not header_res.ok:
        detail = header_res.error or header_res.stderr.strip() or f"exit code {header_res.returncode}"
        diagnostics.append(
            Diagnostic(
                level="error",
                code="backend_error",
                message=f"'{readelf.name} -h' failed: {detail}",
                hint="The file may be malformed or unsupported by the selected readelf backend.",
            )
        )
        return build_envelope(
            command="inspect",
            input_path=input_str,
            status=STATUS_ERROR,
            data={"backend": {"readelf": readelf.to_dict()}},
            diagnostics=diagnostics,
        )

    header = parse_readelf_header(header_res.stdout)

    sections: list[dict[str, Any]] | None = None
    sections_ok = False
    sec_res = run_tool([readelf.path, "-S", "-W", resolved_path], timeout=timeout)
    if sec_res.ok:
        sections = parse_readelf_sections(sec_res.stdout)
        sections_ok = True
    else:
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="sections_unavailable",
                message=f"Failed to read section headers with '{readelf.name} -S -W'.",
            )
        )

    segments: list[dict[str, Any]] | None = None
    seg_res = run_tool([readelf.path, "-l", "-W", resolved_path], timeout=timeout)
    if seg_res.ok:
        segments = parse_readelf_segments(seg_res.stdout)
    else:
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="segments_unavailable",
                message=f"Failed to read program headers with '{readelf.name} -l -W'.",
            )
        )

    symbols: list[dict[str, Any]] | None = None
    sym_res = run_tool([readelf.path, "-s", "-W", resolved_path], timeout=timeout)
    if sym_res.ok:
        symbols = parse_readelf_symbols(sym_res.stdout)
    else:
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="symbols_unavailable",
                message=f"Failed to read symbol tables with '{readelf.name} -s -W'.",
            )
        )

    relocations: list[dict[str, Any]] | None = None
    rel_res = run_tool([readelf.path, "-r", "-W", resolved_path], timeout=timeout)
    if rel_res.ok:
        relocations = parse_readelf_relocations(rel_res.stdout)
    else:
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="relocations_unavailable",
                message=f"Failed to read relocations with '{readelf.name} -r -W'.",
            )
        )

    has_comment_section = (
        any(sec.get("name") == ".comment" for sec in sections) if sections_ok and sections is not None else True
    )
    if not has_comment_section:
        producer: dict[str, Any] = {
            "source": "elf_comment_section",
            "present": False,
            "raw_strings": [],
            "compilers": [],
        }
    else:
        com_res = run_tool([readelf.path, "-p", ".comment", resolved_path], timeout=timeout)
        if com_res.ok:
            producer = parse_readelf_comment(com_res.stdout)
        else:
            producer = {
                "source": "elf_comment_section",
                "present": None,
                "raw_strings": None,
                "compilers": None,
            }
            diagnostics.append(
                Diagnostic(
                    level="warning",
                    code="producer_unavailable",
                    message=f"Failed to read .comment section with '{readelf.name} -p .comment'.",
                )
            )

    if sections_ok and sections is not None:
        size_summary = summarize_sections(sections, preview.file_size)
    else:
        size_summary = {
            "file_size_bytes": preview.file_size,
            "text_bytes": None,
            "rodata_bytes": None,
            "data_bytes": None,
            "bss_bytes": None,
            "alloc_bytes": None,
            "section_count": None,
            "total_non_nobits_section_bytes": None,
        }

    has_note_section = (
        any(sec.get("type") == "NOTE" or str(sec.get("name", "")).startswith(".note") for sec in sections)
        if sections_ok and sections is not None
        else True
    )
    if not has_note_section:
        notes: dict[str, Any] = {
            "source": "elf_notes",
            "present": False,
            "build_id": None,
            "abi_tag": None,
            "sections": [],
        }
    else:
        note_res = run_tool([readelf.path, "-n", resolved_path], timeout=timeout)
        if note_res.ok:
            notes = parse_readelf_notes(note_res.stdout)
        else:
            notes = {
                "source": "elf_notes",
                "present": None,
                "build_id": None,
                "abi_tag": None,
                "sections": None,
            }
            diagnostics.append(
                Diagnostic(
                    level="warning",
                    code="notes_unavailable",
                    message=f"Failed to read ELF notes with '{readelf.name} -n'.",
                )
            )

    if not sections_ok or sections is None:
        dwarf_producer = missing_dwarf_producer_metadata(
            "Section headers unavailable; could not check .debug_info."
        )
    elif not any(sec.get("name") == ".debug_info" for sec in sections):
        dwarf_producer = missing_dwarf_producer_metadata(
            "No .debug_info section present (binary may be stripped or compiled without -g)."
        )
    elif readelf.flavor == "llvm":
        empty_path = search_path is not None and search_path == ""
        llvm_dwarfdump = None if empty_path else shutil.which("llvm-dwarfdump", path=search_path)
        if llvm_dwarfdump is None:
            dwarf_producer = missing_dwarf_producer_metadata(
                "llvm-readelf does not support '--debug-dump=info' and 'llvm-dwarfdump' was not found on PATH."
            )
        else:
            dwarf_res = run_tool([llvm_dwarfdump, "--debug-info", resolved_path], timeout=timeout)
            if dwarf_res.ok:
                dwarf_producer = parse_readelf_dwarf_producers(dwarf_res.stdout)
            else:
                dwarf_producer = missing_dwarf_producer_metadata(
                    "Failed to read DWARF debug info with 'llvm-dwarfdump --debug-info'."
                )
                diagnostics.append(
                    Diagnostic(
                        level="warning",
                        code="dwarf_producer_unavailable",
                        message="Failed to read DWARF info with 'llvm-dwarfdump --debug-info'.",
                    )
                )
    else:
        dwarf_res = run_tool([readelf.path, "--debug-dump=info", resolved_path], timeout=timeout)
        if dwarf_res.ok:
            dwarf_producer = parse_readelf_dwarf_producers(dwarf_res.stdout)
        else:
            dwarf_producer = missing_dwarf_producer_metadata(
                f"Failed to read DWARF debug info with '{readelf.name} --debug-dump=info'."
            )
            diagnostics.append(
                Diagnostic(
                    level="warning",
                    code="dwarf_producer_unavailable",
                    message=f"Failed to read DWARF info with '{readelf.name} --debug-dump=info'.",
                )
            )

    linker_hints = detect_linker_hints(
        comment_strings=producer.get("raw_strings") if isinstance(producer, dict) else None,
        notes=notes,
    )

    data: dict[str, Any] = {
        "backend": {
            "readelf": readelf.to_dict(),
        },
        "file_size_bytes": preview.file_size,
        "header": header,
        "size_summary": size_summary,
        "producer": producer,
        "dwarf_producer": dwarf_producer,
        "notes": notes,
        "linker_hints": linker_hints,
        "sections": sections,
        "segments": segments,
        "symbols": {
            "count": len(symbols) if symbols is not None else None,
            "entries": symbols,
        },
        "relocations": {
            "count": len(relocations) if relocations is not None else None,
            "entries": relocations,
        },
    }

    return build_envelope(
        command="inspect",
        input_path=input_str,
        status=STATUS_SUCCESS,
        data=data,
        diagnostics=diagnostics,
    )
