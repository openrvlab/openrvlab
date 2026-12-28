"""Regression tests for edge cases in attributes, parsing, and validation."""

from openrv.isa.attributes import parse_readelf_arch_attributes, parse_riscv_arch_string
from openrv.isa.disassembly import parse_disassembly
from openrv.validation.evaluator import evaluate_profile


def test_regression_gnu_and_llvm_arch_parity() -> None:
    """GNU and LLVM -A formats for the same binary must yield identical extension names."""
    from pathlib import Path

    outputs = Path(__file__).resolve().parent.parent / "fixtures" / "outputs"
    gnu = parse_readelf_arch_attributes((outputs / "gnu_readelf_A_rv64.txt").read_text(encoding="utf-8"))
    llvm = parse_readelf_arch_attributes((outputs / "llvm_readelf_A_rv64.txt").read_text(encoding="utf-8"))
    assert gnu["arch_raw"] == llvm["arch_raw"]
    assert gnu["stack_align_bytes"] == llvm["stack_align_bytes"]
    assert gnu["parsed_arch"]["extension_names"] == llvm["parsed_arch"]["extension_names"]


def test_regression_gnu_and_llvm_objdump_parity() -> None:
    """GNU and LLVM -d outputs for the same binary must decode the same count and hints."""
    from pathlib import Path

    outputs = Path(__file__).resolve().parent.parent / "fixtures" / "outputs"
    gnu = parse_disassembly((outputs / "gnu_objdump_d_rv64.txt").read_text(encoding="utf-8"))
    llvm = parse_disassembly((outputs / "llvm_objdump_d_rv64.txt").read_text(encoding="utf-8"))
    assert gnu["total_decoded_instructions"] == llvm["total_decoded_instructions"]
    assert gnu["inferred_extension_names"] == llvm["inferred_extension_names"]


def test_regression_missing_attributes_produces_unknown_not_fail() -> None:
    """Absence of .riscv.attributes must produce 'unknown', never silent 'pass' or false 'fail'."""
    profile = {
        "name": "rv64gc",
        "expectations": {
            "required_base_isa": "rv64i",
            "required_extensions": ["m", "c"],
            "disallowed_extensions": ["v"],
        },
    }
    checks, summary = evaluate_profile(
        profile,
        header=None,
        declared_attributes={"available": True, "present": False, "parsed_arch": None},
        observed_disassembly={"available": False},
        backends={},
    )
    assert all(c["status"] == "unknown" for c in checks)
    assert summary["fail"] == 0
    assert summary["pass"] == 0
    assert summary["unknown"] == 4


def test_regression_unparseable_arch_attribute_does_not_crash() -> None:
    raw = 'Tag_RISCV_arch: "rv64_badtoken_2p"\n'
    attrs = parse_readelf_arch_attributes(raw)
    assert attrs["present"] is True
    assert attrs["parsed_arch"]["valid"] is False
    assert attrs["parsed_arch"]["errors"]


def test_regression_unseparated_z_extension_parsed() -> None:
    parsed = parse_riscv_arch_string("rv64imazicsr2p0")
    assert parsed["valid"] is True
    assert "zicsr" in parsed["extension_names"]
    zicsr = next(e for e in parsed["extensions"] if e["name"] == "zicsr")
    assert zicsr["version"] == "2.0"


def test_regression_gnu_version_does_not_pick_gpl_line() -> None:
    """GNU binutils --version must return line 1, not the GPL license line."""
    from openrv.core.tools import parse_version_output

    raw = (
        "GNU objdump (GNU Binutils for Ubuntu) 2.46\n"
        "Copyright (C) 2026 Free Software Foundation, Inc.\n"
        "This program is free software; you may redistribute it under the terms of\n"
        "the GNU General Public License version 3 or (at your option) any later version.\n"
        "This program has absolutely no warranty.\n"
    )
    assert parse_version_output(raw) == "GNU objdump (GNU Binutils for Ubuntu) 2.46"


def test_regression_gnu_and_llvm_rv64gcv_parity() -> None:
    """GNU and LLVM outputs for rv64gcv.elf must agree on vector metadata and classes."""
    from pathlib import Path

    outputs = Path(__file__).resolve().parent.parent / "fixtures" / "outputs"
    gnu_attr = parse_readelf_arch_attributes((outputs / "gnu_readelf_A_rv64gcv.txt").read_text(encoding="utf-8"))
    llvm_attr = parse_readelf_arch_attributes((outputs / "llvm_readelf_A_rv64gcv.txt").read_text(encoding="utf-8"))
    assert gnu_attr["vector_attributes"] == llvm_attr["vector_attributes"]

    gnu_dis = parse_disassembly((outputs / "gnu_objdump_d_rv64gcv.txt").read_text(encoding="utf-8"))
    llvm_dis = parse_disassembly((outputs / "llvm_objdump_d_rv64gcv.txt").read_text(encoding="utf-8"))
    assert gnu_dis["vector_summary"] == llvm_dis["vector_summary"]


def test_regression_objdump_does_not_swallow_add_mnemonic() -> None:
    """Hex-letter mnemonic `add` must not be parsed as part of the raw encoding."""
    sample = (
        "   1015e:\t953e                \tadd\ta0,a0,a5\n"
        "   10160: 95be         \tadd\ta1, a1, a5\n"
    )
    obs = parse_disassembly(sample)
    assert obs["total_decoded_instructions"] == 2
    assert obs["mnemonics"] == [{"mnemonic": "add", "count": 2}]
    assert obs["compressed_16bit_count"] == 2
    assert "I" in obs["inferred_extension_names"]
    assert "C" in obs["inferred_extension_names"]
