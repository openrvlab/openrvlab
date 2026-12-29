"""Regression tests ensuring every `.c` source file in the repo compiles cleanly."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from openrv.core.models import STATUS_SUCCESS
from openrv.isa.analyzer import analyze_isa

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
GCC = shutil.which("riscv64-linux-gnu-gcc")
CLANG = shutil.which("clang")
MAKE = shutil.which("make")

# Map specific C files to the minimal march/abi flags they require.
_PER_FILE_FLAGS: dict[str, tuple[str, str, bool]] = {
    # relative_posix_path: (march, mabi, link_executable)
    "tests/fixtures/vector_add.c": ("rv64gcv", "lp64d", False),
    "tests/fixtures/compiler/vec_axpy.c": ("rv64gcv", "lp64d", False),
    "tests/fixtures/compiler/bitmanip.c": ("rv64gc_zba_zbb", "lp64d", False),
    "integrations/mlir/examples/vec_add.c": ("rv64gcv", "lp64d", False),
    "research/riscv-jit/jit_poc.c": ("rv64gc", "lp64d", True),
}

_ALL_C_FILES = sorted(
    str(path.relative_to(REPO_ROOT).as_posix())
    for path in (REPO_ROOT / d for d in ("tests", "integrations", "research"))
    if path.exists()
    for path in path.rglob("*.c")
)

_FREESTANDING_C_FILES = [rel for rel in _ALL_C_FILES if not _PER_FILE_FLAGS.get(rel, ("", "", False))[2]]


def test_discovered_all_expected_c_files() -> None:
    expected = {
        "tests/fixtures/sample.c",
        "tests/fixtures/vector_add.c",
        "tests/fixtures/compiler/scalar_loop.c",
        "tests/fixtures/compiler/vec_axpy.c",
        "tests/fixtures/compiler/bitmanip.c",
        "integrations/mlir/examples/vec_add.c",
        "research/riscv-jit/jit_poc.c",
    }
    assert expected.issubset(set(_ALL_C_FILES))


@pytest.mark.skipif(GCC is None, reason="riscv64-linux-gnu-gcc not installed")
@pytest.mark.parametrize("rel_path", _ALL_C_FILES)
def test_c_file_compiles_with_riscv_gcc(tmp_path: Path, rel_path: str) -> None:
    march, mabi, link = _PER_FILE_FLAGS.get(rel_path, ("rv64gc", "lp64d", False))
    src = REPO_ROOT / rel_path
    out = tmp_path / (src.stem + ("" if link else ".o"))
    argv = [
        GCC,
        f"-march={march}",
        f"-mabi={mabi}",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        *([] if link else ["-c"]),
        str(src),
        "-o",
        str(out),
    ]
    res = subprocess.run(argv, shell=False, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, f"GCC failed for {rel_path}:\n{res.stderr}"
    assert out.is_file()

    isa = analyze_isa(out)
    assert isa["schema_version"] == "1.0"
    assert isa["status"] == STATUS_SUCCESS
    assert isa["data"]["declared_attributes"]["parsed_arch"]["base_isa"] == "rv64i"


@pytest.mark.skipif(CLANG is None, reason="clang not installed")
@pytest.mark.parametrize("rel_path", _FREESTANDING_C_FILES)
def test_freestanding_c_file_compiles_with_clang(tmp_path: Path, rel_path: str) -> None:
    march, mabi, _ = _PER_FILE_FLAGS.get(rel_path, ("rv64gc", "lp64d", False))
    src = REPO_ROOT / rel_path
    out = tmp_path / f"{src.stem}_clang.o"
    argv = [
        CLANG,
        "--target=riscv64-linux-gnu",
        f"-march={march}",
        f"-mabi={mabi}",
        "-ffreestanding",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-c",
        str(src),
        "-o",
        str(out),
    ]
    res = subprocess.run(argv, shell=False, capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, f"Clang failed for {rel_path}:\n{res.stderr}"
    assert out.is_file()


@pytest.mark.skipif(GCC is None or MAKE is None, reason="riscv64-linux-gnu-gcc or make not installed")
def test_riscv_jit_makefile_builds_cleanly(tmp_path: Path) -> None:
    target = tmp_path / "jit_poc"
    res = subprocess.run(
        [MAKE, "-C", str(REPO_ROOT / "research" / "riscv-jit"), f"TARGET={target}"],
        shell=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, res.stderr
    assert target.is_file()
    assert target.read_bytes()[:4] == b"\x7fELF"
