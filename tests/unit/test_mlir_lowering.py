"""Unit and optional end-to-end tests for `integrations/mlir/lower.py`."""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
MLIR_LOWER_PATH = REPO_ROOT / "integrations" / "mlir" / "lower.py"
VEC_ADD_MLIR = REPO_ROOT / "integrations" / "mlir" / "examples" / "vec_add.mlir"

_SPEC = importlib.util.spec_from_file_location("openrv_mlir_lower", MLIR_LOWER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MLIR_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MLIR_MOD)

build_stage_commands = _MLIR_MOD.build_stage_commands
lower_mlir = _MLIR_MOD.lower_mlir

_ALL_MLIR_TOOLS_AVAILABLE = all(
    shutil.which(tool) is not None for tool in ("mlir-opt", "mlir-translate", "llc")
)


def test_lower_mlir_missing_all_tools_returns_structured_status(tmp_path: Path) -> None:
    res = lower_mlir(VEC_ADD_MLIR, tmp_path / "out.s", search_path="")
    assert res["status"] == "missing_tool"
    assert res["missing_tools"] == ["mlir-opt", "mlir-translate", "llc"]
    assert res["stages"] == []
    assert res["output_path"] is None


def test_lower_mlir_partial_missing_tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        _MLIR_MOD,
        "probe_mlir_tools",
        lambda search_path=None, timeout=5.0: {
            "mlir-opt": {"found": True, "path": "/bin/mlir-opt", "version": "LLVM 23.1.8"},
            "mlir-translate": {"found": False, "path": None, "version": None},
            "llc": {"found": True, "path": "/bin/llc", "version": "LLVM 23.1.8"},
        },
    )
    res = lower_mlir(VEC_ADD_MLIR, tmp_path / "out.s")
    assert res["status"] == "missing_tool"
    assert res["missing_tools"] == ["mlir-translate"]


def test_build_stage_commands_and_mocked_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_tools = {
        "mlir-opt": {"found": True, "path": "/opt/bin/mlir-opt", "version": "LLVM 23.1.8"},
        "mlir-translate": {"found": True, "path": "/opt/bin/mlir-translate", "version": "LLVM 23.1.8"},
        "llc": {"found": True, "path": "/opt/bin/llc", "version": "LLVM 23.1.8"},
    }
    cmds = build_stage_commands(
        fake_tools,
        input_path=VEC_ADD_MLIR,
        llvm_dialect_path=tmp_path / "d.mlir",
        llvm_ir_path=tmp_path / "d.ll",
        output_path=tmp_path / "out.o",
        arch="riscv64",
        mattr="+v",
        emit="obj",
    )
    assert [name for name, _ in cmds] == ["mlir-opt", "mlir-translate", "llc"]
    assert all(isinstance(argv, list) for _, argv in cmds)
    llc_argv = dict(cmds)["llc"]
    assert "-march=riscv64" in llc_argv
    assert "-mattr=+v" in llc_argv
    assert "-filetype=obj" in llc_argv

    recorded: list[list[str]] = []

    def fake_run_stage(argv: list[str], *, timeout: float) -> dict[str, Any]:
        recorded.append(argv)
        return {
            "argv": argv,
            "returncode": 0,
            "stdout": "",
            "stderr": "",
            "timed_out": False,
            "error": None,
            "elapsed_ms": 1.25,
        }

    monkeypatch.setattr(_MLIR_MOD, "probe_mlir_tools", lambda search_path=None, timeout=5.0: fake_tools)
    monkeypatch.setattr(_MLIR_MOD, "_run_stage", fake_run_stage)

    res = lower_mlir(VEC_ADD_MLIR, tmp_path / "out.s", emit="asm")
    assert res["status"] == "success"
    assert len(recorded) == 3
    assert recorded[0][0] == "/opt/bin/mlir-opt"
    assert recorded[1][0] == "/opt/bin/mlir-translate"
    assert recorded[2][0] == "/opt/bin/llc"
    assert "-filetype=asm" in recorded[2]


def test_lower_mlir_missing_input_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_tools = {
        "mlir-opt": {"found": True, "path": "/opt/bin/mlir-opt", "version": "LLVM 23.1.8"},
        "mlir-translate": {"found": True, "path": "/opt/bin/mlir-translate", "version": "LLVM 23.1.8"},
        "llc": {"found": True, "path": "/opt/bin/llc", "version": "LLVM 23.1.8"},
    }
    monkeypatch.setattr(_MLIR_MOD, "probe_mlir_tools", lambda search_path=None, timeout=5.0: fake_tools)
    res = lower_mlir(tmp_path / "missing.mlir", tmp_path / "out.s")
    assert res["status"] == "error"
    assert "does not exist" in res["error"]


@pytest.mark.skipif(not _ALL_MLIR_TOOLS_AVAILABLE, reason="mlir-opt/mlir-translate/llc not installed")
def test_lower_mlir_end_to_end_vec_add_obj(tmp_path: Path) -> None:
    out_obj = tmp_path / "vec_add.o"
    res = lower_mlir(VEC_ADD_MLIR, out_obj, arch="riscv64", mattr="+v", emit="obj")
    assert res["status"] == "success", res.get("error")
    assert out_obj.is_file()
    raw = out_obj.read_bytes()
    assert raw[:4] == b"\x7fELF"
    assert len(res["stages"]) == 3
    assert all(stage["returncode"] == 0 for stage in res["stages"])


def test_lower_mlir_enable_vector_pipeline_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_tools = {
        "mlir-opt": {"found": True, "path": "/opt/bin/mlir-opt", "version": "LLVM 23.1.8"},
        "mlir-translate": {"found": True, "path": "/opt/bin/mlir-translate", "version": "LLVM 23.1.8"},
        "llc": {"found": True, "path": "/opt/bin/llc", "version": "LLVM 23.1.8"},
    }
    recorded: list[list[str]] = []

    def fake_run_stage(argv: list[str], *, timeout: float) -> dict[str, Any]:
        recorded.append(argv)
        return {
            "argv": argv,
            "returncode": 0,
            "stdout": "",
            "stderr": "",
            "timed_out": False,
            "error": None,
            "elapsed_ms": 1.0,
        }

    monkeypatch.setattr(_MLIR_MOD, "probe_mlir_tools", lambda search_path=None, timeout=5.0: fake_tools)
    monkeypatch.setattr(_MLIR_MOD, "_run_stage", fake_run_stage)

    res = lower_mlir(VEC_ADD_MLIR, tmp_path / "out.o", emit="obj", enable_vector=True)
    assert res["status"] == "success"
    assert res["pipeline"] == "linalg-to-vector"
    assert res["enable_vector"] is True
    assert "--affine-super-vectorize=virtual-vector-size=4" in recorded[0]
    assert "--convert-vector-to-scf" in recorded[0]
    assert "-march=riscv64" in recorded[2]
    assert "-mattr=+v" in recorded[2]


@pytest.mark.skipif(not _ALL_MLIR_TOOLS_AVAILABLE, reason="mlir-opt/mlir-translate/llc not installed")
def test_lower_mlir_vectorized_end_to_end_emits_rvv(tmp_path: Path) -> None:
    from openrv.isa.analyzer import analyze_isa

    out_obj = tmp_path / "vec_add_vec.o"
    res = lower_mlir(VEC_ADD_MLIR, out_obj, arch="riscv64", mattr="+v", emit="obj", enable_vector=True)
    assert res["status"] == "success", res.get("error")
    assert res["pipeline"] == "linalg-to-vector"

    isa = analyze_isa(out_obj)
    vec_obs = isa["data"]["observed_disassembly"]["vector_summary"]
    assert vec_obs["total_vector_instructions"] > 0
    vec_mnemonics = {item["mnemonic"] for item in vec_obs.get("mnemonics") or []}
    assert "vsetivli" in vec_mnemonics or "vsetvli" in vec_mnemonics
