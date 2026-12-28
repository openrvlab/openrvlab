"""Unit tests for openrv.isa.disassembly."""

from pathlib import Path

from openrv.isa.disassembly import classify_mnemonic_extension, parse_disassembly

OUTPUTS_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "outputs"


def test_parse_gnu_objdump_rv64() -> None:
    text = (OUTPUTS_DIR / "gnu_objdump_d_rv64.txt").read_text(encoding="utf-8")
    obs = parse_disassembly(text)
    assert obs["evidence_type"] == "static_disassembly"
    assert obs["total_decoded_instructions"] > 0
    assert obs["decode_anomaly_count"] == 0
    assert obs["compressed_16bit_count"] > 0
    assert obs["uncompressed_32bit_count"] > 0
    assert "M" in obs["inferred_extension_names"]
    assert "C" in obs["inferred_extension_names"]
    assert "I" in obs["inferred_extension_names"]
    mnemonics = {m["mnemonic"] for m in obs["mnemonics"]}
    assert "mulw" in mnemonics
    assert "ret" in mnemonics


def test_parse_llvm_objdump_rv64() -> None:
    text = (OUTPUTS_DIR / "llvm_objdump_d_rv64.txt").read_text(encoding="utf-8")
    obs = parse_disassembly(text)
    assert obs["total_decoded_instructions"] > 0
    assert "M" in obs["inferred_extension_names"]
    assert "C" in obs["inferred_extension_names"]
    assert obs["decode_anomaly_count"] == 0


def test_parse_disassembly_counts_decode_anomalies() -> None:
    sample = (
        "Disassembly of section .text:\n"
        "   1000:\t0000                \tunimp\n"
        "   1002:\tdeadbeef            \t.word\t0xdeadbeef\n"
        "   1006:\t12345678            \t<unknown>\n"
        "   100a:\t02b5053b            \tmulw\ta0,a0,a1\n"
    )
    obs = parse_disassembly(sample)
    assert obs["decode_anomaly_count"] == 2
    assert obs["total_decoded_instructions"] == 2
    assert "unimp" in obs["unclassified_mnemonics"]
    assert "M" in obs["inferred_extension_names"]


def test_classify_mnemonic_extension_hints() -> None:
    assert "A" in classify_mnemonic_extension("amoadd.w.aqrl", encoding_bytes=4)
    assert "F" in classify_mnemonic_extension("fmadd.s", encoding_bytes=4)
    assert "D" in classify_mnemonic_extension("fadd.d", encoding_bytes=4)
    assert "Zicsr" in classify_mnemonic_extension("csrrs", encoding_bytes=4)
    assert "Zifencei" in classify_mnemonic_extension("fence.i", encoding_bytes=4)
    assert "V" in classify_mnemonic_extension("vadd.vv", encoding_bytes=4)
    assert "V" in classify_mnemonic_extension("vsetvli", encoding_bytes=4)
    assert "V" in classify_mnemonic_extension("vsetivli", encoding_bytes=4)
    assert "V" in classify_mnemonic_extension("vsetvl", encoding_bytes=4)
    assert "C" in classify_mnemonic_extension("ret", encoding_bytes=2)
    assert "I" in classify_mnemonic_extension("ret", encoding_bytes=2)
    assert classify_mnemonic_extension("<unknown>", encoding_bytes=4) == []


def test_parse_gnu_and_llvm_objdump_rv64gcv() -> None:
    gnu = parse_disassembly((OUTPUTS_DIR / "gnu_objdump_d_rv64gcv.txt").read_text(encoding="utf-8"))
    llvm = parse_disassembly((OUTPUTS_DIR / "llvm_objdump_d_rv64gcv.txt").read_text(encoding="utf-8"))
    assert gnu["total_decoded_instructions"] == llvm["total_decoded_instructions"]
    assert gnu["vector_summary"] == llvm["vector_summary"]
    assert "V" in gnu["inferred_extension_names"]
    vec = gnu["vector_summary"]
    assert vec["total_vector_instructions"] == 5
    assert vec["by_class"] == {
        "config": 1,
        "integer_arith": 1,
        "load_store": 3,
    }


def test_classify_rvv_instruction_classes() -> None:
    from openrv.isa.disassembly import classify_rvv_instruction

    assert classify_rvv_instruction("vsetvli") == "config"
    assert classify_rvv_instruction("vsetivli") == "config"
    assert classify_rvv_instruction("vsetvl") == "config"
    assert classify_rvv_instruction("vle32.v") == "load_store"
    assert classify_rvv_instruction("vse32.v") == "load_store"
    assert classify_rvv_instruction("vluxei32.v") == "load_store"
    assert classify_rvv_instruction("vsuxei32.v") == "load_store"
    assert classify_rvv_instruction("vadd.vv") == "integer_arith"
    assert classify_rvv_instruction("vsub.vx") == "integer_arith"
    assert classify_rvv_instruction("vmul.vv") == "integer_arith"
    assert classify_rvv_instruction("vfmacc.vv") == "fp_arith"
    assert classify_rvv_instruction("vmv.v.i") == "mask_perm_move"
    assert classify_rvv_instruction("vmand.mm") == "mask_perm_move"
    assert classify_rvv_instruction("add") is None
    assert classify_rvv_instruction("<unknown>") is None


def test_parse_disassembly_non_vector_summary_is_empty() -> None:
    obs = parse_disassembly((OUTPUTS_DIR / "gnu_objdump_d_rv64.txt").read_text(encoding="utf-8"))
    assert obs["vector_summary"]["total_vector_instructions"] == 0
    assert obs["vector_summary"]["by_class"] == {}
    assert obs["vector_summary"]["mnemonics"] == []
