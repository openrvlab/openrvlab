"""Unit tests for JSON and text report formatters."""

import json
import re
from pathlib import Path

from openrv.binary.inspector import inspect_elf
from openrv.isa.analyzer import analyze_isa
from openrv.reporting.json_formatter import format_json
from openrv.reporting.text_formatter import format_text
from openrv.validation.validator import validate_elf

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def test_format_json_is_valid_and_has_no_ansi() -> None:
    env = inspect_elf(FIXTURES / "rv64gc.elf")
    rendered = format_json(env)
    assert ANSI_RE.search(rendered) is None
    parsed = json.loads(rendered)
    assert parsed["schema_version"] == "1.0"
    assert parsed["openrv_version"] == "0.5.0"
    assert parsed["command"] == "inspect"


def test_format_text_inspect_contains_key_sections() -> None:
    env = inspect_elf(FIXTURES / "rv64gc.elf")
    out = format_text(env)
    assert "ELF Header:" in out
    assert "ELF64" in out
    assert "lp64d" in out
    assert "Sections:" in out
    assert "Backend:" in out
    assert "Producer (.comment):" in out
    assert "GCC:" in out


def test_format_text_inspect_omits_producer_when_absent() -> None:
    env = inspect_elf(FIXTURES / "rv64gc.elf")
    env["data"]["producer"] = {
        "source": "elf_comment_section",
        "present": False,
        "raw_strings": [],
        "compilers": [],
    }
    out = format_text(env)
    assert "Producer (.comment):" not in out


def test_format_text_inspect_shows_dwarf_notes_and_linker_hints() -> None:
    env = {
        "schema_version": "1.0",
        "openrv_version": "0.5.0",
        "command": "inspect",
        "input": {"path": "app.elf"},
        "status": "success",
        "data": {
            "backend": {},
            "file_size_bytes": 1024,
            "header": {},
            "size_summary": {},
            "producer": {"present": True, "raw_strings": ["Linker: LLD 18.1.3"]},
            "linker_hints": [{"name": "ld.lld", "version": "18.1.3", "source": "elf_comment_section", "raw": "Linker: LLD 18.1.3"}],
            "dwarf_producer": {
                "present": True,
                "status": "found",
                "producers": ["Ubuntu clang version 18.1.3 -march=rv64gc -mabi=lp64d -O2"],
                "producer_flags": {
                    "march": "rv64gc",
                    "mabi": "lp64d",
                    "mcpu": None,
                    "opt_level": "-O2",
                    "vectorize_flags": [],
                },
            },
            "notes": {
                "present": True,
                "build_id": "deadbeef",
                "abi_tag": {"os": "Linux", "abi": "3.2.0"},
            },
            "sections": [],
            "segments": [],
            "symbols": {"count": 0},
            "relocations": {"count": 0},
        },
        "diagnostics": [],
    }
    out = format_text(env)
    assert "Linker Hints:" in out
    assert "ld.lld 18.1.3 (elf_comment_section)" in out
    assert "DWARF Producer (DW_AT_producer):" in out
    assert "march=rv64gc, mabi=lp64d, opt_level=-O2" in out
    assert "ELF Notes:" in out
    assert "Build ID: deadbeef" in out
    assert "ABI Tag:  OS=Linux, ABI=3.2.0" in out


def test_format_text_inspect_shows_not_checked_dwarf_producer() -> None:
    env = inspect_elf(FIXTURES / "rv64gc.elf")
    out = format_text(env)
    assert "DWARF Producer (DW_AT_producer):" in out
    assert "Status: not_checked — no DWARF debug info found" in out
    assert "Build ID: ea2f4eb9ecf4d4582909daa01fd534308681faa4" in out


def test_format_text_isa_separates_declared_and_observed() -> None:
    env = analyze_isa(FIXTURES / "rv64gc.elf")
    out = format_text(env)
    assert "A. Declared ELF RISC-V Architecture Attributes" in out
    assert "B. Statically Observed Disassembly Usage" in out
    assert "not a runtime trace" in out


def test_format_text_validate_includes_disclaimer() -> None:
    env = validate_elf(FIXTURES / "rv64gc.elf", "rv64gc")
    out = format_text(env)
    assert "Result: PASS" in out
    assert "does not prove" in out
    assert "physical CPU" in out


def test_format_text_isa_rvv_displays_vector_sections() -> None:
    env = analyze_isa(FIXTURES / "rv64gcv.elf")
    out = format_text(env)
    assert "RVV declared:" in out
    assert "min_vlen=128b" in out
    assert "RVV observed:" in out
    assert "config:1" in out
    assert "load_store:3" in out
    assert "integer_arith:1" in out
    assert "vsetvli:1" in out


def test_format_text_isa_non_vector_omits_rvv_lines() -> None:
    for fixture in ("rv64gc.elf", "rv32imac.elf"):
        env = analyze_isa(FIXTURES / fixture)
        out = format_text(env)
        assert "RVV declared:" not in out
        assert "Vendor vector exts:" not in out
        assert "RVV observed:" not in out


def test_format_text_isa_vendor_vector_distinguishes_draft_rvv_0p7() -> None:
    env = {
        "schema_version": "1.0",
        "openrv_version": "0.5.0",
        "command": "isa",
        "input": {"path": "thead.elf"},
        "status": "success",
        "data": {
            "backend": {},
            "declared_attributes": {
                "available": True,
                "present": True,
                "arch_raw": "rv64i2p1_xtheadvector0p7",
                "stack_align_bytes": 16,
                "parsed_arch": {
                    "base_isa": "rv64i",
                    "valid": True,
                    "extension_names": ["i", "xtheadvector"],
                },
                "vector_attributes": {
                    "declared_vector_present": False,
                    "has_v_extension": False,
                    "v_version": None,
                    "zve_extensions": [],
                    "zvl_extensions": [],
                    "min_vlen_bits": None,
                    "other_vector_extensions": [],
                    "vendor_vector_extensions": ["xtheadvector"],
                    "draft_rvv_0p7_detected": True,
                },
            },
            "observed_disassembly": {"available": False},
            "limitations": [],
        },
        "diagnostics": [],
    }
    text = format_text(env)
    assert "RVV declared:" not in text
    assert "Vendor vector exts: xtheadvector (draft RVV 0.7.1, NOT RVV 1.0)" in text


def test_format_text_compare_isa_and_inspect(tmp_path: Path) -> None:
    from openrv.compare.engine import compare_reports

    p_gc = tmp_path / "gc.json"
    p_gcv = tmp_path / "gcv.json"
    p_gc.write_text(format_json(inspect_elf(FIXTURES / "rv64gc.elf")), encoding="utf-8")
    p_gcv.write_text(format_json(inspect_elf(FIXTURES / "rv64gcv.elf")), encoding="utf-8")
    out_ins = format_text(compare_reports(p_gc, p_gcv))
    assert "Size Deltas" in out_ins
    assert "do not imply" in out_ins

    p_isa_gc = tmp_path / "isa_gc.json"
    p_isa_gcv = tmp_path / "isa_gcv.json"
    p_isa_gc.write_text(format_json(analyze_isa(FIXTURES / "rv64gc.elf")), encoding="utf-8")
    p_isa_gcv.write_text(format_json(analyze_isa(FIXTURES / "rv64gcv.elf")), encoding="utf-8")
    out_isa = format_text(compare_reports(p_isa_gc, p_isa_gcv))
    assert "A. Declared Attributes Diff" in out_isa
    assert "B. Observed Disassembly Diff" in out_isa
    assert "RVV insns:     0 -> 5 (+5)" in out_isa
    assert "vsetvli" in out_isa


def test_format_text_bench_native_and_emulated() -> None:
    env = {
        "schema_version": "1.0",
        "openrv_version": "0.2.0",
        "command": "bench",
        "input": {"path": "./workload"},
        "status": "success",
        "data": {
            "environment": {
                "os": "Linux",
                "kernel": "7.0",
                "arch": "x86_64",
                "cpu_model": "Test CPU",
                "runner": "qemu-riscv64",
                "runner_version": "qemu-riscv64 version 10.2.1",
                "execution_mode": "emulated",
            },
            "config": {"warmup": 1, "runs": 3, "timeout_seconds": 30.0},
            "stats": {"min_ms": 1.0, "median_ms": 2.0, "mean_ms": 2.0, "max_ms": 3.0, "stdev_ms": 1.0},
            "all_runs_succeeded": True,
            "caveats": ["Executed under an emulator."],
        },
        "diagnostics": [],
    }
    out = format_text(env)
    assert "Execution mode: emulated" in out
    assert "Timing Summary (ms):" in out
    assert "median: 2.0" in out
    assert "Caveats:" in out


def test_format_text_compare_bench_shows_deltas_and_warnings(tmp_path: Path) -> None:
    from openrv.compare.engine import compare_reports

    base = {
        "schema_version": "1.0",
        "openrv_version": "0.2.0",
        "command": "bench",
        "input": {"path": "./w"},
        "status": "success",
        "data": {
            "environment": {"os": "Linux", "kernel": "7.0", "arch": "riscv64", "cpu_model": "Board", "runner": None, "execution_mode": "native"},
            "config": {"warmup": 1, "runs": 3},
            "stats": {"min_ms": 9.0, "median_ms": 10.0, "mean_ms": 10.0, "max_ms": 11.0, "stdev_ms": 1.0},
            "all_runs_succeeded": True,
        },
        "diagnostics": [],
    }
    cand = {
        **base,
        "data": {
            "environment": {"os": "Linux", "kernel": "7.0", "arch": "x86_64", "cpu_model": "Host", "runner": "qemu-riscv64", "execution_mode": "emulated"},
            "config": {"warmup": 1, "runs": 3},
            "stats": {"min_ms": 18.0, "median_ms": 20.0, "mean_ms": 20.0, "max_ms": 22.0, "stdev_ms": 2.0},
            "all_runs_succeeded": True,
        },
    }
    p1 = tmp_path / "b1.json"
    p2 = tmp_path / "b2.json"
    p1.write_text(format_json(base), encoding="utf-8")
    p2.write_text(format_json(cand), encoding="utf-8")
    out = format_text(compare_reports(p1, p2))
    assert "Timing Deltas (ms):" in out
    assert "+10.0 ms, +100.0%" in out
    assert "Environment Differences (WARNING):" in out
    assert "execution_mode: native -> emulated" in out
    assert "execution_mode_mismatch" in out
