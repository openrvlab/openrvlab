"""Unit tests for openrv.isa.attributes."""

from pathlib import Path

from openrv.isa.attributes import parse_readelf_arch_attributes, parse_riscv_arch_string

OUTPUTS_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "outputs"


def test_parse_gnu_readelf_arch_rv64() -> None:
    text = (OUTPUTS_DIR / "gnu_readelf_A_rv64.txt").read_text(encoding="utf-8")
    attrs = parse_readelf_arch_attributes(text)
    assert attrs["present"] is True
    assert attrs["stack_align_bytes"] == 16
    assert attrs["arch_raw"] is not None
    parsed = attrs["parsed_arch"]
    assert parsed["valid"] is True
    assert parsed["xlen"] == 64
    assert parsed["base_isa"] == "rv64i"
    for ext in ("i", "m", "a", "f", "d", "c", "zicsr", "zifencei"):
        assert ext in parsed["extension_names"]


def test_parse_llvm_readelf_arch_rv64() -> None:
    text = (OUTPUTS_DIR / "llvm_readelf_A_rv64.txt").read_text(encoding="utf-8")
    attrs = parse_readelf_arch_attributes(text)
    assert attrs["present"] is True
    assert attrs["stack_align_bytes"] == 16
    parsed = attrs["parsed_arch"]
    assert parsed["valid"] is True
    assert parsed["xlen"] == 64
    assert parsed["base_isa"] == "rv64i"
    assert "d" in parsed["extension_names"]
    assert "zcd" in parsed["extension_names"]


def test_parse_gnu_readelf_arch_rv32() -> None:
    text = (OUTPUTS_DIR / "gnu_readelf_A_rv32.txt").read_text(encoding="utf-8")
    attrs = parse_readelf_arch_attributes(text)
    parsed = attrs["parsed_arch"]
    assert parsed["valid"] is True
    assert parsed["xlen"] == 32
    assert parsed["base_isa"] == "rv32i"
    assert "m" in parsed["extension_names"]
    assert "a" in parsed["extension_names"]
    assert "c" in parsed["extension_names"]
    assert "f" not in parsed["extension_names"]
    assert "d" not in parsed["extension_names"]


def test_parse_readelf_arch_absent() -> None:
    attrs = parse_readelf_arch_attributes("")
    assert attrs["present"] is False
    assert attrs["arch_raw"] is None
    assert attrs["parsed_arch"] is None


def test_parse_arch_string_shorthand_g() -> None:
    parsed = parse_riscv_arch_string("rv64gc")
    assert parsed["valid"] is True
    assert parsed["xlen"] == 64
    assert parsed["base_isa"] == "rv64i"
    assert parsed["g_shorthand"] is True
    assert {"i", "m", "a", "f", "d", "c", "zicsr", "zifencei"}.issubset(
        set(parsed["extension_names"])
    )
    assert parsed["warnings"]


def test_parse_arch_string_rv32e_and_vendor_ext() -> None:
    parsed = parse_riscv_arch_string("rv32e1p9_c2p0_xtheadba1p0_sscofpmf0p5")
    assert parsed["valid"] is True
    assert parsed["xlen"] == 32
    assert parsed["base_isa"] == "rv32e"
    assert parsed["base_version"] == "1.9"
    by_name = {e["name"]: e for e in parsed["extensions"]}
    assert by_name["xtheadba"]["category"] == "x_vendor"
    assert by_name["xtheadba"]["version"] == "1.0"
    assert by_name["sscofpmf"]["category"] == "s_supervisor"
    assert by_name["sscofpmf"]["version"] == "0.5"


def test_parse_arch_string_uppercase_normalized() -> None:
    parsed = parse_riscv_arch_string("RV32IMAC")
    assert parsed["valid"] is True
    assert parsed["xlen"] == 32
    assert parsed["base_isa"] == "rv32i"
    assert parsed["extension_names"] == ["i", "m", "a", "c"]


def test_parse_arch_string_edge_cases_invalid() -> None:
    assert parse_riscv_arch_string("")["valid"] is False
    assert parse_riscv_arch_string(None)["valid"] is False
    assert parse_riscv_arch_string("x86_64")["valid"] is False
    assert parse_riscv_arch_string("rv64")["valid"] is False
    assert parse_riscv_arch_string("rv64i_")["valid"] is False
    assert parse_riscv_arch_string("rv64i_zicsr2p")["valid"] is False
    assert parse_riscv_arch_string("rv64q")["valid"] is False


def test_parse_gnu_and_llvm_arch_rv64gcv() -> None:
    gnu = parse_readelf_arch_attributes(
        (OUTPUTS_DIR / "gnu_readelf_A_rv64gcv.txt").read_text(encoding="utf-8")
    )
    llvm = parse_readelf_arch_attributes(
        (OUTPUTS_DIR / "llvm_readelf_A_rv64gcv.txt").read_text(encoding="utf-8")
    )
    assert gnu["vector_attributes"] == llvm["vector_attributes"]
    vec = gnu["vector_attributes"]
    assert vec["declared_vector_present"] is True
    assert vec["has_v_extension"] is True
    assert vec["v_version"] == "1.0"
    assert vec["zve_extensions"] == ["zve32f", "zve32x", "zve64d", "zve64f", "zve64x"]
    assert vec["zvl_extensions"] == ["zvl32b", "zvl64b", "zvl128b"]
    assert vec["min_vlen_bits"] == 128


def test_parse_arch_rvv_embedded_zve_and_zvl() -> None:
    from openrv.isa.attributes import extract_vector_attributes

    parsed = parse_riscv_arch_string("rv64imac_zve64x1p0_zvl256b1p0_zvfh1p0")
    assert parsed["valid"] is True
    vec = extract_vector_attributes(parsed)
    assert vec is not None
    assert vec["declared_vector_present"] is True
    assert vec["has_v_extension"] is False
    assert vec["v_version"] is None
    assert vec["zve_extensions"] == ["zve64x"]
    assert vec["zvl_extensions"] == ["zvl256b"]
    assert vec["min_vlen_bits"] == 256
    assert vec["other_vector_extensions"] == ["zvfh"]


def test_parse_arch_non_vector_has_declared_vector_false() -> None:
    gnu = parse_readelf_arch_attributes(
        (OUTPUTS_DIR / "gnu_readelf_A_rv64.txt").read_text(encoding="utf-8")
    )
    assert gnu["vector_attributes"]["declared_vector_present"] is False
    assert gnu["vector_attributes"]["has_v_extension"] is False
    assert gnu["vector_attributes"]["min_vlen_bits"] is None


def test_parse_arch_warns_on_non_standard_zvl_and_zve() -> None:
    parsed = parse_riscv_arch_string("rv64i_zve16x1p0_zvl100b1p0")
    assert parsed["valid"] is True
    assert any("zve16x" in w for w in parsed["warnings"])
    assert any("zvl100b" in w for w in parsed["warnings"])
