"""Unit tests for openrv.validation.loader."""

import json
from pathlib import Path

from openrv.validation.loader import list_builtin_profiles, load_profile


def test_list_builtin_profiles() -> None:
    profiles = list_builtin_profiles()
    assert "rv64gc" in profiles
    assert "rv32imac" in profiles
    assert "rv64gcv" in profiles
    assert "rv64gc_zba_zbb" in profiles
    assert "orange-pi-rv2" in profiles
    assert "qemu-riscv64-virt" in profiles
    assert "banana-pi-f3" in profiles
    assert "visionfive2" in profiles
    assert "rva23-baseline" in profiles


def test_load_builtin_profile_rv64gc() -> None:
    profile, source, err = load_profile("rv64gc")
    assert err is None
    assert source == "builtin:rv64gc"
    assert profile is not None
    assert profile["expectations"]["elf_class"] == "ELF64"
    assert profile["expectations"]["abi"] == "lp64d"


def test_load_builtin_profile_rv32imac() -> None:
    profile, source, err = load_profile("rv32imac")
    assert err is None
    assert source == "builtin:rv32imac"
    assert profile is not None
    assert profile["expectations"]["elf_class"] == "ELF32"
    assert "d" in profile["expectations"]["disallowed_extensions"]


def test_load_builtin_profile_rv64gcv() -> None:
    profile, source, err = load_profile("rv64gcv")
    assert err is None
    assert source == "builtin:rv64gcv"
    assert profile is not None
    assert profile["expectations"]["elf_class"] == "ELF64"
    assert profile["expectations"]["abi"] == "lp64d"
    assert "v" in profile["expectations"]["required_extensions"]


def test_load_builtin_profile_rv64gc_zba_zbb() -> None:
    profile, source, err = load_profile("rv64gc_zba_zbb")
    assert err is None
    assert source == "builtin:rv64gc_zba_zbb"
    assert profile is not None
    assert profile["expectations"]["elf_class"] == "ELF64"
    assert profile["expectations"]["abi"] == "lp64d"
    assert {"zba", "zbb"}.issubset(set(profile["expectations"]["required_extensions"]))


def test_load_builtin_profile_orange_pi_rv2() -> None:
    profile, source, err = load_profile("orange-pi-rv2")
    assert err is None
    assert source == "builtin:orange-pi-rv2"
    assert profile is not None
    assert profile["expectations"]["elf_class"] == "ELF64"
    assert profile["expectations"]["abi"] == "lp64d"
    assert {"v", "zba", "zbb"}.issubset(set(profile["expectations"]["required_extensions"]))
    assert "pending" in profile["notes"].lower()


def test_load_builtin_profile_qemu_riscv64_virt() -> None:
    profile, source, err = load_profile("qemu-riscv64-virt")
    assert err is None
    assert source == "builtin:qemu-riscv64-virt"
    assert profile is not None
    assert profile["expectations"]["elf_class"] == "ELF64"
    assert profile["expectations"]["abi"] == "lp64d"
    assert "emulated" in profile["notes"].lower()


def test_load_builtin_profile_banana_pi_f3() -> None:
    profile, source, err = load_profile("banana-pi-f3")
    assert err is None
    assert source == "builtin:banana-pi-f3"
    assert profile is not None
    assert profile["schema_version"] == "1.0"
    assert profile["expectations"]["elf_class"] == "ELF64"
    assert profile["expectations"]["abi"] == "lp64d"
    assert {"v", "zba", "zbb"}.issubset(set(profile["expectations"]["required_extensions"]))


def test_load_builtin_profile_visionfive2() -> None:
    profile, source, err = load_profile("visionfive2")
    assert err is None
    assert source == "builtin:visionfive2"
    assert profile is not None
    assert profile["schema_version"] == "1.0"
    assert profile["expectations"]["elf_class"] == "ELF64"
    assert profile["expectations"]["abi"] == "lp64d"
    assert {"zba", "zbb"}.issubset(set(profile["expectations"]["required_extensions"]))
    assert "v" in profile["expectations"]["disallowed_extensions"]


def test_load_builtin_profile_rva23_baseline() -> None:
    profile, source, err = load_profile("rva23-baseline")
    assert err is None
    assert source == "builtin:rva23-baseline"
    assert profile is not None
    assert profile["schema_version"] == "1.0"
    assert profile["expectations"]["elf_class"] == "ELF64"
    assert profile["expectations"]["abi"] == "lp64d"
    assert {"v", "zba", "zbb", "zbs"}.issubset(set(profile["expectations"]["required_extensions"]))
    assert "h" not in profile["expectations"]["required_extensions"]


def test_list_builtin_profile_details() -> None:
    from openrv.validation.loader import list_builtin_profile_details

    details = list_builtin_profile_details()
    names = [d["name"] for d in details]
    assert "orange-pi-rv2" in names
    assert "qemu-riscv64-virt" in names
    assert "banana-pi-f3" in names
    assert "visionfive2" in names
    assert "rva23-baseline" in names
    assert all(d["source"].startswith("builtin:") for d in details)
    assert all(d["description"] for d in details)


def test_load_custom_profile_json(tmp_path: Path) -> None:
    custom = tmp_path / "custom.json"
    custom.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "name": "custom-rv64",
                "expectations": {
                    "elf_class": "ELF64",
                    "abi": ["lp64", "lp64d"],
                    "required_extensions": ["i", "m"],
                },
            }
        ),
        encoding="utf-8",
    )
    profile, source, err = load_profile(str(custom))
    assert err is None
    assert profile is not None
    assert profile["name"] == "custom-rv64"
    assert source == str(custom)


def test_load_missing_profile() -> None:
    profile, source, err = load_profile("does-not-exist-profile")
    assert profile is None
    assert source is None
    assert err is not None
    assert err.code == "profile_not_found"
    assert err.hint is not None


def test_load_malformed_json_profile(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json", encoding="utf-8")
    profile, _, err = load_profile(str(bad))
    assert profile is None
    assert err is not None
    assert err.code == "invalid_profile"


def test_load_profile_rejects_unknown_expectation_key(tmp_path: Path) -> None:
    bad = tmp_path / "unknown_key.json"
    bad.write_text(
        json.dumps({"name": "bad", "expectations": {"bogus_key": True}}),
        encoding="utf-8",
    )
    profile, _, err = load_profile(str(bad))
    assert profile is None
    assert err is not None
    assert err.code == "invalid_profile"
    assert "bogus_key" in err.message
