# Security Policy

OpenRV Lab (`rvkit`) inspects binary inputs that may be untrusted and invokes external toolchain utilities. Security reports are appreciated and taken seriously.

## Supported versions

| Version | Supported |
| --- | --- |
| `0.5.x` | Yes |
| `0.1.x` – `0.4.x` | No (upgrade to `0.5.x`) |

## Scope

Security issues in OpenRV Lab's Python CLI (`src/openrv/`), profile/report parsing, HTML/Markdown output escaping, and repository scripts (`scripts/validate_env.sh`) are in scope. Vulnerabilities in external toolchain binaries (`readelf`, `objdump`, `gcc`, `clang`, `qemu-riscv64`, `perf`) should be reported upstream. Note that `rvkit bench` and `rvkit runtime profile` intentionally execute the user-specified target binary.

## Reporting a vulnerability

**Please do not report security vulnerabilities through public GitHub issues or pull requests.**

Instead, please use one of the following private channels:

1. **GitHub Private Vulnerability Reporting (preferred):**  
   https://github.com/openrvlab/openrvlab/security/advisories/new
2. **Email:**  
   Contact the maintainers privately via the security contact email listed on the OpenRV Lab GitHub organization / repository profile.

Please include in your report:

- A description of the issue and potential impact.
- Affected version (`rvkit --version`) and environment (OS, Python, backend tool versions).
- Minimal steps to reproduce (avoid sending sensitive or proprietary binaries when a small synthetic reproducer suffices).

## Response expectations

This is an early-stage open-source project maintained on a best-effort basis. We aim to acknowledge reports promptly, validate the issue, and coordinate a fix and disclosure timeline with the reporter before publishing details.
