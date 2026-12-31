"""Human-readable terminal formatters for OpenRV Lab reports."""

from __future__ import annotations

import re
from typing import Any

_TAG_ARCH_RE = re.compile(r"Tag_RISCV_arch '([^']+)'")


def _fmt(value: Any) -> str:
    return "unknown" if value is None else str(value)


def _fmt_ms(value: Any) -> str:
    if isinstance(value, (int, float)):
        return f"{value:.2f}"
    return _fmt(value)


def _fmt_metrics(metrics: Any) -> str:
    if not isinstance(metrics, dict) or not metrics:
        return "none"
    return ", ".join(f"{k}={_fmt(v)}" for k, v in metrics.items())


def _source_gloss(source: Any) -> str:
    if source == "static_disassembly":
        return "instructions present in binary"
    if source == "dynamic_emulated":
        return "QEMU trace counts, not silicon cycles"
    if source == "dynamic_native":
        return "hardware perf counters"
    return "source"


def _fmt_delta_unit(entry: dict[str, Any], unit: str = "", *, decimals: int | None = None) -> str:
    b = entry.get("baseline")
    c = entry.get("candidate")
    d = entry.get("delta")
    if decimals is not None:
        b_str = f"{b:.{decimals}f}" if isinstance(b, (int, float)) else _fmt(b)
        c_str = f"{c:.{decimals}f}" if isinstance(c, (int, float)) else _fmt(c)
        d_str = f"{'+' if d > 0 else ''}{d:.{decimals}f}" if isinstance(d, (int, float)) else None
    else:
        b_str = _fmt(b)
        c_str = _fmt(c)
        d_str = f"{'+' if d > 0 else ''}{d}" if d is not None else None
    suffix = f" {unit}" if unit else ""
    if d_str is None:
        if b is None and c is None:
            return "n/a"
        return f"{b_str}{suffix} -> {c_str}{suffix}"
    return f"{b_str} -> {c_str} ({d_str}){suffix}"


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

    linker_hints = data.get("linker_hints") or []
    if linker_hints:
        lines.extend(["", "Linker Hints:"])
        for hint in linker_hints:
            ver = f" {hint['version']}" if hint.get("version") else ""
            lines.append(f"  {hint.get('name')}{ver} ({hint.get('source')})")

    dwarf_producer = data.get("dwarf_producer")
    if isinstance(dwarf_producer, dict):
        lines.extend(["", "DWARF Producer (DW_AT_producer):"])
        if dwarf_producer.get("present"):
            for entry in dwarf_producer.get("producers") or []:
                lines.append(f"  {entry}")
            flags = dwarf_producer.get("producer_flags") or {}
            parts = []
            for key in ("march", "mabi", "mcpu", "opt_level"):
                if flags.get(key):
                    parts.append(f"{key}={flags[key]}")
            if flags.get("vectorize_flags"):
                parts.append("vectorize=" + ",".join(flags["vectorize_flags"]))
            if parts:
                lines.append(f"  Parsed flags: {', '.join(parts)}")
        else:
            status = dwarf_producer.get("status", "not_checked")
            if status == "not_checked":
                lines.append(
                    "  Status: not_checked — no DWARF debug info found "
                    "(recompile with -g to capture compiler flags)"
                )
            else:
                lines.append(f"  Status: {status}")

    notes = data.get("notes") or {}
    if notes.get("present"):
        lines.extend(["", "ELF Notes:"])
        if notes.get("build_id"):
            lines.append(f"  Build ID: {notes['build_id']}")
        abi_tag = notes.get("abi_tag")
        if isinstance(abi_tag, dict):
            lines.append(f"  ABI Tag:  OS={abi_tag.get('os')}, ABI={abi_tag.get('abi')}")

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
        vendor_vec = vec_attr.get("vendor_vector_extensions") or []
        if vendor_vec:
            label = (
                "draft RVV 0.7.1, NOT RVV 1.0"
                if vec_attr.get("draft_rvv_0p7_detected")
                else "vendor/non-standard, NOT RVV 1.0"
            )
            lines.append(f"  Vendor vector exts: {', '.join(vendor_vec)} ({label})")

    lines.extend(["", "B. Statically Observed Disassembly Usage (not a runtime trace):"])
    if not observed.get("available"):
        lines.append("  Status: unavailable (objdump backend missing or failed)")
    else:
        lines.append(f"  Decoded insns:      {_fmt(observed.get('total_decoded_instructions'))}")
        lines.append(f"  Unique mnemonics:   {_fmt(observed.get('unique_mnemonic_count'))}")
        lines.append(f"  16-bit compressed (C ext): {_fmt(observed.get('compressed_16bit_count'))}")
        lines.append(f"  32-bit standard:           {_fmt(observed.get('uncompressed_32bit_count'))}")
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
            if by_class.get("config"):
                lines.append(
                    "  RVV note:           config = vector setup instructions (vsetvli/vsetivli/vsetvl)"
                )
            vec_mnems = vec_obs.get("mnemonics") or []
            if vec_mnems:
                vm_str = ", ".join(f"{m['mnemonic']}:{m['count']}" for m in vec_mnems[:10])
                vm_suffix = f" (+{len(vec_mnems) - 10} more)" if len(vec_mnems) > 10 else ""
                lines.append(f"  RVV mnemonics:      {vm_str}{vm_suffix}")

    limitations = data.get("limitations") or []
    if limitations:
        lines.extend(["", "Limitations:"])
        for item in limitations:
            lines.append(f"  - {item}")

    lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
    return "\n".join(lines)


def format_validate_text(envelope: dict[str, Any]) -> str:
    data = envelope.get("data", {})
    if "profiles" in data:
        profiles = data.get("profiles") or []
        lines = [
            f"OpenRV Lab {envelope.get('openrv_version')} — built-in target profiles ({len(profiles)})",
            "",
        ]
        if not profiles:
            lines.append("  (none)")
        else:
            width = max(len(str(p.get("name", ""))) for p in profiles)
            for prof in profiles:
                name = str(prof.get("name", ""))
                desc = prof.get("description") or "No description provided."
                lines.append(f"  {name:<{width}}  {desc}")
        lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
        return "\n".join(lines)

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

    declared_arch_once: str | None = None
    for check in checks:
        ev = str(check.get("evidence", ""))
        match = _TAG_ARCH_RE.search(ev)
        if match:
            declared_arch_once = match.group(1)
            break

    lines.extend(
        [
            "",
            "Backend:",
            *_format_backend_lines(backend),
            *(["" , f"Declared arch: {declared_arch_once}"] if declared_arch_once else []),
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
        evidence = str(check.get("evidence", ""))
        if declared_arch_once:
            evidence = re.sub(r"declared Tag_RISCV_arch '[^']+'", "declared attributes", evidence)
            evidence = re.sub(r"^Tag_RISCV_arch '[^']+' declares", "Declared attributes declare", evidence)
            evidence = _TAG_ARCH_RE.sub("declared attributes", evidence)
        lines.append(f"  [{status_label:<11}] {check['id']}: {evidence}")

    disclaimer = data.get("disclaimer")
    if disclaimer:
        lines.extend(["", f"Note: {disclaimer}"])

    lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
    return "\n".join(lines)


def _fmt_delta(entry: dict[str, Any]) -> str:
    b = entry.get("baseline")
    c = entry.get("candidate")
    d = entry.get("delta")
    if d is None:
        return f"{_fmt(b)} -> {_fmt(c)}"
    sign = "+" if d > 0 else ""
    return f"{b} -> {c} ({sign}{d})"


def format_compare_text(envelope: dict[str, Any]) -> str:
    data = envelope.get("data", {})
    lines = [
        f"OpenRV Lab {envelope.get('openrv_version')} — compare",
        f"Baseline:  {(data.get('baseline') or {}).get('path')}",
        f"Candidate: {(data.get('candidate') or {}).get('path')}",
        f"Status:    {envelope.get('status')}",
    ]

    if envelope.get("status") == "error" and "diff" not in data:
        lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
        return "\n".join(lines)

    report_cmd = data.get("report_command")
    has_diff = data.get("has_differences")
    lines.append(f"Report:    {report_cmd} ({'differences found' if has_diff else 'no differences'})")
    diff = data.get("diff") or {}

    if report_cmd == "inspect":
        hdr_changes = diff.get("header_changes") or []
        lines.extend(["", "Header Changes:"])
        if hdr_changes:
            for item in hdr_changes:
                lines.append(f"  {item['field']}: {_fmt(item['baseline'])} -> {_fmt(item['candidate'])}")
        else:
            lines.append("  (none)")

        lines.extend(["", "Size Deltas (bytes / counts):"])
        for key, entry in (diff.get("size_deltas") or {}).items():
            lines.append(f"  {key:<18} {_fmt_delta(entry)}")

        sec = diff.get("section_diff") or {}
        if sec.get("added") or sec.get("removed") or sec.get("resized"):
            lines.extend(["", "Section Changes:"])
            if sec.get("added"):
                lines.append(f"  Added:   {', '.join(sec['added'])}")
            if sec.get("removed"):
                lines.append(f"  Removed: {', '.join(sec['removed'])}")
            for r in sec.get("resized") or []:
                sign = "+" if r["delta"] > 0 else ""
                lines.append(
                    f"  Resized: {r['name']} {r['baseline_size']} -> {r['candidate_size']} ({sign}{r['delta']})"
                )

        lines.extend(["", "Counts:"])
        for key, entry in (diff.get("counts_deltas") or {}).items():
            lines.append(f"  {key:<18} {_fmt_delta(entry)}")

        prod = diff.get("producer_diff") or {}
        if prod.get("changed"):
            lines.extend(["", "Producer (.comment) Changes:"])
            if prod.get("removed_raw"):
                lines.append(f"  Removed: {'; '.join(prod['removed_raw'])}")
            if prod.get("added_raw"):
                lines.append(f"  Added:   {'; '.join(prod['added_raw'])}")
    elif report_cmd == "isa":
        decl = diff.get("declared_diff") or {}
        lines.extend(["", "A. Declared Attributes Diff (metadata only):"])
        base_isa = decl.get("base_isa") or {}
        if base_isa.get("changed"):
            lines.append(f"  Base ISA:    {_fmt(base_isa.get('baseline'))} -> {_fmt(base_isa.get('candidate'))}")
        ext_d = decl.get("extensions") or {}
        lines.append(f"  Added exts:  {', '.join(ext_d.get('added') or []) or '(none)'}")
        lines.append(f"  Removed:     {', '.join(ext_d.get('removed') or []) or '(none)'}")
        vec_a = decl.get("vector_attributes") or {}
        if vec_a.get("changed"):
            lines.append(
                f"  RVV attr:    present {vec_a.get('baseline_present')} -> {vec_a.get('candidate_present')}; "
                f"min_vlen {_fmt(vec_a.get('baseline_min_vlen_bits'))} -> {_fmt(vec_a.get('candidate_min_vlen_bits'))}"
            )

        obs = diff.get("observed_diff") or {}
        lines.extend(["", "B. Observed Disassembly Diff (static evidence only):"])
        for key, entry in (obs.get("instruction_deltas") or {}).items():
            lines.append(f"  {key:<28} {_fmt_delta(entry)}")
        h_d = obs.get("extension_hints") or {}
        if h_d.get("added"):
            lines.append(f"  Added hints:   {', '.join(h_d['added'])}")
        if h_d.get("removed"):
            lines.append(f"  Removed hints: {', '.join(h_d['removed'])}")
        vec_o = obs.get("vector_summary_diff") or {}
        if vec_o.get("delta") not in (0, None) or vec_o.get("added_mnemonics") or vec_o.get("removed_mnemonics"):
            vec_delta_entry = {
                "baseline": vec_o.get("baseline_total"),
                "candidate": vec_o.get("candidate_total"),
                "delta": vec_o.get("delta"),
            }
            lines.append(f"  RVV insns:     {_fmt_delta(vec_delta_entry)}")
            if vec_o.get("added_mnemonics"):
                lines.append(f"  Added RVV:     {', '.join(vec_o['added_mnemonics'])}")
            if vec_o.get("removed_mnemonics"):
                lines.append(f"  Removed RVV:   {', '.join(vec_o['removed_mnemonics'])}")
    elif report_cmd == "bench":
        lines.extend(["", "Timing Deltas (ms):"])
        for key, entry in (diff.get("timing_deltas") or {}).items():
            b = _fmt(entry.get("baseline"))
            c = _fmt(entry.get("candidate"))
            d = entry.get("delta")
            pct = entry.get("percent_change")
            if d is None:
                lines.append(f"  {key:<10} {b} -> {c}")
            else:
                sign = "+" if d > 0 else ""
                pct_str = f", {'+' if pct > 0 else ''}{pct}%" if pct is not None else ""
                lines.append(f"  {key:<10} {b} -> {c} ({sign}{d} ms{pct_str})")

        env_changes = diff.get("environment_changes") or []
        if env_changes:
            lines.extend(["", "Environment Differences (WARNING):"])
            for item in env_changes:
                lines.append(
                    f"  {item['field']}: {_fmt(item['baseline'])} -> {_fmt(item['candidate'])}"
                )

        run_meta = diff.get("run_metadata") or {}
        if any(entry.get("changed") for entry in run_meta.values()):
            lines.extend(["", "Run Metadata Differences:"])
            for key, entry in run_meta.items():
                if entry.get("changed"):
                    lines.append(
                        f"  {key}: {_fmt(entry.get('baseline'))} -> {_fmt(entry.get('candidate'))}"
                    )

    disclaimer = data.get("disclaimer")
    if disclaimer:
        lines.extend(["", f"Note: {disclaimer}"])

    lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
    return "\n".join(lines)


def format_bench_text(envelope: dict[str, Any]) -> str:
    data = envelope.get("data", {})
    lines = [
        f"OpenRV Lab {envelope.get('openrv_version')} — bench",
        f"Target: {envelope.get('input', {}).get('path')}",
        f"Status: {envelope.get('status')}",
    ]

    if envelope.get("status") == "error" and "stats" not in data:
        lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
        return "\n".join(lines)

    env = data.get("environment") or {}
    cfg = data.get("config") or {}
    stats = data.get("stats") or {}

    lines.extend(
        [
            "",
            "Environment:",
            f"  Execution mode: {_fmt(env.get('execution_mode'))}",
            f"  Host:           {_fmt(env.get('os'))} {_fmt(env.get('kernel'))} ({_fmt(env.get('arch'))})",
            f"  CPU model:      {_fmt(env.get('cpu_model'))}",
            f"  Runner:         {_fmt(env.get('runner') or 'direct (native)')}",
        ]
    )
    if env.get("runner_version"):
        lines.append(f"  Runner version: {env['runner_version']}")

    lines.extend(
        [
            "",
            f"Config: warmup={_fmt(cfg.get('warmup'))}, runs={_fmt(cfg.get('runs'))}, "
            f"timeout={_fmt(cfg.get('timeout_seconds'))}s",
            "",
            "Timing Summary (ms):",
            f"  min:    {_fmt(stats.get('min_ms'))}",
            f"  median: {_fmt(stats.get('median_ms'))}",
            f"  mean:   {_fmt(stats.get('mean_ms'))}",
            f"  max:    {_fmt(stats.get('max_ms'))}",
            f"  stdev:  {_fmt(stats.get('stdev_ms'))}",
            f"  All runs succeeded: {data.get('all_runs_succeeded')}",
        ]
    )

    caveats = data.get("caveats") or []
    if caveats:
        lines.extend(["", "Caveats:"])
        for caveat in caveats:
            lines.append(f"  - {caveat}")

    lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
    return "\n".join(lines)


def format_compiler_text(envelope: dict[str, Any]) -> str:
    data = envelope.get("data") or {}
    sub = data.get("subcommand", "unknown")
    lines = [
        f"OpenRV Lab {envelope.get('openrv_version')} — compiler {sub}",
        f"Status: {envelope.get('status')}",
    ]

    if sub == "detect":
        summary = data.get("summary") or {}
        lines.append(
            f"Summary: {summary.get('found', 0)}/{summary.get('total', 0)} found, "
            f"{summary.get('missing', 0)} missing"
        )
        lines.append("")
        for tool in data.get("tools") or []:
            if tool.get("found"):
                ver = tool.get("version") or "version unknown"
                lines.append(f"  [FOUND]   {tool['name']:<24} {tool['path']} ({ver})")
            else:
                lines.append(f"  [MISSING] {tool['name']:<24} not found on PATH")
    elif sub == "build":
        src = (envelope.get("input") or {}).get("path")
        lines.insert(1, f"Source: {src}")
        build = data.get("build") or {}
        if build:
            lines.extend(
                [
                    "",
                    "Build:",
                    f"  Toolchain:   {build.get('compiler_name')} ({_fmt(build.get('compiler_version'))})",
                    f"  Profile:     {(build.get('profile') or {}).get('name')}",
                    f"  Flags:       {' '.join(build.get('derived_flags') or [])}",
                ]
            )
            cmd_line = build.get("command_line") or data.get("command_line")
            if cmd_line:
                lines.append(f"  Command:     {cmd_line}")
            lines.append(
                f"  Compiled:    {build.get('compiled')} (rc={_fmt(build.get('returncode'))}, {_fmt_ms(build.get('elapsed_ms'))} ms)"
            )
        post = data.get("post_build") or {}
        if post:
            lines.append(f"  Validate:    {_fmt(post.get('validate_result'))} (strict)")
        elif build and build.get("validate_enabled") is False:
            lines.append("  Validate:    skipped (--no-validate)")
    elif sub == "matrix":
        src = (envelope.get("input") or {}).get("path")
        lines.insert(1, f"Source: {src}")
        lines.append("")
        for cell in data.get("cells") or []:
            lines.append(
                f"  [{cell.get('status')}] {cell.get('id'):<28} "
                f"compiled={cell.get('compiled')} validate={_fmt(cell.get('validate_result'))} "
                f"elapsed={_fmt_ms(cell.get('elapsed_ms'))} ms"
            )
            if not cell.get("compiled") or cell.get("status") == "error":
                cell_diags = cell.get("diagnostics") or []
                if cell_diags:
                    first = cell_diags[0]
                    full_msg = " ".join(str(first.get("message", "")).strip().splitlines())
                    if "undefined reference to" in full_msg and "`main'" in full_msg:
                        lines.append(
                            f"      {first.get('code', 'error')}: linker error — undefined reference to 'main'"
                        )
                        lines.append(
                            "      Hint: compiler matrix links an executable; provide a C file that defines main()."
                        )
                    else:
                        msg = full_msg if len(full_msg) <= 180 else full_msg[:177] + "..."
                        lines.append(f"      {first.get('code', 'error')}: {msg}")
        baseline_deltas = data.get("baseline_deltas") or []
        if baseline_deltas:
            base_meta = data.get("baseline") or {}
            lines.extend(["", f"Baseline Deltas (vs {base_meta.get('requested')}):"])
            for entry in baseline_deltas:
                cs = entry.get("code_size") or {}
                rvv = entry.get("rvv_density_pct") or {}
                vs = entry.get("vset_count") or {}
                ct = entry.get("compile_time_ms") or {}
                no_metrics = cs.get("delta") is None
                if no_metrics:
                    tag = "N/A"
                elif entry.get("regressed"):
                    tag = "REGRESSION"
                else:
                    tag = "OK"
                lines.append(
                    f"  [{tag:<10}] {entry.get('candidate_id')} vs {entry.get('baseline_id')}: "
                    f"text={_fmt_delta_unit(cs, 'B')}, rvv_density={_fmt_delta_unit(rvv, ' pp')}, "
                    f"vset*={_fmt_delta_unit(vs)}, compile={_fmt_delta_unit(ct, 'ms', decimals=2)}"
                )
                for reg in entry.get("regressions") or []:
                    lines.append(f"      - {reg['metric']}: {reg['reason']}")
        comps = data.get("comparisons") or []
        if comps:
            lines.extend(["", f"Comparisons ({len(comps)}):"])
            for cmp_entry in comps:
                has_diff = (cmp_entry.get("report", {}).get("data") or {}).get("has_differences")
                lines.append(
                    f"  {cmp_entry.get('baseline_id')} vs {cmp_entry.get('candidate_id')}: "
                    f"{'differences found' if has_diff else 'identical'}"
                )

    lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
    return "\n".join(lines)


def format_runtime_text(envelope: dict[str, Any]) -> str:
    data = envelope.get("data") or {}
    sub = data.get("subcommand", "unknown")
    lines = [
        f"OpenRV Lab {envelope.get('openrv_version')} — runtime {sub} [experimental]",
        f"File: {(envelope.get('input') or {}).get('path')}",
        f"Status: {envelope.get('status')}",
    ]

    if envelope.get("status") == "error":
        lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
        return "\n".join(lines)

    if sub == "profile":
        dyn = data.get("dynamic") or {}
        static = data.get("static") or {}
        lines.extend(
            [
                "",
                f"Dynamic ({_source_gloss(dyn.get('source'))}):",
                f"  Source:  {_fmt(dyn.get('source'))}",
                f"  Tool:    {_fmt(dyn.get('tool'))} ({_fmt(dyn.get('tool_version'))})",
                f"  Metrics: {_fmt_metrics(dyn.get('metrics'))}",
                "",
                f"Static ({_source_gloss(static.get('source'))}):",
                f"  Source:        {_fmt(static.get('source'))}",
                f"  Decoded insns: {_fmt(static.get('total_decoded_instructions'))}",
            ]
        )
    elif sub == "step":
        profile = data.get("profile")
        if isinstance(profile, dict) and profile.get("name"):
            source = profile.get("source") or "unknown source"
            lines.append(f"Profile: {profile.get('name')} ({source})")
        final_pc = data.get("final_pc")
        halt_reason = data.get("halt_reason")
        lines.extend(
            [
                "",
                f"Entry PC:    0x{data.get('entry_point', 0):x}" if isinstance(data.get("entry_point"), int) else "Entry PC:    unknown",
                f"Final PC:    0x{final_pc:x}" if isinstance(final_pc, int) else "Final PC:    unknown",
                f"Steps:       {_fmt(data.get('steps'))}",
                f"Halt reason: {_fmt(halt_reason)}",
            ]
        )
        if halt_reason == "profile_extension_disallowed":
            trap = profile.get("trap") if isinstance(profile, dict) else None
            if isinstance(trap, dict) and trap.get("message"):
                lines.append(f"Trap:        {trap['message']}")
            trap_diag = next(
                (
                    d
                    for d in (envelope.get("diagnostics") or [])
                    if d.get("code") == "profile_extension_disallowed" and d.get("hint")
                ),
                None,
            )
            if trap_diag is not None:
                lines.append(f"Hint:        {trap_diag['hint']}")
            elif isinstance(trap, dict) and trap.get("profile"):
                lines.append(
                    f"Hint:        Simulated trap based on profile '{trap['profile']}' (not physical hardware execution)."
                )
        elif halt_reason == "illegal_instruction":
            if final_pc == 0:
                lines.append(
                    "Note:        program returned from _start to ra=0x0 (normal end for bare sample without exit syscall)."
                )
            else:
                lines.append(
                    "Note:        encountered an instruction outside the minimal RV64I/M + common RV64C subset (e.g. RVV, FP, atomics, or syscall)."
                )
        hist = data.get("histogram") or {}
        if hist:
            lines.append("Histogram:   " + ", ".join(f"{k}:{v}" for k, v in hist.items()))
        watch_events = data.get("watch_events") or []
        if watch_events:
            lines.extend(["", "Watch Events:"])
            for ev in watch_events:
                lines.append(
                    f"  step={ev['step']} pc=0x{ev['pc']:x} {ev['kind']}:{ev['target']} "
                    f"{ev['before']} -> {ev['after']}"
                )
    elif sub == "diff":
        static = data.get("static") or {}
        dyn = data.get("dynamic") or {}
        comp = data.get("comparison") or {}
        lines.extend(
            [
                "",
                "Static vs. Dynamic Comparison:",
                f"  Static ({static.get('source')} — {_source_gloss(static.get('source'))}):",
                f"    decoded={_fmt(static.get('total_decoded_instructions'))}",
                f"  Dynamic ({dyn.get('source')} — {_source_gloss(dyn.get('source'))}):",
                f"    metrics={_fmt_metrics(dyn.get('metrics'))}",
            ]
        )
        if comp.get("dynamic_to_static_ratio") is not None:
            lines.append(f"  Dynamic/Static ratio:  {comp['dynamic_to_static_ratio']}")
        if comp.get("ipc") is not None:
            lines.append(f"  IPC (native):          {comp['ipc']}")
        top = static.get("top_mnemonics") or []
        if top:
            lines.extend(["", "Top Static Mnemonic Shares:"])
            for row in top[:5]:
                lines.append(
                    f"  {row['mnemonic']:<10} count={row['static_count']:<6} "
                    f"static_share={row['static_share_pct']}%  dynamic_share=n/a"
                )
            if len(top) > 5:
                lines.append(f"  (+{len(top) - 5} more in --format json)")

    caveats = data.get("caveats") or []
    if caveats:
        lines.extend(["", "Caveats:"])
        for caveat in caveats:
            lines.append(f"  - {caveat}")

    lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
    return "\n".join(lines)


def format_doctor_text(envelope: dict[str, Any]) -> str:
    data = envelope.get("data") or {}
    host = data.get("host") or {}
    caps = data.get("capabilities") or {}
    summary = data.get("summary") or {}
    lines = [
        f"OpenRV Lab {envelope.get('openrv_version')} — doctor",
        f"Host: {host.get('os')} {host.get('kernel')} ({host.get('arch')}), Python {host.get('python_version')}",
        f"Tools: {summary.get('found', 0)}/{summary.get('total', 0)} found, {summary.get('missing', 0)} missing",
        "",
        "Capabilities:",
    ]
    for key, ok in caps.items():
        lines.append(f"  [{'OK' if ok else 'NO'}] {key}")
    lines.extend(["", "Tool Matrix:"])
    for tool in data.get("tools") or []:
        if tool.get("found"):
            lines.append(f"  [FOUND]   {tool['name']:<26} {tool.get('path')} ({_fmt(tool.get('version'))})")
        else:
            lines.append(f"  [MISSING] {tool['name']:<26} hint: {tool.get('install_hint')}")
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
    if command == "compare":
        return format_compare_text(envelope)
    if command == "bench":
        return format_bench_text(envelope)
    if command == "compiler":
        return format_compiler_text(envelope)
    if command == "runtime":
        return format_runtime_text(envelope)
    if command == "doctor":
        return format_doctor_text(envelope)
    lines = [
        f"OpenRV Lab {envelope.get('openrv_version')} — {command}",
        f"File: {envelope.get('input', {}).get('path')}",
        f"Status: {envelope.get('status')}",
    ]
    lines.extend(_format_diagnostics(envelope.get("diagnostics", [])))
    return "\n".join(lines)
