"""Unit tests for openrv.core.models."""

from openrv.core.models import (
    EXIT_ERROR,
    EXIT_SUCCESS,
    EXIT_VALIDATION_FAILED,
    OPENRV_VERSION,
    SCHEMA_VERSION,
    STATUS_ERROR,
    STATUS_SUCCESS,
    STATUS_VALIDATION_FAILED,
    BackendTool,
    Diagnostic,
    build_envelope,
)


def test_version_and_exit_code_constants() -> None:
    assert SCHEMA_VERSION == "1.0"
    assert OPENRV_VERSION == "0.2.0"
    assert (EXIT_SUCCESS, EXIT_VALIDATION_FAILED, EXIT_ERROR) == (0, 1, 2)


def test_diagnostic_to_dict_omits_none_hint() -> None:
    d = Diagnostic(level="warning", code="missing_attr", message="No attributes found")
    assert d.to_dict() == {
        "level": "warning",
        "code": "missing_attr",
        "message": "No attributes found",
    }


def test_diagnostic_to_dict_includes_hint() -> None:
    d = Diagnostic(
        level="error",
        code="tool_not_found",
        message="readelf not found",
        hint="Install binutils-riscv64-linux-gnu",
    )
    assert d.to_dict()["hint"] == "Install binutils-riscv64-linux-gnu"


def test_backend_tool_to_dict() -> None:
    tool = BackendTool(
        role="readelf",
        name="riscv64-linux-gnu-readelf",
        path="/usr/bin/riscv64-linux-gnu-readelf",
        flavor="gnu",
        version="GNU readelf 2.46",
    )
    assert tool.to_dict() == {
        "role": "readelf",
        "name": "riscv64-linux-gnu-readelf",
        "path": "/usr/bin/riscv64-linux-gnu-readelf",
        "flavor": "gnu",
        "version": "GNU readelf 2.46",
    }


def test_build_envelope_structure() -> None:
    diag = Diagnostic(level="info", code="ok", message="done")
    env = build_envelope(
        command="inspect",
        input_path="prog.elf",
        status=STATUS_SUCCESS,
        data={"elf_class": "ELF64"},
        diagnostics=[diag],
    )
    assert env == {
        "schema_version": "1.0",
        "openrv_version": "0.2.0",
        "command": "inspect",
        "input": {"path": "prog.elf"},
        "status": STATUS_SUCCESS,
        "data": {"elf_class": "ELF64"},
        "diagnostics": [{"level": "info", "code": "ok", "message": "done"}],
    }


def test_build_envelope_defaults() -> None:
    env = build_envelope(command="isa", input_path="a.elf", status=STATUS_ERROR)
    assert env["data"] == {}
    assert env["diagnostics"] == []
    assert STATUS_VALIDATION_FAILED == "validation_failed"
