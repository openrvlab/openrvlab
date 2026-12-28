# Contributing to OpenRV Lab

Thank you for contributing to **OpenRV Lab**! Keep changes small, focused, verifiable, and honest about analysis scope and limitations.

## Workflow lifecycle

All changes follow this workflow:

```text
Issue -> Branch -> Implementation -> PR -> Review -> Merge
```

1. **Issue** — Open or claim a GitHub issue describing the problem, feature, or research question (use the templates under `.github/ISSUE_TEMPLATE/`).
2. **Branch** — Branch from an up-to-date `main`:
   ```bash
   git checkout main
   git pull origin main
   git checkout -b <type>/<short-slug>
   ```
3. **Implementation** — Make small, atomic commits using [Conventional Commits](https://www.conventionalcommits.org/).
4. **Pull Request** — Push your branch and open a PR using `.github/PULL_REQUEST_TEMPLATE.md`, linking the related issue (`Closes #<number>`).
5. **Review** — Address review comments and ensure CI (`pytest`) is green.
6. **Merge** — Once approved and green, the PR is merged into `main`.

## Branch naming

Use lowercase kebab-case slugs with one of these prefixes:

- `feature/<slug>` — new user-facing capability
- `fix/<slug>` — bug fix
- `docs/<slug>` — documentation, templates, release notes
- `refactor/<slug>` — internal cleanup with no intended behavior change
- `research/<slug>` — exploratory analysis, benchmarks, or prototypes
- `chore/<slug>` — build, CI, dependencies, or repository maintenance

## Commit style

Follow Conventional Commits:

- `feat:` / `feat(scope):` — new feature
- `fix:` / `fix(scope):` — bug fix
- `docs:` — documentation
- `test:` — tests or fixtures
- `refactor:` — code restructuring
- `ci:` — GitHub Actions / CI configuration
- `chore:` — maintenance

Keep commits small and logical rather than batching unrelated changes.

## Development & testing

Set up a local environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Run the test suite before opening or updating a PR:

```bash
pytest -q
```

Guidelines:

- Prefer standard library modules for runtime code; avoid adding runtime dependencies unnecessarily.
- Invoke external tools (`readelf`, `objdump`, etc.) via argument arrays (`shell=False`) with timeouts. Never execute arbitrary or untrusted ELF binaries in tests.
- Distinguish clearly between declared ELF metadata, static disassembly observations, emulated execution (QEMU), and physical hardware measurements.
- Record tool versions and environments accurately.

## Public interfaces & documentation

The `rvkit` CLI and v1.0 JSON envelope (`schema_version: "1.0"`) are public interfaces:

- Update [docs/cli-reference/commands.md](docs/cli-reference/commands.md) for any CLI flag, command, or exit-code change.
- Update [docs/architecture/json-schema.md](docs/architecture/json-schema.md) and tests for any JSON output schema change.
- Keep `openrv_version` and schema versioning accurate and note any breaking changes in `CHANGELOG.md`.

## Security

Do **not** open public issues for security vulnerabilities. See [SECURITY.md](SECURITY.md).
