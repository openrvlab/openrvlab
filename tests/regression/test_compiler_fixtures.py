"""Regression tests compiling C kernels with GCC and Clang across RISC-V profiles.

Compiles into ``tmp_path`` and uses ``pytest.mark.skipif`` when optional
cross-compilers or backends are absent so the repository stays lean and CI stays green.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from openrv.binary.inspector import inspect_elf
from openrv.core.models import STATUS_SUCCESS
from openrv.isa.analyzer import analyze_isa
from openrv.validation.validator import validate_elf

COMPILER_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "compiler"

GCC = shutil.which("riscv64-linux-gnu-gcc")
CLANG = shutil.which("clang")
STRIP = shutil.which("riscv64-linux-gnu-strip")
GNU_READELF = shutil.which("riscv64-linux-gnu-readelf")
GNU_OBJDUMP = shutil.which("riscv64-linux-gnu-objdump")
LLVM_READELF = shutil.which("llvm-readelf")
LLVM_OBJDUMP = shutil.which("llvm-objdump")

_COMPILERS: list[tuple[str, str, list[str]]] = []
if GCC:
    _COMPILERS.append(("gcc", GCC, []))
if CLANG:
    _COMPILERS.append(("clang", CLANG, ["--target=riscv64-linux-gnu"]))


def _compile_obj(
    compiler_path: str,
    prefix_args: list[str],
    source_name: str,
    out_path: Path,
    *,
    march: str,
    opt_level: str,
    debug: bool = False,
) -> Path:
    argv = [
        compiler_path,
        *prefix_args,
        f"-march={march}",
        "-mabi=lp64d",
        opt_level,
        *(["-g"] if debug else []),
        "-c",
        str(COMPILER_FIXTURES / source_name),
        "-o",
        str(out_path),
    ]
    res = subprocess.run(argv, shell=False, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, f"compile failed: {argv}\nstderr={res.stderr}"
    return out_path


@pytest.mark.skipif(not _COMPILERS, reason="no RISC-V cross-compiler (gcc/clang) installed")
@pytest.mark.parametrize("toolchain,compiler_path,prefix_args", _COMPILERS, ids=[c[0] for c in _COMPILERS])
@pytest.mark.parametrize(
    "source_name,march,opt_level,profile_name",
    [
        ("scalar_loop.c", "rv64gc", "-O0", "rv64gc"),
        ("scalar_loop.c", "rv64gc", "-O2", "rv64gc"),
        ("vec_axpy.c", "rv64gcv", "-O2", "rv64gcv"),
        ("vec_axpy.c", "rv64gcv", "-O3", "rv64gcv"),
        ("vec_axpy.c", "rv64gcv_zba_zbb", "-O3", "banana-pi-f3"),
        ("bitmanip.c", "rv64gc_zba_zbb", "-O2", "visionfive2"),
    ],
)
def test_compiler_matrix_inspect_isa_validate_strict(
    tmp_path: Path,
    toolchain: str,
    compiler_path: str,
    prefix_args: list[str],
    source_name: str,
    march: str,
    opt_level: str,
    profile_name: str,
) -> None:
    obj = _compile_obj(
        compiler_path,
        prefix_args,
        source_name,
        tmp_path / f"{toolchain}_{Path(source_name).stem}_{profile_name}_{opt_level.lstrip('-')}.o",
        march=march,
        opt_level=opt_level,
    )

    ins = inspect_elf(obj)
    assert ins["schema_version"] == "1.0"
    assert ins["status"] == STATUS_SUCCESS
    assert ins["data"]["producer"]["present"] is True
    compiler_names = {c["name"] for c in ins["data"]["producer"]["compilers"]}
    assert toolchain in compiler_names

    isa = analyze_isa(obj)
    assert isa["schema_version"] == "1.0"
    assert isa["status"] == STATUS_SUCCESS
    assert isa["data"]["declared_attributes"]["parsed_arch"]["base_isa"] == "rv64i"
    if profile_name in ("rv64gcv", "banana-pi-f3"):
        assert isa["data"]["declared_attributes"]["vector_attributes"]["has_v_extension"] is True
    else:
        assert isa["data"]["declared_attributes"]["vector_attributes"]["has_v_extension"] is False

    val = validate_elf(obj, profile_name, strict=True)
    assert val["schema_version"] == "1.0"
    assert val["status"] == STATUS_SUCCESS, val["data"].get("checks")
    assert val["data"]["result"] == "pass"
    assert val["data"]["strict"] is True


@pytest.mark.skipif(not (_COMPILERS and STRIP), reason="RISC-V compiler or strip not installed")
@pytest.mark.parametrize("toolchain,compiler_path,prefix_args", _COMPILERS, ids=[c[0] for c in _COMPILERS])
def test_compiler_debug_vs_stripped_dwarf_producer(
    tmp_path: Path,
    toolchain: str,
    compiler_path: str,
    prefix_args: list[str],
) -> None:
    obj = _compile_obj(
        compiler_path,
        prefix_args,
        "scalar_loop.c",
        tmp_path / f"{toolchain}_dbg.o",
        march="rv64gc",
        opt_level="-O2",
        debug=True,
    )

    ins_dbg = inspect_elf(obj)
    assert ins_dbg["schema_version"] == "1.0"
    assert ins_dbg["status"] == STATUS_SUCCESS
    assert ins_dbg["data"]["dwarf_producer"]["status"] == "found"
    assert ins_dbg["data"]["dwarf_producer"]["present"] is True
    assert ins_dbg["data"]["dwarf_producer"]["producer_flags"] is not None

    stripped = tmp_path / f"{toolchain}_stripped.o"
    stripped.write_bytes(obj.read_bytes())
    res = subprocess.run(
        [STRIP, "--strip-all", str(stripped)],
        shell=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert res.returncode == 0, res.stderr

    ins_strip = inspect_elf(stripped)
    assert ins_strip["schema_version"] == "1.0"
    assert ins_strip["status"] == STATUS_SUCCESS
    assert ins_strip["data"]["dwarf_producer"]["status"] == "not_checked"
    assert ins_strip["data"]["dwarf_producer"]["producer_flags"] is None


@pytest.mark.skipif(
    not (_COMPILERS and GNU_READELF and GNU_OBJDUMP and LLVM_READELF and LLVM_OBJDUMP),
    reason="Both GNU and LLVM RISC-V backends plus a compiler are required",
)
@pytest.mark.parametrize("toolchain,compiler_path,prefix_args", _COMPILERS, ids=[c[0] for c in _COMPILERS])
def test_compiler_gnu_and_llvm_backend_parity(
    tmp_path: Path,
    toolchain: str,
    compiler_path: str,
    prefix_args: list[str],
) -> None:
    obj = _compile_obj(
        compiler_path,
        prefix_args,
        "vec_axpy.c",
        tmp_path / f"{toolchain}_parity.o",
        march="rv64gcv",
        opt_level="-O3",
    )

    gnu_bin = tmp_path / "gnu_bin"
    llvm_bin = tmp_path / "llvm_bin"
    gnu_bin.mkdir()
    llvm_bin.mkdir()
    (gnu_bin / "riscv64-linux-gnu-readelf").symlink_to(GNU_READELF)
    (gnu_bin / "riscv64-linux-gnu-objdump").symlink_to(GNU_OBJDUMP)
    (llvm_bin / "llvm-readelf").symlink_to(LLVM_READELF)
    (llvm_bin / "llvm-objdump").symlink_to(LLVM_OBJDUMP)

    ins_gnu = inspect_elf(obj, search_path=str(gnu_bin))
    ins_llvm = inspect_elf(obj, search_path=str(llvm_bin))
    assert ins_gnu["data"]["backend"]["readelf"]["flavor"] == "gnu"
    assert ins_llvm["data"]["backend"]["readelf"]["flavor"] == "llvm"
    assert ins_gnu["data"]["header"]["elf_class"] == ins_llvm["data"]["header"]["elf_class"]
    assert ins_gnu["data"]["header"]["endianness"] == ins_llvm["data"]["header"]["endianness"]
    assert ins_gnu["data"]["header"]["abi"] == ins_llvm["data"]["header"]["abi"]
    assert ins_gnu["data"]["producer"]["compilers"] == ins_llvm["data"]["producer"]["compilers"]

    isa_gnu = analyze_isa(obj, search_path=str(gnu_bin))
    isa_llvm = analyze_isa(obj, search_path=str(llvm_bin))
    assert isa_gnu["data"]["declared_attributes"]["parsed_arch"]["extension_names"] == (
        isa_llvm["data"]["declared_attributes"]["parsed_arch"]["extension_names"]
    )
    assert isa_gnu["data"]["declared_attributes"]["vector_attributes"] == (
        isa_llvm["data"]["declared_attributes"]["vector_attributes"]
    )
    assert isa_gnu["data"]["observed_disassembly"]["total_decoded_instructions"] == (
        isa_llvm["data"]["observed_disassembly"]["total_decoded_instructions"]
    )
