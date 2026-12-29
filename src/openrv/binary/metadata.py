"""Parsers for DWARF DW_AT_producer, ELF notes, and linker producer hints.

All parsers are strictly evidence-based: missing debug info or stripped
binaries yield explicit ``status="not_checked"`` and ``producer_flags=None``
rather than guessing flags from disassembly.
"""

from __future__ import annotations

import re
import shlex
from typing import Any

# DWARF DW_AT_producer patterns:
#   GNU:  "    <c>   DW_AT_producer    : (indirect string, offset: 0x0): GNU C17 13.3.0 -march=rv64gc ..."
#   GNU:  "    <c>   DW_AT_producer    : GNU C17 13.3.0 -march=rv64gc ..."
#   LLVM: '    DW_AT_producer ("Ubuntu clang version 18.1.3 ...")'
_GNU_PRODUCER_RE = re.compile(
    r"DW_AT_producer\s*:\s*(?:\(indirect string,\s*offset:\s*0x[0-9a-fA-F]+\):\s*)?(.*?)\s*$"
)
_LLVM_PRODUCER_RE = re.compile(r'DW_AT_producer\s*\(\s*"(.*)"\s*\)\s*$')

# ELF note patterns (`readelf -n` / `llvm-readelf -n`):
_NOTE_HEADER_RE = re.compile(r"^Displaying notes found in:\s*(\S+)")
_NOTE_ROW_RE = re.compile(r"^\s*(\S+)\s+(0x[0-9a-fA-F]+)\s+(NT_\S+)(?:\s+\(([^)]*)\))?\s*$")
_BUILD_ID_RE = re.compile(r"^\s*Build ID:\s*([0-9a-fA-F]+)\s*$")
_ABI_TAG_RE = re.compile(r"^\s*OS:\s*([^,\r\n]+),\s*ABI:\s*([^\r\n]+?)\s*$")

# Linker producer patterns (from .comment or note descriptions; never inferred from code):
_LLD_RE = re.compile(
    r"\b(?:ld\.lld|lld)\b(?:\s*\([^()]*?(\d+(?:\.\d+)+)[^()]*\)|[\s:]*(?:version\s+)?(\d+(?:\.\d+)+))?",
    re.IGNORECASE,
)
_GOLD_RE = re.compile(r"\b(?:gnu\s+)?gold\b(?:\s*\([^)]*\))?\s*(\d+(?:\.\d+)+)?", re.IGNORECASE)
_BFD_RE = re.compile(
    r"\b(?:gnu\s+ld|ld\.bfd)\b(?:\s*\([^)]*\))?\s*(\d+(?:\.\d+)+)?", re.IGNORECASE
)

_OPT_LEVELS = frozenset({"-O0", "-O1", "-O2", "-O3", "-Os", "-Oz", "-Og", "-Ofast"})
_VECTORIZE_FLAG_PREFIXES = (
    "-ftree-vectorize",
    "-fno-tree-vectorize",
    "-ftree-loop-vectorize",
    "-fno-tree-loop-vectorize",
    "-ftree-slp-vectorize",
    "-fno-tree-slp-vectorize",
    "-fvectorize",
    "-fno-vectorize",
    "-fslp-vectorize",
    "-fno-slp-vectorize",
)


def parse_dwarf_producer_flags(producer_str: str) -> dict[str, Any]:
    """Parse explicit compiler flags recorded inside a ``DW_AT_producer`` string.

    Returns ``None`` for absent scalar flags and empty lists for absent list
    flags; never infers missing flags.
    """
    text = producer_str.strip()
    if not text:
        return {
            "march": None,
            "mabi": None,
            "mcpu": None,
            "mtune": None,
            "opt_level": None,
            "vectorize_flags": [],
            "raw_flags": [],
        }

    try:
        tokens = shlex.split(text)
    except ValueError:
        tokens = text.split()

    raw_flags: list[str] = []
    march: str | None = None
    mabi: str | None = None
    mcpu: str | None = None
    mtune: str | None = None
    opt_level: str | None = None
    vectorize_flags: set[str] = set()

    for tok in tokens:
        if not tok.startswith("-") or tok == "-":
            continue
        raw_flags.append(tok)
        if tok.startswith("-march="):
            march = tok.split("=", 1)[1] or None
        elif tok.startswith("-mabi="):
            mabi = tok.split("=", 1)[1] or None
        elif tok.startswith("-mcpu="):
            mcpu = tok.split("=", 1)[1] or None
        elif tok.startswith("-mtune="):
            mtune = tok.split("=", 1)[1] or None
        elif tok in _OPT_LEVELS:
            opt_level = tok
        elif tok.startswith(_VECTORIZE_FLAG_PREFIXES):
            vectorize_flags.add(tok)

    return {
        "march": march,
        "mabi": mabi,
        "mcpu": mcpu,
        "mtune": mtune,
        "opt_level": opt_level,
        "vectorize_flags": sorted(vectorize_flags),
        "raw_flags": raw_flags,
    }


def missing_dwarf_producer_metadata(reason: str) -> dict[str, Any]:
    """Return an explicit ``not_checked`` DWARF producer payload."""
    return {
        "source": "dwarf_debug_info",
        "status": "not_checked",
        "present": False,
        "producers": [],
        "producer_flags": None,
        "per_producer": [],
        "reason": reason,
    }


def parse_readelf_dwarf_producers(text: str) -> dict[str, Any]:
    """Extract ``DW_AT_producer`` entries from GNU/LLVM debug-info dump output."""
    producers: list[str] = []
    seen: set[str] = set()

    for line in text.splitlines():
        match = _GNU_PRODUCER_RE.search(line)
        if match:
            val = match.group(1).strip()
            if val and val not in seen:
                seen.add(val)
                producers.append(val)
            continue
        llvm_match = _LLVM_PRODUCER_RE.search(line)
        if llvm_match:
            val = llvm_match.group(1).strip()
            if val and val not in seen:
                seen.add(val)
                producers.append(val)

    if not producers:
        return missing_dwarf_producer_metadata(
            "No DW_AT_producer entries found in DWARF debug info."
        )

    per_producer = [
        {"raw": entry, "flags": parse_dwarf_producer_flags(entry)} for entry in producers
    ]
    primary_flags = per_producer[0]["flags"]

    return {
        "source": "dwarf_debug_info",
        "status": "found",
        "present": True,
        "producers": producers,
        "producer_flags": primary_flags,
        "per_producer": per_producer,
        "reason": None,
    }


def parse_readelf_notes(text: str) -> dict[str, Any]:
    """Parse GNU ``readelf -n`` / LLVM ``llvm-readelf -n`` output."""
    sections: list[dict[str, Any]] = []
    current_section: str | None = None
    current_note: dict[str, Any] | None = None
    build_id: str | None = None
    abi_tag: dict[str, str] | None = None

    for line in text.splitlines():
        header_match = _NOTE_HEADER_RE.match(line.strip())
        if header_match:
            current_section = header_match.group(1)
            current_note = None
            continue

        row_match = _NOTE_ROW_RE.match(line)
        if row_match and current_section is not None:
            current_note = {
                "section": current_section,
                "owner": row_match.group(1),
                "data_size": row_match.group(2),
                "type": row_match.group(3),
                "description": row_match.group(4) or None,
            }
            sections.append(current_note)
            continue

        bid_match = _BUILD_ID_RE.match(line)
        if bid_match:
            bid = bid_match.group(1).lower()
            if build_id is None:
                build_id = bid
            if current_note is not None:
                current_note["build_id"] = bid
            continue

        abi_match = _ABI_TAG_RE.match(line)
        if abi_match:
            tag = {"os": abi_match.group(1).strip(), "abi": abi_match.group(2).strip()}
            if abi_tag is None:
                abi_tag = tag
            if current_note is not None:
                current_note["abi_tag"] = tag

    present = bool(sections or build_id is not None or abi_tag is not None)
    return {
        "source": "elf_notes",
        "present": present,
        "build_id": build_id,
        "abi_tag": abi_tag,
        "sections": sections,
    }


def _match_linker_string(raw: str, *, source: str) -> dict[str, Any] | None:
    text = raw.strip()
    if not text:
        return None
    for name, pattern in (
        ("ld.lld", _LLD_RE),
        ("gold", _GOLD_RE),
        ("ld.bfd", _BFD_RE),
    ):
        match = pattern.search(text)
        if match:
            version = next((g for g in match.groups() if g), None)
            return {
                "name": name,
                "version": version,
                "source": source,
                "raw": text,
            }
    return None


def detect_linker_hints(
    *,
    comment_strings: list[str] | None = None,
    notes: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Detect explicit linker identity hints from ``.comment`` and ELF notes.

    Never guesses linker identity from section layouts or disassembly.
    """
    hints: list[dict[str, Any]] = []
    seen: set[tuple[str, str | None, str, str]] = set()

    for entry in comment_strings or []:
        matched = _match_linker_string(entry, source="elf_comment_section")
        if matched is not None:
            key = (matched["name"], matched["version"], matched["source"], matched["raw"])
            if key not in seen:
                seen.add(key)
                hints.append(matched)

    for note in (notes or {}).get("sections") or []:
        desc = note.get("description")
        if isinstance(desc, str):
            matched = _match_linker_string(desc, source="elf_notes")
            if matched is not None:
                key = (matched["name"], matched["version"], matched["source"], matched["raw"])
                if key not in seen:
                    seen.add(key)
                    hints.append(matched)

    return hints
