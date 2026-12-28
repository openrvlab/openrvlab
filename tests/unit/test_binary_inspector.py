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
