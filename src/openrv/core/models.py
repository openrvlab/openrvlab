"""Shared data models, constants, diagnostics, and JSON envelope builder."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from openrv import __version__

SCHEMA_VERSION = "1.0"
OPENRV_VERSION = __version__

EXIT_SUCCESS = 0
EXIT_VALIDATION_FAILED = 1
EXIT_ERROR = 2

STATUS_SUCCESS = "success"
STATUS_VALIDATION_FAILED = "validation_failed"
STATUS_ERROR = "error"

DiagnosticLevel = Literal["info", "warning", "error"]


@dataclass(frozen=True)
class Diagnostic:
    """Structured diagnostic message emitted alongside command output."""

    level: DiagnosticLevel
    code: str
    message: str
    hint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "level": self.level,
            "code": self.code,
            "message": self.message,
        }
        if self.hint is not None:
            payload["hint"] = self.hint
        return payload


@dataclass(frozen=True)
class BackendTool:
    """Discovered external binary-analysis utility and its version."""

    role: str
    name: str
    path: str
    flavor: Literal["gnu", "llvm"]
    version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "name": self.name,
            "path": self.path,
            "flavor": self.flavor,
            "version": self.version,
        }


@dataclass
class Envelope:
    """Public v1.0 JSON response envelope for structured commands."""

    command: str
    input_path: str | None
    status: str
    data: dict[str, Any] = field(default_factory=dict)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    schema_version: str = SCHEMA_VERSION
    openrv_version: str = OPENRV_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "openrv_version": self.openrv_version,
            "command": self.command,
            "input": {"path": self.input_path},
            "status": self.status,
            "data": self.data,
            "diagnostics": [d.to_dict() for d in self.diagnostics],
        }


def build_envelope(
    *,
    command: str,
    input_path: str | None,
    status: str,
    data: dict[str, Any] | None = None,
    diagnostics: list[Diagnostic] | None = None,
) -> dict[str, Any]:
    """Build the canonical v1.0 envelope dictionary."""
    return Envelope(
        command=command,
        input_path=input_path,
        status=status,
        data=data if data is not None else {},
        diagnostics=list(diagnostics) if diagnostics is not None else [],
    ).to_dict()
