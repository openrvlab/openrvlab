# OpenRV Lab Governance

OpenRV Lab is currently a **founder-led open-source project** (`openrvlab/openrvlab`). This document describes how decisions are made today, how changes land, and how contributors grow into co-maintainers.

## 1. Current Stage & Maintainers

- **Model:** Single-maintainer / BDFL stage while the project establishes its initial contributor base and hardware validation corpus.
- **Maintainer responsibilities:** Final merge approval on `main`, release tagging, public interface stewardship (`rvkit` CLI and `schema_version: "1.0"` JSON envelope), security triage, and keeping documentation aligned with verified evidence.

## 2. Standard Contribution Workflow

All changes — including maintainer changes — follow one transparent lifecycle (see [CONTRIBUTING.md](CONTRIBUTING.md)):

```text
Issue -> Branch -> Implementation -> PR -> Review -> Merge
```

1. **Issue first:** Open or claim a GitHub issue with clear scope, constraints, and acceptance criteria.
2. **Branch:** Create a short-lived branch off up-to-date `main` (`feat/`, `fix/`, `docs/`, `chore/`, `research/`).
3. **Implementation:** Use Conventional Commits, prefer Python stdlib modules (zero mandatory third-party runtime dependencies), invoke external tools strictly with `shell=False`, and preserve `schema_version: "1.0"` backwards compatibility.
4. **Pull Request:** Open a PR targeting `main` linking the issue (`Closes #<id>`) with exact verification outputs (e.g., `pytest -q` counts).
5. **Review & Merge:** CI must pass (`pytest`), and claims must match actual evidence before merging.

## 3. Evidence-First Rules for Board Profiles

Every built-in profile in `src/openrv/validation/profiles/` must obey three strict rules:

1. **Never claim unverified silicon execution.** A profile stays labeled **`provisional`** until native validation artifacts (`validation-report.md` / `meta.env` / JSON smoke outputs) from real hardware are archived under `docs/hardware/reports/` or verified via Cloud-V CI in [`.github/workflows/riscv-hardware.yml`](.github/workflows/riscv-hardware.yml).
2. **Separate draft/vendor extensions from ratified specs.** For example, T-Head `XTheadVector` 0.7.1 boards (`licheepi-4a`, `milkv-meles`, `milkv-pioneer`) must disallow ratified RVV 1.0 (`v`).
3. **Schema & tests required.** Every added or modified profile must pass `tests/unit/test_validation_loader.py` and clearly document its `elf_class`, `abi`, `required_base_isa`, `required_extensions`, and `disallowed_extensions`.

## 4. Public Interfaces & Versioning

- The `rvkit` CLI and `schema_version: "1.0"` JSON envelope are public contracts.
- Additive fields are allowed under `schema_version: "1.0"`. Breaking changes require explicit discussion in an issue and a documented schema/version bump.
- Releases follow Semantic Versioning (`pyproject.toml`, `CHANGELOG.md`, and `docs/releases/`).

## 5. Path to Co-Maintainer

OpenRV Lab welcomes dedicated contributors into co-maintainer roles based on sustained, trustworthy stewardship rather than arbitrary titles or sponsorship. Typical progression:

1. **Contributor:** Land focused PRs (board profiles, hardware reports, fixtures, docs, tests, or CLI features) following the standard workflow.
2. **Trusted Reviewer:** Consistently review PRs, triage issues, and help uphold evidence-first accuracy and test quality across one or more areas (Binary/ELF, ISA, Validation/Profiles, Compiler/MLIR, Runtime, Hardware CI, or Docs).
3. **Co-Maintainer:** Invited by existing maintainers once a track record of thoughtful PRs and reviews is established; gains merge/triage permissions for the project or owned subsystem.

## 6. Conflict Resolution & Conduct

- Technical disagreements are resolved openly in GitHub issues/PRs using reproducible evidence (tool outputs, specs, tests, hardware logs).
- Sponsorship or organizational affiliation never buys control over technical decisions or governance.
- Community behavior is governed by [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
