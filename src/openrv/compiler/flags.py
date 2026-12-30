"""Derive explicit RISC-V compiler flags from target profiles."""

from __future__ import annotations

import re
from typing import Any

# Canonical RISC-V single-letter extension ordering for -march strings.
_SINGLE_LETTER_ORDER = ("m", "a", "f", "d", "q", "c", "v", "h")
_ALLOWED_OPT_LEVELS = frozenset({"O0", "O1", "O2", "O3", "Os", "Oz", "Og", "Ofast"})
_BASE_ISA_RE = re.compile(r"^rv(?:32|64)[a-z0-9_]+$")
_EXT_RE = re.compile(r"^[a-z][a-z0-9]*$")
_ABI_RE = re.compile(r"^[a-z][a-z0-9]*$")


def _normalize_arch_string(expectations: dict[str, Any]) -> str | None:
    elf_class = expectations.get("elf_class")
    base_isa = expectations.get("required_base_isa")
    if isinstance(base_isa, str) and base_isa.strip():
        base = base_isa.strip().lower()
        if not _BASE_ISA_RE.fullmatch(base):
            raise ValueError(f"Invalid 'required_base_isa' value for compiler flags: {base_isa!r}")
    elif elf_class == "ELF32":
        base = "rv32i"
    elif elf_class == "ELF64":
        base = "rv64i"
    else:
        return None

    req_raw = expectations.get("required_extensions") or []
    req_set: set[str] = set()
    for ext in req_raw:
        token = str(ext).strip().lower()
        if not token:
            continue
        if not _EXT_RE.fullmatch(token):
            raise ValueError(f"Invalid 'required_extensions' token for compiler flags: {ext!r}")
        req_set.add(token)
    # Base letter ('i' or 'e') is already encoded in `base`.
    req_set.discard("i")
    req_set.discard("e")

    singles = [letter for letter in _SINGLE_LETTER_ORDER if letter in req_set]
    unknown_singles = sorted(ext for ext in req_set if len(ext) == 1 and ext not in _SINGLE_LETTER_ORDER)
    multi_z = sorted(ext for ext in req_set if len(ext) > 1 and ext.startswith("z"))
    multi_s = sorted(ext for ext in req_set if len(ext) > 1 and ext.startswith("s"))
    multi_x = sorted(ext for ext in req_set if len(ext) > 1 and ext.startswith("x"))
    multi_other = sorted(
        ext for ext in req_set if len(ext) > 1 and not ext.startswith(("z", "s", "x"))
    )

    arch = base + "".join(singles) + "".join(unknown_singles)
    extras = multi_z + multi_s + multi_x + multi_other
    if extras:
        arch = f"{arch}_{'_'.join(extras)}"
    return arch


def derive_compiler_flags(
    profile: dict[str, Any],
    *,
    toolchain: str,
    opt_level: str | None = "-O2",
    debug: bool = False,
) -> list[str]:
    """Derive deterministic RISC-V compiler flags from a loaded target profile."""
    expectations = profile.get("expectations") or {}
    flags: list[str] = []

    elf_class = expectations.get("elf_class")
    if toolchain == "clang":
        target = "riscv32-linux-gnu" if elf_class == "ELF32" else "riscv64-linux-gnu"
        flags.append(f"--target={target}")

    march = _normalize_arch_string(expectations)
    if march:
        flags.append(f"-march={march}")

    abi_val = expectations.get("abi")
    abi_token: str | None = None
    if isinstance(abi_val, str) and abi_val.strip():
        abi_token = abi_val.strip()
    elif isinstance(abi_val, list) and abi_val and isinstance(abi_val[0], str) and abi_val[0].strip():
        abi_token = abi_val[0].strip()
    if abi_token is not None:
        if not _ABI_RE.fullmatch(abi_token):
            raise ValueError(f"Invalid 'abi' value for compiler flags: {abi_token!r}")
        flags.append(f"-mabi={abi_token}")

    if opt_level:
        stripped = opt_level.strip()
        bare = stripped[1:] if stripped.startswith("-") else stripped
        if bare not in _ALLOWED_OPT_LEVELS:
            allowed = ", ".join(sorted(_ALLOWED_OPT_LEVELS))
            raise ValueError(f"Unsupported optimization level {opt_level!r}; allowed values: {allowed}.")
        flags.append(f"-{bare}")

    if debug:
        flags.append("-g")

    return flags
