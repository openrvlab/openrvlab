"""Unit tests for openrv.isa.analyzer."""

from pathlib import Path

from openrv.core.models import STATUS_ERROR, STATUS_SUCCESS
from openrv.isa.analyzer import analyze_isa

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_analyze_isa_separates_declared_and_observed() -> None:
    env = analyze_isa(FIXTURES / "rv64gc.elf")
    assert env["schema_version"] == "1.0"
    assert env["command"] == "isa"
    assert env["status"] == STATUS_SUCCESS
    data = env["data"]
    assert "declared_attributes" in data
    assert "observed_disassembly" in data
    assert "supported_isa" not in data

    declared = data["declared_attributes"]
    assert declared["source"] == "elf_riscv_attributes"
    assert declared["available"] is True
    assert declared["parsed_arch"]["base_isa"] == "rv64i"
    assert "d" in declared["parsed_arch"]["extension_names"]

    observed = data["observed_disassembly"]
    assert observed["source"] == "static_disassembly"
    assert observed["available"] is True
    assert observed["total_decoded_instructions"] > 0
    # Sample has no floating-point instructions, so D is declared but NOT observed!
    assert "D" not in observed["inferred_extension_names"]
    assert "M" in observed["inferred_extension_names"]
    assert "C" in observed["inferred_extension_names"]
    assert data["limitations"]


def test_analyze_isa_rv32_fixture() -> None:
    env = analyze_isa(FIXTURES / "rv32imac.elf")
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["declared_attributes"]["parsed_arch"]["base_isa"] == "rv32i"
    assert env["data"]["declared_attributes"]["parsed_arch"]["xlen"] == 32


def test_analyze_isa_missing_all_tools() -> None:
    env = analyze_isa(FIXTURES / "rv64gc.elf", search_path="")
    assert env["status"] == STATUS_ERROR
    codes = {d["code"] for d in env["diagnostics"]}
    assert "tool_not_found" in codes


def test_analyze_isa_non_elf(tmp_path: Path) -> None:
    txt = tmp_path / "notelf.bin"
    txt.write_bytes(b"hello world")
    env = analyze_isa(txt)
    assert env["status"] == STATUS_ERROR
    assert env["diagnostics"][0]["code"] == "not_an_elf"


def test_analyze_isa_rv64gcv_separates_declared_and_observed() -> None:
    env = analyze_isa(FIXTURES / "rv64gcv.elf")
    assert env["status"] == STATUS_SUCCESS
    declared = env["data"]["declared_attributes"]
    observed = env["data"]["observed_disassembly"]

    assert declared["vector_attributes"]["declared_vector_present"] is True
    assert declared["vector_attributes"]["has_v_extension"] is True
    assert declared["vector_attributes"]["min_vlen_bits"] == 128

    assert observed["vector_summary"]["total_vector_instructions"] == 5
    assert observed["vector_summary"]["by_class"] == {
        "config": 1,
        "integer_arith": 1,
        "load_store": 3,
    }
    assert "V" in observed["inferred_extension_names"]
    assert "supported_isa" not in env["data"]


def test_analyze_isa_rvv_decode_anomaly_emits_diagnostic(monkeypatch) -> None:
    from openrv.core.models import BackendTool
    from openrv.core.runner import CommandResult

    fake_readelf = BackendTool(role="readelf", name="readelf", path="/bin/readelf", flavor="gnu", version="2.46")
    fake_objdump = BackendTool(role="objdump", name="objdump", path="/bin/objdump", flavor="gnu", version="2.46")

    def fake_discover(role, search_path=None):
        return fake_readelf if role == "readelf" else fake_objdump

    def fake_run(args, timeout=30.0):
        if "-A" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout='Tag_RISCV_arch: "rv64i2p1_v1p0_zve64d1p0_zvl128b1p0"\n',
                stderr="",
            )
        return CommandResult(
            command=list(args),
            returncode=0,
            stdout="   1000:\t0d06f757            \t.word\t0x0d06f757\n",
            stderr="",
        )

    monkeypatch.setattr("openrv.isa.analyzer.discover_tool", fake_discover)
    monkeypatch.setattr("openrv.isa.analyzer.run_tool", fake_run)

    env = analyze_isa(FIXTURES / "rv64gcv.elf")
    assert env["status"] == STATUS_SUCCESS
    codes = {d["code"] for d in env["diagnostics"]}
    assert "rvv_disassembly_decode_anomalies" in codes
    diag = next(d for d in env["diagnostics"] if d["code"] == "rvv_disassembly_decode_anomalies")
    assert "-M max" in diag["hint"]


def test_analyze_isa_rvv_declared_not_observed_emits_info(monkeypatch) -> None:
    from openrv.core.models import BackendTool
    from openrv.core.runner import CommandResult

    fake_readelf = BackendTool(role="readelf", name="readelf", path="/bin/readelf", flavor="gnu", version="2.46")
    fake_objdump = BackendTool(role="objdump", name="objdump", path="/bin/objdump", flavor="gnu", version="2.46")

    def fake_discover(role, search_path=None):
        return fake_readelf if role == "readelf" else fake_objdump

    def fake_run(args, timeout=30.0):
        if "-A" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout='Tag_RISCV_arch: "rv64i2p1_v1p0_zve64d1p0_zvl128b1p0"\n',
                stderr="",
            )
        return CommandResult(
            command=list(args),
            returncode=0,
            stdout="   1000:\t8082                \tret\n",
            stderr="",
        )

    monkeypatch.setattr("openrv.isa.analyzer.discover_tool", fake_discover)
    monkeypatch.setattr("openrv.isa.analyzer.run_tool", fake_run)

    env = analyze_isa(FIXTURES / "rv64gcv.elf")
    assert env["status"] == STATUS_SUCCESS
    codes = {d["code"] for d in env["diagnostics"]}
    assert "rvv_declared_not_observed" in codes


def test_analyze_isa_xtheadvector_emits_draft_warning_and_keeps_v1_false(monkeypatch) -> None:
    from openrv.core.models import BackendTool
    from openrv.core.runner import CommandResult

    fake_readelf = BackendTool(role="readelf", name="readelf", path="/bin/readelf", flavor="gnu", version="2.46")
    fake_objdump = BackendTool(role="objdump", name="objdump", path="/bin/objdump", flavor="gnu", version="2.46")

    def fake_discover(role, search_path=None):
        return fake_readelf if role == "readelf" else fake_objdump

    def fake_run(args, timeout=30.0):
        if "-A" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout='Tag_RISCV_arch: "rv64i2p1_m2p0_a2p1_f2p2_d2p2_c2p0_xtheadvector0p7_xspacemit1p0"\n',
                stderr="",
            )
        return CommandResult(
            command=list(args),
            returncode=0,
            stdout="   1000:\t8082                \tret\n",
            stderr="",
        )

    monkeypatch.setattr("openrv.isa.analyzer.discover_tool", fake_discover)
    monkeypatch.setattr("openrv.isa.analyzer.run_tool", fake_run)

    env = analyze_isa(FIXTURES / "rv64gc.elf")
    assert env["schema_version"] == "1.0"
    assert env["command"] == "isa"
    assert env["status"] == STATUS_SUCCESS

    vec_attr = env["data"]["declared_attributes"]["vector_attributes"]
    assert vec_attr["declared_vector_present"] is False
    assert vec_attr["has_v_extension"] is False
    assert vec_attr["draft_rvv_0p7_detected"] is True
    assert vec_attr["vendor_vector_extensions"] == ["xtheadvector"]
    assert env["data"]["declared_attributes"]["parsed_arch"]["vendor_extensions"] == [
        "xspacemit",
        "xtheadvector",
    ]

    codes = {d["code"] for d in env["diagnostics"]}
    assert "draft_rvv_0p7_declared" in codes
    assert "rvv_declared_not_observed" not in codes


def test_analyze_isa_missing_riscv_attributes_preserves_schema(monkeypatch) -> None:
    from openrv.core.models import BackendTool
    from openrv.core.runner import CommandResult

    fake_readelf = BackendTool(role="readelf", name="readelf", path="/bin/readelf", flavor="gnu", version="2.46")
    fake_objdump = BackendTool(role="objdump", name="objdump", path="/bin/objdump", flavor="gnu", version="2.46")

    def fake_discover(role, search_path=None):
        return fake_readelf if role == "readelf" else fake_objdump

    def fake_run(args, timeout=30.0):
        if "-A" in args:
            return CommandResult(command=list(args), returncode=0, stdout="", stderr="")
        return CommandResult(
            command=list(args),
            returncode=0,
            stdout="   1000:\t8082                \tret\n",
            stderr="",
        )

    monkeypatch.setattr("openrv.isa.analyzer.discover_tool", fake_discover)
    monkeypatch.setattr("openrv.isa.analyzer.run_tool", fake_run)

    env = analyze_isa(FIXTURES / "rv64gc.elf")
    assert env["schema_version"] == "1.0"
    assert env["command"] == "isa"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["declared_attributes"]["available"] is True
    assert env["data"]["declared_attributes"]["present"] is False
    assert env["data"]["declared_attributes"]["vector_attributes"] is None
    assert any(d["code"] == "missing_riscv_attributes" for d in env["diagnostics"])


def test_analyze_isa_stripped_elf_preserves_schema_and_analysis(monkeypatch, tmp_path: Path) -> None:
    from openrv.core.models import BackendTool
    from openrv.core.runner import CommandResult

    # Minimal synthetic ELF64 RISC-V header matching validate_elf_file().
    stripped = tmp_path / "stripped.elf"
    stripped.write_bytes((FIXTURES / "rv64gc.elf").read_bytes())

    fake_readelf = BackendTool(role="readelf", name="readelf", path="/bin/readelf", flavor="gnu", version="2.46")
    fake_objdump = BackendTool(role="objdump", name="objdump", path="/bin/objdump", flavor="gnu", version="2.46")

    def fake_discover(role, search_path=None):
        return fake_readelf if role == "readelf" else fake_objdump

    def fake_run(args, timeout=30.0):
        if "-A" in args:
            return CommandResult(
                command=list(args),
                returncode=0,
                stdout='Tag_RISCV_arch: "rv64i2p1_m2p0_a2p1_c2p0_xspacemit1p0"\n',
                stderr="",
            )
        # Simulate stripped binary disassembly with no function symbol headers.
        return CommandResult(
            command=list(args),
            returncode=0,
            stdout=(
                "Disassembly of section .text:\n"
                "   1000:\t00000013            \tnop\n"
                "   1004:\t8082                \tret\n"
            ),
            stderr="",
        )

    monkeypatch.setattr("openrv.isa.analyzer.discover_tool", fake_discover)
    monkeypatch.setattr("openrv.isa.analyzer.run_tool", fake_run)

    env = analyze_isa(stripped)
    assert env["schema_version"] == "1.0"
    assert env["command"] == "isa"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["declared_attributes"]["parsed_arch"]["vendor_extensions"] == ["xspacemit"]
    assert env["data"]["observed_disassembly"]["total_decoded_instructions"] == 2
    assert env["diagnostics"] == []


def test_analyze_isa_stripped_elf_with_real_strip_when_available(tmp_path: Path) -> None:
    import shutil
    import subprocess

    strip_bin = shutil.which("riscv64-linux-gnu-strip")
    if not strip_bin:
        return

    stripped = tmp_path / "rv64gc_stripped.elf"
    stripped.write_bytes((FIXTURES / "rv64gc.elf").read_bytes())
    res = subprocess.run([strip_bin, "--strip-all", str(stripped)], shell=False, capture_output=True, text=True, timeout=15)
    assert res.returncode == 0, res.stderr

    env = analyze_isa(stripped)
    assert env["schema_version"] == "1.0"
    assert env["command"] == "isa"
    assert env["status"] == STATUS_SUCCESS
    assert env["data"]["observed_disassembly"]["available"] is True
