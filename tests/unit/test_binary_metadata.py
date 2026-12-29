"""Unit tests for openrv.binary.metadata (DWARF producer, notes, linker hints)."""

from __future__ import annotations

from openrv.binary.metadata import (
    detect_linker_hints,
    missing_dwarf_producer_metadata,
    parse_dwarf_producer_flags,
    parse_readelf_dwarf_producers,
    parse_readelf_notes,
)


def test_parse_dwarf_producer_flags_gcc_and_clang() -> None:
    gcc_flags = parse_dwarf_producer_flags(
        "GNU C17 13.3.0 -march=rv64gc -mabi=lp64d -mcpu=sifive-u74 -O3 -ftree-vectorize -g"
    )
    assert gcc_flags["march"] == "rv64gc"
    assert gcc_flags["mabi"] == "lp64d"
    assert gcc_flags["mcpu"] == "sifive-u74"
    assert gcc_flags["opt_level"] == "-O3"
    assert gcc_flags["vectorize_flags"] == ["-ftree-vectorize"]
    assert "-g" in gcc_flags["raw_flags"]

    clang_flags = parse_dwarf_producer_flags(
        "Ubuntu clang version 18.1.3 -O2 -fvectorize"
    )
    assert clang_flags["march"] is None
    assert clang_flags["mabi"] is None
    assert clang_flags["opt_level"] == "-O2"
    assert clang_flags["vectorize_flags"] == ["-fvectorize"]


def test_parse_dwarf_producer_flags_empty_and_malformed_quotes() -> None:
    empty = parse_dwarf_producer_flags("")
    assert empty["march"] is None
    assert empty["opt_level"] is None
    assert empty["raw_flags"] == []

    # Must not crash on unbalanced quotes
    unbalanced = parse_dwarf_producer_flags('GNU C17 13.3.0 "unclosed -O2 -march=rv64gcv')
    assert unbalanced["opt_level"] == "-O2"
    assert unbalanced["march"] == "rv64gcv"


def test_parse_readelf_dwarf_producers_gnu_and_llvm() -> None:
    gnu_dump = (
        "Compilation Unit @ offset 0x0:\n"
        "  <0><b>: Abbrev Number: 1 (DW_TAG_compile_unit)\n"
        "    <c>   DW_AT_producer    : (indirect string, offset: 0x0): "
        "GNU C17 13.3.0 -march=rv64gc -mabi=lp64d -O2 -g\n"
        "  <0><10>: Abbrev Number: 1 (DW_TAG_compile_unit)\n"
        "    <11>  DW_AT_producer    : (indirect string, offset: 0x0): "
        "GNU C17 13.3.0 -march=rv64gc -mabi=lp64d -O2 -g\n"
    )
    parsed_gnu = parse_readelf_dwarf_producers(gnu_dump)
    assert parsed_gnu["status"] == "found"
    assert parsed_gnu["present"] is True
    assert len(parsed_gnu["producers"]) == 1
    assert parsed_gnu["producer_flags"]["march"] == "rv64gc"
    assert parsed_gnu["producer_flags"]["mabi"] == "lp64d"
    assert parsed_gnu["producer_flags"]["opt_level"] == "-O2"

    llvm_dump = (
        "0x0000000b: DW_TAG_compile_unit\n"
        '              DW_AT_producer ("Ubuntu clang version 18.1.3 -march=rv64gcv -O3 -ftree-vectorize")\n'
    )
    parsed_llvm = parse_readelf_dwarf_producers(llvm_dump)
    assert parsed_llvm["status"] == "found"
    assert parsed_llvm["producer_flags"]["march"] == "rv64gcv"
    assert parsed_llvm["producer_flags"]["opt_level"] == "-O3"
    assert parsed_llvm["producer_flags"]["vectorize_flags"] == ["-ftree-vectorize"]


def test_parse_readelf_dwarf_producers_absent_returns_not_checked() -> None:
    parsed = parse_readelf_dwarf_producers("")
    assert parsed["source"] == "dwarf_debug_info"
    assert parsed["status"] == "not_checked"
    assert parsed["present"] is False
    assert parsed["producer_flags"] is None
    assert parsed["producers"] == []

    explicit = missing_dwarf_producer_metadata("stripped binary")
    assert explicit["status"] == "not_checked"
    assert explicit["producer_flags"] is None
    assert explicit["reason"] == "stripped binary"


def test_parse_readelf_notes_build_id_and_abi_tag() -> None:
    sample = (
        "\nDisplaying notes found in: .note.gnu.build-id\n"
        "  Owner                Data size \tDescription\n"
        "  GNU                  0x00000014\tNT_GNU_BUILD_ID (unique build ID bitstring)\n"
        "    Build ID: ea2f4eb9ecf4d4582909daa01fd534308681faa4\n"
        "\nDisplaying notes found in: .note.ABI-tag\n"
        "  Owner                Data size \tDescription\n"
        "  GNU                  0x00000010\tNT_GNU_ABI_TAG (ABI version tag)\n"
        "    OS: Linux, ABI: 3.2.0\n"
    )
    notes = parse_readelf_notes(sample)
    assert notes["present"] is True
    assert notes["build_id"] == "ea2f4eb9ecf4d4582909daa01fd534308681faa4"
    assert notes["abi_tag"] == {"os": "Linux", "abi": "3.2.0"}
    assert len(notes["sections"]) == 2
    assert notes["sections"][0]["type"] == "NT_GNU_BUILD_ID"
    assert notes["sections"][1]["type"] == "NT_GNU_ABI_TAG"


def test_parse_readelf_notes_empty() -> None:
    notes = parse_readelf_notes("")
    assert notes == {
        "source": "elf_notes",
        "present": False,
        "build_id": None,
        "abi_tag": None,
        "sections": [],
    }


def test_detect_linker_hints_variants_and_no_false_positives() -> None:
    comments = [
        "GCC: (Ubuntu 13.3.0-6ubuntu2) 13.3.0",
        "Linker: LLD 18.1.3",
        "GNU gold (GNU Binutils for Ubuntu) 1.16",
        "GNU ld (GNU Binutils for Ubuntu) 2.42",
        "ld.lld (LLVM 19.1.0)",
        "Custom goldfish tool 1.0",
    ]
    hints = detect_linker_hints(comment_strings=comments)
    assert [(h["name"], h["version"]) for h in hints] == [
        ("ld.lld", "18.1.3"),
        ("gold", "1.16"),
        ("ld.bfd", "2.42"),
        ("ld.lld", "19.1.0"),
    ]
    assert all(h["source"] == "elf_comment_section" for h in hints)

    # No linker strings -> empty list (never guesses)
    assert detect_linker_hints(comment_strings=["GCC: (Ubuntu 13.3.0) 13.3.0"]) == []
