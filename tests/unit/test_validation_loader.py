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
