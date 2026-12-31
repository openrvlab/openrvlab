"""Regression tests for P1 correctness, honesty, and edge-case audit fixes."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from openrv.binary.inspector import inspect_elf
from openrv.compare.engine import compare_reports, load_report
from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, build_envelope
from openrv.core.runner import CommandResult
from openrv.isa.analyzer import analyze_isa
from openrv.isa.disassembly import classify_mnemonic_extension, classify_rvv_instruction
from openrv.reporting.json_formatter import format_json
from openrv.runtime.interpreter import RV64IMInterpreter, step_elf
from openrv.runtime.profiler import _select_backend, parse_perf_stat_output, profile_binary

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _make_minimal_rv64_elf(code: bytes, *, entry: int = 0x10000, phentsize: int = 56, filesz: int | None = None) -> bytes:
    ehdr = bytearray(64)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 2
    ehdr[5] = 1
    ehdr[6] = 1
    struct.pack_into("<HHIQQQIHHHHHH", ehdr, 16, 2, 243, 1, entry, 64, 0, 0, 64, phentsize, 1, 0, 0, 0)
    ph_filesz = len(code) if filesz is None else filesz
    phdr = struct.pack("<IIQQQQQQ", 1, 5, 120, entry, entry, ph_filesz, ph_filesz, 0x1000)
    return bytes(ehdr) + phdr + code


def test_parse_perf_stat_csv_unsupported_and_exact_events() -> None:
    csv_unavail = (
        "<not supported>,,cycles,0,100.00,,\n"
        "<not counted>,,instructions,0,100.00,,\n"
    )
    assert parse_perf_stat_output(csv_unavail) == {
        "cycles": "<not supported>",
        "instructions": "<not counted>",
    }

    csv_sub = (
        "500,,stalled-cycles-frontend,100,100.00,,\n"
        "1000,,cycles:u,100,100.00,,\n"
        "2000,,cpu_core/instructions/,100,100.00,,\n"
    )
    assert parse_perf_stat_output(csv_sub) == {
        "cycles": 1000,
        "instructions": 2000,
    }


def test_select_backend_auto_does_not_mislabel_host_perf_as_native(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("openrv.runtime.profiler.platform.machine", lambda: "x86_64")
    monkeypatch.setattr(
        "openrv.runtime.profiler.shutil.which",
        lambda name, path=None: "/usr/bin/perf" if name == "perf" else None,
    )
    name, path, source = _select_backend("auto", search_path="/usr/bin")
    assert name == "qemu-riscv64"
    assert path is None
    assert source is None


def test_profile_binary_timeout_returns_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "openrv.runtime.profiler.shutil.which",
        lambda name, path=None: "/usr/bin/qemu-riscv64" if name == "qemu-riscv64" else None,
    )
    monkeypatch.setattr("openrv.runtime.profiler.probe_tool_version", lambda p, timeout=5.0: "qemu 10.2")
    monkeypatch.setattr(
        "openrv.runtime.profiler.run_tool",
        lambda args, timeout=30.0: CommandResult(
            command=list(args),
            returncode=None,
            stdout="",
            stderr="",
            timed_out=True,
            error="command timed out after 0.1s",
        ),
    )
    env = profile_binary(FIXTURES / "rv64gc.elf", mode="emulated", timeout=0.1)
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "profiler_timeout"


def test_interpreter_mem_wrap_resume_and_malformed_elf(tmp_path: Path) -> None:
    interp = RV64IMInterpreter(pc=0x1000)
    interp.write_u(0xFFFFFFFFFFFFFFFF, 2, 0xABCD)
    assert interp.read_u(0xFFFFFFFFFFFFFFFF, 1) == 0xCD
    assert interp.read_u(0x0, 1) == 0xAB
    assert 0x10000000000000000 not in interp.mem

    # Resuming after a breakpoint clears stale halt_reason.
    nop = 0x00000013
    interp2 = RV64IMInterpreter(pc=0x1000)
    interp2.load_bytes(0x1000, struct.pack("<III", nop, nop, nop))
    r1 = interp2.run(max_steps=5, breakpoints={0x1004})
    assert r1["halt_reason"] == "breakpoint_hit"
    r2 = interp2.run(max_steps=2)
    assert r2["halt_reason"] == "step_limit_reached"

    # Malformed e_phentsize and out-of-bounds p_filesz rejected cleanly.
    bad_phent = tmp_path / "bad_phent.elf"
    bad_phent.write_bytes(_make_minimal_rv64_elf(struct.pack("<I", nop), phentsize=32))
    assert step_elf(bad_phent)["status"] == STATUS_ERROR

    bad_seg = tmp_path / "bad_seg.elf"
    bad_seg.write_bytes(_make_minimal_rv64_elf(struct.pack("<I", nop), filesz=9999))
    assert step_elf(bad_seg)["status"] == STATUS_ERROR

    assert step_elf(bad_phent, max_steps=0)["diagnostics"][0]["code"] == "invalid_max_steps"


def test_compare_rejects_nan_and_preserves_none_vs_zero(tmp_path: Path) -> None:
    bad = tmp_path / "nan.json"
    bad.write_text('{"schema_version": "1.0", "command": "bench", "data": {"x": NaN}}', encoding="utf-8")
    rep, err = load_report(bad)
    assert rep is None and err is not None and err.code == "invalid_json"

    with pytest.raises(ValueError):
        format_json({"x": float("nan")})

    # Unavailable vector_summary stays None (not fabricated 0) and None -> value sets has_differences=True.
    base_isa = tmp_path / "base.json"
    cand_isa = tmp_path / "cand.json"
    base_isa.write_text(
        json.dumps(
            build_envelope(
                command="isa",
                input_path="a.elf",
                status=STATUS_SUCCESS,
                data={
                    "declared_attributes": {"parsed_arch": {"base_isa": "rv64i", "extension_names": ["i"]}, "vector_attributes": {}},
                    "observed_disassembly": {"available": False, "vector_summary": None},
                },
                diagnostics=[],
            )
        ),
        encoding="utf-8",
    )
    cand_isa.write_text(
        json.dumps(
            build_envelope(
                command="isa",
                input_path="b.elf",
                status=STATUS_SUCCESS,
                data={
                    "declared_attributes": {
                        "parsed_arch": {"base_isa": "rv64i", "extension_names": ["i"]},
                        "vector_attributes": {"vendor_vector_extensions": ["xtheadvector"], "draft_rvv_0p7_detected": True},
                    },
                    "observed_disassembly": {
                        "available": True,
                        "total_decoded_instructions": 10,
                        "vector_summary": {"total_vector_instructions": 2, "by_class": {"load_store": 2}, "mnemonics": [{"mnemonic": "vle32.v", "count": 2}]},
                    },
                },
                diagnostics=[],
            )
        ),
        encoding="utf-8",
    )
    cmp_env = compare_reports(base_isa, cand_isa)
    assert cmp_env["data"]["has_differences"] is True
    vec_diff = cmp_env["data"]["diff"]["observed_diff"]["vector_summary_diff"]
    assert vec_diff["baseline_total"] is None
    assert vec_diff["candidate_total"] == 2
    assert vec_diff["delta"] is None
    assert vec_diff["by_class_deltas"]["load_store"]["baseline"] is None
    assert cmp_env["data"]["diff"]["declared_diff"]["vector_attributes"]["added_vendor_vector"] == ["xtheadvector"]
    assert cmp_env["data"]["diff"]["declared_diff"]["vector_attributes"]["changed"] is True


def test_disassembly_does_not_classify_arbitrary_v_mnemonic_as_rvv1() -> None:
    assert classify_rvv_instruction("vcustom.vv") is None
    assert classify_mnemonic_extension("vcustom.vv") == []
    assert classify_rvv_instruction("vadd.vv") == "integer_arith"
    assert classify_mnemonic_extension("vadd.vv") == ["V"]


def test_analyzer_skips_disassembly_for_non_riscv_elf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ehdr = bytearray(64)
    ehdr[0:4] = b"\x7fELF"
    ehdr[4] = 2
    ehdr[5] = 1
    ehdr[6] = 1
    struct.pack_into("<HHIQQQIHHHHHH", ehdr, 16, 2, 62, 1, 0, 64, 0, 0, 64, 56, 0, 0, 0, 0)  # EM_X86_64=62
    x86_elf = tmp_path / "x86.elf"
    x86_elf.write_bytes(bytes(ehdr))

    called_objdump = False

    def fake_run(argv, timeout=30.0, env=None):
        nonlocal called_objdump
        if "objdump" in argv[0]:
            called_objdump = True
        return CommandResult(command=list(argv), returncode=0, stdout="", stderr="")

    monkeypatch.setattr("openrv.isa.analyzer.run_tool", fake_run)
    env = analyze_isa(x86_elf)
    assert called_objdump is False
    assert any(d["code"] == "non_riscv_elf" for d in env["diagnostics"])


def test_inspector_marks_sections_unavailable_honestly(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv, timeout=30.0, env=None):
        if "-h" in argv:
            return CommandResult(command=list(argv), returncode=0, stdout="ELF Header:\n  Class: ELF64\n", stderr="")
        return CommandResult(command=list(argv), returncode=1, stdout="", stderr="boom")

    monkeypatch.setattr("openrv.binary.inspector.run_tool", fake_run)
    env = inspect_elf(FIXTURES / "rv64gc.elf")
    assert env["data"]["sections"] is None
    assert env["data"]["segments"] is None
    assert env["data"]["size_summary"]["text_bytes"] is None
    assert "Section headers unavailable" in env["data"]["dwarf_producer"]["reason"]
