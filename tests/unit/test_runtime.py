"""Unit and CLI tests for experimental `openrv.runtime`."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from openrv.cli.main import main
from openrv.core.models import EXIT_ERROR, EXIT_SUCCESS, STATUS_ERROR, STATUS_SUCCESS
from openrv.core.runner import CommandResult
from openrv.reporting.text_formatter import format_text
from openrv.runtime.interpreter import RV64IMInterpreter, step_elf
from openrv.runtime.profiler import (
    parse_perf_stat_output,
    parse_qemu_trace_summary,
    profile_binary,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


# --- RV64I / RV64IM instruction encoders (for clean self-contained tests) ---


def _enc_i(imm: int, rs1: int, funct3: int, rd: int, opcode: int) -> int:
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def _enc_r(funct7: int, rs2: int, rs1: int, funct3: int, rd: int, opcode: int) -> int:
    return (funct7 << 25) | (rs2 << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def _enc_s(imm: int, rs2: int, rs1: int, funct3: int, opcode: int) -> int:
    u = imm & 0xFFF
    return (((u >> 5) & 0x7F) << 25) | (rs2 << 20) | (rs1 << 15) | (funct3 << 12) | ((u & 0x1F) << 7) | opcode


def _enc_b(imm: int, rs2: int, rs1: int, funct3: int) -> int:
    u = imm & 0x1FFF
    return (
        (((u >> 12) & 1) << 31)
        | (((u >> 5) & 0x3F) << 25)
        | (rs2 << 20)
        | (rs1 << 15)
        | (funct3 << 12)
        | (((u >> 1) & 0xF) << 8)
        | (((u >> 11) & 1) << 7)
        | 0x63
    )


def _pack_insns(insns: list[int]) -> bytes:
    return b"".join(struct.pack("<I", insn) for insn in insns)


def _make_minimal_rv64_elf(code: bytes, *, entry: int = 0x10000) -> bytes:
    # 64-byte ELF64 header + 56-byte PT_LOAD program header + code
    ehdr = bytearray(64)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 2  # ELFCLASS64
    ehdr[5] = 1  # ELFDATA2LSB
    ehdr[6] = 1  # EV_CURRENT
    struct.pack_into("<HHIQQQIHHHHHH", ehdr, 16, 2, 243, 1, entry, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    phdr = struct.pack("<IIQQQQQQ", 1, 5, 120, entry, entry, len(code), len(code), 0x1000)
    return bytes(ehdr) + phdr + code


# --- Profiler tests ---


def test_parse_perf_stat_csv_and_human() -> None:
    csv_out = (
        "1234567,,cycles,100000,100.00,,\n"
        "2345678,,instructions,100000,100.00,1.90,insn per cycle\n"
    )
    assert parse_perf_stat_output(csv_out) == {"cycles": 1234567, "instructions": 2345678}

    human_out = (
        " Performance counter stats for './app':\n"
        "         <not supported>      cycles\n"
        "               42,000      instructions\n"
    )
    assert parse_perf_stat_output(human_out) == {
        "cycles": "<not supported>",
        "instructions": 42000,
    }


def test_parse_qemu_trace_summary() -> None:
    trace = (
        "----------------\n"
        "IN: _start\n"
        "0x0000000000010158:  00000513          li      a0,0\n"
        "0x000000000001015c:  00000073          ecall\n"
        "IN: exit\n"
        "0x0000000000010200:  00008067          ret\n"
    )
    assert parse_qemu_trace_summary(trace) == {
        "translated_blocks": 2,
        "traced_instruction_lines": 3,
    }


def test_profile_binary_missing_tool() -> None:
    env = profile_binary(FIXTURES / "rv64gc.elf", search_path="")
    assert env["schema_version"] == "1.0"
    assert env["command"] == "runtime"
    assert env["status"] == STATUS_ERROR
    assert env["data"]["status"] == "missing_tool"
    assert env["diagnostics"][0]["code"] == "missing_tool"


def test_profile_binary_mocked_native_and_emulated(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[list[str]] = []

    def fake_run_tool(args, timeout=30.0):
        recorded.append(list(args))
        if "perf" in args[0]:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout="",
                stderr="1000,,cycles,100,100.00,,\n2000,,instructions,100,100.00,,\n",
            )
        return CommandResult(
            command=list(args),
            returncode=0,
            stdout="",
            stderr="IN: main\n0x1000: 00000013 nop\n0x1004: 00000073 ecall\n",
        )

    monkeypatch.setattr(
        "openrv.runtime.profiler.shutil.which",
        lambda name, path=None: f"/usr/bin/{name}" if name in ("perf", "qemu-riscv64") else None,
    )
    monkeypatch.setattr("openrv.runtime.profiler.probe_tool_version", lambda p, timeout=5.0: "mock 1.0")
    monkeypatch.setattr("openrv.runtime.profiler.run_tool", fake_run_tool)
    monkeypatch.setattr(
        "openrv.runtime.profiler.analyze_isa",
        lambda path, search_path=None: {
            "data": {"observed_disassembly": {"available": True, "total_decoded_instructions": 12, "unique_mnemonic_count": 6}}
        },
    )

    native_env = profile_binary(FIXTURES / "rv64gc.elf", mode="native")
    assert native_env["schema_version"] == "1.0"
    assert native_env["status"] == STATUS_SUCCESS
    assert native_env["data"]["dynamic"]["source"] == "dynamic_native"
    assert native_env["data"]["dynamic"]["metrics"] == {"cycles": 1000, "instructions": 2000}
    assert native_env["data"]["static"]["source"] == "static_disassembly"
    assert native_env["data"]["static"]["total_decoded_instructions"] == 12
    assert recorded[0][0] == "/usr/bin/perf"

    emu_env = profile_binary(FIXTURES / "rv64gc.elf", mode="emulated")
    assert emu_env["data"]["dynamic"]["source"] == "dynamic_emulated"
    assert emu_env["data"]["dynamic"]["metrics"] == {"translated_blocks": 1, "traced_instruction_lines": 2}
    assert recorded[1][0] == "/usr/bin/qemu-riscv64"
    assert "dynamic_emulated" in format_text(emu_env)


# --- Interpreter tests ---


def test_interpreter_arithmetic_mul_div_branch_and_mem() -> None:
    EBREAK = 0x00100073
    prog = [
        _enc_i(6, 0, 0, 1, 0x13),               # addi x1, x0, 6
        _enc_i(7, 0, 0, 2, 0x13),               # addi x2, x0, 7
        _enc_r(0x01, 2, 1, 0, 3, 0x33),         # mul  x3, x1, x2  -> 42
        _enc_r(0x01, 1, 3, 4, 4, 0x33),         # div  x4, x3, x1  -> 7
        _enc_r(0x01, 0, 3, 4, 5, 0x33),         # div  x5, x3, x0  -> -1 (RISC-V spec)
        _enc_s(0, 3, 10, 3, 0x23),              # sd   x3, 0(x10)
        _enc_i(0, 10, 3, 6, 0x03),              # ld   x6, 0(x10)  -> 42
        _enc_b(8, 3, 6, 0),                     # beq  x6, x3, +8  (skip next)
        _enc_i(99, 0, 0, 7, 0x13),              # addi x7, x0, 99  (skipped)
        _enc_i(1, 0, 0, 0, 0x13),               # addi x0, x0, 1   (x0 stays 0)
        EBREAK,
    ]
    interp = RV64IMInterpreter(pc=0x10000)
    interp.set_reg(10, 0x20000)
    interp.load_bytes(0x10000, _pack_insns(prog))
    res = interp.run(max_steps=50)

    assert res["halted"] is True
    assert res["halt_reason"] == "ebreak"
    assert res["registers"]["x0"] == 0
    assert res["registers"]["x3"] == 42
    assert res["registers"]["x4"] == 7
    assert res["registers"]["x5"] == (1 << 64) - 1
    assert res["registers"]["x6"] == 42
    assert res["registers"]["x7"] == 0
    assert res["histogram"]["mul"] == 1
    assert res["histogram"]["div"] == 2
    assert res["histogram"]["beq"] == 1
    assert res["histogram"]["sd"] == 1
    assert res["histogram"]["ld"] == 1
    assert res["trace"][2]["reg_deltas"] == {"x3": {"before": 0, "after": 42}}


def test_interpreter_step_limit_guard() -> None:
    # Infinite loop: beq x0, x0, 0
    loop_insn = _enc_b(0, 0, 0, 0)
    interp = RV64IMInterpreter(pc=0x1000)
    interp.load_bytes(0x1000, _pack_insns([loop_insn]))
    res = interp.run(max_steps=10)
    assert res["halted"] is False
    assert res["halt_reason"] == "step_limit_reached"
    assert res["steps"] == 10
    assert res["histogram"] == {"beq": 10}


def test_step_elf_and_cli_envelopes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = _pack_insns(
        [
            _enc_i(10, 0, 0, 10, 0x13),         # addi a0, x0, 10
            _enc_i(32, 10, 0, 10, 0x13),        # addi a0, a0, 32  -> 42
            0x00100073,                         # ebreak
        ]
    )
    elf = tmp_path / "tiny.elf"
    elf.write_bytes(_make_minimal_rv64_elf(code))

    env = step_elf(elf, max_steps=20)
    assert env["schema_version"] == "1.0"
    assert env["command"] == "runtime"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["experimental"] is True
    assert env["data"]["halt_reason"] == "ebreak"
    assert env["data"]["registers"]["x10"] == 42

    code_cli = main(["runtime", "step", str(elf), "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert code_cli == EXIT_SUCCESS
    assert payload["schema_version"] == "1.0"
    assert payload["data"]["registers"]["x10"] == 42

    code_text = main(["runtime", "step", str(elf)])
    out_text = capsys.readouterr().out
    assert code_text == EXIT_SUCCESS
    assert "[experimental]" in out_text
    assert "Halt reason: ebreak" in out_text

    # Non-ELF returns error (exit 2)
    bad = tmp_path / "bad.bin"
    bad.write_bytes(b"not elf")
    assert main(["runtime", "step", str(bad)]) == EXIT_ERROR
    capsys.readouterr()
