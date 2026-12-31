"""Static disassembly parser and conservative RISC-V extension observer.

All outputs from this module represent **static evidence inferred from
disassembly**. They are not dynamic instruction traces and must never be
merged into declared ELF architecture attributes as a single unqualified
"supported ISA" claim.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

# Matches GNU and LLVM objdump instruction lines, e.g.:
#   10144:\t02b5053b          \tmulw\ta0,a0,a1
#   10148: 2505         \taddiw\ta0, a0, 0x1
# Note: only single-space-separated byte pairs or contiguous 4/8-hex-digit words
# are allowed in group 2 so hex-letter mnemonics such as `add` are never swallowed.
_INSN_LINE_RE = re.compile(
    r"^\s*([0-9a-fA-F]+):[ \t]+"
    r"([0-9a-fA-F]{8}|[0-9a-fA-F]{4}|[0-9a-fA-F]{2}(?: [0-9a-fA-F]{2}){1,3})[ \t]+"
    r"([^\s]+)"
    r"(?:[ \t]+(.*?))?\s*$"
)

_DECODE_FAILURE_TOKENS = frozenset(
    {"<unknown>", "(bad)", ".2byte", ".4byte", ".8byte", ".word", ".short", ".byte", ".insn"}
)

# Conservative mnemonic -> extension hint mapping (non-exhaustive).
_MNEMONIC_TO_EXTENSION: dict[str, str] = {
    # M: Integer multiplication and division
    **{
        m: "M"
        for m in (
            "mul", "mulh", "mulhsu", "mulhu", "mulw",
            "div", "divu", "rem", "remu",
            "divw", "divuw", "remw", "remuw",
        )
    },
    # A: Atomic instructions
    **{
        m: "A"
        for m in (
            "lr.w", "sc.w", "lr.d", "sc.d",
            "amoswap.w", "amoadd.w", "amoxor.w", "amoand.w", "amoor.w",
            "amomin.w", "amomax.w", "amominu.w", "amomaxu.w",
            "amoswap.d", "amoadd.d", "amoxor.d", "amoand.d", "amoor.d",
            "amomin.d", "amomax.d", "amominu.d", "amomaxu.d",
        )
    },
    # F: Single-precision floating-point
    **{
        m: "F"
        for m in (
            "flw", "fsw", "fmadd.s", "fmsub.s", "fnmsub.s", "fnmadd.s",
            "fadd.s", "fsub.s", "fmul.s", "fdiv.s", "fsqrt.s",
            "fsgnj.s", "fsgnjn.s", "fsgnjx.s", "fmin.s", "fmax.s",
            "fcvt.w.s", "fcvt.wu.s", "fcvt.s.w", "fcvt.s.wu",
            "fcvt.l.s", "fcvt.lu.s", "fcvt.s.l", "fcvt.s.lu",
            "fmv.x.w", "fmv.w.x", "fmv.s", "fneg.s", "fabs.s",
            "feq.s", "flt.s", "fle.s", "fclass.s", "frcsr", "fscsr",
            "frrm", "fsrm", "frflags", "fsflags",
        )
    },
    # D: Double-precision floating-point
    **{
        m: "D"
        for m in (
            "fld", "fsd", "fmadd.d", "fmsub.d", "fnmsub.d", "fnmadd.d",
            "fadd.d", "fsub.d", "fmul.d", "fdiv.d", "fsqrt.d",
            "fsgnj.d", "fsgnjn.d", "fsgnjx.d", "fmin.d", "fmax.d",
            "fcvt.s.d", "fcvt.d.s",
            "fcvt.w.d", "fcvt.wu.d", "fcvt.d.w", "fcvt.d.wu",
            "fcvt.l.d", "fcvt.lu.d", "fcvt.d.l", "fcvt.d.lu",
            "fmv.x.d", "fmv.d.x", "fmv.d", "fneg.d", "fabs.d",
            "feq.d", "flt.d", "fle.d", "fclass.d",
        )
    },
    # Zicsr
    **{m: "Zicsr" for m in ("csrrw", "csrrs", "csrrc", "csrrwi", "csrrsi", "csrrci", "csrr", "csrw", "csrs", "csrc")},
    # Zifencei
    "fence.i": "Zifencei",
    # Zba / Zbb / Zbc / Zbs (common bitmanip instructions)
    **{m: "Zba" for m in ("add.uw", "sh1add", "sh1add.uw", "sh2add", "sh2add.uw", "sh3add", "sh3add.uw", "slli.uw")},
    **{
        m: "Zbb"
        for m in (
            "andn", "orn", "xnor", "clz", "clzw", "ctz", "ctzw", "cpop", "cpopw",
            "max", "maxu", "min", "minu", "sext.b", "sext.h", "zext.h",
            "rol", "rolw", "ror", "rori", "roriw", "rorw", "orc.b", "rev8",
        )
    },
    **{m: "Zbc" for m in ("clmul", "clmulh", "clmulr")},
    **{m: "Zbs" for m in ("bclr", "bclri", "bext", "bexti", "binv", "binvi", "bset", "bseti")},
    # Base integer instructions and common pseudos
    **{
        m: "I"
        for m in (
            "lui", "auipc", "jal", "jalr", "beq", "bne", "blt", "bge", "bltu", "bgeu",
            "lb", "lh", "lw", "ld", "lbu", "lhu", "lwu", "sb", "sh", "sw", "sd",
            "addi", "addiw", "slti", "sltiu", "xori", "ori", "andi",
            "slli", "slliw", "srli", "srliw", "srai", "sraiw",
            "add", "addw", "sub", "subw", "sll", "sllw", "slt", "sltu",
            "xor", "srl", "srlw", "sra", "sraw", "or", "and",
            "fence", "ecall", "ebreak",
            # Common pseudos
            "nop", "li", "la", "mv", "not", "neg", "negw", "sext.w", "zext.b",
            "seqz", "snez", "sltz", "sgtz", "j", "jr", "ret", "call", "tail",
            "beqz", "bnez", "blez", "bgez", "bltz", "bgtz", "bgt", "ble", "bgtu", "bleu",
        )
    },
}


# RVV 1.0 instruction classification patterns (conservative, non-exhaustive).
_RVV_CONFIG_MNEMONICS = frozenset({"vsetvli", "vsetivli", "vsetvl"})
_RVV_LOAD_STORE_RE = re.compile(
    r"^(?:vl|vs)(?:"
    r"e(?:8|16|32|64)(?:ff)?\.v|"
    r"se(?:8|16|32|64)\.v|"
    r"[uo]xei(?:8|16|32|64)\.v|"
    r"seg\d+e(?:8|16|32|64)(?:ff)?\.v|"
    r"sseg\d+e(?:8|16|32|64)\.v|"
    r"[uo]xseg\d+ei(?:8|16|32|64)\.v|"
    r"[1248]re?(?:8|16|32|64)?\.v|"
    r"m\.v"
    r")$"
)
_RVV_FP_PREFIXES = (
    "vfadd", "vfsub", "vfrsub", "vfwadd", "vfwsub",
    "vfmul", "vfdiv", "vfrdiv", "vfwmul",
    "vfmacc", "vfnmacc", "vfmsac", "vfnmsac",
    "vfmadd", "vfnmadd", "vfmsub", "vfnmsub",
    "vfwmacc", "vfwnmacc", "vfwmsac", "vfwnmsac",
    "vfsqrt", "vfrsqrt", "vfrec", "vfmin", "vfmax",
    "vfsgnj", "vfclass", "vfmerge",
    "vfcvt", "vfwcvt", "vfncvt",
    "vmfeq", "vmfne", "vmflt", "vmfle", "vmfgt", "vmfge",
    "vfred", "vfwred",
)
_RVV_MASK_PERM_MOVE_PREFIXES = (
    "vmv", "vfmv",
    "vmand", "vmnand", "vmxor", "vmor", "vmnor", "vmorn", "vmxnor",
    "vcpop", "vfirst", "vmsbf", "vmsif", "vmsof", "viota", "vid",
    "vslide", "vrgather", "vcompress",
)
_RVV_INT_ARITH_PREFIXES = (
    "vadd", "vsub", "vrsub", "vwadd", "vwsub", "vzext", "vsext",
    "vadc", "vsbc", "vmadc", "vmsbc",
    "vand", "vor", "vxor",
    "vsll", "vsrl", "vsra", "vnsrl", "vnsra",
    "vmseq", "vmsne", "vmslt", "vmsle", "vmsgt",
    "vmin", "vmax",
    "vmul", "vdiv", "vrem", "vwmul",
    "vmacc", "vnmsac", "vmadd", "vnmsub", "vwmacc",
    "vmerge", "vsadd", "vssub", "vaadd", "vasub", "vsmul",
    "vssrl", "vssra", "vnclip",
    "vred", "vwred",
)


def classify_rvv_instruction(mnemonic: str) -> str | None:
    """Classify an RVV 1.0 mnemonic into a high-level instruction class.

    Returns one of ``"config"``, ``"load_store"``, ``"integer_arith"``,
    ``"fp_arith"``, ``"mask_perm_move"``, ``"other_vector"``, or ``None`` if
    the mnemonic does not appear to be an RVV 1.0 instruction.
    """
    low = mnemonic.lower()
    if low in _DECODE_FAILURE_TOKENS or low.startswith("<") or low == "unimp":
        return None
    if low in _RVV_CONFIG_MNEMONICS:
        return "config"
    if _RVV_LOAD_STORE_RE.match(low):
        return "load_store"
    if "." not in low:
        return None
    stem = low.split(".", 1)[0]
    if stem.startswith(_RVV_FP_PREFIXES):
        return "fp_arith"
    if stem.startswith(_RVV_MASK_PERM_MOVE_PREFIXES):
        return "mask_perm_move"
    if stem.startswith(_RVV_INT_ARITH_PREFIXES):
        return "integer_arith"
    return None


def classify_mnemonic_extension(mnemonic: str, *, encoding_bytes: int | None = None) -> list[str]:
    """Return conservative extension hint labels for a decoded mnemonic.

    If ``encoding_bytes == 2``, ``"C"`` (compressed 16-bit encoding) is included
    alongside the underlying semantic extension hint when known.
    """
    low = mnemonic.lower()
    if low in _DECODE_FAILURE_TOKENS or low.startswith("<") or low == "unimp":
        return []

    hints: list[str] = []
    if low.startswith("c.") or encoding_bytes == 2:
        hints.append("C")

    if classify_rvv_instruction(low) is not None:
        hints.append("V")
        return hints

    # Strip trailing ".aq"/".rl"/".aqrl" suffixes on atomics.
    base = re.sub(r"\.(aqrl|aq|rl)$", "", low)
    if base in _MNEMONIC_TO_EXTENSION:
        ext = _MNEMONIC_TO_EXTENSION[base]
        if ext not in hints:
            hints.append(ext)
    elif base.startswith("c.") and base[2:] in _MNEMONIC_TO_EXTENSION:
        ext = _MNEMONIC_TO_EXTENSION[base[2:]]
        if ext not in hints:
            hints.append(ext)
    elif base.startswith("f") and base.endswith(".s") and "C" not in hints:
        hints.append("F")
    elif base.startswith("f") and base.endswith(".d") and "C" not in hints:
        hints.append("D")

    return hints


def parse_disassembly(text: str) -> dict[str, Any]:
    """Parse GNU ``objdump -d`` or LLVM ``llvm-objdump -d`` output.

    Returns counts and conservative extension hints strictly scoped as static
    disassembly observations.
    """
    mnemonic_counts: Counter[str] = Counter()
    extension_hint_counts: Counter[str] = Counter()
    vector_class_counts: Counter[str] = Counter()
    vector_mnemonic_classes: dict[str, str] = {}
    vector_mnemonic_counts: Counter[str] = Counter()
    unclassified_mnemonics: set[str] = set()
    total_instructions = 0
    decode_anomalies = 0
    compressed_16bit_count = 0
    uncompressed_32bit_count = 0

    for line in text.splitlines():
        match = _INSN_LINE_RE.match(line)
        if not match:
            continue

        raw_hex = match.group(2).replace(" ", "")
        mnemonic = match.group(3).strip()
        tail = (match.group(4) or "").strip()

        if len(raw_hex) % 2 != 0:
            continue
        encoding_bytes = len(raw_hex) // 2

        # Detect decoding failures such as `<unknown>`, `.word`, or `(bad)`.
        if (
            mnemonic.lower() in _DECODE_FAILURE_TOKENS
            or mnemonic.startswith("<")
            or "(bad)" in tail.lower()
        ):
            decode_anomalies += 1
            continue

        total_instructions += 1
        if encoding_bytes == 2:
            compressed_16bit_count += 1
        elif encoding_bytes == 4:
            uncompressed_32bit_count += 1

        mnemonic_low = mnemonic.lower()
        mnemonic_counts[mnemonic_low] += 1

        rvv_class = classify_rvv_instruction(mnemonic_low)
        if rvv_class is not None:
            vector_class_counts[rvv_class] += 1
            vector_mnemonic_counts[mnemonic_low] += 1
            vector_mnemonic_classes[mnemonic_low] = rvv_class

        hints = classify_mnemonic_extension(mnemonic_low, encoding_bytes=encoding_bytes)
        if hints:
            for hint in hints:
                extension_hint_counts[hint] += 1
        else:
            unclassified_mnemonics.add(mnemonic_low)

    sorted_mnemonics = [
        {"mnemonic": name, "count": count}
        for name, count in sorted(mnemonic_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    sorted_hints = [
        {"extension": ext, "observed_instruction_count": count}
        for ext, count in sorted(extension_hint_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    sorted_vector_mnemonics = [
        {
            "mnemonic": name,
            "class": vector_mnemonic_classes[name],
            "count": count,
        }
        for name, count in sorted(vector_mnemonic_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    return {
        "evidence_type": "static_disassembly",
        "total_decoded_instructions": total_instructions,
        "unique_mnemonic_count": len(mnemonic_counts),
        "compressed_16bit_count": compressed_16bit_count,
        "uncompressed_32bit_count": uncompressed_32bit_count,
        "decode_anomaly_count": decode_anomalies,
        "mnemonics": sorted_mnemonics,
        "inferred_extension_hints": sorted_hints,
        "inferred_extension_names": sorted(extension_hint_counts.keys()),
        "unclassified_mnemonics": sorted(unclassified_mnemonics),
        "vector_summary": {
            "total_vector_instructions": sum(vector_class_counts.values()),
            "by_class": {k: vector_class_counts[k] for k in sorted(vector_class_counts)},
            "mnemonics": sorted_vector_mnemonics,
        },
    }


def parse_disassembly_entries(text: str) -> list[dict[str, Any]]:
    """Parse GNU or LLVM ``objdump -d`` output into per-instruction entries.

    Used by the interactive ``rvkit isa --interactive`` explorer so it can
    display PC, raw encoding hex, mnemonic, operands, extension tags, and
    decode anomalies without bloating the ``schema_version: "1.0"`` JSON report.
    """
    entries: list[dict[str, Any]] = []
    for line in text.splitlines():
        match = _INSN_LINE_RE.match(line)
        if not match:
            continue

        addr_str = match.group(1).strip().lower()
        raw_hex = match.group(2).replace(" ", "").lower()
        mnemonic = match.group(3).strip()
        operands = (match.group(4) or "").strip()

        if len(raw_hex) % 2 != 0:
            continue
        encoding_bytes = len(raw_hex) // 2
        mnemonic_low = mnemonic.lower()

        is_anomaly = (
            mnemonic_low in _DECODE_FAILURE_TOKENS
            or mnemonic.startswith("<")
            or "(bad)" in operands.lower()
        )
        if is_anomaly:
            rvv_class: str | None = None
            tags: list[str] = []
        else:
            rvv_class = classify_rvv_instruction(mnemonic_low)
            tags = classify_mnemonic_extension(mnemonic_low, encoding_bytes=encoding_bytes)

        entries.append(
            {
                "pc": f"0x{addr_str}",
                "raw_hex": raw_hex,
                "encoding_bytes": encoding_bytes,
                "mnemonic": mnemonic_low,
                "operands": operands,
                "extension_tags": tags,
                "rvv_class": rvv_class,
                "is_anomaly": is_anomaly,
            }
        )
    return entries
