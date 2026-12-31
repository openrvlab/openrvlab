"""Orchestrator for `rvkit validate` against built-in or custom target profiles."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openrv.binary.parser import parse_readelf_header
from openrv.core.elf_check import validate_elf_file
from openrv.core.models import (
    STATUS_ERROR,
    STATUS_SUCCESS,
    STATUS_VALIDATION_FAILED,
    Diagnostic,
    build_envelope,
)
from openrv.core.runner import run_tool
from openrv.core.tools import discover_tool, missing_tool_diagnostic
from openrv.isa.attributes import parse_readelf_arch_attributes
from openrv.isa.disassembly import parse_disassembly
from openrv.validation.evaluator import VALIDATION_DISCLAIMER, evaluate_profile
from openrv.validation.loader import load_profile


def collect_validation_evidence(
    path: str | Path,
    *,
    search_path: str | None = None,
    timeout: float = 30.0,
) -> tuple[dict[str, Any] | None, list[Diagnostic], Diagnostic | None]:
    """Collect ELF header, declared attributes, disassembly, and backend info once.

    Reused by ``validate_elf()`` and the multi-board ``rvkit validate -i`` TUI
    so evaluating all built-in profiles does not spawn ``readelf``/``objdump`` 26 times.
    Returns ``(evidence, warnings, fatal_error_diagnostic)``.
    """
    elf_path = Path(path)
    diagnostics: list[Diagnostic] = []

    preview, err_diag = validate_elf_file(elf_path)
    if err_diag is not None or preview is None:
        return None, diagnostics, err_diag

    readelf = discover_tool("readelf", search_path=search_path)
    objdump = discover_tool("objdump", search_path=search_path)

    if readelf is None and objdump is None:
        return (
            {
                "backend": {"readelf": None, "objdump": None},
                "header": None,
                "declared_attributes": None,
                "observed_disassembly": None,
            },
            [missing_tool_diagnostic("readelf"), missing_tool_diagnostic("objdump")],
            missing_tool_diagnostic("readelf"),
        )

    header: dict[str, Any] | None = None
    declared_attributes: dict[str, Any] | None = {
        "available": False,
        "present": None,
        "parsed_arch": None,
    }
    resolved_path = str(elf_path.resolve())
    if readelf is None:
        missing = missing_tool_diagnostic("readelf")
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="readelf_not_found",
                message=missing.message,
                hint=missing.hint,
            )
        )
    else:
        hdr_res = run_tool([readelf.path, "-h", resolved_path], timeout=timeout)
        if hdr_res.ok:
            header = parse_readelf_header(hdr_res.stdout)
        else:
            err = Diagnostic(
                level="error",
                code="backend_error",
                message=f"'{readelf.name} -h' failed: {hdr_res.error or hdr_res.stderr.strip()}",
            )
            return (
                {
                    "backend": {
                        "readelf": readelf.to_dict(),
                        "objdump": objdump.to_dict() if objdump else None,
                    },
                    "header": None,
                    "declared_attributes": None,
                    "observed_disassembly": None,
                },
                [err],
                err,
            )

        attr_res = run_tool([readelf.path, "-A", resolved_path], timeout=timeout)
        if attr_res.ok:
            parsed_attrs = parse_readelf_arch_attributes(attr_res.stdout)
            declared_attributes = {"available": True, **parsed_attrs}
            if not parsed_attrs["present"]:
                diagnostics.append(
                    Diagnostic(
                        level="warning",
                        code="missing_riscv_attributes",
                        message="No .riscv.attributes section found; attribute-based rules are marked unknown.",
                    )
                )
        else:
            diagnostics.append(
                Diagnostic(
                    level="warning",
                    code="arch_attributes_unavailable",
                    message=f"'{readelf.name} -A' failed; attribute-based rules could not be checked.",
                )
            )

    observed_disassembly: dict[str, Any] | None = {"available": False}
    if objdump is None:
        missing = missing_tool_diagnostic("objdump")
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="objdump_not_found",
                message=missing.message,
                hint=missing.hint,
            )
        )
    else:
        dis_res = run_tool([objdump.path, "-d", resolved_path], timeout=timeout)
        if dis_res.ok:
            observed_disassembly = {"available": True, **parse_disassembly(dis_res.stdout)}
        else:
            diagnostics.append(
                Diagnostic(
                    level="warning",
                    code="disassembly_unavailable",
                    message=f"'{objdump.name} -d' failed; disassembly-based rules could not be checked.",
                )
            )

    backends_dict = {
        "readelf": readelf.to_dict() if readelf is not None else None,
        "objdump": objdump.to_dict() if objdump is not None else None,
    }
    return (
        {
            "backend": backends_dict,
            "header": header,
            "declared_attributes": declared_attributes,
            "observed_disassembly": observed_disassembly,
        },
        diagnostics,
        None,
    )


def validate_elf(
    path: str | Path,
    profile_ref: str,
    *,
    search_path: str | None = None,
    timeout: float = 30.0,
    strict: bool = False,
) -> dict[str, Any]:
    """Validate an ELF binary against a built-in or custom JSON target profile."""
    input_str = str(path)
    profile, profile_source, profile_err = load_profile(profile_ref)
    if profile_err is not None or profile is None:
        return build_envelope(
            command="validate",
            input_path=input_str,
            status=STATUS_ERROR,
            data={"profile": {"requested": profile_ref, "source": profile_source}},
            diagnostics=[profile_err] if profile_err is not None else [],
        )

    evidence, diagnostics, fatal_err = collect_validation_evidence(
        path, search_path=search_path, timeout=timeout
    )
    if fatal_err is not None or evidence is None:
        data_err: dict[str, Any] = {"profile": {"name": profile["name"], "source": profile_source}}
        if evidence is not None and "backend" in evidence:
            data_err["backend"] = evidence["backend"]
        return build_envelope(
            command="validate",
            input_path=input_str,
            status=STATUS_ERROR,
            data=data_err,
            diagnostics=diagnostics if diagnostics else ([fatal_err] if fatal_err is not None else []),
        )

    backends_dict = evidence["backend"]
    checks, summary = evaluate_profile(
        profile,
        header=evidence["header"],
        declared_attributes=evidence["declared_attributes"],
        observed_disassembly=evidence["observed_disassembly"],
        backends=backends_dict,
    )

    incomplete_count = summary["unknown"] + summary["not_checked"]
    if incomplete_count > 0:
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="incomplete_validation",
                message=(
                    f"{summary['unknown']} check(s) returned 'unknown' and "
                    f"{summary['not_checked']} check(s) returned 'not_checked'."
                ),
            )
        )

    strict_failed = strict and summary["fail"] == 0 and incomplete_count > 0
    if strict_failed:
        diagnostics.append(
            Diagnostic(
                level="error",
                code="strict_validation_failed",
                message=(
                    "Strict mode failed validation due to "
                    f"{summary['unknown']} 'unknown' and {summary['not_checked']} 'not_checked' check(s)."
                ),
                hint="Resolve incomplete evidence or re-run without --strict to allow unknown/not_checked checks.",
            )
        )

    failed = summary["fail"] > 0 or strict_failed
    status = STATUS_VALIDATION_FAILED if failed else STATUS_SUCCESS

    data: dict[str, Any] = {
        "backend": backends_dict,
        "profile": {
            "name": profile["name"],
            "description": profile.get("description"),
            "source": profile_source,
            "schema_version": profile.get("schema_version"),
        },
        "strict": strict,
        "result": "fail" if failed else "pass",
        "summary": summary,
        "checks": checks,
        "disclaimer": VALIDATION_DISCLAIMER,
    }

    return build_envelope(
        command="validate",
        input_path=input_str,
        status=status,
        data=data,
        diagnostics=diagnostics,
    )
