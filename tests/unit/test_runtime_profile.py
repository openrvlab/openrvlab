"""Unit and CLI tests for profile-aware extension gating in `rvkit runtime step`."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from openrv.cli.main import build_parser, main
from openrv.core.models import EXIT_ERROR, EXIT_SUCCESS, STATUS_ERROR, STATUS_SUCCESS
from openrv.reporting.summary_formatter import format_summary
from openrv.reporting.text_formatter import format_text
from openrv.runtime.interpreter import RV64IMInterpreter, step_elf


def _enc_i(imm: int, rs1: int, funct3: int, rd: int, opcode: int) -> int:
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def _enc_r(funct7: int, rs2: int, rs1: int, funct3: int, rd: int, opcode: int) -> int:
    return (funct7 << 25) | (rs2 << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def _pack_insns(insns: list[int]) -> bytes:
    return b"".join(struct.pack("<I", insn) for insn in insns)


def _make_minimal_rv64_elf(code: bytes, *, entry: int = 0x10000) -> bytes:
    ehdr = bytearray(64)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 2  # ELFCLASS64
    ehdr[5] = 1  # ELFDATA2LSB
    ehdr[6] = 1  # EV_CURRENT
    struct.pack_into("<HHIQQQIHHHHHH", ehdr, 16, 2, 243, 1, entry, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    phdr = struct.pack("<IIQQQQQQ", 1, 5, 120, entry, entry, len(code), len(code), 0x1000)
    return bytes(ehdr) + phdr + code


def _write_custom_profile(tmp_path: Path, name: str, disallowed: list[str]) -> Path:
    path = tmp_path / f"{name}.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "name": name,
                "description": f"Custom test profile disallowing {disallowed}.",
                "expectations": {
                    "elf_class": "ELF64",
                    "machine": "RISC-V",
                    "endianness": "little",
                    "required_base_isa": "rv64i",
                    "required_extensions": ["i"],
                    "disallowed_extensions": disallowed,
                },
            }
        ),
        encoding="utf-8",
    )
    return path


def test_rvv_visionfive2_disallowed_and_banana_pi_f3_allowed(tmp_path: Path) -> None:
    # 0x0d05f557: vsetvli a0, a1, e32, m1, ta, ma (opcode 0x57)
    # 0x02056007: vle32.v v0, (a0) (opcode 0x07, funct3=6)
    # 0x02056027: vse32.v v0, (a0) (opcode 0x27, funct3=6)
    cases = [
        ("vsetvli", 0x0D05F557),
        ("vle32.v", 0x02056007),
        ("vse32.v", 0x02056027),
    ]
    for expected_mnemonic, insn in cases:
        elf = tmp_path / f"{expected_mnemonic.replace('.', '_')}.elf"
        elf.write_bytes(_make_minimal_rv64_elf(struct.pack("<I", insn)))

        vf2 = step_elf(elf, max_steps=10, profile="visionfive2")
        assert vf2["schema_version"] == "1.0"
        assert vf2["status"] == STATUS_SUCCESS
        data = vf2["data"]
        assert data["experimental"] is True
        assert data["halted"] is True
        assert data["halt_reason"] == "profile_extension_disallowed"
        assert data["final_pc"] == 0x10000
        assert data["steps"] == 1
        assert data["profile"]["name"] == "visionfive2"
        assert data["profile"]["source"] == "builtin:visionfive2"
        assert "v" in data["profile"]["disallowed_extensions"]
        trap = data["profile"]["trap"]
        assert trap["extension"] == "V"
        assert trap["mnemonic"] == expected_mnemonic
        expected_msg = (
            f"SIGILL (simulated on visionfive2): '{expected_mnemonic}' "
            "requires extension 'V', which this profile disallows."
        )
        assert trap["message"] == expected_msg
        assert data["trace"][0]["profile"] == "visionfive2"
        assert data["trace"][0]["profile_trap"] == trap
        assert data["trace"][0]["reg_deltas"] == {}
        assert any(
            d["code"] == "profile_extension_disallowed" and expected_msg in d["message"]
            for d in vf2["diagnostics"]
        )

        # banana-pi-f3 permits V, so execution hits the existing unimplemented RVV trap.
        bpi = step_elf(elf, max_steps=10, profile="banana-pi-f3")
        assert bpi["schema_version"] == "1.0"
        assert bpi["status"] == STATUS_SUCCESS
        bpi_data = bpi["data"]
        assert bpi_data["halt_reason"] == "unsupported_rvv_instruction"
        assert bpi_data["profile"]["name"] == "banana-pi-f3"
        assert bpi_data["profile"]["source"] == "builtin:banana-pi-f3"
        assert bpi_data["profile"]["trap"] is None
        assert bpi_data["histogram"] == {"rvv_unsupported": 1}
        assert bpi_data["trace"][0]["profile"] == "banana-pi-f3"
        assert "profile_trap" not in bpi_data["trace"][0]
        assert any(d["code"] == "unsupported_rvv_instruction" for d in bpi["diagnostics"])


def test_m_extension_disallowed_halts_before_register_write(tmp_path: Path) -> None:
    prof = _write_custom_profile(tmp_path, "rv64i-no-m", ["m"])
    prog_op = [
        _enc_i(6, 0, 0, 1, 0x13),        # addi x1, x0, 6
        _enc_i(7, 0, 0, 2, 0x13),        # addi x2, x0, 7
        _enc_r(0x01, 2, 1, 0, 3, 0x33),  # mul  x3, x1, x2 (must trap before write)
    ]
    elf_op = tmp_path / "mul.elf"
    elf_op.write_bytes(_make_minimal_rv64_elf(_pack_insns(prog_op)))

    env_op = step_elf(elf_op, max_steps=10, profile=str(prof))
    data = env_op["data"]
    assert env_op["schema_version"] == "1.0"
    assert env_op["status"] == STATUS_SUCCESS
    assert data["halt_reason"] == "profile_extension_disallowed"
    assert data["steps"] == 3
    assert data["final_pc"] == 0x10008
    assert data["registers"]["x1"] == 6
    assert data["registers"]["x2"] == 7
    assert data["registers"]["x3"] == 0
    assert data["profile"]["name"] == "rv64i-no-m"
    assert data["profile"]["source"] == str(prof)
    assert data["profile"]["trap"]["extension"] == "M"
    assert data["profile"]["trap"]["mnemonic"] == "mul"
    assert (
        data["profile"]["trap"]["message"]
        == "SIGILL (simulated on rv64i-no-m): 'mul' requires extension 'M', which this profile disallows."
    )

    # OP-32 mulw also gates cleanly on disallowed M.
    elf_mulw = tmp_path / "mulw.elf"
    elf_mulw.write_bytes(_make_minimal_rv64_elf(_pack_insns([_enc_r(0x01, 2, 1, 0, 3, 0x3B)])))
    env_mulw = step_elf(elf_mulw, max_steps=10, profile=str(prof))
    assert env_mulw["data"]["halt_reason"] == "profile_extension_disallowed"
    assert env_mulw["data"]["profile"]["trap"]["mnemonic"] == "mulw"

    # Reserved OP-32 funct7=0x01, funct3=1 encoding stays illegal_instruction.
    elf_bad_m = tmp_path / "bad_m.elf"
    elf_bad_m.write_bytes(_make_minimal_rv64_elf(_pack_insns([_enc_r(0x01, 2, 1, 1, 3, 0x3B)])))
    env_bad_m = step_elf(elf_bad_m, max_steps=10, profile=str(prof))
    assert env_bad_m["data"]["halt_reason"] == "illegal_instruction"


def test_c_extension_disallowed_halts_before_execution(tmp_path: Path) -> None:
    prof = _write_custom_profile(tmp_path, "rv64i-no-c", ["c"])
    # 0x10000: addi a0, x0, 5 (32-bit)
    # 0x10004: c.addi a0, 3   (16-bit, 0x050d) -> must trap before updating a0
    stream = struct.pack("<I", _enc_i(5, 0, 0, 10, 0x13)) + struct.pack("<H", 0x050D)
    elf = tmp_path / "compressed.elf"
    elf.write_bytes(_make_minimal_rv64_elf(stream))

    env = step_elf(elf, max_steps=10, profile=str(prof))
    data = env["data"]
    assert data["halt_reason"] == "profile_extension_disallowed"
    assert data["steps"] == 2
    assert data["final_pc"] == 0x10004
    assert data["registers"]["x10"] == 5
    assert data["profile"]["trap"]["extension"] == "C"
    assert data["profile"]["trap"]["mnemonic"] == "c.addi"
    assert (
        data["profile"]["trap"]["message"]
        == "SIGILL (simulated on rv64i-no-c): 'c.addi' requires extension 'C', which this profile disallows."
    )

    # All-zero halfword (0x0000) is explicitly illegal in RISC-V even without C.
    elf_zero = tmp_path / "zero.elf"
    elf_zero.write_bytes(_make_minimal_rv64_elf(struct.pack("<H", 0x0000)))
    env_zero = step_elf(elf_zero, max_steps=10, profile=str(prof))
    assert env_zero["data"]["halt_reason"] == "illegal_instruction"


def test_invalid_profile_returns_error_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    elf = tmp_path / "tiny.elf"
    elf.write_bytes(_make_minimal_rv64_elf(_pack_insns([0x00100073])))

    env = step_elf(elf, profile="does-not-exist-board")
    assert env["schema_version"] == "1.0"
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "profile_not_found"

    rc = main(["runtime", "step", str(elf), "--profile", "does-not-exist-board"])
    err_out = capsys.readouterr().err
    assert rc == EXIT_ERROR
    assert "profile_not_found" in err_out

    with pytest.raises(ValueError, match="not found"):
        RV64IMInterpreter(profile="does-not-exist-board")

    bad_json = tmp_path / "bad_profile.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    rc_bad = main(["runtime", "step", str(elf), "--profile", str(bad_json)])
    err_bad = capsys.readouterr().err
    assert rc_bad == EXIT_ERROR
    assert "invalid_profile" in err_bad


def test_cli_formatting_and_no_profile_compatibility(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    elf = tmp_path / "rvv.elf"
    elf.write_bytes(_make_minimal_rv64_elf(struct.pack("<I", 0x0D05F557)))

    # Without --profile, no profile key is added (strictly additive compatibility).
    no_prof = step_elf(elf, max_steps=10)
    assert "profile" not in no_prof["data"]
    assert "profile" not in no_prof["data"]["trace"][0]
    assert no_prof["data"]["halt_reason"] == "unsupported_rvv_instruction"

    # Text output
    rc_text = main(["runtime", "step", str(elf), "--profile", "visionfive2"])
    out_text = capsys.readouterr().out
    assert rc_text == EXIT_SUCCESS
    assert "[experimental]" in out_text
    assert "Profile: visionfive2" in out_text
    assert "Halt reason: profile_extension_disallowed" in out_text
    assert "SIGILL (simulated on visionfive2): 'vsetvli' requires extension 'V', which this profile disallows." in out_text
    assert "Hint:" in out_text

    # Summary output (CLI and direct formatter)
    rc_sum = main(["runtime", "step", str(elf), "--profile", "visionfive2", "--format", "summary"])
    out_sum = capsys.readouterr().out
    assert rc_sum == EXIT_SUCCESS
    assert "[experimental]" in out_sum
    assert "Profile: visionfive2" in out_sum
    assert "profile_extension_disallowed" in out_sum
    assert "SIGILL (simulated on visionfive2): 'vsetvli' requires extension 'V', which this profile disallows." in out_sum
    assert "Hint:" in out_sum
    assert format_summary(step_elf(elf, profile="visionfive2")) == out_sum.rstrip("\n")

    # JSON output
    rc_json = main(["runtime", "step", str(elf), "--profile", "visionfive2", "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert rc_json == EXIT_SUCCESS
    assert payload["schema_version"] == "1.0"
    assert payload["data"]["profile"]["name"] == "visionfive2"

    # JSONL output includes additive profile and profile_trap fields.
    rc_jsonl = main(["runtime", "step", str(elf), "--profile", "visionfive2", "--trace", "--format", "jsonl"])
    rows = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert rc_jsonl == EXIT_SUCCESS
    assert len(rows) == 1
    assert rows[0]["profile"] == "visionfive2"
    assert rows[0]["profile_trap"]["extension"] == "V"

    # Help text mentions --profile and simulated extension gating.
    help_text = build_parser().format_help()
    assert "runtime" in help_text
    env_vf2 = step_elf(elf, profile="visionfive2")
    assert "Profile: visionfive2" in format_text(env_vf2)
