"""Unit tests for openrv.binary.parser using captured tool outputs."""

from pathlib import Path

from openrv.binary.parser import (
    derive_riscv_abi,
    parse_readelf_header,
    parse_readelf_relocations,
    parse_readelf_sections,
    parse_readelf_segments,
    parse_readelf_symbols,
    summarize_sections,
)

OUTPUTS_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "outputs"


def test_parse_readelf_header_rv64() -> None:
    text = (OUTPUTS_DIR / "gnu_readelf_h_rv64.txt").read_text(encoding="utf-8")
    header = parse_readelf_header(text)
    assert header["elf_class"] == "ELF64"
    assert header["endianness"] == "little"
    assert header["machine"] == "RISC-V"
    assert header["elf_type"] == "EXEC (Executable file)"
    assert header["flags_value"] == 0x5
    assert header["abi"] == "lp64d"
    assert header["float_abi"] == "double"
    assert header["rvc_flag"] is True
    assert header["rve_flag"] is False
    assert header["entry_point"] is not None


def test_derive_riscv_abi_variants() -> None:
    assert derive_riscv_abi(elf_class="ELF32", machine="RISC-V", flags_int=0x1)["abi"] == "ilp32"
    assert derive_riscv_abi(elf_class="ELF32", machine="RISC-V", flags_int=0x2)["abi"] == "ilp32f"
    assert derive_riscv_abi(elf_class="ELF32", machine="RISC-V", flags_int=0x4)["abi"] == "ilp32d"
    assert derive_riscv_abi(elf_class="ELF32", machine="RISC-V", flags_int=0x8)["abi"] == "ilp32e"
    assert derive_riscv_abi(elf_class="ELF64", machine="RISC-V", flags_int=0x0)["abi"] == "lp64"
    assert derive_riscv_abi(elf_class="ELF64", machine="RISC-V", flags_int=0x4)["abi"] == "lp64d"
    assert derive_riscv_abi(elf_class="ELF64", machine="RISC-V", flags_int=0x6)["abi"] == "lp64q"
    assert derive_riscv_abi(elf_class="ELF64", machine="Advanced Micro Devices X86-64", flags_int=0x0) == {
        "abi": None,
        "float_abi": None,
    }


def test_parse_readelf_sections_rv64() -> None:
    text = (OUTPUTS_DIR / "gnu_readelf_S_rv64.txt").read_text(encoding="utf-8")
    sections = parse_readelf_sections(text)
    names = [s["name"] for s in sections]
    assert "" in names
    assert ".text" in names
    assert ".data" in names
    assert ".riscv.attributes" in names
    text_sec = next(s for s in sections if s["name"] == ".text")
    assert text_sec["flags"] == "AX"
    assert text_sec["size"] > 0


def test_parse_readelf_segments_rv64() -> None:
    text = (OUTPUTS_DIR / "gnu_readelf_l_rv64.txt").read_text(encoding="utf-8")
    segments = parse_readelf_segments(text)
    assert len(segments) >= 2
    types = [seg["type"] for seg in segments]
    assert "LOAD" in types
    load_exec = next(seg for seg in segments if seg["type"] == "LOAD" and "E" in seg["flags"])
    assert load_exec["flags"] == "R E"


def test_parse_readelf_symbols_rv64() -> None:
    text = (OUTPUTS_DIR / "gnu_readelf_s_rv64.txt").read_text(encoding="utf-8")
    symbols = parse_readelf_symbols(text)
    assert symbols
    names = {sym["name"] for sym in symbols}
    assert "add_mul" in names
    assert "_start" in names
    assert "shared_value" in names


def test_parse_readelf_relocations_object() -> None:
    text = (OUTPUTS_DIR / "gnu_readelf_r_rv64_obj.txt").read_text(encoding="utf-8")
    relocs = parse_readelf_relocations(text)
    assert len(relocs) == 14
    types = {r["type"] for r in relocs}
    assert "R_RISCV_PCREL_HI20" in types
    assert "R_RISCV_RELAX" in types


def test_parse_readelf_relocations_none() -> None:
    assert parse_readelf_relocations("\nThere are no relocations in this file.\n") == []


def test_summarize_sections() -> None:
    sections = [
        {"name": "", "type": "NULL", "flags": "", "size": 0},
        {"name": ".text", "type": "PROGBITS", "flags": "AX", "size": 32},
        {"name": ".rodata", "type": "PROGBITS", "flags": "A", "size": 16},
        {"name": ".data", "type": "PROGBITS", "flags": "WA", "size": 8},
        {"name": ".bss", "type": "NOBITS", "flags": "WA", "size": 64},
    ]
    summary = summarize_sections(sections, file_size=512)
    assert summary["file_size_bytes"] == 512
    assert summary["text_bytes"] == 32
    assert summary["rodata_bytes"] == 16
    assert summary["data_bytes"] == 8
    assert summary["bss_bytes"] == 64
    assert summary["alloc_bytes"] == 120
    assert summary["total_non_nobits_section_bytes"] == 56


def test_parse_readelf_comment_gnu_and_llvm_gcc() -> None:
    from openrv.binary.parser import parse_readelf_comment

    gnu = parse_readelf_comment((OUTPUTS_DIR / "gnu_readelf_p_comment_rv64.txt").read_text(encoding="utf-8"))
    llvm = parse_readelf_comment((OUTPUTS_DIR / "llvm_readelf_p_comment_rv64.txt").read_text(encoding="utf-8"))
    assert gnu == llvm
    assert gnu["source"] == "elf_comment_section"
    assert gnu["present"] is True
    assert gnu["raw_strings"] == ["GCC: (Ubuntu 15.2.0-16ubuntu1) 15.2.0"]
    assert gnu["compilers"] == [
        {
            "name": "gcc",
            "version": "15.2.0",
            "raw": "GCC: (Ubuntu 15.2.0-16ubuntu1) 15.2.0",
        }
    ]


def test_parse_readelf_comment_clang_and_mixed_dedup() -> None:
    from openrv.binary.parser import parse_readelf_comment

    sample = (
        "\nString dump of section '.comment':\n"
        "  [     0]  Ubuntu clang version 18.1.3 (1ubuntu1)\n"
        "  [    28]  GCC: (14.2.0+19) 14.2.0\n"
        "  [    42]  Ubuntu clang version 18.1.3 (1ubuntu1)\n"
        "  [    6a]  Linker: LLD 18.1.3\n"
    )
    parsed = parse_readelf_comment(sample)
    assert parsed["present"] is True
    assert parsed["raw_strings"] == [
        "Ubuntu clang version 18.1.3 (1ubuntu1)",
        "GCC: (14.2.0+19) 14.2.0",
        "Linker: LLD 18.1.3",
    ]
    assert parsed["compilers"] == [
        {"name": "clang", "version": "18.1.3", "raw": "Ubuntu clang version 18.1.3 (1ubuntu1)"},
        {"name": "gcc", "version": "14.2.0", "raw": "GCC: (14.2.0+19) 14.2.0"},
    ]


def test_parse_readelf_comment_missing_or_empty() -> None:
    from openrv.binary.parser import parse_readelf_comment

    parsed = parse_readelf_comment("")
    assert parsed == {
        "source": "elf_comment_section",
        "present": False,
        "raw_strings": [],
        "compilers": [],
    }
