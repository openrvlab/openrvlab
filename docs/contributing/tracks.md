# Contribution Tracks

Whether you have **30 minutes**, **2 hours**, or a **weekend**, there is a clear, self-contained way to contribute to OpenRV Lab. Every track follows the same workflow in [CONTRIBUTING.md](../../CONTRIBUTING.md): **Issue → Branch → PR → Review → Merge**.

---

## 1. Hardware Contributors

Have a physical RISC-V SBC, dev kit, or MCU board on your desk? Real hardware reports are the most valuable evidence in the ecosystem.

| Effort | Task | Output |
| --- | --- | --- |
| **30 min** | Run `./scripts/validate_env.sh --label <board> --mode native` on your board and paste `validation-report.md` into an issue (or [#6](https://github.com/openrvlab/openrvlab/issues/6) for Orange Pi RV2). | Verified native hardware snapshot |
| **2 hrs** | Promote a `provisional` board profile to verified status by archiving its report under `docs/hardware/reports/<board>/` and updating [compatibility-matrix.md](../hardware/compatibility-matrix.md). | Draft PR via `scripts/validate_env.sh --auto-pr` |
| **Weekend** | Capture real `perf stat` and `rvkit bench` numbers on native RVV 1.0 silicon for [`docs/research/mlir-llvm-codegen.md`](../research/mlir-llvm-codegen.md) or run [`research/riscv-jit/`](../../research/riscv-jit/jit_poc.c) natively. | Reproducible hardware benchmark report |

## 2. Python Developers

Core `rvkit` uses **zero third-party runtime dependencies** (pure Python 3.10+ standard library) and runs `pytest` without needing a RISC-V board.

| Effort | Task | Output |
| --- | --- | --- |
| **30 min** | Improve an error message, CLI hint, or edge-case unit test in `tests/unit/` using captured tool output fixtures. | Small focused PR |
| **2 hrs** | Polish one of the 6 stdlib `curses` TUIs (`build`, `inspect`, `isa`, `validate`, `runtime step`, `compiler matrix`) or add keyboard shortcuts / narrow-terminal tests. | UI/UX improvement PR |
| **Weekend** | Expand the experimental `RV64IMInterpreter` (`src/openrv/runtime/`) with additional RV64C / M / RVV 1.0 subset instructions and clean undo-snapshot tests. | Runtime feature PR |

## 3. Compiler Enthusiasts

Interested in GCC, Clang, LLVM, MLIR, RVV 1.0 codegen, or ELF metadata?

| Effort | Task | Output |
| --- | --- | --- |
| **30 min** | Add a GCC vs. Clang comparison kernel under `tests/fixtures/compiler/` or `tests/fixtures/` with zero `-Wall -Wextra -Werror` warnings. | New fixture PR |
| **2 hrs** | Add an MLIR lowering example under `tests/fixtures/mlir/` verified with `integrations/mlir/lower.py` (scalar + `--enable-vector`) and document its observed output. | MLIR fixture PR |
| **Weekend** | Improve `integrations/mlir/lower.py` vectorization pipelines, compare LLVM `23+` vs. GCC `15+` `vsetvli`/LMUL choices, or harden DWARF `DW_AT_producer` / linker-hint parsing. | Compiler analysis PR |

## 4. Students & Educators

OpenRV Lab is built to make RISC-V toolchains tangible instead of a black box.

| Effort | Task | Output |
| --- | --- | --- |
| **30 min** | Try the 60-second quickstart in [README.md](../../README.md) and open an issue for anything confusing, surprising, or poorly worded. | Usability feedback issue |
| **2 hrs** | Write a short classroom lab worksheet walking students through `rvkit build -i` → `rvkit isa -i` → `rvkit runtime step -i` using `step_demo.c` or `bitmanip_crc.c`. | Teaching guide PR |
| **Weekend** | Build a small multi-week course module comparing hosted vs. `--nostdlib`, scalar vs. RVV 1.0 (`dot_product.c`), and `visionfive2` vs. `banana-pi-f3` trap gating. | Curriculum module PR |

## 5. Docs & Community

Great documentation turns a working CLI into a tool people actually adopt and trust.

| Effort | Task | Output |
| --- | --- | --- |
| **30 min** | Fix a typo, clarify a flag in [docs/cli-reference/commands.md](../cli-reference/commands.md), or add a missing board profile JSON (~20 lines + schema test). | Clean docs/profile PR |
| **2 hrs** | Keep [docs/guides/custom-profiles.md](../guides/custom-profiles.md) and [docs/hardware/compatibility-matrix.md](../hardware/compatibility-matrix.md) aligned with new profiles and archived reports. | Accuracy PR |
| **Weekend** | Create a crisp walkthrough post, talk demo script, or reproducible workshop guide demonstrating declared vs. emitted vs. executed evidence layers with `rvkit`. | Community showcase / guide PR |

---

## Need a Starting Point?

- Browse issues labeled [`good first issue`](https://github.com/openrvlab/openrvlab/labels/good%20first%20issue) or [`help wanted`](https://github.com/openrvlab/openrvlab/labels/help%20wanted).
- Check [GOVERNANCE.md](../../GOVERNANCE.md) to see how contributors grow into co-maintainers.
- Follow [CODE_OF_CONDUCT.md](../../CODE_OF_CONDUCT.md) in all project spaces.
