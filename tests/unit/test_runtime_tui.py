"""Unit and CLI tests for the experimental `rvkit runtime step` curses TUI."""

from __future__ import annotations

import struct
import subprocess
import sys
from pathlib import Path

import pytest

from openrv.cli.main import main
from openrv.core.models import EXIT_ERROR, STATUS_ERROR
from openrv.runtime.interpreter import RV64IMInterpreter, load_elf_interpreter
from openrv.runtime.tui import StepSession, run_interactive_step


def _enc_i(imm: int, rs1: int, funct3: int, rd: int, opcode: int) -> int:
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (funct3 << 12) | (rd << 7) | opcode


def _enc_s(imm: int, rs2: int, rs1: int, funct3: int, opcode: int) -> int:
    u = imm & 0xFFF
    return (((u >> 5) & 0x7F) << 25) | (rs2 << 20) | (rs1 << 15) | (funct3 << 12) | ((u & 0x1F) << 7) | opcode


def _pack_insns(insns: list[int]) -> bytes:
    return b"".join(struct.pack("<I", insn) for insn in insns)


def _make_minimal_rv64_elf(code: bytes, *, entry: int = 0x10000) -> bytes:
    ehdr = bytearray(64)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 2
    ehdr[5] = 1
    ehdr[6] = 1
    struct.pack_into("<HHIQQQIHHHHHH", ehdr, 16, 2, 243, 1, entry, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    phdr = struct.pack("<IIQQQQQQ", 1, 5, 120, entry, entry, len(code), len(code), 0x1000)
    return bytes(ehdr) + phdr + code


def test_non_tty_interactive_returns_clean_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    elf = tmp_path / "tiny.elf"
    elf.write_bytes(_make_minimal_rv64_elf(_pack_insns([0x00100073])))

    monkeypatch.setattr("openrv.runtime.tui.sys.stdin.isatty", lambda: False)
    monkeypatch.setattr("openrv.runtime.tui.sys.stdout.isatty", lambda: False)
    env = run_interactive_step(elf)
    assert env["schema_version"] == "1.0"
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "interactive_unavailable"

    # Real piped subprocess test (no curses traceback).
    proc = subprocess.run(
        [sys.executable, "-m", "openrv", "runtime", "step", str(elf), "--interactive"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        input=b"",
        timeout=15,
    )
    stderr_text = proc.stderr.decode("utf-8", errors="replace")
    assert proc.returncode == EXIT_ERROR
    assert "interactive_unavailable" in stderr_text
    assert "Traceback" not in stderr_text


def test_cli_interactive_with_format_json_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    elf = tmp_path / "tiny.elf"
    elf.write_bytes(_make_minimal_rv64_elf(_pack_insns([0x00100073])))

    for flag in ("--interactive", "-i", "--tui"):
        rc = main(["runtime", "step", str(elf), flag, "--format", "json"])
        err = capsys.readouterr().err
        assert rc == EXIT_ERROR
        assert "invalid_cli_flags" in err


def test_step_session_forward_back_restores_regs_mem_and_histogram() -> None:
    prog = [
        _enc_i(10, 0, 0, 10, 0x13),   # 0x10000: addi a0, x0, 10
        _enc_i(32, 10, 0, 10, 0x13),  # 0x10004: addi a0, a0, 32 -> 42
        _enc_s(0, 10, 2, 3, 0x23),    # 0x10008: sd   a0, 0(sp)
        _enc_i(0, 2, 3, 11, 0x03),    # 0x1000c: ld   a1, 0(sp) -> 42
        0x00100073,                   # 0x10010: ebreak
    ]
    interp = RV64IMInterpreter(pc=0x10000, sp=0x30000)
    interp.load_bytes(0x10000, _pack_insns(prog))
    session = StepSession(interp, elf_path="test.elf", entry_point=0x10000, max_steps=20)

    # Step 1: a0 = 10
    ev1 = session.step_forward()
    assert ev1 is not None and ev1["mnemonic"] == "addi"
    assert interp.pc == 0x10004
    assert interp.regs[10] == 10
    assert session.last_changed_regs == {10}

    # Step 2: a0 = 42
    session.step_forward()
    assert interp.pc == 0x10008
    assert interp.regs[10] == 42

    # Step 3: sd a0, 0(sp)
    session.step_forward()
    assert interp.read_u(0x30000, 8) == 42
    assert session.last_changed_regs == set()

    # Step back off sd -> memory cleared, PC & changed reg restored to step 2 state.
    assert session.step_back() is True
    assert interp.pc == 0x10008
    assert interp.read_u(0x30000, 8) == 0
    assert interp.regs[10] == 42
    assert session.last_changed_regs == {10}
    assert interp.steps == 2

    # Step back twice more -> back to initial state.
    assert session.step_back() is True
    assert interp.regs[10] == 10
    assert session.step_back() is True
    assert interp.pc == 0x10000
    assert interp.regs[10] == 0
    assert interp.steps == 0
    assert session.last_changed_regs == set()
    assert dict(interp.histogram) == {}
    assert session.step_back() is False


def test_step_session_profile_trap_banner_and_undo(tmp_path: Path) -> None:
    # 0x10000: addi a0, x0, 5
    # 0x10004: vsetvli a0, a1, e32, m1, ta, ma (disallowed on visionfive2)
    code = _pack_insns([_enc_i(5, 0, 0, 10, 0x13), 0x0D05F557])
    elf = tmp_path / "rvv.elf"
    elf.write_bytes(_make_minimal_rv64_elf(code))

    loaded, err = load_elf_interpreter(elf, max_steps=20, profile="visionfive2")
    assert err is None and loaded is not None
    interp, entry, _segs, bp_set, _watch, _prof = loaded
    session = StepSession(interp, elf_path=str(elf), entry_point=entry, max_steps=20, breakpoints=bp_set)

    count = session.run_to_stop()
    assert count == 2
    assert interp.halted is True
    assert interp.halt_reason == "profile_extension_disallowed"
    assert interp.regs[10] == 5  # trap did not commit vsetvli write
    assert session.banner_message == (
        "SIGILL (simulated on visionfive2): 'vsetvli' requires extension 'V', which this profile disallows."
    )

    # Stepping back clears the trap cleanly so the student can step forward again.
    assert session.step_back() is True
    assert interp.halted is False
    assert interp.halt_reason is None
    assert interp.profile_trap is None
    assert interp.pc == 0x10004
    assert session.banner_message is None

    # Envelope output keeps schema v1.0 and experimental flag.
    env = session.to_envelope()
    assert env["schema_version"] == "1.0"
    assert env["data"]["experimental"] is True
    assert env["data"]["profile"]["name"] == "visionfive2"


def test_step_session_breakpoints_in_run_to_stop() -> None:
    prog = [
        _enc_i(1, 0, 0, 10, 0x13),  # 0x10000
        _enc_i(2, 0, 0, 10, 0x13),  # 0x10004 (breakpoint)
        _enc_i(3, 0, 0, 10, 0x13),  # 0x10008
        0x00100073,                 # 0x1000c
    ]
    interp = RV64IMInterpreter(pc=0x10000)
    interp.load_bytes(0x10000, _pack_insns(prog))
    session = StepSession(interp, elf_path="bp.elf", entry_point=0x10000, max_steps=20, breakpoints={0x10004})

    assert session.run_to_stop() == 1
    assert interp.pc == 0x10004
    assert interp.halt_reason == "breakpoint_hit"
    assert "0x10004" in (session.banner_message or "")

    # Pressing r again advances past the breakpoint and reaches ebreak.
    assert session.run_to_stop() == 3
    assert interp.halted is True
    assert interp.halt_reason == "ebreak"
