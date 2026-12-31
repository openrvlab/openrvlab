"""Unit tests for openrv.validation.loader."""

import json
from pathlib import Path

from openrv.validation.loader import list_builtin_profiles, load_profile


def test_list_builtin_profiles() -> None:
    profiles = list_builtin_profiles()
    expected = {
        "banana-pi-f3",
        "canmv-k230",
        "ch32v003",
        "ch32v307",
        "esp32-c3",
        "esp32-c6",
        "esp32-p4",
        "hifive-premier-p550",
        "licheepi-4a",
        "milkv-duo",
        "milkv-jupiter",
        "milkv-jupiter2",
        "milkv-mars",
        "milkv-megrez",
        "milkv-meles",
        "milkv-pioneer",
        "orange-pi-rv2",
        "qemu-riscv64-virt",
        "rp2350-rv32",
        "rv32imac",
        "rv64gc",
        "rv64gc_zba_zbb",
        "rv64gcv",
        "rva23-baseline",
        "visionfive2",
        "xiao-ch32x035",
    }
    assert expected == set(profiles)
    assert len(profiles) == 26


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


def test_load_all_new_released_board_profiles() -> None:
    specs = {
        "milkv-jupiter2": ("ELF64", "lp64d", {"v", "h", "zba", "zbb", "zbs"}, set()),
        "milkv-jupiter": ("ELF64", "lp64d", {"v", "zba", "zbb", "zbs"}, set()),
        "hifive-premier-p550": ("ELF64", "lp64d", {"zba", "zbb"}, {"v"}),
        "milkv-mars": ("ELF64", "lp64d", {"zba", "zbb"}, {"v"}),
        "licheepi-4a": ("ELF64", "lp64d", {"i", "m", "a", "f", "d", "c"}, {"v"}),
        "milkv-pioneer": ("ELF64", "lp64d", {"i", "m", "a", "f", "d", "c"}, {"v"}),
        "canmv-k230": ("ELF64", "lp64d", {"i", "m", "a", "f", "d", "c", "v"}, set()),
        "esp32-c6": ("ELF32", "ilp32", {"i", "m", "a", "c"}, {"f", "d", "v"}),
        "rp2350-rv32": (
            "ELF32",
            "ilp32",
            {"i", "m", "a", "c", "zba", "zbb", "zbs", "zbkb", "zcb"},
            {"f", "d", "v"},
        ),
    }
    for name, (elf_class, abi, req_sub, dis_sub) in specs.items():
        profile, source, err = load_profile(name)
        assert err is None, f"{name} failed schema validation: {err}"
        assert source == f"builtin:{name}"
        assert profile is not None
        assert profile["schema_version"] == "1.0"
        assert profile["name"] == name
        assert "provisional" in (profile.get("description") or "").lower()
        exp = profile["expectations"]
        assert exp["elf_class"] == elf_class
        assert exp["machine"] == "RISC-V"
        assert exp["endianness"] == "little"
        assert exp["abi"] == abi
        assert req_sub.issubset(set(exp["required_extensions"]))
        assert dis_sub.issubset(set(exp.get("disallowed_extensions") or []))


def test_load_additional_provisional_board_profiles() -> None:
    specs = {
        "milkv-megrez": ("ELF64", "lp64d", "rv64i", {"i", "m", "a", "f", "d", "c", "zba", "zbb"}, {"v"}),
        "milkv-meles": ("ELF64", "lp64d", "rv64i", {"i", "m", "a", "f", "d", "c"}, {"v"}),
        "milkv-duo": ("ELF64", "lp64d", "rv64i", {"i", "m", "a", "f", "d", "c"}, {"v"}),
        "esp32-p4": ("ELF32", "ilp32f", "rv32i", {"i", "m", "a", "f", "c"}, {"d", "v"}),
        "esp32-c3": ("ELF32", "ilp32", "rv32i", {"i", "m", "c"}, {"a", "f", "d", "v"}),
        "ch32v003": ("ELF32", "ilp32e", "rv32e", {"e", "c"}, {"m", "a", "f", "d", "v"}),
        "ch32v307": ("ELF32", "ilp32f", "rv32i", {"i", "m", "a", "f", "c"}, {"d", "v"}),
        "xiao-ch32x035": ("ELF32", "ilp32", "rv32i", {"i", "m", "a", "c"}, {"f", "d", "v"}),
    }
    for name, (elf_class, abi, base_isa, req_sub, dis_sub) in specs.items():
        profile, source, err = load_profile(name)
        assert err is None, f"{name} failed schema validation: {err}"
        assert source == f"builtin:{name}"
        assert profile is not None
        assert profile["schema_version"] == "1.0"
        assert profile["status"] == "provisional"
        assert profile["name"] == name
        exp = profile["expectations"]
        assert exp["elf_class"] == elf_class
        assert exp["machine"] == "RISC-V"
        assert exp["endianness"] == "little"
        assert exp["abi"] == abi
        assert exp["required_base_isa"] == base_isa
        assert req_sub.issubset(set(exp["required_extensions"]))
        assert dis_sub.issubset(set(exp.get("disallowed_extensions") or []))


def test_list_builtin_profile_details() -> None:
    from openrv.validation.loader import list_builtin_profile_details

    details = list_builtin_profile_details()
    names = [d["name"] for d in details]
    assert len(names) == 26
    for expected in (
        "orange-pi-rv2",
        "qemu-riscv64-virt",
        "banana-pi-f3",
        "visionfive2",
        "rva23-baseline",
        "milkv-jupiter2",
        "milkv-jupiter",
        "hifive-premier-p550",
        "milkv-mars",
        "licheepi-4a",
        "milkv-pioneer",
        "canmv-k230",
        "esp32-c6",
        "rp2350-rv32",
        "milkv-megrez",
        "milkv-meles",
        "milkv-duo",
        "esp32-p4",
        "esp32-c3",
        "ch32v003",
        "ch32v307",
        "xiao-ch32x035",
    ):
        assert expected in names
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
