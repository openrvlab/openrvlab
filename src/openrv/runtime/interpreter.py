"""Minimal educational RV64I / RV64IM interpreter prototype.

Supports stepping through small static / ``no_std`` RV64 code sequences or
ELF64 executables without executing native host machine code. Exposes PC
progression, register deltas, step-limit / halt handling, and a dynamic
instruction histogram.
"""

from __future__ import annotations

import struct
from collections import Counter
from pathlib import Path
from typing import Any

from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS, Diagnostic, build_envelope
from openrv.validation.loader import load_profile, validate_profile_schema

_MASK64 = (1 << 64) - 1
_MASK32 = (1 << 32) - 1

_RV64M_OP_MNEMONICS: dict[int, str] = {
    0: "mul",
    1: "mulh",
    2: "mulhsu",
    3: "mulhu",
    4: "div",
    5: "divu",
    6: "rem",
    7: "remu",
}

_RV64M_OP32_MNEMONICS: dict[int, str] = {
    0: "mulw",
    4: "divw",
    5: "divuw",
    6: "remw",
    7: "remuw",
}

_ABI_REG_MAP: dict[str, int] = {
    "zero": 0,
    "ra": 1,
    "sp": 2,
    "gp": 3,
    "tp": 4,
    "t0": 5,
    "t1": 6,
    "t2": 7,
    "s0": 8,
    "fp": 8,
    "s1": 9,
    "a0": 10,
    "a1": 11,
    "a2": 12,
    "a3": 13,
    "a4": 14,
    "a5": 15,
    "a6": 16,
    "a7": 17,
    "s2": 18,
    "s3": 19,
    "s4": 20,
    "s5": 21,
    "s6": 22,
    "s7": 23,
    "s8": 24,
    "s9": 25,
    "s10": 26,
    "s11": 27,
    "t3": 28,
    "t4": 29,
    "t5": 30,
    "t6": 31,
}


def parse_addr(spec: str) -> int:
    """Parse a hex (``0x...``) or decimal address string."""
    val = int(spec.strip(), 0)
    if val < 0:
        raise ValueError(f"Address must be non-negative: {spec!r}")
    return _u64(val)


def parse_watch_spec(spec: str) -> tuple[str, int, str]:
    """Parse a watchpoint spec into ``(kind, value, label)``.

    Accepts register names (``x10``, ``a0``, ``sp``) or hex/decimal memory
    addresses (``0x20000``).
    """
    token = spec.strip().lower()
    if not token:
        raise ValueError("Watchpoint specifier must not be empty.")
    if token in _ABI_REG_MAP:
        return ("reg", _ABI_REG_MAP[token], token)
    if token.startswith("x") and token[1:].isdigit():
        idx = int(token[1:], 10)
        if 0 <= idx <= 31:
            return ("reg", idx, f"x{idx}")
        raise ValueError(f"Register index out of range (x0-x31): {spec!r}")
    addr = parse_addr(token)
    return ("mem", addr, f"0x{addr:x}")


def _u64(val: int) -> int:
    return val & _MASK64


def _s64(val: int) -> int:
    val &= _MASK64
    return val - (1 << 64) if (val & (1 << 63)) else val


def _u32(val: int) -> int:
    return val & _MASK32


def _s32(val: int) -> int:
    val &= _MASK32
    return val - (1 << 32) if (val & (1 << 31)) else val


def _sext(val: int, bits: int) -> int:
    sign = 1 << (bits - 1)
    return (val & (sign - 1)) - (val & sign)


def _c_div_s(a: int, b: int, bits: int) -> int:
    """Truncating-toward-zero signed division matching RISC-V semantics."""
    min_val = -(1 << (bits - 1))
    if b == 0:
        return -1
    if a == min_val and b == -1:
        return min_val
    q = abs(a) // abs(b)
    return -q if (a < 0) ^ (b < 0) else q


def _c_rem_s(a: int, b: int, bits: int) -> int:
    min_val = -(1 << (bits - 1))
    if b == 0:
        return a
    if a == min_val and b == -1:
        return 0
    r = abs(a) % abs(b)
    return -r if a < 0 else r


def _mulh_ss(a: int, b: int) -> int:
    return _u64((_s64(a) * _s64(b)) >> 64)


def _mulh_su(a: int, b: int) -> int:
    return _u64((_s64(a) * _u64(b)) >> 64)


def _mulh_uu(a: int, b: int) -> int:
    return _u64((_u64(a) * _u64(b)) >> 64)


def _compressed_mnemonic(hw: int) -> str:
    """Decode the mnemonic of a 16-bit RV64C instruction without mutating state."""
    op = hw & 0x3
    funct3 = (hw >> 13) & 0x7
    rd = (hw >> 7) & 0x1F
    rs2 = (hw >> 2) & 0x1F

    if op == 0:
        if funct3 == 0:
            return "c.addi4spn"
        if funct3 == 3:
            return "c.ld"
        if funct3 == 7:
            return "c.sd"
    elif op == 1:
        if funct3 == 0:
            return "c.nop" if rd == 0 else "c.addi"
        if funct3 == 2:
            return "c.li"
        if funct3 == 3 and rd not in (0, 2):
            return "c.lui"
        if funct3 == 5:
            return "c.j"
        if funct3 == 6:
            return "c.beqz"
        if funct3 == 7:
            return "c.bnez"
    elif op == 2:
        if funct3 == 3 and rd != 0:
            return "c.ldsp"
        if funct3 == 4:
            bit12 = (hw >> 12) & 1
            if bit12 == 0:
                if rs2 == 0 and rd != 0:
                    return "c.jr"
                if rs2 != 0:
                    return "c.mv"
            else:
                if rd == 0 and rs2 == 0:
                    return "c.ebreak"
                if rd != 0 and rs2 == 0:
                    return "c.jalr"
                if rs2 != 0:
                    return "c.add"
        if funct3 == 7:
            return "c.sdsp"
    return "compressed"


def _rvv_trap_mnemonic(insn: int, opcode: int, funct3: int) -> str:
    """Best-effort RVV mnemonic label for educational trap diagnostics."""
    if opcode == 0x57 and funct3 == 7:
        if ((insn >> 31) & 1) == 0:
            return "vsetvli"
        if ((insn >> 30) & 0x3) == 0x3:
            return "vsetivli"
        if ((insn >> 25) & 0x7F) == 0x40:
            return "vsetvl"
    if opcode in (0x07, 0x27) and funct3 in (0, 5, 6, 7):
        mop = (insn >> 26) & 0x3
        umop = (insn >> 20) & 0x1F
        if mop == 0 and umop == 0:
            width = {0: 8, 5: 16, 6: 32, 7: 64}[funct3]
            prefix = "vle" if opcode == 0x07 else "vse"
            return f"{prefix}{width}.v"
    return "rvv_unsupported"


def _profile_trap_hint(ext: str, profile_name: str) -> str:
    """Return an educational hint for a simulated profile extension trap."""
    if ext == "V":
        return (
            f"This is a simulated trap on '{profile_name}'. Recompile without RVV "
            "(e.g. -march=rv64gc) or step with a profile that permits 'V' "
            "(e.g. 'banana-pi-f3' or 'rv64gcv')."
        )
    return (
        f"This is a simulated trap on '{profile_name}'. Recompile without extension "
        f"'{ext}' or step with a profile that permits it."
    )


class RV64IMInterpreter:
    """Minimal self-contained RV64I/RV64IM step interpreter."""

    def __init__(
        self,
        *,
        pc: int = 0,
        sp: int = 0,
        profile: dict[str, Any] | str | None = None,
        profile_source: str | None = None,
    ) -> None:
        self.regs: list[int] = [0] * 32
        self.regs[2] = _u64(sp)
        self.pc: int = _u64(pc)
        self.mem: dict[int, int] = {}
        self.halted: bool = False
        self.halt_reason: str | None = None
        self.steps: int = 0
        self.histogram: Counter[str] = Counter()

        self.profile: dict[str, Any] | None = None
        self.profile_name: str | None = None
        self.profile_source: str | None = None
        self._required_extensions: set[str] = set()
        self._disallowed_extensions: set[str] = set()
        self.profile_trap: dict[str, Any] | None = None

        if profile is not None:
            if isinstance(profile, str):
                loaded, src, err = load_profile(profile)
                if err is not None or loaded is None:
                    raise ValueError(err.message if err is not None else f"Failed to load profile: {profile!r}")
                prof_dict, prof_src = loaded, profile_source or src
            elif isinstance(profile, dict):
                prof_src = profile_source or "inline"
                err = validate_profile_schema(profile, prof_src)
                if err is not None:
                    raise ValueError(err.message)
                prof_dict = profile
            else:
                raise TypeError("profile must be a profile name/path string, a profile dict, or None.")

            expectations = prof_dict.get("expectations") or {}
            self.profile = prof_dict
            self.profile_name = str(prof_dict["name"])
            self.profile_source = prof_src
            self._required_extensions = {
                ext.strip().lower() for ext in (expectations.get("required_extensions") or [])
            }
            self._disallowed_extensions = {
                ext.strip().lower() for ext in (expectations.get("disallowed_extensions") or [])
            }

    def _trap_disallowed_extension(
        self,
        *,
        ext: str,
        mnemonic: str,
        pc: int,
        insn_hex: str,
    ) -> dict[str, Any]:
        ext_upper = ext.upper()
        message = (
            f"SIGILL (simulated on {self.profile_name}): "
            f"'{mnemonic}' requires extension '{ext_upper}', which this profile disallows."
        )
        trap = {
            "code": "profile_extension_disallowed",
            "extension": ext_upper,
            "mnemonic": mnemonic,
            "pc": pc,
            "insn": insn_hex,
            "profile": self.profile_name,
            "message": message,
        }
        self.halted = True
        self.halt_reason = "profile_extension_disallowed"
        self.profile_trap = trap
        return trap

    def _profile_summary(self) -> dict[str, Any]:
        return {
            "name": self.profile_name,
            "source": self.profile_source,
            "required_extensions": sorted(self._required_extensions),
            "disallowed_extensions": sorted(self._disallowed_extensions),
            "trap": self.profile_trap,
        }

    def load_bytes(self, addr: int, data: bytes) -> None:
        base = _u64(addr)
        for i, byte in enumerate(data):
            self.mem[_u64(base + i)] = byte

    def read_u(self, addr: int, size: int) -> int:
        base = _u64(addr)
        val = 0
        for i in range(size):
            val |= self.mem.get(_u64(base + i), 0) << (8 * i)
        return val

    def write_u(self, addr: int, size: int, val: int) -> None:
        base = _u64(addr)
        for i in range(size):
            self.mem[_u64(base + i)] = (val >> (8 * i)) & 0xFF

    def get_reg(self, idx: int) -> int:
        return 0 if idx == 0 else self.regs[idx]

    def set_reg(self, idx: int, val: int) -> None:
        if idx != 0:
            self.regs[idx] = _u64(val)

    def _imm_i(self, insn: int) -> int:
        return _sext(insn >> 20, 12)

    def _imm_s(self, insn: int) -> int:
        raw = ((insn >> 25) << 5) | ((insn >> 7) & 0x1F)
        return _sext(raw, 12)

    def _imm_b(self, insn: int) -> int:
        raw = (
            (((insn >> 31) & 1) << 12)
            | (((insn >> 7) & 1) << 11)
            | (((insn >> 25) & 0x3F) << 5)
            | (((insn >> 8) & 0xF) << 1)
        )
        return _sext(raw, 13)

    def _imm_u(self, insn: int) -> int:
        return _sext(insn & 0xFFFFF000, 32)

    def _imm_j(self, insn: int) -> int:
        raw = (
            (((insn >> 31) & 1) << 20)
            | (((insn >> 12) & 0xFF) << 12)
            | (((insn >> 20) & 1) << 11)
            | (((insn >> 21) & 0x3FF) << 1)
        )
        return _sext(raw, 21)

    def _exec_compressed(self, hw: int, pc_before: int, default_next_pc: int) -> tuple[str, int]:
        """Decode and execute common 16-bit RV64C compressed instructions."""
        op = hw & 0x3
        funct3 = (hw >> 13) & 0x7
        rd = (hw >> 7) & 0x1F
        rs2 = (hw >> 2) & 0x1F
        r_d = 8 + ((hw >> 2) & 0x7)  # rd'/rs2'
        r_s1 = 8 + ((hw >> 7) & 0x7)  # rs1'

        if op == 0:  # Q0
            if funct3 == 0:  # C.ADDI4SPN
                nzuimm = (
                    (((hw >> 11) & 0x3) << 4)
                    | (((hw >> 7) & 0xF) << 6)
                    | (((hw >> 6) & 1) << 2)
                    | (((hw >> 5) & 1) << 3)
                )
                if nzuimm == 0:
                    self.halted, self.halt_reason = True, "illegal_instruction"
                    return "illegal", default_next_pc
                self.set_reg(r_d, self.get_reg(2) + nzuimm)
                return "c.addi4spn", default_next_pc
            if funct3 == 3:  # C.LD
                uimm = (((hw >> 10) & 0x7) << 3) | (((hw >> 5) & 0x3) << 6)
                addr = _u64(self.get_reg(r_s1) + uimm)
                self.set_reg(r_d, self.read_u(addr, 8))
                return "c.ld", default_next_pc
            if funct3 == 7:  # C.SD
                uimm = (((hw >> 10) & 0x7) << 3) | (((hw >> 5) & 0x3) << 6)
                addr = _u64(self.get_reg(r_s1) + uimm)
                self.write_u(addr, 8, self.get_reg(r_d))
                return "c.sd", default_next_pc

        elif op == 1:  # Q1
            if funct3 == 0:  # C.NOP / C.ADDI
                imm = _sext((((hw >> 12) & 1) << 5) | ((hw >> 2) & 0x1F), 6)
                if rd == 0:
                    return "c.nop", default_next_pc
                self.set_reg(rd, self.get_reg(rd) + imm)
                return "c.addi", default_next_pc
            if funct3 == 2:  # C.LI
                imm = _sext((((hw >> 12) & 1) << 5) | ((hw >> 2) & 0x1F), 6)
                self.set_reg(rd, imm)
                return "c.li", default_next_pc
            if funct3 == 3 and rd != 0 and rd != 2:  # C.LUI
                nzimm = _sext((((hw >> 12) & 1) << 17) | (((hw >> 2) & 0x1F) << 12), 18)
                if nzimm == 0:
                    self.halted, self.halt_reason = True, "illegal_instruction"
                    return "illegal", default_next_pc
                self.set_reg(rd, nzimm)
                return "c.lui", default_next_pc
            if funct3 == 5:  # C.J
                imm_j = (
                    (((hw >> 12) & 1) << 11)
                    | (((hw >> 11) & 1) << 4)
                    | (((hw >> 9) & 0x3) << 8)
                    | (((hw >> 8) & 1) << 10)
                    | (((hw >> 7) & 1) << 6)
                    | (((hw >> 6) & 1) << 7)
                    | (((hw >> 3) & 0x7) << 1)
                    | (((hw >> 2) & 1) << 5)
                )
                return "c.j", _u64(pc_before + _sext(imm_j, 12))
            if funct3 in (6, 7):  # C.BEQZ / C.BNEZ
                imm_b = (
                    (((hw >> 12) & 1) << 8)
                    | (((hw >> 10) & 0x3) << 3)
                    | (((hw >> 5) & 0x3) << 6)
                    | (((hw >> 3) & 0x3) << 1)
                    | (((hw >> 2) & 1) << 5)
                )
                offset = _sext(imm_b, 9)
                val = self.get_reg(r_s1)
                if funct3 == 6:
                    return "c.beqz", _u64(pc_before + offset) if val == 0 else default_next_pc
                return "c.bnez", _u64(pc_before + offset) if val != 0 else default_next_pc

        elif op == 2:  # Q2
            if funct3 == 3 and rd != 0:  # C.LDSP
                uimm = (
                    (((hw >> 12) & 1) << 5)
                    | (((hw >> 5) & 0x3) << 3)
                    | (((hw >> 2) & 0x7) << 6)
                )
                addr = _u64(self.get_reg(2) + uimm)
                self.set_reg(rd, self.read_u(addr, 8))
                return "c.ldsp", default_next_pc
            if funct3 == 4:
                bit12 = (hw >> 12) & 1
                if bit12 == 0:
                    if rs2 == 0 and rd != 0:  # C.JR
                        return "c.jr", self.get_reg(rd) & ~1
                    if rs2 != 0:  # C.MV
                        self.set_reg(rd, self.get_reg(rs2))
                        return "c.mv", default_next_pc
                else:
                    if rd == 0 and rs2 == 0:  # C.EBREAK
                        self.halted, self.halt_reason = True, "ebreak"
                        return "c.ebreak", default_next_pc
                    if rd != 0 and rs2 == 0:  # C.JALR
                        target = self.get_reg(rd) & ~1
                        self.set_reg(1, default_next_pc)
                        return "c.jalr", target
                    if rs2 != 0:  # C.ADD
                        self.set_reg(rd, self.get_reg(rd) + self.get_reg(rs2))
                        return "c.add", default_next_pc
            if funct3 == 7:  # C.SDSP
                uimm = (((hw >> 10) & 0x7) << 3) | (((hw >> 7) & 0x7) << 6)
                addr = _u64(self.get_reg(2) + uimm)
                self.write_u(addr, 8, self.get_reg(rs2))
                return "c.sdsp", default_next_pc

        self.halted, self.halt_reason = True, "illegal_instruction"
        return "illegal", default_next_pc

    def step(self) -> dict[str, Any]:
        """Execute a single 16-bit RV64C or 32-bit RV64I/RV64IM instruction."""
        if self.halted:
            return {"pc": self.pc, "next_pc": self.pc, "mnemonic": None, "reg_deltas": {}, "halted": True}

        pc_before = self.pc
        first_hw = self.read_u(pc_before, 2)
        before_regs = self.regs.copy()

        # 16-bit compressed RV64C instructions have lowest two bits != 0b11.
        if (first_hw & 0x3) != 0x3:
            next_pc = _u64(pc_before + 2)
            insn_hex = f"0x{first_hw:04x}"
            trap: dict[str, Any] | None = None
            if "c" in self._disallowed_extensions and first_hw != 0x0000:
                mnemonic = _compressed_mnemonic(first_hw)
                trap = self._trap_disallowed_extension(
                    ext="c",
                    mnemonic=mnemonic,
                    pc=pc_before,
                    insn_hex=insn_hex,
                )
            else:
                mnemonic, next_pc = self._exec_compressed(first_hw, pc_before, next_pc)
            reg_deltas: dict[str, dict[str, int]] = {}
            for idx in range(1, 32):
                if self.regs[idx] != before_regs[idx]:
                    reg_deltas[f"x{idx}"] = {"before": before_regs[idx], "after": self.regs[idx]}
            if not self.halted:
                self.pc = next_pc
            self.steps += 1
            self.histogram[mnemonic] += 1
            event: dict[str, Any] = {
                "pc": pc_before,
                "next_pc": self.pc,
                "insn": insn_hex,
                "mnemonic": mnemonic,
                "reg_deltas": reg_deltas,
                "halted": self.halted,
            }
            if self.profile_name is not None:
                event["profile"] = self.profile_name
                if trap is not None:
                    event["profile_trap"] = trap
            return event

        insn = self.read_u(pc_before, 4)
        insn_hex = f"0x{insn:08x}"
        opcode = insn & 0x7F
        rd = (insn >> 7) & 0x1F
        funct3 = (insn >> 12) & 0x7
        rs1 = (insn >> 15) & 0x1F
        rs2 = (insn >> 20) & 0x1F
        funct7 = (insn >> 25) & 0x7F

        next_pc = _u64(pc_before + 4)
        mnemonic = "illegal"
        trap = None

        if opcode == 0x37:  # LUI
            mnemonic = "lui"
            self.set_reg(rd, self._imm_u(insn))
        elif opcode == 0x17:  # AUIPC
            mnemonic = "auipc"
            self.set_reg(rd, pc_before + self._imm_u(insn))
        elif opcode == 0x6F:  # JAL
            mnemonic = "jal"
            self.set_reg(rd, next_pc)
            next_pc = _u64(pc_before + self._imm_j(insn))
        elif opcode == 0x67 and funct3 == 0:  # JALR
            mnemonic = "jalr"
            target = _u64(self.get_reg(rs1) + self._imm_i(insn)) & ~1
            self.set_reg(rd, next_pc)
            next_pc = target
        elif opcode == 0x63:  # BRANCH
            offset = self._imm_b(insn)
            v1, v2 = self.get_reg(rs1), self.get_reg(rs2)
            taken = False
            if funct3 == 0:
                mnemonic, taken = "beq", v1 == v2
            elif funct3 == 1:
                mnemonic, taken = "bne", v1 != v2
            elif funct3 == 4:
                mnemonic, taken = "blt", _s64(v1) < _s64(v2)
            elif funct3 == 5:
                mnemonic, taken = "bge", _s64(v1) >= _s64(v2)
            elif funct3 == 6:
                mnemonic, taken = "bltu", v1 < v2
            elif funct3 == 7:
                mnemonic, taken = "bgeu", v1 >= v2
            else:
                self.halted, self.halt_reason = True, "illegal_instruction"
            if taken:
                next_pc = _u64(pc_before + offset)
        elif opcode == 0x03:  # LOAD
            addr = _u64(self.get_reg(rs1) + self._imm_i(insn))
            if funct3 == 0:
                mnemonic = "lb"
                self.set_reg(rd, _sext(self.read_u(addr, 1), 8))
            elif funct3 == 1:
                mnemonic = "lh"
                self.set_reg(rd, _sext(self.read_u(addr, 2), 16))
            elif funct3 == 2:
                mnemonic = "lw"
                self.set_reg(rd, _sext(self.read_u(addr, 4), 32))
            elif funct3 == 3:
                mnemonic = "ld"
                self.set_reg(rd, self.read_u(addr, 8))
            elif funct3 == 4:
                mnemonic = "lbu"
                self.set_reg(rd, self.read_u(addr, 1))
            elif funct3 == 5:
                mnemonic = "lhu"
                self.set_reg(rd, self.read_u(addr, 2))
            elif funct3 == 6:
                mnemonic = "lwu"
                self.set_reg(rd, self.read_u(addr, 4))
            else:
                self.halted, self.halt_reason = True, "illegal_instruction"
        elif opcode == 0x23:  # STORE
            addr = _u64(self.get_reg(rs1) + self._imm_s(insn))
            val = self.get_reg(rs2)
            if funct3 == 0:
                mnemonic = "sb"
                self.write_u(addr, 1, val)
            elif funct3 == 1:
                mnemonic = "sh"
                self.write_u(addr, 2, val)
            elif funct3 == 2:
                mnemonic = "sw"
                self.write_u(addr, 4, val)
            elif funct3 == 3:
                mnemonic = "sd"
                self.write_u(addr, 8, val)
            else:
                self.halted, self.halt_reason = True, "illegal_instruction"
        elif opcode == 0x13:  # OP-IMM
            imm = self._imm_i(insn)
            v1 = self.get_reg(rs1)
            shamt = (insn >> 20) & 0x3F
            if funct3 == 0:
                mnemonic = "addi"
                self.set_reg(rd, v1 + imm)
            elif funct3 == 2:
                mnemonic = "slti"
                self.set_reg(rd, 1 if _s64(v1) < imm else 0)
            elif funct3 == 3:
                mnemonic = "sltiu"
                self.set_reg(rd, 1 if v1 < _u64(imm) else 0)
            elif funct3 == 4:
                mnemonic = "xori"
                self.set_reg(rd, v1 ^ _u64(imm))
            elif funct3 == 6:
                mnemonic = "ori"
                self.set_reg(rd, v1 | _u64(imm))
            elif funct3 == 7:
                mnemonic = "andi"
                self.set_reg(rd, v1 & _u64(imm))
            elif funct3 == 1 and (insn >> 26) == 0:
                mnemonic = "slli"
                self.set_reg(rd, v1 << shamt)
            elif funct3 == 5 and (insn >> 26) == 0:
                mnemonic = "srli"
                self.set_reg(rd, v1 >> shamt)
            elif funct3 == 5 and (insn >> 26) == 0x10:
                mnemonic = "srai"
                self.set_reg(rd, _s64(v1) >> shamt)
            else:
                self.halted, self.halt_reason = True, "illegal_instruction"
        elif opcode == 0x1B:  # OP-IMM-32
            imm = self._imm_i(insn)
            v1 = self.get_reg(rs1)
            shamt = (insn >> 20) & 0x1F
            if funct3 == 0:
                mnemonic = "addiw"
                self.set_reg(rd, _s32(v1 + imm))
            elif funct3 == 1 and funct7 == 0:
                mnemonic = "slliw"
                self.set_reg(rd, _s32(_u32(v1) << shamt))
            elif funct3 == 5 and funct7 == 0:
                mnemonic = "srliw"
                self.set_reg(rd, _s32(_u32(v1) >> shamt))
            elif funct3 == 5 and funct7 == 0x20:
                mnemonic = "sraiw"
                self.set_reg(rd, _s32(_s32(v1) >> shamt))
            else:
                self.halted, self.halt_reason = True, "illegal_instruction"
        elif opcode == 0x33:  # OP (RV64I + RV64M)
            v1, v2 = self.get_reg(rs1), self.get_reg(rs2)
            shamt = v2 & 0x3F
            if funct7 == 0x01:  # RV64M
                mnemonic = _RV64M_OP_MNEMONICS[funct3]
                if "m" in self._disallowed_extensions:
                    trap = self._trap_disallowed_extension(
                        ext="m",
                        mnemonic=mnemonic,
                        pc=pc_before,
                        insn_hex=insn_hex,
                    )
                elif funct3 == 0:
                    self.set_reg(rd, _s64(v1) * _s64(v2))
                elif funct3 == 1:
                    self.set_reg(rd, _mulh_ss(v1, v2))
                elif funct3 == 2:
                    self.set_reg(rd, _mulh_su(v1, v2))
                elif funct3 == 3:
                    self.set_reg(rd, _mulh_uu(v1, v2))
                elif funct3 == 4:
                    self.set_reg(rd, _c_div_s(_s64(v1), _s64(v2), 64))
                elif funct3 == 5:
                    self.set_reg(rd, _MASK64 if v2 == 0 else v1 // v2)
                elif funct3 == 6:
                    self.set_reg(rd, _c_rem_s(_s64(v1), _s64(v2), 64))
                elif funct3 == 7:
                    self.set_reg(rd, v1 if v2 == 0 else v1 % v2)
            elif funct3 == 0 and funct7 == 0:
                mnemonic = "add"
                self.set_reg(rd, v1 + v2)
            elif funct3 == 0 and funct7 == 0x20:
                mnemonic = "sub"
                self.set_reg(rd, v1 - v2)
            elif funct3 == 1 and funct7 == 0:
                mnemonic = "sll"
                self.set_reg(rd, v1 << shamt)
            elif funct3 == 2 and funct7 == 0:
                mnemonic = "slt"
                self.set_reg(rd, 1 if _s64(v1) < _s64(v2) else 0)
            elif funct3 == 3 and funct7 == 0:
                mnemonic = "sltu"
                self.set_reg(rd, 1 if v1 < v2 else 0)
            elif funct3 == 4 and funct7 == 0:
                mnemonic = "xor"
                self.set_reg(rd, v1 ^ v2)
            elif funct3 == 5 and funct7 == 0:
                mnemonic = "srl"
                self.set_reg(rd, v1 >> shamt)
            elif funct3 == 5 and funct7 == 0x20:
                mnemonic = "sra"
                self.set_reg(rd, _s64(v1) >> shamt)
            elif funct3 == 6 and funct7 == 0:
                mnemonic = "or"
                self.set_reg(rd, v1 | v2)
            elif funct3 == 7 and funct7 == 0:
                mnemonic = "and"
                self.set_reg(rd, v1 & v2)
            else:
                self.halted, self.halt_reason = True, "illegal_instruction"
        elif opcode == 0x3B:  # OP-32 (RV64I + RV64M)
            v1, v2 = self.get_reg(rs1), self.get_reg(rs2)
            shamt = v2 & 0x1F
            if funct7 == 0x01:
                if funct3 not in _RV64M_OP32_MNEMONICS:
                    self.halted, self.halt_reason = True, "illegal_instruction"
                else:
                    mnemonic = _RV64M_OP32_MNEMONICS[funct3]
                    if "m" in self._disallowed_extensions:
                        trap = self._trap_disallowed_extension(
                            ext="m",
                            mnemonic=mnemonic,
                            pc=pc_before,
                            insn_hex=insn_hex,
                        )
                    elif funct3 == 0:
                        self.set_reg(rd, _s32(_s32(v1) * _s32(v2)))
                    elif funct3 == 4:
                        self.set_reg(rd, _s32(_c_div_s(_s32(v1), _s32(v2), 32)))
                    elif funct3 == 5:
                        u2 = _u32(v2)
                        self.set_reg(rd, _s32(_MASK32 if u2 == 0 else _u32(v1) // u2))
                    elif funct3 == 6:
                        self.set_reg(rd, _s32(_c_rem_s(_s32(v1), _s32(v2), 32)))
                    elif funct3 == 7:
                        u1, u2 = _u32(v1), _u32(v2)
                        self.set_reg(rd, _s32(u1 if u2 == 0 else u1 % u2))
            elif funct3 == 0 and funct7 == 0:
                mnemonic = "addw"
                self.set_reg(rd, _s32(v1 + v2))
            elif funct3 == 0 and funct7 == 0x20:
                mnemonic = "subw"
                self.set_reg(rd, _s32(v1 - v2))
            elif funct3 == 1 and funct7 == 0:
                mnemonic = "sllw"
                self.set_reg(rd, _s32(_u32(v1) << shamt))
            elif funct3 == 5 and funct7 == 0:
                mnemonic = "srlw"
                self.set_reg(rd, _s32(_u32(v1) >> shamt))
            elif funct3 == 5 and funct7 == 0x20:
                mnemonic = "sraw"
                self.set_reg(rd, _s32(_s32(v1) >> shamt))
            else:
                self.halted, self.halt_reason = True, "illegal_instruction"
        elif opcode == 0x73 and funct3 == 0:
            imm12 = insn >> 20
            if imm12 == 0:
                mnemonic = "ecall"
                self.halted, self.halt_reason = True, "ecall"
            elif imm12 == 1:
                mnemonic = "ebreak"
                self.halted, self.halt_reason = True, "ebreak"
            else:
                self.halted, self.halt_reason = True, "illegal_instruction"
        elif opcode == 0x57 or (opcode in (0x07, 0x27) and funct3 in (0, 5, 6, 7)):
            # RVV OP-V (vsetvli/vsetivli/vsetvl/ALU/masking) or vector load/store widths
            if "v" in self._disallowed_extensions:
                mnemonic = _rvv_trap_mnemonic(insn, opcode, funct3)
                trap = self._trap_disallowed_extension(
                    ext="v",
                    mnemonic=mnemonic,
                    pc=pc_before,
                    insn_hex=insn_hex,
                )
            else:
                mnemonic = "rvv_unsupported"
                self.halted, self.halt_reason = True, "unsupported_rvv_instruction"
        else:
            self.halted, self.halt_reason = True, "illegal_instruction"

        reg_deltas: dict[str, dict[str, int]] = {}
        for idx in range(1, 32):
            if self.regs[idx] != before_regs[idx]:
                reg_deltas[f"x{idx}"] = {"before": before_regs[idx], "after": self.regs[idx]}

        if not self.halted:
            self.pc = next_pc
        self.steps += 1
        self.histogram[mnemonic] += 1

        event = {
            "pc": pc_before,
            "next_pc": self.pc,
            "insn": insn_hex,
            "mnemonic": mnemonic,
            "reg_deltas": reg_deltas,
            "halted": self.halted,
        }
        if self.profile_name is not None:
            event["profile"] = self.profile_name
            if trap is not None:
                event["profile_trap"] = trap
        return event

    def run(
        self,
        *,
        max_steps: int = 1000,
        breakpoints: set[int] | None = None,
        watchpoints: list[tuple[str, int, str]] | None = None,
    ) -> dict[str, Any]:
        """Run up to ``max_steps`` instructions with optional breakpoints/watchpoints."""
        bp_set = breakpoints or set()
        watches = watchpoints or []
        trace: list[dict[str, Any]] = []
        watch_events: list[dict[str, Any]] = []

        if not self.halted:
            self.halt_reason = None

        while not self.halted and self.steps < max_steps:
            if self.pc in bp_set:
                self.halt_reason = "breakpoint_hit"
                break

            before_watch = [
                self.get_reg(val) if kind == "reg" else self.read_u(val, 8)
                for kind, val, _label in watches
            ]
            event = self.step()
            trace.append(event)

            triggered = False
            for (kind, val, label), before_val in zip(watches, before_watch):
                after_val = self.get_reg(val) if kind == "reg" else self.read_u(val, 8)
                if after_val != before_val:
                    watch_events.append(
                        {
                            "step": self.steps,
                            "pc": event["pc"],
                            "kind": kind,
                            "target": label,
                            "before": before_val,
                            "after": after_val,
                        }
                    )
                    triggered = True
            if triggered and not self.halted:
                self.halt_reason = "watchpoint_hit"
                break

        if not self.halted and self.halt_reason is None and self.steps >= max_steps:
            self.halt_reason = "step_limit_reached"
        summary: dict[str, Any] = {
            "steps": self.steps,
            "final_pc": self.pc,
            "halted": self.halted,
            "halt_reason": self.halt_reason,
            "registers": {f"x{i}": self.regs[i] for i in range(32)},
            "histogram": dict(self.histogram.most_common()),
            "watch_events": watch_events,
            "trace": trace,
        }
        if self.profile_name is not None:
            summary["profile"] = self._profile_summary()
        return summary


_MAX_ELF_BYTES = 64 * 1024 * 1024  # 64 MiB ceiling for experimental interpreter


def step_elf(
    elf_path: str | Path,
    *,
    max_steps: int = 100,
    sp_init: int = 0x7FFF0000,
    breakpoints: list[str] | None = None,
    watchpoints: list[str] | None = None,
    profile: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Load PT_LOAD segments of a little-endian ELF64 RISC-V binary and step it."""
    path_str = str(elf_path)
    path = Path(elf_path)

    if isinstance(max_steps, bool) or not isinstance(max_steps, int) or max_steps < 1:
        return build_envelope(
            command="runtime",
            input_path=path_str,
            status=STATUS_ERROR,
            data={"subcommand": "step", "experimental": True},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="invalid_max_steps",
                    message=f"max_steps must be a positive integer, got {max_steps!r}.",
                )
            ],
        )

    try:
        bp_set = {parse_addr(b) for b in (breakpoints or [])}
        watch_specs = [parse_watch_spec(w) for w in (watchpoints or [])]
    except ValueError as exc:
        return build_envelope(
            command="runtime",
            input_path=path_str,
            status=STATUS_ERROR,
            data={"subcommand": "step", "experimental": True},
            diagnostics=[Diagnostic(level="error", code="invalid_debug_spec", message=str(exc))],
        )

    loaded_profile: dict[str, Any] | None = None
    profile_source: str | None = None
    if profile is not None:
        if isinstance(profile, str):
            loaded_profile, profile_source, profile_err = load_profile(profile)
            if profile_err is not None or loaded_profile is None:
                err_diag = profile_err or Diagnostic(
                    level="error",
                    code="invalid_profile",
                    message=f"Failed to load target profile '{profile}'.",
                )
                return build_envelope(
                    command="runtime",
                    input_path=path_str,
                    status=STATUS_ERROR,
                    data={"subcommand": "step", "experimental": True},
                    diagnostics=[err_diag],
                )
        elif isinstance(profile, dict):
            profile_err = validate_profile_schema(profile, "inline")
            if profile_err is not None:
                return build_envelope(
                    command="runtime",
                    input_path=path_str,
                    status=STATUS_ERROR,
                    data={"subcommand": "step", "experimental": True},
                    diagnostics=[profile_err],
                )
            loaded_profile = profile
            profile_source = "inline"
        else:
            return build_envelope(
                command="runtime",
                input_path=path_str,
                status=STATUS_ERROR,
                data={"subcommand": "step", "experimental": True},
                diagnostics=[
                    Diagnostic(
                        level="error",
                        code="invalid_profile",
                        message="Target profile must be a built-in name, file path, or profile dict.",
                    )
                ],
            )

    if not path.is_file():
        return build_envelope(
            command="runtime",
            input_path=path_str,
            status=STATUS_ERROR,
            data={"subcommand": "step", "experimental": True},
            diagnostics=[
                Diagnostic(level="error", code="file_not_found", message=f"ELF file not found: {path}")
            ],
        )

    file_size = path.stat().st_size
    if file_size > _MAX_ELF_BYTES:
        return build_envelope(
            command="runtime",
            input_path=path_str,
            status=STATUS_ERROR,
            data={"subcommand": "step", "experimental": True},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="unsupported_elf",
                    message=f"ELF file exceeds interpreter limit ({file_size} bytes > {_MAX_ELF_BYTES} bytes).",
                )
            ],
        )
    raw = path.read_bytes()
    if len(raw) < 64 or raw[:4] != b"\x7fELF":
        return build_envelope(
            command="runtime",
            input_path=path_str,
            status=STATUS_ERROR,
            data={"subcommand": "step", "experimental": True},
            diagnostics=[Diagnostic(level="error", code="not_an_elf", message="Input is not a valid ELF file.")],
        )

    ei_class, ei_data = raw[4], raw[5]
    if ei_class != 2 or ei_data != 1:
        return build_envelope(
            command="runtime",
            input_path=path_str,
            status=STATUS_ERROR,
            data={"subcommand": "step", "experimental": True},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="unsupported_elf",
                    message="Experimental interpreter supports little-endian ELF64 RISC-V only.",
                )
            ],
        )

    e_machine = struct.unpack_from("<H", raw, 18)[0]
    if e_machine != 243:  # EM_RISCV
        return build_envelope(
            command="runtime",
            input_path=path_str,
            status=STATUS_ERROR,
            data={"subcommand": "step", "experimental": True},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="unsupported_machine",
                    message=f"Expected EM_RISCV (243), got {e_machine}.",
                )
            ],
        )

    e_entry = struct.unpack_from("<Q", raw, 24)[0]
    e_phoff = struct.unpack_from("<Q", raw, 32)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", raw, 54)

    if e_phnum > 0 and e_phentsize < 56:
        return build_envelope(
            command="runtime",
            input_path=path_str,
            status=STATUS_ERROR,
            data={"subcommand": "step", "experimental": True},
            diagnostics=[
                Diagnostic(
                    level="error",
                    code="unsupported_elf",
                    message=f"Invalid ELF64 program header entry size: {e_phentsize} (expected >= 56).",
                )
            ],
        )

    interp = RV64IMInterpreter(
        pc=e_entry,
        sp=sp_init,
        profile=loaded_profile,
        profile_source=profile_source,
    )
    loaded_segments = 0
    for idx in range(e_phnum):
        off = e_phoff + idx * e_phentsize
        if off + 56 > len(raw):
            break
        p_type, _p_flags, p_offset, p_vaddr, _p_paddr, p_filesz = struct.unpack_from("<IIQQQQ", raw, off)
        if p_type == 1 and p_filesz > 0:  # PT_LOAD
            if p_offset > len(raw) or p_offset + p_filesz > len(raw):
                return build_envelope(
                    command="runtime",
                    input_path=path_str,
                    status=STATUS_ERROR,
                    data={"subcommand": "step", "experimental": True},
                    diagnostics=[
                        Diagnostic(
                            level="error",
                            code="unsupported_elf",
                            message=(
                                f"Malformed PT_LOAD segment {idx}: offset={p_offset} + filesz={p_filesz} "
                                f"exceeds file size ({len(raw)})."
                            ),
                        )
                    ],
                )
            interp.load_bytes(p_vaddr, raw[p_offset : p_offset + p_filesz])
            loaded_segments += 1

    result = interp.run(max_steps=max_steps, breakpoints=bp_set, watchpoints=watch_specs)
    diagnostics: list[Diagnostic] = []
    if result.get("halt_reason") == "profile_extension_disallowed":
        trap = (result.get("profile") or {}).get("trap") or {}
        ext = str(trap.get("extension") or "?")
        prof_name = str(trap.get("profile") or interp.profile_name or "unknown")
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="profile_extension_disallowed",
                message=str(
                    trap.get("message")
                    or f"SIGILL (simulated on {prof_name}): instruction requires disallowed extension '{ext}'."
                ),
                hint=_profile_trap_hint(ext, prof_name),
            )
        )
    elif result.get("halt_reason") == "unsupported_rvv_instruction":
        diagnostics.append(
            Diagnostic(
                level="warning",
                code="unsupported_rvv_instruction",
                message=(
                    f"Stopped at 0x{result['final_pc']:x}: RVV vector instructions are not "
                    "implemented in the experimental RV64I/M/C interpreter."
                ),
                hint="Inspect RVV instructions statically with `rvkit isa` or execute via QEMU/native hardware.",
            )
        )
    caveats = [
        "Experimental RV64I/RV64IM + common RV64C subset interpreter only (no RV64A/F/D/V or Linux syscalls)."
    ]
    if loaded_profile is not None:
        caveats.append(
            "Profile-aware extension gating is a simulated educational check (no cycle counts, no Linux syscall emulation, not silicon execution)."
        )
    return build_envelope(
        command="runtime",
        input_path=path_str,
        status=STATUS_SUCCESS,
        data={
            "subcommand": "step",
            "experimental": True,
            "entry_point": e_entry,
            "loaded_segments": loaded_segments,
            "breakpoints": [f"0x{addr:x}" for addr in sorted(bp_set)],
            **result,
            "caveats": caveats,
        },
        diagnostics=diagnostics,
    )
