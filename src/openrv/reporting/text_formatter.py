"""Human-readable terminal formatters for OpenRV Lab reports."""

from __future__ import annotations

from typing import Any


def _fmt(value: Any) -> str:
    return "unknown" if value is None else str(value)


def _format_diagnostics(diagnostics: list[dict[str, Any]]) -> list[str]:
    if not diagnostics:
        return []
    lines = ["", "Diagnostics:"]
    for diag in diagnostics:
        level = str(diag.get("level", "info")).upper()
        code = diag.get("code", "")
        message = diag.get("message", "")
        lines.append(f"  [{level}] {code}: {message}")
        hint = diag.get("hint")
        if hint:
            lines.append(f"    Hint: {hint}")
    return lines


def _format_backend_lines(backend: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for role, info in backend.items():
        if info is None:
            lines.append(f"  {role}: unavailable")
        else:
            version = info.get("version") or "version unknown"
            lines.append(f"  {role}: {info.get('name')} ({version})")
    return lines


def format_inspect_text(envelope: dict[str, Any]) -> str:
    data = envelope.get("data", {})
    lines = [
        f"OpenRV Lab {envelope.get('openrv_version')} — inspect",
        f"File: {envelope.get('input', {}).get('path')}",
        f"Status: {envelope.get('status')}",
    ]

    if envelope.get("status") == "error" and "header" not in data:
        lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
        return "\n".join(lines)

    header = data.get("header", {})
    sizes = data.get("size_summary", {})
    backend = data.get("backend", {})

    lines.extend(
        [
            "",
            "Backend:",
            *_format_backend_lines(backend),
            "",
            "ELF Header:",
            f"  Class:        {_fmt(header.get('elf_class'))}",
            f"  Endianness:   {_fmt(header.get('endianness'))}",
            f"  Machine:      {_fmt(header.get('machine'))}",
            f"  Type:         {_fmt(header.get('elf_type'))}",
            f"  OS/ABI:       {_fmt(header.get('os_abi'))}",
            f"  ABI:          {_fmt(header.get('abi'))}",
            f"  Float ABI:    {_fmt(header.get('float_abi'))}",
            f"  Entry point:  {_fmt(header.get('entry_point'))}",
            f"  Flags:        {_fmt(header.get('flags_raw'))}",
            "",
            "Size Summary (bytes):",
            f"  File size:    {_fmt(sizes.get('file_size_bytes'))}",
            f"  .text (exec): {_fmt(sizes.get('text_bytes'))}",
            f"  .rodata:      {_fmt(sizes.get('rodata_bytes'))}",
            f"  .data:        {_fmt(sizes.get('data_bytes'))}",
            f"  .bss:         {_fmt(sizes.get('bss_bytes'))}",
            f"  Total alloc:  {_fmt(sizes.get('alloc_bytes'))}",
            f"  Sections:     {_fmt(sizes.get('section_count'))}",
        ]
    )

    sections = data.get("sections", [])
    if sections:
        lines.extend(["", "Sections:"])
        lines.append(f"  {'Idx':>3}  {'Name':<22} {'Type':<16} {'Size':>10}  {'Flags'}")
        for sec in sections:
            name = sec["name"] or "(null)"
            lines.append(
                f"  {sec['index']:>3}  {name:<22} {sec['type']:<16} "
                f"{sec['size']:>10}  {sec['flags']}"
            )

    segments = data.get("segments", [])
    if segments:
        lines.extend(["", f"Program Headers ({len(segments)}):"])
        for seg in segments:
            lines.append(
                f"  {seg['type']:<14} off=0x{seg['offset']:x} "
                f"vaddr=0x{seg['virt_addr']:x} filesz={seg['file_size']} "
                f"memsz={seg['mem_size']} flg={seg['flags']}"
            )

    sym_info = data.get("symbols", {})
    rel_info = data.get("relocations", {})
    lines.extend(
        [
            "",
            "Counts:",
            f"  Symbols:      {_fmt(sym_info.get('count'))}",
            f"  Relocations:  {_fmt(rel_info.get('count'))}",
        ]
    )

    producer = data.get("producer") or {}
    if producer.get("present"):
        raw_list = producer.get("raw_strings") or []
        if raw_list:
            lines.extend(["", "Producer (.comment):"])
            for entry in raw_list:
                lines.append(f"  {entry}")

    lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
    return "\n".join(lines)


def format_isa_text(envelope: dict[str, Any]) -> str:
    data = envelope.get("data", {})
    lines = [
        f"OpenRV Lab {envelope.get('openrv_version')} — isa",
        f"File: {envelope.get('input', {}).get('path')}",
        f"Status: {envelope.get('status')}",
    ]

    if envelope.get("status") == "error" and "declared_attributes" not in data:
        lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
        return "\n".join(lines)

    backend = data.get("backend", {})
    declared = data.get("declared_attributes", {})
    observed = data.get("observed_disassembly", {})

    lines.extend(["", "Backend:", *_format_backend_lines(backend)])

    lines.extend(["", "A. Declared ELF RISC-V Architecture Attributes (metadata only):"])
    if not declared.get("available"):
        lines.append("  Status: unavailable (readelf backend missing or failed)")
    elif not declared.get("present"):
        lines.append("  Status: no .riscv.attributes section present")
    else:
        lines.append(f"  Raw Tag_RISCV_arch: {_fmt(declared.get('arch_raw'))}")
        lines.append(f"  Stack alignment:    {_fmt(declared.get('stack_align_bytes'))} bytes")
        parsed = declared.get("parsed_arch") or {}
        lines.append(f"  Base ISA:           {_fmt(parsed.get('base_isa'))}")
        lines.append(f"  Parse valid:        {parsed.get('valid')}")
        exts = parsed.get("extension_names") or []
        lines.append(f"  Declared exts:      {', '.join(exts) if exts else 'none'}")
        vec_attr = declared.get("vector_attributes") or {}
        if vec_attr.get("declared_vector_present"):
            parts: list[str] = []
            if vec_attr.get("has_v_extension"):
                ver = vec_attr.get("v_version")
                parts.append(f"v {ver}" if ver else "v")
            if vec_attr.get("zve_extensions"):
                parts.append("zve=" + ",".join(vec_attr["zve_extensions"]))
            if vec_attr.get("zvl_extensions"):
                parts.append("zvl=" + ",".join(vec_attr["zvl_extensions"]))
            if vec_attr.get("min_vlen_bits") is not None:
                parts.append(f"min_vlen={vec_attr['min_vlen_bits']}b")
            if vec_attr.get("other_vector_extensions"):
                parts.append("other=" + ",".join(vec_attr["other_vector_extensions"]))
            lines.append(f"  RVV declared:       {'; '.join(parts)}")

    lines.extend(["", "B. Statically Observed Disassembly Usage (not a runtime trace):"])
    if not observed.get("available"):
        lines.append("  Status: unavailable (objdump backend missing or failed)")
    else:
        lines.append(f"  Decoded insns:      {_fmt(observed.get('total_decoded_instructions'))}")
        lines.append(f"  Unique mnemonics:   {_fmt(observed.get('unique_mnemonic_count'))}")
        lines.append(f"  16-bit compressed:  {_fmt(observed.get('compressed_16bit_count'))}")
        lines.append(f"  32-bit standard:    {_fmt(observed.get('uncompressed_32bit_count'))}")
        lines.append(f"  Decode anomalies:   {_fmt(observed.get('decode_anomaly_count'))}")
        hints = observed.get("inferred_extension_hints") or []
        if hints:
            hint_str = ", ".join(
                f"{h['extension']} ({h['observed_instruction_count']})" for h in hints
            )
            lines.append(f"  Inferred hints:     {hint_str}")
        else:
            lines.append("  Inferred hints:     none")
        mnemonics = observed.get("mnemonics") or []
        if mnemonics:
            top = mnemonics[:12]
            top_str = ", ".join(f"{m['mnemonic']}:{m['count']}" for m in top)
            suffix = f" (+{len(mnemonics) - 12} more)" if len(mnemonics) > 12 else ""
            lines.append(f"  Top mnemonics:      {top_str}{suffix}")
        vec_obs = observed.get("vector_summary") or {}
        total_vec = int(vec_obs.get("total_vector_instructions") or 0)
        if total_vec > 0:
            by_class = vec_obs.get("by_class") or {}
            cls_str = ", ".join(f"{k}:{v}" for k, v in by_class.items())
            lines.append(f"  RVV observed:       {total_vec} insns ({cls_str})")
            vec_mnems = vec_obs.get("mnemonics") or []
            if vec_mnems:
                vm_str = ", ".join(f"{m['mnemonic']}:{m['count']}" for m in vec_mnems[:10])
                lines.append(f"  RVV mnemonics:      {vm_str}")

    limitations = data.get("limitations") or []
    if limitations:
        lines.extend(["", "Limitations:"])
        for item in limitations:
            lines.append(f"  - {item}")

    lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
    return "\n".join(lines)


def format_validate_text(envelope: dict[str, Any]) -> str:
    data = envelope.get("data", {})
    lines = [
        f"OpenRV Lab {envelope.get('openrv_version')} — validate",
        f"File: {envelope.get('input', {}).get('path')}",
        f"Status: {envelope.get('status')}",
    ]

    profile = data.get("profile", {})
    if profile:
        lines.append(
            f"Profile: {profile.get('name') or profile.get('requested')} "
            f"({profile.get('source') or 'unknown source'})"
        )

    if envelope.get("status") == "error" and "checks" not in data:
        lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
        return "\n".join(lines)

    backend = data.get("backend", {})
    summary = data.get("summary", {})
    checks = data.get("checks", [])

    lines.extend(
        [
            "",
            "Backend:",
            *_format_backend_lines(backend),
            "",
            f"Result: {str(data.get('result', 'unknown')).upper()} "
            f"({summary.get('pass', 0)} pass, {summary.get('fail', 0)} fail, "
            f"{summary.get('unknown', 0)} unknown, {summary.get('not_checked', 0)} not_checked)",
            "",
            "Checks:",
        ]
    )

    for check in checks:
        status_label = str(check["status"]).upper()
        lines.append(f"  [{status_label:<11}] {check['id']}: {check['evidence']}")

    disclaimer = data.get("disclaimer")
    if disclaimer:
        lines.extend(["", f"Note: {disclaimer}"])

    lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
    return "\n".join(lines)


def format_text(envelope: dict[str, Any]) -> str:
    """Dispatch terminal formatting based on envelope command name."""
    command = envelope.get("command")
    if command == "inspect":
        return format_inspect_text(envelope)
    if command == "isa":
        return format_isa_text(envelope)
    if command == "validate":
        return format_validate_text(envelope)
    lines = [
        f"OpenRV Lab {envelope.get('openrv_version')} — {command}",
        f"File: {envelope.get('input', {}).get('path')}",
        f"Status: {envelope.get('status')}",
    ]
    lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
    return "\n".join(lines)
