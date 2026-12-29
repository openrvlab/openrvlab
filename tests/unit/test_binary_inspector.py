"""Unit tests for openrv.binary.inspector."""

from pathlib import Path

from openrv.binary.inspector import inspect_elf
from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_inspect_elf_rv64_fixture() -> None:
    env = inspect_elf(FIXTURES / "rv64gc.elf")
    assert env["schema_version"] == "1.0"
    assert env["command"] == "inspect"
    assert env["status"] == STATUS_SUCCESS
    data = env["data"]
    assert data["header"]["elf_class"] == "ELF64"
    assert data["header"]["endianness"] == "little"
    assert data["header"]["machine"] == "RISC-V"
    assert data["header"]["abi"] == "lp64d"
    assert data["file_size_bytes"] > 0
    assert data["size_summary"]["text_bytes"] > 0
    assert data["backend"]["readelf"]["name"]
    assert any(s["name"] == ".text" for s in data["sections"])
    assert len(data["segments"]) >= 1
    assert data["symbols"]["count"] is not None


def test_inspect_elf_relocations_in_object() -> None:
    env = inspect_elf(FIXTURES / "rv64gc.o")
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["relocations"]["count"] == 14


def test_inspect_elf_missing_tool() -> None:
    env = inspect_elf(FIXTURES / "rv64gc.elf", search_path="")
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "tool_not_found"


def test_inspect_elf_missing_file(tmp_path: Path) -> None:
    env = inspect_elf(tmp_path / "missing.elf")
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "file_not_found"


def test_inspect_elf_non_elf(tmp_path: Path) -> None:
    txt = tmp_path / "plain.txt"
    txt.write_text("hello world", encoding="utf-8")
    env = inspect_elf(txt)
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "not_an_elf"


def test_inspect_elf_extracts_producer_metadata() -> None:
    env = inspect_elf(FIXTURES / "rv64gc.elf")
    assert env["status"] == STATUS_SUCCESS
    producer = env["data"]["producer"]
    assert producer["source"] == "elf_comment_section"
    assert producer["present"] is True
    assert producer["compilers"]
    assert producer["compilers"][0]["name"] == "gcc"
    assert producer["compilers"][0]["version"] is not None


def test_inspect_elf_missing_comment_section_returns_absent(monkeypatch) -> None:
    from openrv.core.models import BackendTool
    from openrv.core.runner import CommandResult

    fake_readelf = BackendTool(role="readelf", name="readelf", path="/bin/readelf", flavor="gnu", version="2.46")
    called_comment = False

    def fake_discover(role, search_path=None):
        return fake_readelf

    def fake_run(args, timeout=30.0):
        nonlocal called_comment
        if "-p" in args and ".comment" in args:
            called_comment = True
            return CommandResult(command=list(args), returncode=0, stdout="", stderr="")
        if "-h" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout="  Class: ELF64\n  Data: little endian\n  Machine: RISC-V\n  Flags: 0x5\n",
                stderr="",
            )
        if "-S" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout="  [ 0] NULL 0000000000000000 000000 000000 00  0 0 0\n  [ 1] .text PROGBITS 0000000000010000 000100 000010 00 AX 0 0 4\n",
                stderr="",
            )
        return CommandResult(command=list(args), returncode=0, stdout="", stderr="")

    monkeypatch.setattr("openrv.binary.inspector.discover_tool", fake_discover)
    monkeypatch.setattr("openrv.binary.inspector.run_tool", fake_run)

    env = inspect_elf(FIXTURES / "rv64gc.elf")
    assert env["status"] == STATUS_SUCCESS
    assert called_comment is False
    assert env["data"]["producer"] == {
        "source": "elf_comment_section",
        "present": False,
        "raw_strings": [],
        "compilers": [],
    }
    assert env["data"]["dwarf_producer"]["status"] == "not_checked"
    assert env["data"]["dwarf_producer"]["producer_flags"] is None
    assert env["data"]["notes"]["present"] is False
    assert env["data"]["linker_hints"] == []


def test_inspect_elf_real_fixture_notes_and_no_dwarf() -> None:
    env = inspect_elf(FIXTURES / "rv64gc.elf")
    assert env["schema_version"] == "1.0"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["notes"]["present"] is True
    assert env["data"]["notes"]["build_id"] == "ea2f4eb9ecf4d4582909daa01fd534308681faa4"
    assert env["data"]["dwarf_producer"]["status"] == "not_checked"
    assert env["data"]["dwarf_producer"]["producer_flags"] is None


def test_inspect_elf_with_debug_info_and_linker_hint(monkeypatch) -> None:
    from openrv.core.models import BackendTool
    from openrv.core.runner import CommandResult

    fake_readelf = BackendTool(role="readelf", name="readelf", path="/bin/readelf", flavor="gnu", version="2.46")

    def fake_discover(role, search_path=None):
        return fake_readelf

    def fake_run(args, timeout=30.0):
        if "-h" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout="  Class: ELF64\n  Data: little endian\n  Machine: RISC-V\n  Flags: 0x5\n",
                stderr="",
            )
        if "-S" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout=(
                    "  [ 0] NULL 0000000000000000 000000 000000 00  0 0 0\n"
                    "  [ 1] .text PROGBITS 0000000000010000 000100 000010 00 AX 0 0 4\n"
                    "  [ 2] .comment PROGBITS 0000000000000000 000110 000020 01 MS 0 0 1\n"
                    "  [ 3] .note.ABI-tag NOTE 0000000000010130 000130 000020 00 A 0 0 4\n"
                    "  [ 4] .debug_info PROGBITS 0000000000000000 000150 000040 00  0 0 1\n"
                ),
                stderr="",
            )
        if "-p" in args and ".comment" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout="  [     0]  Ubuntu clang version 18.1.3\n  [    20]  Linker: LLD 18.1.3\n",
                stderr="",
            )
        if "-n" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout=(
                    "Displaying notes found in: .note.ABI-tag\n"
                    "  Owner Data size Description\n"
                    "  GNU 0x00000010 NT_GNU_ABI_TAG (ABI version tag)\n"
                    "    OS: Linux, ABI: 3.2.0\n"
                ),
                stderr="",
            )
        if "--debug-dump=info" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout="    <c> DW_AT_producer : Ubuntu clang version 18.1.3 -march=rv64gcv -mabi=lp64d -O2 -g\n",
                stderr="",
            )
        return CommandResult(command=list(args), returncode=0, stdout="", stderr="")

    monkeypatch.setattr("openrv.binary.inspector.discover_tool", fake_discover)
    monkeypatch.setattr("openrv.binary.inspector.run_tool", fake_run)

    env = inspect_elf(FIXTURES / "rv64gc.elf")
    assert env["schema_version"] == "1.0"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["dwarf_producer"]["status"] == "found"
    assert env["data"]["dwarf_producer"]["producer_flags"]["march"] == "rv64gcv"
    assert env["data"]["dwarf_producer"]["producer_flags"]["opt_level"] == "-O2"
    assert env["data"]["notes"]["abi_tag"] == {"os": "Linux", "abi": "3.2.0"}
    assert env["data"]["linker_hints"][0]["name"] == "ld.lld"
    assert env["data"]["linker_hints"][0]["version"] == "18.1.3"
