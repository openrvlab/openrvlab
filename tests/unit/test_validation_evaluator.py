"""Unit tests for openrv.validation.evaluator."""

from openrv.validation.evaluator import evaluate_profile


def _sample_header() -> dict:
    return {
        "elf_class": "ELF64",
        "machine": "RISC-V",
        "endianness": "little",
        "abi": "lp64d",
        "flags_raw": "0x5, RVC, double-float ABI",
    }


def _sample_declared(arch_raw: str = "rv64i2p1_m2p0_a2p1_f2p2_d2p2_c2p0") -> dict:
    return {
        "available": True,
        "present": True,
        "parsed_arch": {
            "raw": arch_raw,
            "valid": True,
            "base_isa": "rv64i",
            "extension_names": ["i", "m", "a", "f", "d", "c"],
            "errors": [],
        },
    }


def test_evaluator_all_pass() -> None:
    profile = {
        "name": "test-rv64",
        "expectations": {
            "elf_class": "ELF64",
            "machine": "RISC-V",
            "endianness": "little",
            "abi": "lp64d",
            "required_base_isa": "rv64i",
            "required_extensions": ["i", "m", "a", "c"],
            "disallowed_extensions": ["v"],
            "required_tools": ["readelf"],
        },
    }
    checks, summary = evaluate_profile(
        profile,
        header=_sample_header(),
        declared_attributes=_sample_declared(),
        observed_disassembly={"available": True, "total_decoded_instructions": 10, "inferred_extension_names": ["I", "M", "C"]},
        backends={"readelf": {"name": "readelf", "version": "2.46"}},
    )
    assert summary["fail"] == 0
    assert summary["unknown"] == 0
    assert summary["not_checked"] == 0
    assert summary["pass"] == len(checks)


def test_evaluator_reports_fail_with_evidence() -> None:
    profile = {
        "name": "strict-rv32",
        "expectations": {
            "elf_class": "ELF32",
            "abi": "ilp32",
            "disallowed_extensions": ["d"],
            "disallowed_observed_extensions": ["m"],
            "required_tools": ["objdump"],
        },
    }
    _, summary = evaluate_profile(
        profile,
        header=_sample_header(),
        declared_attributes=_sample_declared(),
        observed_disassembly={"available": True, "total_decoded_instructions": 5, "inferred_extension_names": ["I", "M"]},
        backends={"objdump": None},
    )
    assert summary["fail"] == 5
    assert summary["pass"] == 0


def test_evaluator_unknown_and_not_checked_when_evidence_missing() -> None:
    profile = {
        "name": "missing-ev",
        "expectations": {
            "elf_class": "ELF64",
            "required_base_isa": "rv64i",
            "required_extensions": ["m"],
            "disallowed_observed_extensions": ["v"],
        },
    }
    checks, summary = evaluate_profile(
        profile,
        header=None,
        declared_attributes={"available": True, "present": False, "parsed_arch": None},
        observed_disassembly={"available": False},
        backends={},
    )
    by_id = {c["id"]: c["status"] for c in checks}
    assert by_id["elf.class"] == "not_checked"
    assert by_id["isa.base"] == "unknown"
    assert by_id["ext.required.m"] == "unknown"
    assert by_id["ext.disallowed_observed.v"] == "not_checked"
    assert summary["unknown"] == 2
    assert summary["not_checked"] == 2
    assert summary["fail"] == 0


def test_disallowed_observed_extension_with_partial_decode_is_unknown() -> None:
    profile = {
        "name": "strict-no-vector",
        "expectations": {"disallowed_observed_extensions": ["v"]},
    }
    checks, summary = evaluate_profile(
        profile,
        header=None,
        declared_attributes=None,
        observed_disassembly={
            "available": True,
            "total_decoded_instructions": 2,
            "decode_anomaly_count": 1,
            "inferred_extension_names": ["I", "C"],
        },
        backends={},
    )
    assert checks[0]["status"] == "unknown"
    assert summary["unknown"] == 1
    assert summary["pass"] == 0


def test_disallowed_observed_extension_detected_despite_decode_anomaly() -> None:
    profile = {
        "name": "strict-no-vector",
        "expectations": {"disallowed_observed_extensions": ["v"]},
    }
    checks, summary = evaluate_profile(
        profile,
        header=None,
        declared_attributes=None,
        observed_disassembly={
            "available": True,
            "total_decoded_instructions": 2,
            "decode_anomaly_count": 1,
            "inferred_extension_names": ["I", "V"],
        },
        backends={},
    )
    assert checks[0]["status"] == "fail"
    assert summary["fail"] == 1


def test_disallowed_observed_extension_absent_with_clean_decode_passes() -> None:
    profile = {
        "name": "strict-no-vector",
        "expectations": {"disallowed_observed_extensions": ["v"]},
    }
    checks, summary = evaluate_profile(
        profile,
        header=None,
        declared_attributes=None,
        observed_disassembly={
            "available": True,
            "total_decoded_instructions": 2,
            "decode_anomaly_count": 0,
            "inferred_extension_names": ["I", "C"],
        },
        backends={},
    )
    assert checks[0]["status"] == "pass"
    assert summary["pass"] == 1
