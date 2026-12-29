"""Integration tests invoking the `rvkit` CLI as a subprocess.

These tests inspect controlled ELF fixtures and never execute inspected binaries.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
OPENRV_REQUIRED_ENVELOPE_KEYS = {
    "schema_version",
    "openrv_version",
    "command",
    "input",
    "status",
    "data",
    "diagnostics",
}


def _run_rvkit(args: list[str], *, env_override: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    if env_override is not None:
        env.update(env_override)
    return subprocess.run(
        [sys.executable, "-m", "openrv", *args],
        shell=False,
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
    )


def _assert_envelope(payload: dict, expected_command: str, expected_status: str) -> None:
    assert OPENRV_REQUIRED_ENVELOPE_KEYS.issubset(payload.keys())
    assert payload["schema_version"] == "1.0"
    assert payload["openrv_version"] == "0.5.0"
    assert payload["command"] == expected_command
    assert payload["status"] == expected_status
    assert isinstance(payload["input"], dict) and "path" in payload["input"]
    assert isinstance(payload["data"], dict)
    assert isinstance(payload["diagnostics"], list)


def test_integration_inspect_rv64_json_and_text() -> None:
    rv64 = str(FIXTURES / "rv64gc.elf")
    res_json = _run_rvkit(["inspect", rv64, "--format", "json"])
    assert res_json.returncode == 0
    payload = json.loads(res_json.stdout)
    _assert_envelope(payload, "inspect", "success")
    assert payload["data"]["header"]["elf_class"] == "ELF64"
    assert payload["data"]["header"]["abi"] == "lp64d"
    assert payload["data"]["backend"]["readelf"]["version"] is not None

    res_text = _run_rvkit(["inspect", rv64])
    assert res_text.returncode == 0
    assert "ELF64" in res_text.stdout
    assert "lp64d" in res_text.stdout


def test_integration_isa_rv32_and_rv64_json() -> None:
    for filename, expected_base in (("rv64gc.elf", "rv64i"), ("rv32imac.elf", "rv32i")):
        res = _run_rvkit(["isa", str(FIXTURES / filename), "--format", "json"])
        assert res.returncode == 0
        payload = json.loads(res.stdout)
        _assert_envelope(payload, "isa", "success")
        assert payload["data"]["declared_attributes"]["parsed_arch"]["base_isa"] == expected_base
        assert payload["data"]["observed_disassembly"]["available"] is True
        assert "supported_isa" not in payload["data"]


def test_integration_validate_pass_and_fail() -> None:
    res_ok = _run_rvkit(["validate", str(FIXTURES / "rv64gc.elf"), "--profile", "rv64gc", "--format", "json"])
    assert res_ok.returncode == 0
    payload_ok = json.loads(res_ok.stdout)
    _assert_envelope(payload_ok, "validate", "success")
    assert payload_ok["data"]["result"] == "pass"

    res_fail = _run_rvkit(["validate", str(FIXTURES / "rv64gc.elf"), "--profile", "rv32imac", "--format", "json"])
    assert res_fail.returncode == 1
    payload_fail = json.loads(res_fail.stdout)
    _assert_envelope(payload_fail, "validate", "validation_failed")
    assert payload_fail["data"]["result"] == "fail"


def test_integration_tool_not_found_empty_path() -> None:
    rv64 = str(FIXTURES / "rv64gc.elf")
    for cmd in (
        ["inspect", rv64, "--format", "json"],
        ["isa", rv64, "--format", "json"],
        ["validate", rv64, "--profile", "rv64gc", "--format", "json"],
    ):
        res = _run_rvkit(cmd, env_override={"PATH": ""})
        assert res.returncode == 2
        payload = json.loads(res.stdout)
        _assert_envelope(payload, cmd[0], "error")
        assert any(d["code"] == "tool_not_found" for d in payload["diagnostics"])


def test_integration_non_elf_and_malformed_inputs(tmp_path: Path) -> None:
    non_elf = tmp_path / "script.sh"
    non_elf.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
    res_non = _run_rvkit(["inspect", str(non_elf), "--format", "json"])
    assert res_non.returncode == 2
    payload_non = json.loads(res_non.stdout)
    assert payload_non["diagnostics"][0]["code"] == "not_an_elf"

    truncated = tmp_path / "truncated.elf"
    truncated.write_bytes(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 10)
    res_trunc = _run_rvkit(["isa", str(truncated), "--format", "json"])
    assert res_trunc.returncode == 2
    payload_trunc = json.loads(res_trunc.stdout)
    assert payload_trunc["diagnostics"][0]["code"] == "malformed_elf"


def test_integration_llvm_backend_when_isolated_on_path(tmp_path: Path) -> None:
    """Verify rvkit works when only LLVM utilities are exposed on PATH."""
    import shutil

    llvm_readelf = shutil.which("llvm-readelf")
    llvm_objdump = shutil.which("llvm-objdump")
    if not llvm_readelf or not llvm_objdump:
        return

    (tmp_path / "llvm-readelf").symlink_to(llvm_readelf)
    (tmp_path / "llvm-objdump").symlink_to(llvm_objdump)

    rv64 = str(FIXTURES / "rv64gc.elf")
    res = _run_rvkit(["isa", rv64, "--format", "json"], env_override={"PATH": str(tmp_path)})
    assert res.returncode == 0
    payload = json.loads(res.stdout)
    assert payload["data"]["backend"]["readelf"]["flavor"] == "llvm"
    assert payload["data"]["backend"]["objdump"]["flavor"] == "llvm"
    assert payload["data"]["declared_attributes"]["parsed_arch"]["base_isa"] == "rv64i"
    assert payload["data"]["observed_disassembly"]["total_decoded_instructions"] > 0


def test_integration_isa_rv64gcv_text_and_json() -> None:
    rv64gcv = str(FIXTURES / "rv64gcv.elf")
    res_json = _run_rvkit(["isa", rv64gcv, "--format", "json"])
    assert res_json.returncode == 0
    payload = json.loads(res_json.stdout)
    _assert_envelope(payload, "isa", "success")
    vec_attr = payload["data"]["declared_attributes"]["vector_attributes"]
    vec_obs = payload["data"]["observed_disassembly"]["vector_summary"]
    assert vec_attr["has_v_extension"] is True
    assert vec_attr["min_vlen_bits"] == 128
    assert vec_obs["total_vector_instructions"] == 5
    assert "V" in payload["data"]["observed_disassembly"]["inferred_extension_names"]

    res_text = _run_rvkit(["isa", rv64gcv])
    assert res_text.returncode == 0
    assert "RVV declared:" in res_text.stdout
    assert "RVV observed:" in res_text.stdout
    assert "vsetvli:1" in res_text.stdout


def test_integration_inspect_producer_metadata_rv64gc_and_rv64gcv() -> None:
    for filename in ("rv64gc.elf", "rv64gcv.elf"):
        target = str(FIXTURES / filename)
        res_json = _run_rvkit(["inspect", target, "--format", "json"])
        assert res_json.returncode == 0
        payload = json.loads(res_json.stdout)
        _assert_envelope(payload, "inspect", "success")
        producer = payload["data"]["producer"]
        assert producer["source"] == "elf_comment_section"
        assert producer["present"] is True
        assert producer["raw_strings"]
        assert producer["compilers"][0]["name"] == "gcc"
        assert producer["compilers"][0]["version"] is not None

        res_text = _run_rvkit(["inspect", target])
        assert res_text.returncode == 0
        assert "Producer (.comment):" in res_text.stdout


def test_integration_validate_rv64gcv_and_bitmanip_profiles() -> None:
    # rv64gcv.elf passes rv64gcv
    res_pass = _run_rvkit(
        ["validate", str(FIXTURES / "rv64gcv.elf"), "--profile", "rv64gcv", "--format", "json"]
    )
    assert res_pass.returncode == 0
    payload_pass = json.loads(res_pass.stdout)
    _assert_envelope(payload_pass, "validate", "success")
    assert payload_pass["data"]["result"] == "pass"

    # rv64gc.elf fails rv64gcv cleanly (missing 'v')
    res_fail_v = _run_rvkit(
        ["validate", str(FIXTURES / "rv64gc.elf"), "--profile", "rv64gcv", "--format", "json"]
    )
    assert res_fail_v.returncode == 1
    payload_fail_v = json.loads(res_fail_v.stdout)
    _assert_envelope(payload_fail_v, "validate", "validation_failed")
    by_id_v = {c["id"]: c for c in payload_fail_v["data"]["checks"]}
    assert by_id_v["ext.required.v"]["status"] == "fail"
    assert by_id_v["ext.required.v"]["evidence"]

    # rv64gc.elf fails rv64gc_zba_zbb cleanly (missing 'zba' and 'zbb')
    res_fail_b = _run_rvkit(
        ["validate", str(FIXTURES / "rv64gc.elf"), "--profile", "rv64gc_zba_zbb", "--format", "json"]
    )
    assert res_fail_b.returncode == 1
    payload_fail_b = json.loads(res_fail_b.stdout)
    _assert_envelope(payload_fail_b, "validate", "validation_failed")
    by_id_b = {c["id"]: c for c in payload_fail_b["data"]["checks"]}
    assert by_id_b["ext.required.zba"]["status"] == "fail"
    assert by_id_b["ext.required.zbb"]["status"] == "fail"
    assert by_id_b["ext.required.zba"]["evidence"]
    assert by_id_b["ext.required.zbb"]["evidence"]


def test_integration_compare_inspect_and_isa_reports(tmp_path: Path) -> None:
    ins_gc = tmp_path / "inspect_gc.json"
    ins_gcv = tmp_path / "inspect_gcv.json"
    isa_gc = tmp_path / "isa_gc.json"
    isa_gcv = tmp_path / "isa_gcv.json"

    for out_path, cmd in (
        (ins_gc, ["inspect", str(FIXTURES / "rv64gc.elf"), "--format", "json"]),
        (ins_gcv, ["inspect", str(FIXTURES / "rv64gcv.elf"), "--format", "json"]),
        (isa_gc, ["isa", str(FIXTURES / "rv64gc.elf"), "--format", "json"]),
        (isa_gcv, ["isa", str(FIXTURES / "rv64gcv.elf"), "--format", "json"]),
    ):
        r = _run_rvkit(cmd)
        assert r.returncode == 0
        out_path.write_text(r.stdout, encoding="utf-8")

    # Compare inspect JSON + text
    res_ins_json = _run_rvkit(["compare", str(ins_gc), str(ins_gcv), "--format", "json"])
    assert res_ins_json.returncode == 0
    payload_ins = json.loads(res_ins_json.stdout)
    _assert_envelope(payload_ins, "compare", "success")
    assert payload_ins["data"]["report_command"] == "inspect"
    assert payload_ins["data"]["has_differences"] is True

    res_ins_text = _run_rvkit(["compare", str(ins_gc), str(ins_gcv)])
    assert res_ins_text.returncode == 0
    assert "Size Deltas" in res_ins_text.stdout

    # Compare isa JSON + text
    res_isa_json = _run_rvkit(["compare", str(isa_gc), str(isa_gcv), "--format", "json"])
    assert res_isa_json.returncode == 0
    payload_isa = json.loads(res_isa_json.stdout)
    _assert_envelope(payload_isa, "compare", "success")
    assert "v" in payload_isa["data"]["diff"]["declared_diff"]["extensions"]["added"]
    assert "V" in payload_isa["data"]["diff"]["observed_diff"]["extension_hints"]["added"]

    res_isa_text = _run_rvkit(["compare", str(isa_gc), str(isa_gcv)])
    assert res_isa_text.returncode == 0
    assert "A. Declared Attributes Diff" in res_isa_text.stdout
    assert "B. Observed Disassembly Diff" in res_isa_text.stdout

    # Mismatched report types exit 2
    res_mismatch = _run_rvkit(["compare", str(ins_gc), str(isa_gc), "--format", "json"])
    assert res_mismatch.returncode == 2
    payload_mm = json.loads(res_mismatch.stdout)
    _assert_envelope(payload_mm, "compare", "error")
    assert payload_mm["diagnostics"][0]["code"] == "command_mismatch"


def test_integration_validate_list_profiles_and_error() -> None:
    res_text = _run_rvkit(["validate", "--list-profiles"])
    assert res_text.returncode == 0
    assert "orange-pi-rv2" in res_text.stdout
    assert "qemu-riscv64-virt" in res_text.stdout

    res_json = _run_rvkit(["validate", "--list-profiles", "--format", "json"])
    assert res_json.returncode == 0
    payload = json.loads(res_json.stdout)
    _assert_envelope(payload, "validate", "success")
    names = {p["name"] for p in payload["data"]["profiles"]}
    assert "orange-pi-rv2" in names
    assert "qemu-riscv64-virt" in names

    res_missing = _run_rvkit(["validate"])
    assert res_missing.returncode == 2


def test_integration_bench_text_json_and_passthrough(tmp_path: Path) -> None:
    import stat

    script = tmp_path / "workload.py"
    script.write_text(
        f"#!{sys.executable}\nimport sys\nsys.stdout.write(' '.join(sys.argv[1:]))\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)

    res_json = _run_rvkit(
        ["bench", str(script), "--warmup", "1", "--runs", "3", "--format", "json", "--", "hello", "rv"]
    )
    assert res_json.returncode == 0
    payload = json.loads(res_json.stdout)
    _assert_envelope(payload, "bench", "success")
    assert payload["data"]["environment"]["execution_mode"] == "native"
    assert payload["data"]["all_runs_succeeded"] is True
    assert len(payload["data"]["samples"]) == 3
    assert payload["data"]["samples"][0]["stdout_bytes"] == len(b"hello rv")
    assert payload["data"]["stats"]["median_ms"] is not None

    res_text = _run_rvkit(["bench", str(script), "--warmup", "0", "--runs", "2"])
    assert res_text.returncode == 0
    assert "Execution mode: native" in res_text.stdout
    assert "Timing Summary (ms):" in res_text.stdout

    # Non-zero exit returns 1
    fail_script = tmp_path / "fail.py"
    fail_script.write_text(f"#!{sys.executable}\nimport sys; sys.exit(2)\n", encoding="utf-8")
    fail_script.chmod(fail_script.stat().st_mode | stat.S_IXUSR)
    res_fail = _run_rvkit(["bench", str(fail_script), "--warmup", "0", "--runs", "1", "--format", "json"])
    assert res_fail.returncode == 1
    payload_fail = json.loads(res_fail.stdout)
    _assert_envelope(payload_fail, "bench", "validation_failed")

    # Missing target returns 2
    res_err = _run_rvkit(["bench", str(tmp_path / "missing.bin"), "--format", "json"])
    assert res_err.returncode == 2


def test_integration_compare_bench_reports(tmp_path: Path) -> None:
    import stat

    script = tmp_path / "w.py"
    script.write_text(f"#!{sys.executable}\nprint('ok')\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)

    b1 = tmp_path / "bench_a.json"
    b2 = tmp_path / "bench_b.json"
    for out_path in (b1, b2):
        r = _run_rvkit(["bench", str(script), "--warmup", "0", "--runs", "2", "--format", "json"])
        assert r.returncode == 0
        out_path.write_text(r.stdout, encoding="utf-8")

    res_json = _run_rvkit(["compare", str(b1), str(b2), "--format", "json"])
    assert res_json.returncode == 0
    payload = json.loads(res_json.stdout)
    _assert_envelope(payload, "compare", "success")
    assert payload["data"]["report_command"] == "bench"
    assert "median_ms" in payload["data"]["diff"]["timing_deltas"]

    res_text = _run_rvkit(["compare", str(b1), str(b2)])
    assert res_text.returncode == 0
    assert "Timing Deltas (ms):" in res_text.stdout

    # Mismatch bench vs inspect -> exit 2
    ins = tmp_path / "ins.json"
    r_ins = _run_rvkit(["inspect", str(FIXTURES / "rv64gc.elf"), "--format", "json"])
    assert r_ins.returncode == 0
    ins.write_text(r_ins.stdout, encoding="utf-8")
    res_mm = _run_rvkit(["compare", str(b1), str(ins), "--format", "json"])
    assert res_mm.returncode == 2
    assert json.loads(res_mm.stdout)["diagnostics"][0]["code"] == "command_mismatch"
