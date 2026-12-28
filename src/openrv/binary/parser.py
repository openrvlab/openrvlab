"""Parsers for GNU readelf and llvm-readelf textual output."""

from __future__ import annotations

import re
from typing import Any

# Header key-value line: "  Class:                             ELF64"
_HEADER_KV_RE = re.compile(r"^\s*([^:]+?):\s+(.*?)\s*$")

# Section header row:
# "  [ 2] .text             PROGBITS        000000000001017c 00017c 00001e 00  AX  0   0  2"
_SECTION_RE = re.compile(
    r"^\s*\[\s*(\d+)\]\s+"
    r"(\S*)\s+"
    r"([A-Z0-9_]+)\s+"
    r"([0-9a-fA-F]+)\s+"
    r"([0-9a-fA-F]+)\s+"
    r"([0-9a-fA-F]+)\s+"
    r"([0-9a-fA-F]+)\s+"
    r"([A-Za-z]*)\s+"
    r"(\d+)\s+"
    r"(\d+)\s+"
    r"(\d+)\s*$"
)

# Null section row (index 0 with empty Name) can have two spaces before NULL.
_SECTION_NULL_RE = re.compile(
    r"^\s*\[\s*(\d+)\]\s+"
    r"(NULL)\s+"
    r"([0-9a-fA-F]+)\s+"
    r"([0-9a-fA-F]+)\s+"
    r"([0-9a-fA-F]+)\s+"
    r"([0-9a-fA-F]+)\s+"
    r"([A-Za-z]*)\s+"
    r"(\d+)\s+"
    r"(\d+)\s+"
    r"(\d+)\s*$"
)

# Program header row:
# "  LOAD           0x000000 0x0000000000010000 0x0000000000010000 0x0001dc 0x0001dc R E 0x1000"
_SEGMENT_RE = re.compile(
    r"^\s*(\S+)\s+"
    r"(0x[0-9a-fA-F]+)\s+"
    r"(0x[0-9a-fA-F]+)\s+"
    r"(0x[0-9a-fA-F]+)\s+"
    r"(0x[0-9a-fA-F]+)\s+"
    r"(0x[0-9a-fA-F]+)\s+"
    r"([RWE ]{1,3}?)\s+"
    r"(0x[0-9a-fA-F]+)\s*$"
)

# Symbol table header & row
_SYMTAB_HEADER_RE = re.compile(r"^Symbol table '([^']+)' contains (\d+) entr")
_SYMBOL_RE = re.compile(
    r"^\s*(\d+):\s+"
    r"([0-9a-fA-F]+)\s+"
    r"(0x[0-9a-fA-F]+|\d+)\s+"
    r"(\S+)\s+"
    r"(\S+)\s+"
    r"(\S+)\s+"
    r"(\S+)"
    r"(?:\s+(.*?))?\s*$"
)

# Relocation section header & row
_RELOC_HEADER_RE = re.compile(
    r"^Relocation section '([^']+)' at offset (0x[0-9a-fA-F]+) contains (\d+) entr"
)
_RELOC_ROW_RE = re.compile(
    r"^\s*([0-9a-fA-F]+)\s+"
    r"([0-9a-fA-F]+)\s+"
    r"(\S+)"
    r"(?:\s+(.*))?$"
)

# Section string dump row (`readelf -p .comment` / `llvm-readelf -p .comment`)
# GNU:  "  [     0]  GCC: (Ubuntu 15.2.0-16ubuntu1) 15.2.0"
# LLVM: "[     0] GCC: (Ubuntu 15.2.0-16ubuntu1) 15.2.0"
_COMMENT_ROW_RE = re.compile(r"^\s*\[\s*[0-9a-fA-F]+\]\s+(.*?)\s*$")
_GCC_VERSION_RE = re.compile(r"\bgcc\b:?(?:\s*\([^)]*\))?\s*(\d+(?:\.\d+)+)?", re.IGNORECASE)
_CLANG_VERSION_RE = re.compile(r"\bclang\b\s+version\s+(\d+(?:\.\d+)+)?", re.IGNORECASE)


def _parse_int_auto(value: str) -> int:
    return int(value, 16) if value.lower().startswith("0x") else int(value, 10)


def parse_endianness(data_field: str | None) -> str | None:
    """Normalize ELF header Data field to 'little', 'big', or None."""
    if not data_field:
        return None
    low = data_field.lower()
    if "little endian" in low:
        return "little"
    if "big endian" in low:
        return "big"
    return None


def parse_elf_flags_int(flags_field: str | None) -> int | None:
    """Extract numeric e_flags value from header Flags string."""
    if not flags_field:
        return None
    match = re.search(r"0x[0-9a-fA-F]+", flags_field)
    return int(match.group(0), 16) if match else None


def parse_elf_flags_names(flags_field: str | None) -> list[str]:
    """Extract human-readable flag labels following the hex value."""
    if not flags_field or "," not in flags_field:
        return []
    parts = [part.strip() for part in flags_field.split(",")[1:]]
    return [part for part in parts if part]


def derive_riscv_abi(
    *,
    elf_class: str | None,
    machine: str | None,
    flags_int: int | None,
) -> dict[str, str | None]:
    """Derive RISC-V ABI details strictly from ELF class and e_flags bits.

    Uses standard ELF psABI flags:
      - ``EF_RISCV_RVC`` (0x0001)
      - ``EF_RISCV_FLOAT_ABI`` mask (0x0006):
          0x0 = soft, 0x2 = single, 0x4 = double, 0x6 = quad
      - ``EF_RISCV_RVE`` (0x0008)
    """
    if not machine or "risc-v" not in machine.lower():
        return {"abi": None, "float_abi": None}
    if flags_int is None or elf_class not in ("ELF32", "ELF64"):
        return {"abi": "unknown", "float_abi": "unknown"}

    float_bits = flags_int & 0x6
    rve = bool(flags_int & 0x8)
    float_abi_map = {
        0x0: "soft",
        0x2: "single",
        0x4: "double",
        0x6: "quad",
    }
    float_abi = float_abi_map.get(float_bits, "unknown")

    if elf_class == "ELF32":
        if rve:
            abi = "ilp32e" if float_abi == "soft" else "unknown"
        else:
            abi = {
                "soft": "ilp32",
                "single": "ilp32f",
                "double": "ilp32d",
                "quad": "unknown",
            }.get(float_abi, "unknown")
    else:
        if rve:
            abi = "lp64e" if float_abi == "soft" else "unknown"
        else:
            abi = {
                "soft": "lp64",
                "single": "lp64f",
                "double": "lp64d",
                "quad": "lp64q",
            }.get(float_abi, "unknown")

    return {"abi": abi, "float_abi": float_abi}


def parse_readelf_header(text: str) -> dict[str, Any]:
    """Parse ``readelf -h`` / ``llvm-readelf -h`` output."""
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if line.startswith("ELF Header:"):
            continue
        match = _HEADER_KV_RE.match(line)
        if not match:
            continue
        key, val = match.group(1).strip(), match.group(2).strip()
        # Keep the first Version field ("1 (current)") and record e_version separately if repeated.
        if key in fields and key == "Version":
            fields["ELF Version"] = val
        else:
            fields[key] = val

    elf_class = fields.get("Class") or None
    endianness = parse_endianness(fields.get("Data"))
    machine = fields.get("Machine") or None
    elf_type = fields.get("Type") or None
    os_abi = fields.get("OS/ABI") or None
    flags_raw = fields.get("Flags") or None
    flags_int = parse_elf_flags_int(flags_raw)
    flags_names = parse_elf_flags_names(flags_raw)
    entry_point = fields.get("Entry point address") or None
    abi_info = derive_riscv_abi(elf_class=elf_class, machine=machine, flags_int=flags_int)

    return {
        "elf_class": elf_class,
        "endianness": endianness,
        "os_abi": os_abi,
        "abi_version": fields.get("ABI Version"),
        "elf_type": elf_type,
        "machine": machine,
        "entry_point": entry_point,
        "flags_raw": flags_raw,
        "flags_value": flags_int,
        "flags_decoded": flags_names,
        "abi": abi_info["abi"],
        "float_abi": abi_info["float_abi"],
        "rvc_flag": bool(flags_int & 0x1) if flags_int is not None else None,
        "rve_flag": bool(flags_int & 0x8) if flags_int is not None else None,
        "tso_flag": bool(flags_int & 0x10) if flags_int is not None else None,
    }


def parse_readelf_sections(text: str) -> list[dict[str, Any]]:
    """Parse ``readelf -S -W`` / ``llvm-readelf -S -W`` output."""
    sections: list[dict[str, Any]] = []
    for line in text.splitlines():
        null_match = _SECTION_NULL_RE.match(line)
        if null_match:
            sections.append(
                {
                    "index": int(null_match.group(1)),
                    "name": "",
                    "type": null_match.group(2),
                    "address": int(null_match.group(3), 16),
                    "offset": int(null_match.group(4), 16),
                    "size": int(null_match.group(5), 16),
                    "entsize": int(null_match.group(6), 16),
                    "flags": null_match.group(7),
                    "link": int(null_match.group(8)),
                    "info": int(null_match.group(9)),
                    "align": int(null_match.group(10)),
                }
            )
            continue

        match = _SECTION_RE.match(line)
        if match:
            sections.append(
                {
                    "index": int(match.group(1)),
                    "name": match.group(2),
                    "type": match.group(3),
                    "address": int(match.group(4), 16),
                    "offset": int(match.group(5), 16),
                    "size": int(match.group(6), 16),
                    "entsize": int(match.group(7), 16),
                    "flags": match.group(8),
                    "link": int(match.group(9)),
                    "info": int(match.group(10)),
                    "align": int(match.group(11)),
                }
            )
    return sections


def parse_readelf_segments(text: str) -> list[dict[str, Any]]:
    """Parse ``readelf -l -W`` / ``llvm-readelf -l -W`` program headers."""
    segments: list[dict[str, Any]] = []
    in_headers = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("Program Headers:"):
            in_headers = True
            continue
        if stripped.startswith("Section to Segment mapping:"):
            break
        if not in_headers:
            continue
        match = _SEGMENT_RE.match(line)
        if match:
            segments.append(
                {
                    "type": match.group(1),
                    "offset": int(match.group(2), 16),
                    "virt_addr": int(match.group(3), 16),
                    "phys_addr": int(match.group(4), 16),
                    "file_size": int(match.group(5), 16),
                    "mem_size": int(match.group(6), 16),
                    "flags": " ".join(match.group(7).split()),
                    "align": int(match.group(8), 16),
                }
            )
    return segments


def parse_readelf_symbols(text: str) -> list[dict[str, Any]]:
    """Parse ``readelf -s -W`` / ``llvm-readelf -s -W`` symbol tables."""
    symbols: list[dict[str, Any]] = []
    current_table: str | None = None
    for line in text.splitlines():
        header_match = _SYMTAB_HEADER_RE.match(line.strip())
        if header_match:
            current_table = header_match.group(1)
            continue
        if current_table is None:
            continue
        match = _SYMBOL_RE.match(line)
        if match:
            symbols.append(
                {
                    "table": current_table,
                    "index": int(match.group(1)),
                    "value": int(match.group(2), 16),
                    "size": _parse_int_auto(match.group(3)),
                    "type": match.group(4),
                    "bind": match.group(5),
                    "visibility": match.group(6),
                    "ndx": match.group(7),
                    "name": (match.group(8) or "").strip(),
                }
            )
    return symbols


def parse_readelf_relocations(text: str) -> list[dict[str, Any]]:
    """Parse ``readelf -r -W`` / ``llvm-readelf -r -W`` relocation sections."""
    relocations: list[dict[str, Any]] = []
    current_section: str | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("Offset"):
            continue
        if stripped.startswith("There are no relocations"):
            return []
        header_match = _RELOC_HEADER_RE.match(stripped)
        if header_match:
            current_section = header_match.group(1)
            continue
        if current_section is None:
            continue
        match = _RELOC_ROW_RE.match(line)
        if not match:
            continue
        tail = (match.group(4) or "").strip()
        relocations.append(
            {
                "section": current_section,
                "offset": int(match.group(1), 16),
                "info": match.group(2),
                "type": match.group(3),
                "symbol_and_addend": tail if tail else None,
            }
        )
    return relocations


def summarize_sections(sections: list[dict[str, Any]], file_size: int) -> dict[str, int]:
    """Compute common size summaries from parsed ELF sections."""
    text_bytes = 0
    data_bytes = 0
    bss_bytes = 0
    rodata_bytes = 0
    alloc_bytes = 0
    total_section_bytes = 0

    for sec in sections:
        size = int(sec["size"])
        name = sec["name"]
        sec_type = sec["type"]
        flags = sec["flags"]
        if sec_type == "NULL":
            continue
        if sec_type != "NOBITS":
            total_section_bytes += size
        if "A" in flags:
            alloc_bytes += size
        if sec_type == "NOBITS" and "A" in flags:
            bss_bytes += size
        elif name.startswith(".text") or ("A" in flags and "X" in flags):
            text_bytes += size
        elif name.startswith(".rodata"):
            rodata_bytes += size
        elif name.startswith(".data") or name.startswith(".sdata"):
            data_bytes += size

    return {
        "file_size_bytes": file_size,
        "section_count": len(sections),
        "total_non_nobits_section_bytes": total_section_bytes,
        "alloc_bytes": alloc_bytes,
        "text_bytes": text_bytes,
        "rodata_bytes": rodata_bytes,
        "data_bytes": data_bytes,
        "bss_bytes": bss_bytes,
    }


def parse_compiler_entry(raw: str) -> dict[str, Any] | None:
    """Parse a normalized GCC or Clang compiler entry from a ``.comment`` string.

    Returns ``None`` if the string does not match GCC or Clang (caller keeps the
    original text in ``raw_strings`` without inventing a compiler identity).
    """
    text = raw.strip()
    if not text:
        return None

    gcc_match = _GCC_VERSION_RE.search(text)
    if gcc_match:
        return {
            "name": "gcc",
            "version": gcc_match.group(1) or None,
            "raw": text,
        }

    clang_match = _CLANG_VERSION_RE.search(text)
    if clang_match:
        return {
            "name": "clang",
            "version": clang_match.group(1) or None,
            "raw": text,
        }

    return None


def parse_readelf_comment(text: str) -> dict[str, Any]:
    """Parse GNU ``readelf -p .comment`` or LLVM ``llvm-readelf -p .comment`` output."""
    raw_strings: list[str] = []
    seen_raw: set[str] = set()
    compilers: list[dict[str, Any]] = []
    seen_compilers: set[tuple[str, str | None, str]] = set()

    for line in text.splitlines():
        match = _COMMENT_ROW_RE.match(line)
        if not match:
            continue
        entry = match.group(1).strip()
        if not entry or entry in seen_raw:
            continue
        seen_raw.add(entry)
        raw_strings.append(entry)

        parsed = parse_compiler_entry(entry)
        if parsed is not None:
            key = (parsed["name"], parsed["version"], parsed["raw"])
            if key not in seen_compilers:
                seen_compilers.add(key)
                compilers.append(parsed)

    return {
        "source": "elf_comment_section",
        "present": len(raw_strings) > 0,
        "raw_strings": raw_strings,
        "compilers": compilers,
    }
