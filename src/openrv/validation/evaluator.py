"""Target profile rule evaluator producing pass/fail/unknown/not_checked checks."""

from __future__ import annotations

from typing import Any

VALIDATION_DISCLAIMER = (
    "A validation pass means the available checks found no conflict with the selected "
    "profile. It does not prove that the binary will execute on a physical CPU."
)


def _check(
    *,
    rule_id: str,
    category: str,
    description: str,
    status: str,
    expected: Any,
    actual: Any,
    evidence: str,
) -> dict[str, Any]:
    return {
        "id": rule_id,
        "category": category,
        "description": description,
        "status": status,
        "expected": expected,
        "actual": actual,
        "evidence": evidence,
    }


def evaluate_profile(
    profile: dict[str, Any],
    *,
    header: dict[str, Any] | None,
    declared_attributes: dict[str, Any] | None,
    observed_disassembly: dict[str, Any] | None,
    backends: dict[str, dict[str, Any] | None],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Evaluate target profile expectations against gathered static evidence.

    Returns ``(checks, summary)``.
    """
    expectations: dict[str, Any] = profile.get("expectations", {})
    checks: list[dict[str, Any]] = []

    # 1. Required external tools
    for tool_role in expectations.get("required_tools", []):
        tool_info = backends.get(tool_role)
        if tool_info is not None:
            checks.append(
                _check(
                    rule_id=f"tool.required.{tool_role}",
                    category="toolchain",
                    description=f"Required backend tool '{tool_role}' must be available.",
                    status="pass",
                    expected=tool_role,
                    actual=tool_info.get("name"),
                    evidence=f"Discovered {tool_info.get('name')} ({tool_info.get('version') or 'version unknown'}).",
                )
            )
        else:
            checks.append(
                _check(
                    rule_id=f"tool.required.{tool_role}",
                    category="toolchain",
                    description=f"Required backend tool '{tool_role}' must be available.",
                    status="fail",
                    expected=tool_role,
                    actual=None,
                    evidence=f"No compatible '{tool_role}' backend tool was discovered on PATH.",
                )
            )

    # 2. ELF header fields
    for field_key, rule_id, label in (
        ("elf_class", "elf.class", "ELF class"),
        ("machine", "elf.machine", "ELF machine architecture"),
        ("endianness", "elf.endianness", "ELF endianness"),
    ):
        if field_key not in expectations:
            continue
        expected_val = expectations[field_key]
        if header is None:
            checks.append(
                _check(
                    rule_id=rule_id,
                    category="elf_header",
                    description=f"Expected {label} '{expected_val}'.",
                    status="not_checked",
                    expected=expected_val,
                    actual=None,
                    evidence="ELF header could not be inspected.",
                )
            )
            continue
        actual_val = header.get(field_key)
        if actual_val is None or actual_val == "unknown":
            checks.append(
                _check(
                    rule_id=rule_id,
                    category="elf_header",
                    description=f"Expected {label} '{expected_val}'.",
                    status="unknown",
                    expected=expected_val,
                    actual=actual_val,
                    evidence=f"{label} could not be determined from ELF header.",
                )
            )
            continue
        matched = str(actual_val).lower() == str(expected_val).lower()
        checks.append(
            _check(
                rule_id=rule_id,
                category="elf_header",
                description=f"Expected {label} '{expected_val}'.",
                status="pass" if matched else "fail",
                expected=expected_val,
                actual=actual_val,
                evidence=f"ELF header reports {label} = '{actual_val}'.",
            )
        )

    # 3. ABI check (single value or list of allowed values)
    if "abi" in expectations:
        raw_expected = expectations["abi"]
        allowed_abis = [raw_expected] if isinstance(raw_expected, str) else list(raw_expected)
        allowed_low = {a.lower() for a in allowed_abis}
        if header is None:
            checks.append(
                _check(
                    rule_id="elf.abi",
                    category="abi",
                    description="ELF ABI must match target profile expectation.",
                    status="not_checked",
                    expected=raw_expected,
                    actual=None,
                    evidence="ELF header could not be inspected.",
                )
            )
        else:
            actual_abi = header.get("abi")
            if actual_abi is None or actual_abi == "unknown":
                checks.append(
                    _check(
                        rule_id="elf.abi",
                        category="abi",
                        description="ELF ABI must match target profile expectation.",
                        status="unknown",
                        expected=raw_expected,
                        actual=actual_abi,
                        evidence=(
                            f"ABI could not be determined from ELF flags ({header.get('flags_raw')})."
                        ),
                    )
                )
            else:
                matched = actual_abi.lower() in allowed_low
                checks.append(
                    _check(
                        rule_id="elf.abi",
                        category="abi",
                        description="ELF ABI must match target profile expectation.",
                        status="pass" if matched else "fail",
                        expected=raw_expected,
                        actual=actual_abi,
                        evidence=(
                            f"Derived ABI '{actual_abi}' from ELF class '{header.get('elf_class')}' "
                            f"and e_flags '{header.get('flags_raw')}'."
                        ),
                    )
                )

    # Helper for declared RISC-V architecture attributes
    attr_available = bool(declared_attributes and declared_attributes.get("available"))
    attr_present = bool(declared_attributes and declared_attributes.get("present"))
    parsed_arch = declared_attributes.get("parsed_arch") if declared_attributes else None
    arch_valid = bool(parsed_arch and parsed_arch.get("valid"))
    declared_ext_names = (
        {e.lower() for e in parsed_arch.get("extension_names", [])}
        if parsed_arch
        else set()
    )

    def _declared_unavailable_status_and_reason() -> tuple[str, str]:
        if not attr_available:
            return "not_checked", "RISC-V architecture attributes could not be read (backend unavailable)."
        if not attr_present:
            return "unknown", "ELF does not contain a .riscv.attributes section."
        if not arch_valid:
            errs = "; ".join(parsed_arch.get("errors", [])) if parsed_arch else "missing arch tag"
            return "unknown", f"Declared Tag_RISCV_arch attribute could not be parsed cleanly: {errs}"
        return "ok", ""

    # 4. Required base ISA
    if "required_base_isa" in expectations:
        expected_base = expectations["required_base_isa"].lower()
        status_hint, reason = _declared_unavailable_status_and_reason()
        if status_hint != "ok":
            checks.append(
                _check(
                    rule_id="isa.base",
                    category="declared_isa",
                    description=f"Declared base ISA must be '{expected_base}'.",
                    status=status_hint,
                    expected=expected_base,
                    actual=None,
                    evidence=reason,
                )
            )
        else:
            actual_base = (parsed_arch or {}).get("base_isa")
            matched = actual_base is not None and actual_base.lower() == expected_base
            checks.append(
                _check(
                    rule_id="isa.base",
                    category="declared_isa",
                    description=f"Declared base ISA must be '{expected_base}'.",
                    status="pass" if matched else "fail",
                    expected=expected_base,
                    actual=actual_base,
                    evidence=f"Tag_RISCV_arch '{parsed_arch.get('raw')}' declares base ISA '{actual_base}'.",
                )
            )

    # 5. Required declared extensions
    for ext in expectations.get("required_extensions", []):
        ext_low = ext.lower()
        status_hint, reason = _declared_unavailable_status_and_reason()
        if status_hint != "ok":
            checks.append(
                _check(
                    rule_id=f"ext.required.{ext_low}",
                    category="declared_isa",
                    description=f"Extension '{ext_low}' must be declared in ELF attributes.",
                    status=status_hint,
                    expected=f"present:{ext_low}",
                    actual=None,
                    evidence=reason,
                )
            )
            continue
        present = ext_low in declared_ext_names
        checks.append(
            _check(
                rule_id=f"ext.required.{ext_low}",
                category="declared_isa",
                description=f"Extension '{ext_low}' must be declared in ELF attributes.",
                status="pass" if present else "fail",
                expected=f"present:{ext_low}",
                actual="present" if present else "absent",
                evidence=(
                    f"Extension '{ext_low}' {'found' if present else 'not found'} in "
                    f"declared Tag_RISCV_arch '{parsed_arch.get('raw')}'."
                ),
            )
        )

    # 6. Disallowed declared extensions
    for ext in expectations.get("disallowed_extensions", []):
        ext_low = ext.lower()
        status_hint, reason = _declared_unavailable_status_and_reason()
        if status_hint != "ok":
            checks.append(
                _check(
                    rule_id=f"ext.disallowed.{ext_low}",
                    category="declared_isa",
                    description=f"Extension '{ext_low}' must not be declared in ELF attributes.",
                    status=status_hint,
                    expected=f"absent:{ext_low}",
                    actual=None,
                    evidence=reason,
                )
            )
            continue
        present = ext_low in declared_ext_names
        checks.append(
            _check(
                rule_id=f"ext.disallowed.{ext_low}",
                category="declared_isa",
                description=f"Extension '{ext_low}' must not be declared in ELF attributes.",
                status="fail" if present else "pass",
                expected=f"absent:{ext_low}",
                actual="present" if present else "absent",
                evidence=(
                    f"Extension '{ext_low}' {'found (disallowed)' if present else 'absent'} in "
                    f"declared Tag_RISCV_arch '{parsed_arch.get('raw')}'."
                ),
            )
        )

    # 7. Disallowed extensions observed in static disassembly
    obs_available = bool(observed_disassembly and observed_disassembly.get("available"))
    obs_names = (
        {e.lower() for e in observed_disassembly.get("inferred_extension_names", [])}
        if obs_available
        else set()
    )
    obs_total = observed_disassembly.get("total_decoded_instructions") if obs_available else None
    obs_anomalies = observed_disassembly.get("decode_anomaly_count", 0) if obs_available else 0
    for ext in expectations.get("disallowed_observed_extensions", []):
        ext_low = ext.lower()
        if not obs_available:
            checks.append(
                _check(
                    rule_id=f"ext.disallowed_observed.{ext_low}",
                    category="observed_disassembly",
                    description=(
                        f"Instructions associated with '{ext_low}' must not appear in static disassembly."
                    ),
                    status="not_checked",
                    expected=f"not_observed:{ext_low}",
                    actual=None,
                    evidence="Static disassembly was unavailable.",
                )
            )
            continue
        if obs_total == 0:
            checks.append(
                _check(
                    rule_id=f"ext.disallowed_observed.{ext_low}",
                    category="observed_disassembly",
                    description=(
                        f"Instructions associated with '{ext_low}' must not appear in static disassembly."
                    ),
                    status="unknown",
                    expected=f"not_observed:{ext_low}",
                    actual=None,
                    evidence="Disassembly decoded zero instructions; cannot rule out usage.",
                )
            )
            continue
        observed = ext_low in obs_names
        # A positive observation proves a conflict, even with incomplete decoding.
        # An absence of hints is inconclusive if any instruction failed to decode.
        if not observed and obs_anomalies:
            checks.append(
                _check(
                    rule_id=f"ext.disallowed_observed.{ext_low}",
                    category="observed_disassembly",
                    description=(
                        f"Instructions associated with '{ext_low}' must not appear in static disassembly."
                    ),
                    status="unknown",
                    expected=f"not_observed:{ext_low}",
                    actual=None,
                    evidence=(
                        f"Static disassembly decoded {obs_total} instructions but encountered "
                        f"{obs_anomalies} decode anomalies; cannot rule out usage of '{ext_low}'."
                    ),
                )
            )
            continue
        checks.append(
            _check(
                rule_id=f"ext.disallowed_observed.{ext_low}",
                category="observed_disassembly",
                description=(
                    f"Instructions associated with '{ext_low}' must not appear in static disassembly."
                ),
                status="fail" if observed else "pass",
                expected=f"not_observed:{ext_low}",
                actual="observed" if observed else "not_observed",
                evidence=(
                    f"Static disassembly ({obs_total} decoded instructions) "
                    f"{'contained' if observed else 'did not contain'} mnemonic hints for '{ext_low}'."
                ),
            )
        )

    summary = {
        "total": len(checks),
        "pass": sum(1 for c in checks if c["status"] == "pass"),
        "fail": sum(1 for c in checks if c["status"] == "fail"),
        "unknown": sum(1 for c in checks if c["status"] == "unknown"),
        "not_checked": sum(1 for c in checks if c["status"] == "not_checked"),
    }
    return checks, summary
