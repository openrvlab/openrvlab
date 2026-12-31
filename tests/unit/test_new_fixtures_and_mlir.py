"""Smoke tests for curated C fixtures and MLIR lowering examples."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from openrv.compiler.builder import build_with_profile
from openrv.core.models import STATUS_SUCCESS

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
MLIR_DIR = FIXTURES / "mlir"


@pytest.mark.skipif(
    shutil.which("riscv64-linux-gnu-gcc") is None,
    reason="riscv64-linux-gnu-gcc not installed",
)
@pytest.mark.parametrize(
    "fixture_name,profile_name,nostdlib",
    [
        ("dot_product.c", "banana-pi-f3", True),
        ("bitmanip_crc.c", "visionfive2", True),
        ("rv32_gpio_blink.c", "rv64gc", True),
        ("hosted_axpy_main.c", "banana-pi-f3", False),
        ("step_demo.c", "visionfive2", True),
    ],
)
def test_curated_c_fixtures_build_and_validate_strict(
    tmp_path: Path,
    fixture_name: str,
    profile_name: str,
    nostdlib: bool,
) -> None:
    out_elf = tmp_path / f"{Path(fixture_name).stem}.{profile_name}.elf"
    env = build_with_profile(
        FIXTURES / fixture_name,
        profile_name,
        output_path=out_elf,
        nostdlib=nostdlib,
        validate=True,
    )
    assert env["status"] == STATUS_SUCCESS, env
    assert out_elf.is_file()
    assert env["data"]["post_build"]["validate_result"] == "pass"


def test_mlir_examples_exist_and_are_documented() -> None:
    readme = (MLIR_DIR / "README.md").read_text(encoding="utf-8")
    for name in ("saxpy.mlir", "reduction_sum.mlir", "matmul_tile.mlir"):
        path = MLIR_DIR / name
        assert path.is_file()
        assert name in readme


@pytest.mark.skipif(shutil.which("mlir-opt") is None, reason="mlir-opt not installed")
@pytest.mark.parametrize("name", ["saxpy.mlir", "reduction_sum.mlir", "matmul_tile.mlir"])
def test_mlir_examples_parse_with_mlir_opt(name: str) -> None:
    mlir_opt = shutil.which("mlir-opt")
    assert mlir_opt is not None
    proc = subprocess.run(
        [mlir_opt, "--verify-diagnostics", str(MLIR_DIR / name)],
        shell=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"mlir-opt failed on {name}:\n{proc.stderr}"
