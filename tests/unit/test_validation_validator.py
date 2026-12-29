"""Unit tests for openrv.validation.validator."""

import json
from pathlib import Path

from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, STATUS_VALIDATION_FAILED
from openrv.validation.validator import validate_elf

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_validate_rv64gc_against_matching_profile() -> None:
    env = validate_elf(FIXTURES / "rv64gc.elf", "rv64gc")
    assert env["schema_version"] == "1.0"
    assert env["command"] == "validate"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["result"] == "pass"
    assert env["data"]["summary"]["fail"] == 0
    assert "physical CPU" in env["data"]["disclaimer"]


def test_validate_rv32imac_against_matching_profile() -> None:
    env = validate_elf(FIXTURES / "rv32imac.elf", "rv32imac")
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["result"] == "pass"
    assert env["data"]["summary"]["fail"] == 0


def test_validate_rv64gc_against_rv32imac_fails() -> None:
    env = validate_elf(FIXTURES / "rv64gc.elf", "rv32imac")
    assert env["status"] == STATUS_VALIDATION_FAILED
    assert env["data"]["result"] == "fail"
    assert env["data"]["summary"]["fail"] > 0
    by_id = {c["id"]: c["status"] for c in env["data"]["checks"]}
    assert by_id["elf.class"] == "fail"
    assert by_id["elf.abi"] == "fail"
    assert by_id["ext.disallowed.d"] == "fail"


def test_validate_custom_profile_disallowed_observed_extension(tmp_path: Path) -> None:
    custom = tmp_path / "no_mul.json"
    custom.write_text(
        json.dumps(
            {
                "name": "no-mul",
                "expectations": {
                    "elf_class": "ELF64",
                    "disallowed_observed_extensions": ["M"],
                },
            }
        ),
        encoding="utf-8",
    )
    env = validate_elf(FIXTURES / "rv64gc.elf", str(custom))
    assert env["status"] == STATUS_VALIDATION_FAILED
    by_id = {c["id"]: c["status"] for c in env["data"]["checks"]}
    assert by_id["ext.disallowed_observed.m"] == "fail"


def test_validate_missing_profile_returns_error() -> None:
    env = validate_elf(FIXTURES / "rv64gc.elf", "no-such-profile")
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "profile_not_found"


def test_validate_missing_tools_returns_error() -> None:
    env = validate_elf(FIXTURES / "rv64gc.elf", "rv64gc", search_path="")
    assert env["status"] == STATUS_ERROR
    assert any(d["code"] == "tool_not_found" for d in env["diagnostics"])


def test_validate_rv64gcv_against_matching_profile() -> None:
    env = validate_elf(FIXTURES / "rv64gcv.elf", "rv64gcv")
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["result"] == "pass"
    assert env["data"]["summary"]["fail"] == 0
    by_id = {c["id"]: c["status"] for c in env["data"]["checks"]}
    assert by_id["ext.required.v"] == "pass"


def test_validate_rv64gc_against_rv64gcv_fails() -> None:
    env = validate_elf(FIXTURES / "rv64gc.elf", "rv64gcv")
    assert env["status"] == STATUS_VALIDATION_FAILED
    assert env["data"]["result"] == "fail"
    by_id = {c["id"]: c["status"] for c in env["data"]["checks"]}
    assert by_id["ext.required.v"] == "fail"


def test_validate_rv64gc_against_rv64gc_zba_zbb_fails() -> None:
    env = validate_elf(FIXTURES / "rv64gc.elf", "rv64gc_zba_zbb")
    assert env["status"] == STATUS_VALIDATION_FAILED
    assert env["data"]["result"] == "fail"
    by_id = {c["id"]: c["status"] for c in env["data"]["checks"]}
    assert by_id["ext.required.zba"] == "fail"
    assert by_id["ext.required.zbb"] == "fail"


def test_validate_rv64gc_against_qemu_riscv64_virt_passes() -> None:
    env = validate_elf(FIXTURES / "rv64gc.elf", "qemu-riscv64-virt")
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["result"] == "pass"
    assert env["data"]["summary"]["fail"] == 0


def test_validate_rv64gcv_against_orange_pi_rv2_reports_missing_bitmanip() -> None:
    env = validate_elf(FIXTURES / "rv64gcv.elf", "orange-pi-rv2")
    assert env["status"] == STATUS_VALIDATION_FAILED
    by_id = {c["id"]: c["status"] for c in env["data"]["checks"]}
    assert by_id["ext.required.v"] == "pass"
    assert by_id["ext.required.zba"] == "fail"
    assert by_id["ext.required.zbb"] == "fail"


def test_validate_rv64gcv_against_banana_pi_f3() -> None:
    env = validate_elf(FIXTURES / "rv64gcv.elf", "banana-pi-f3")
    assert env["schema_version"] == "1.0"
    assert env["status"] == STATUS_VALIDATION_FAILED
    by_id = {c["id"]: c["status"] for c in env["data"]["checks"]}
    assert by_id["elf.class"] == "pass"
    assert by_id["elf.abi"] == "pass"
    assert by_id["ext.required.v"] == "pass"
    assert by_id["ext.required.zba"] == "fail"
    assert by_id["ext.required.zbb"] == "fail"


def test_validate_against_visionfive2_disallows_rvv_and_requires_bitmanip() -> None:
    env_gcv = validate_elf(FIXTURES / "rv64gcv.elf", "visionfive2")
    assert env_gcv["schema_version"] == "1.0"
    assert env_gcv["status"] == STATUS_VALIDATION_FAILED
    by_id_gcv = {c["id"]: c["status"] for c in env_gcv["data"]["checks"]}
    assert by_id_gcv["ext.disallowed.v"] == "fail"

    env_gc = validate_elf(FIXTURES / "rv64gc.elf", "visionfive2")
    assert env_gc["schema_version"] == "1.0"
    assert env_gc["status"] == STATUS_VALIDATION_FAILED
    by_id_gc = {c["id"]: c["status"] for c in env_gc["data"]["checks"]}
    assert by_id_gc["ext.disallowed.v"] == "pass"
    assert by_id_gc["ext.required.zba"] == "fail"
    assert by_id_gc["ext.required.zbb"] == "fail"


def test_validate_rv64gcv_against_rva23_baseline() -> None:
    env = validate_elf(FIXTURES / "rv64gcv.elf", "rva23-baseline")
    assert env["schema_version"] == "1.0"
    assert env["status"] == STATUS_VALIDATION_FAILED
    by_id = {c["id"]: c["status"] for c in env["data"]["checks"]}
    assert by_id["ext.required.v"] == "pass"
    assert by_id["ext.required.h"] == "fail"
    assert by_id["ext.required.zba"] == "fail"
    assert by_id["ext.required.zbb"] == "fail"
    assert by_id["ext.required.zbs"] == "fail"


def test_validate_strict_mode_with_all_pass_succeeds() -> None:
    env = validate_elf(FIXTURES / "rv64gc.elf", "rv64gc", strict=True)
    assert env["schema_version"] == "1.0"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["result"] == "pass"
    assert env["data"]["strict"] is True
    assert env["data"]["summary"]["unknown"] == 0
    assert env["data"]["summary"]["not_checked"] == 0


def test_validate_strict_mode_fails_on_unknown_rules(monkeypatch) -> None:
    from openrv.core.models import BackendTool
    from openrv.core.runner import CommandResult

    fake_readelf = BackendTool(role="readelf", name="readelf", path="/bin/readelf", flavor="gnu", version="2.46")
    fake_objdump = BackendTool(role="objdump", name="objdump", path="/bin/objdump", flavor="gnu", version="2.46")

    def fake_discover(role, search_path=None):
        return fake_readelf if role == "readelf" else fake_objdump

    def fake_run(args, timeout=30.0):
        if "-h" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout=(
                    "ELF Header:\n"
                    "  Class:                             ELF64\n"
                    "  Data:                              2's complement, little endian\n"
                    "  Machine:                           RISC-V\n"
                    "  Flags:                             0x5, RVC, double-float ABI\n"
                ),
                stderr="",
            )
        if "-A" in args:
            # Missing .riscv.attributes triggers 'unknown' rules.
            return CommandResult(command=list(args), returncode=0, stdout="", stderr="")
        return CommandResult(command=list(args), returncode=0, stdout="   1000:\t8082\tret\n", stderr="")

    monkeypatch.setattr("openrv.validation.validator.discover_tool", fake_discover)
    monkeypatch.setattr("openrv.validation.validator.run_tool", fake_run)

    env_default = validate_elf(FIXTURES / "rv64gc.elf", "rv64gc", strict=False)
    assert env_default["status"] == STATUS_SUCCESS
    assert env_default["data"]["result"] == "pass"
    assert env_default["data"]["strict"] is False
    assert env_default["data"]["summary"]["fail"] == 0
    assert env_default["data"]["summary"]["unknown"] > 0

    env_strict = validate_elf(FIXTURES / "rv64gc.elf", "rv64gc", strict=True)
    assert env_strict["schema_version"] == "1.0"
    assert env_strict["status"] == STATUS_VALIDATION_FAILED
    assert env_strict["data"]["result"] == "fail"
    assert env_strict["data"]["strict"] is True
    assert any(d["code"] == "strict_validation_failed" for d in env_strict["diagnostics"])
