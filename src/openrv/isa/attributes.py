"""Parser for RISC-V ELF architecture attributes (`.riscv.attributes`).

Supports both GNU ``readelf -A`` and LLVM ``llvm-readelf -A`` output formats
and parses ``Tag_RISCV_arch`` strings according to the RISC-V ISA naming string
conventions (XLEN prefix, base ISA ``i``/``e``, single-letter extensions with
optional ``majorpminor`` versions, and underscore-separated multi-letter
extensions ``z*``, ``s*``, ``x*``).
"""

from __future__ import annotations

import re
from typing import Any

# GNU readelf -A patterns
_GNU_ARCH_RE = re.compile(r'Tag_RISCV_arch:\s*"?([^"\r\n]+)"?')
_GNU_STACK_ALIGN_RE = re.compile(r"Tag_RISCV_stack_align:\s*(\d+)(?:-bytes)?")
_GNU_UNALIGNED_RE = re.compile(r"Tag_RISCV_unaligned_access:\s*([^\r\n]+)")

# LLVM readelf -A block pattern
_LLVM_ATTR_BLOCK_RE = re.compile(r"Attribute\s*\{([^}]*)\}", re.DOTALL)
_LLVM_TAGNAME_RE = re.compile(r"TagName:\s*(\S+)")
_LLVM_VALUE_RE = re.compile(r"Value:\s*(.+)")

# ISA arch string patterns
_PREFIX_RE = re.compile(r"^rv(32|64|128)([a-z0-9_]*)$")
_VERSIONED_TOKEN_RE = re.compile(r"^([a-z]+)(\d+)p(\d+)$")
_SINGLE_EXT_RE = re.compile(r"([a-z])(?:(\d+)p(\d+))?")
_MULTI_LETTER_RE = re.compile(r"^([zsx][a-z0-9]*?)(?:(\d+)p(\d+))?$")

# Standard shorthand expansion note for `g` (General purpose: IMAFD + Zicsr + Zifencei).
_G_EXPANSION = ("i", "m", "a", "f", "d", "zicsr", "zifencei")

# Known standard single-letter RISC-V extensions (non-exhaustive; unknown letters kept with warning).
_KNOWN_SINGLE_LETTERS = frozenset("iemafdqclbjtpvnh")
_G_LETTER = "g"

# RVV 1.0 vector extension constants.
_VALID_ZVE_EXTENSIONS = frozenset({"zve32x", "zve32f", "zve64x", "zve64f", "zve64d"})
_VALID_ZVL_BITS = frozenset({32, 64, 128, 256, 512, 1024, 2048, 4096, 8192, 16384, 32768, 65536})
_ZVL_RE = re.compile(r"^zvl(\d+)b$")
_OTHER_VECTOR_EXT_PREFIXES = ("zvf", "zvb", "zvk", "zvq", "zvt")

# Draft / vendor vector extensions that must NOT be misclassified as ratified RVV 1.0.
_DRAFT_RVV_0P7_EXTENSIONS = frozenset({"xtheadvector"})
_VENDOR_VECTOR_PREFIXES = ("xtheadv", "xtheadzv", "xspacemitv", "xsmtvec")


def extract_vector_attributes(parsed_arch: dict[str, Any] | None) -> dict[str, Any] | None:
    """Summarize declared RVV 1.0 extensions from a parsed ``Tag_RISCV_arch`` dict.

    Returns ``None`` if ``parsed_arch`` is ``None``. Never inspects disassembly
    or merges observed instruction hints. Vendor/draft vector extensions (such as
    ``xtheadvector`` for draft RVV 0.7.1) are reported separately under
    ``vendor_vector_extensions`` and never set ``has_v_extension`` or
    ``declared_vector_present``.
    """
    if parsed_arch is None:
        return None

    extensions = parsed_arch.get("extensions") or []
    ext_names = [e.lower() for e in (parsed_arch.get("extension_names") or [])]
    ext_by_name = {e["name"].lower(): e for e in extensions if isinstance(e, dict) and "name" in e}

    has_v = "v" in ext_names
    v_version = ext_by_name["v"].get("version") if "v" in ext_by_name else None

    zve_extensions = sorted({n for n in ext_names if n in _VALID_ZVE_EXTENSIONS})
    zvl_pairs: list[tuple[int, str]] = []
    other_vector: set[str] = set()
    vendor_vector: set[str] = set()

    for name in ext_names:
        if name.startswith("x"):
            if name in _DRAFT_RVV_0P7_EXTENSIONS or name.startswith(_VENDOR_VECTOR_PREFIXES):
                vendor_vector.add(name)
            continue
        zvl_match = _ZVL_RE.match(name)
        if zvl_match:
            bits = int(zvl_match.group(1))
            if bits in _VALID_ZVL_BITS:
                zvl_pairs.append((bits, name))
            else:
                other_vector.add(name)
            continue
        if name in _VALID_ZVE_EXTENSIONS:
            continue
        if name.startswith("zve") or name.startswith(_OTHER_VECTOR_EXT_PREFIXES):
            other_vector.add(name)

    zvl_pairs.sort(key=lambda item: item[0])
    zvl_extensions = [name for _, name in zvl_pairs]
    min_vlen_bits = zvl_pairs[-1][0] if zvl_pairs else None
    other_vector_extensions = sorted(other_vector)
    vendor_vector_extensions = sorted(vendor_vector)
    draft_rvv_0p7_detected = any(n in _DRAFT_RVV_0P7_EXTENSIONS for n in vendor_vector_extensions)
    declared_vector_present = bool(
        has_v or zve_extensions or zvl_extensions or other_vector_extensions
    )

    return {
        "has_v_extension": has_v,
        "v_version": v_version,
        "zve_extensions": zve_extensions,
        "zvl_extensions": zvl_extensions,
        "min_vlen_bits": min_vlen_bits,
        "other_vector_extensions": other_vector_extensions,
        "vendor_vector_extensions": vendor_vector_extensions,
        "draft_rvv_0p7_detected": draft_rvv_0p7_detected,
        "declared_vector_present": declared_vector_present,
    }


def _classify_extension(name: str) -> str:
    if name in ("i", "e"):
        return "base"
    if len(name) == 1:
        return "single_letter"
    if name.startswith("z"):
        return "z_standard"
    if name.startswith("s"):
        return "s_supervisor"
    if name.startswith("x"):
        return "x_vendor"
    return "unknown"


def _parse_single_segment(
    segment: str,
    *,
    extensions: list[dict[str, Any]],
    warnings: list[str],
    errors: list[str],
    is_first: bool,
) -> tuple[str | None, str | None, bool]:
    """Parse the leading single-letter (and possibly shorthand `g`) segment.

    Returns ``(base_isa, base_version, g_shorthand_present)``.
    """
    base_isa: str | None = None
    base_version: str | None = None
    has_g = False

    pos = 0
    while pos < len(segment):
        match = _SINGLE_EXT_RE.match(segment, pos)
        if not match or match.start() != pos:
            errors.append(f"Malformed token inside ISA segment '{segment}' at offset {pos}")
            break
        letter = match.group(1)
        maj, minor = match.group(2), match.group(3)
        version = f"{maj}.{minor}" if maj is not None and minor is not None else None
        raw_version = f"{maj}p{minor}" if maj is not None and minor is not None else None
        pos = match.end()

        if is_first and base_isa is None:
            if letter in ("i", "e"):
                base_isa = letter
                base_version = version
                extensions.append(
                    {
                        "name": letter,
                        "version": version,
                        "raw_version": raw_version,
                        "category": "base",
                    }
                )
                continue
            if letter == _G_LETTER:
                base_isa = "i"
                base_version = version
                has_g = True
                warnings.append(
                    "Arch string uses 'g' shorthand; expanded conceptually to "
                    "i, m, a, f, d, zicsr, zifencei (without inventing versions)."
                )
                for implied in _G_EXPANSION:
                    extensions.append(
                        {
                            "name": implied,
                            "version": version if implied == "i" else None,
                            "raw_version": raw_version if implied == "i" else None,
                            "category": _classify_extension(implied),
                            "implied_by": "g",
                        }
                    )
                continue
            errors.append(
                f"Expected base ISA ('i', 'e', or 'g') at start of arch string, got '{letter}'."
            )
            continue

        if letter == _G_LETTER:
            has_g = True
            warnings.append("Unexpected 'g' shorthand after base ISA token.")
            continue

        if letter in ("z", "s", "x"):
            # Unseparated multi-letter extension tail (e.g. "rv64imazicsr").
            remainder = segment[match.start() :]
            multi_match = _MULTI_LETTER_RE.match(remainder)
            if multi_match:
                m_name = multi_match.group(1)
                if len(m_name) == 1:
                    errors.append(f"Incomplete multi-letter extension prefix '{remainder}'.")
                    break
                if re.search(r"\d+p$", m_name):
                    errors.append(f"Malformed version suffix in extension token '{remainder}'.")
                    break
                m_maj, m_min = multi_match.group(2), multi_match.group(3)
                m_ver = f"{m_maj}.{m_min}" if m_maj is not None and m_min is not None else None
                m_raw = f"{m_maj}p{m_min}" if m_maj is not None and m_min is not None else None
                extensions.append(
                    {
                        "name": m_name,
                        "version": m_ver,
                        "raw_version": m_raw,
                        "category": _classify_extension(m_name),
                    }
                )
                break
            errors.append(f"Malformed multi-letter extension '{remainder}'.")
            break

        if letter not in _KNOWN_SINGLE_LETTERS:
            warnings.append(f"Unrecognized single-letter RISC-V extension '{letter}'.")

        extensions.append(
            {
                "name": letter,
                "version": version,
                "raw_version": raw_version,
                "category": "single_letter",
            }
        )

    return base_isa, base_version, has_g


def parse_riscv_arch_string(arch_string: str | None) -> dict[str, Any]:
    """Parse a RISC-V ``Tag_RISCV_arch`` ISA string into structured fields.

    Always preserves ``raw`` and reports parsing issues in ``warnings`` and
    ``errors`` instead of guessing or silently dropping unrecognized tokens.
    """
    if arch_string is None or not arch_string.strip():
        return {
            "raw": arch_string,
            "valid": False,
            "xlen": None,
            "base_isa": None,
            "base_version": None,
            "g_shorthand": False,
            "extensions": [],
            "extension_names": [],
            "vendor_extensions": [],
            "warnings": [],
            "errors": ["Empty or missing RISC-V arch attribute string."],
        }

    normalized = arch_string.strip().lower()
    prefix_match = _PREFIX_RE.match(normalized)
    if not prefix_match:
        return {
            "raw": arch_string,
            "valid": False,
            "xlen": None,
            "base_isa": None,
            "base_version": None,
            "g_shorthand": False,
            "extensions": [],
            "extension_names": [],
            "vendor_extensions": [],
            "warnings": [],
            "errors": [f"Invalid RISC-V arch string prefix or characters: '{arch_string}'."],
        }

    xlen = int(prefix_match.group(1))
    body = prefix_match.group(2)
    if not body:
        return {
            "raw": arch_string,
            "valid": False,
            "xlen": xlen,
            "base_isa": None,
            "base_version": None,
            "g_shorthand": False,
            "extensions": [],
            "extension_names": [],
            "vendor_extensions": [],
            "warnings": [],
            "errors": [f"RISC-V arch string '{arch_string}' is missing base ISA (expected 'i' or 'e')."],
        }

    # Check for dangling underscores or empty segments.
    raw_segments = body.split("_")
    warnings: list[str] = []
    errors: list[str] = []
    extensions: list[dict[str, Any]] = []

    if any(seg == "" for seg in raw_segments):
        errors.append(f"RISC-V arch string '{arch_string}' contains an empty underscore-separated segment.")

    segments = [seg for seg in raw_segments if seg]
    base_isa: str | None = None
    base_version: str | None = None
    g_shorthand = False

    for idx, seg in enumerate(segments):
        if idx == 0:
            base_isa, base_version, g_shorthand = _parse_single_segment(
                seg,
                extensions=extensions,
                warnings=warnings,
                errors=errors,
                is_first=True,
            )
            continue

        # Subsequent segments are usually multi-letter extensions (z*, s*, x*)
        # or versioned single-letter extensions (e.g. m2p0, a2p1, f2p2).
        ver_match = _VERSIONED_TOKEN_RE.match(seg)
        if ver_match and len(ver_match.group(1)) == 1:
            letter = ver_match.group(1)
            if letter in ("z", "s", "x"):
                errors.append(f"Incomplete multi-letter extension token '{seg}'.")
                continue
            maj, minor = ver_match.group(2), ver_match.group(3)
            if letter not in _KNOWN_SINGLE_LETTERS:
                warnings.append(f"Unrecognized single-letter RISC-V extension '{letter}'.")
            extensions.append(
                {
                    "name": letter,
                    "version": f"{maj}.{minor}",
                    "raw_version": f"{maj}p{minor}",
                    "category": "single_letter",
                }
            )
            continue

        multi_match = _MULTI_LETTER_RE.match(seg)
        if multi_match:
            name = multi_match.group(1)
            maj, minor = multi_match.group(2), multi_match.group(3)
            # Reject bare multi-letter prefixes ("z", "s", "x").
            if len(name) == 1:
                errors.append(f"Incomplete multi-letter extension token '{seg}'.")
                continue
            # Detect malformed trailing partial version like "zicsr2p".
            if re.search(r"\d+p$", name):
                errors.append(f"Malformed version suffix in extension token '{seg}'.")
                continue
            version = f"{maj}.{minor}" if maj is not None and minor is not None else None
            raw_version = f"{maj}p{minor}" if maj is not None and minor is not None else None
            extensions.append(
                {
                    "name": name,
                    "version": version,
                    "raw_version": raw_version,
                    "category": _classify_extension(name),
                }
            )
            continue

        # Fallback: unversioned single-letter extension segment (e.g. rv64i_m_a).
        if len(seg) == 1 and seg.isalpha():
            if seg not in _KNOWN_SINGLE_LETTERS:
                warnings.append(f"Unrecognized single-letter RISC-V extension '{seg}'.")
            extensions.append(
                {
                    "name": seg,
                    "version": None,
                    "raw_version": None,
                    "category": "single_letter",
                }
            )
            continue

        errors.append(f"Unrecognized or malformed extension token '{seg}'.")

    # Deduplicate extension names while preserving encounter order.
    ext_names: list[str] = []
    seen: set[str] = set()
    for ext in extensions:
        name = ext["name"]
        if name not in seen:
            seen.add(name)
            ext_names.append(name)
        zvl_match = _ZVL_RE.match(name)
        if zvl_match:
            bits = int(zvl_match.group(1))
            if bits not in _VALID_ZVL_BITS:
                warnings.append(
                    f"Non-standard or unsupported RVV vector-length extension '{name}' "
                    "(expected power-of-two width from zvl32b to zvl65536b)."
                )
        elif name.startswith("zve") and name not in _VALID_ZVE_EXTENSIONS:
            warnings.append(
                f"Unrecognized RVV embedded vector extension '{name}' "
                f"(known: {', '.join(sorted(_VALID_ZVE_EXTENSIONS))})."
            )
        elif name in _DRAFT_RVV_0P7_EXTENSIONS:
            warnings.append(
                f"Vendor extension '{name}' implements draft RVV 0.7.1 and is NOT "
                "ratified RVV 1.0 ('v', 'zve*', 'zvl*')."
            )

    vendor_extensions = sorted({ext["name"] for ext in extensions if ext["category"] == "x_vendor"})

    parsed_result = {
        "raw": arch_string,
        "valid": len(errors) == 0 and base_isa is not None,
        "xlen": xlen,
        "base_isa": f"rv{xlen}{base_isa}" if base_isa is not None else None,
        "base_version": base_version,
        "g_shorthand": g_shorthand,
        "extensions": extensions,
        "extension_names": ext_names,
        "vendor_extensions": vendor_extensions,
        "warnings": warnings,
        "errors": errors,
    }
    return parsed_result


def parse_readelf_arch_attributes(text: str) -> dict[str, Any]:
    """Extract RISC-V attributes from GNU ``readelf -A`` or LLVM ``llvm-readelf -A`` output."""
    arch_raw: str | None = None
    stack_align: int | None = None
    unaligned_access: str | None = None

    # Try GNU readelf -A style first.
    arch_match = _GNU_ARCH_RE.search(text)
    if arch_match:
        arch_raw = arch_match.group(1).strip()

    align_match = _GNU_STACK_ALIGN_RE.search(text)
    if align_match:
        stack_align = int(align_match.group(1))

    unaligned_match = _GNU_UNALIGNED_RE.search(text)
    if unaligned_match:
        unaligned_access = unaligned_match.group(1).strip()

    # Try LLVM llvm-readelf -A style when GNU tags are not found.
    if arch_raw is None or stack_align is None:
        for block in _LLVM_ATTR_BLOCK_RE.findall(text):
            tag_match = _LLVM_TAGNAME_RE.search(block)
            val_match = _LLVM_VALUE_RE.search(block)
            if not tag_match or not val_match:
                continue
            tag_name = tag_match.group(1).strip().lower()
            val_str = val_match.group(1).strip()
            if tag_name == "arch" and arch_raw is None:
                arch_raw = val_str.strip('"')
            elif tag_name == "stack_align" and stack_align is None:
                try:
                    stack_align = int(val_str)
                except ValueError:
                    pass
            elif tag_name == "unaligned_access" and unaligned_access is None:
                unaligned_access = val_str

    present = any(v is not None for v in (arch_raw, stack_align, unaligned_access))
    parsed_arch = parse_riscv_arch_string(arch_raw) if arch_raw is not None else None
    vector_attributes = extract_vector_attributes(parsed_arch)

    return {
        "present": present,
        "stack_align_bytes": stack_align,
        "unaligned_access": unaligned_access,
        "arch_raw": arch_raw,
        "parsed_arch": parsed_arch,
        "vector_attributes": vector_attributes,
    }
