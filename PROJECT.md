# OpenRV Lab --- Project Overview

**Project status:** Active development (current release: `v0.5.0`, plus post-`0.5.0` additions on `main`)\
**Working name:** OpenRV Lab\
**Initial release target:** `0.1.0` --- RISC-V Binary Intelligence (shipped); **Current release:** `v0.5.0` (see `CHANGELOG.md` and `pytest` for live suite counts)\
**Project model:** Founder-led, open-source engineering toolkit\
**Primary platform:** Linux; initial hardware reference: Orange Pi RV2 (physical validation pending) + verified Cloud-V native CI boards (`banana-pi-f3`, `starfive-visionfive-2-v1.3b`; `milkv-jupiter2` configured for RVA23)\
**License:** Apache License 2.0

> Explore. Analyze. Optimize. Validate.

## 1. Executive summary

OpenRV Lab is an open-source engineering toolkit for the RISC-V
ecosystem. It aims to help engineers understand, inspect, validate,
compare, and benchmark RISC-V software and the systems on which it runs.

The project will initially integrate with established tools such as
LLVM, GNU binutils, and QEMU rather than attempting to replace them. Its
first releases will provide a practical workflow around ELF and ISA
inspection, target-profile validation, and reproducible benchmarking.
Later work may explore LLVM/MLIR integration, compiler experiments,
profiling, and native RISC-V runtime or JIT research.

OpenRV Lab is intended for compiler engineers, architecture and hardware
developers, firmware engineers, performance engineers, researchers,
educators, and other members of the RISC-V community.

The Orange Pi RV2 is the project's first reference development board. It
is a validation target, not a platform restriction: the toolkit should
support other RISC-V systems and emulated environments where practical.

## 2. Vision, mission, and principles

### Vision

Build a trusted, extensible open-source engineering toolkit that
improves how the RISC-V community analyzes, validates, and optimizes
software and hardware systems.

### Mission

Provide reliable, reproducible, and accessible tools that connect
existing RISC-V development workflows, expose useful engineering
information, and create a foundation for future compiler and runtime
research.

### Engineering principles

1.  **Useful before ambitious.** Deliver a small tool that solves real
    problems before building a new compiler or runtime.
2.  **Integrate, do not duplicate.** Reuse LLVM, GCC, GNU binutils,
    QEMU, and other mature projects where appropriate.
3.  **Evidence over claims.** Clearly distinguish static analysis from
    runtime measurements and report limitations.
4.  **Reproducibility.** Record tool versions, target details, flags,
    workload identity, and relevant environment information.
5.  **Open by default.** Keep core workflows usable without proprietary
    services or mandatory network access.
6.  **Modular architecture.** Keep the core small and make integrations
    and future research components optional.
7.  **Community-led quality.** Welcome contributions while maintaining
    clear review, testing, and compatibility standards.

## 3. Goals and non-goals

### Initial goals

-   Inspect RISC-V ELF binaries and expose useful metadata.
-   Analyze declared RISC-V architecture attributes and statically
    observed instruction usage.
-   Validate binaries against explicit target profiles and user-defined
    expectations.
-   Run repeatable benchmarks and produce machine-readable and
    human-readable reports.
-   Integrate with existing toolchains and QEMU.
-   Provide documentation, tests, and a contributor-friendly development
    process.

### Long-term goals

-   Compare binaries and benchmark results across builds and targets.
-   Integrate with LLVM and MLIR for compiler experimentation.
-   Support multiple RISC-V boards, emulators, and target profiles.
-   Explore profiling, optimization experiments, interpreters, and
    native JIT execution.
-   Build an ecosystem of extensions, integrations, test profiles, and
    community-maintained workflows.

### Non-goals for the first release

-   Replacing GCC, LLVM, GNU binutils, QEMU, GDB, or vendor toolchains.
-   Claiming complete hardware conformance or formal ISA verification.
-   Guaranteeing that a binary will run on a physical CPU solely from
    ELF metadata.
-   Claiming performance improvements without controlled measurements.
-   Shipping a production-grade JIT or a new general-purpose compiler.
-   Supporting every RISC-V extension, ABI, operating system, or board
    in v0.1.0.

## 4. Intended users and use cases

  -----------------------------------------------------------------------
  Audience                            Example use
  ----------------------------------- -----------------------------------
  Compiler engineers                  Inspect generated binaries and
                                      compare compiler outputs

  Architecture engineers              Review ISA attributes and
                                      instruction usage

  Hardware developers                 Check software artifacts against
                                      documented target profiles

  Firmware developers                 Inspect ELF layout, ABI, and target
                                      compatibility

  Performance engineers               Run repeatable workloads and retain
                                      benchmark metadata

  Researchers and educators           Build reproducible experiments and
                                      teach RISC-V tool workflows
  -----------------------------------------------------------------------

Representative workflows:

-   Inspect an ELF file produced by a RISC-V cross-toolchain.
-   Determine the architecture attributes declared by the binary.
-   Review instruction usage inferred from disassembly.
-   Check a binary against a named target profile.
-   Execute a workload through QEMU when the required emulator is
    installed.
-   Run repeated benchmarks and save a JSON report for later comparison.

## 5. Product scope and modules

The command-line interface is exposed through a single `rvkit` command
(`openrv` was the initial working name in the original proposal; the
Python package namespace remains `src/openrv/`).

  -----------------------------------------------------------------------
  Module                  Responsibility          Status / priority
  ----------------------- ----------------------- -----------------------
  `rv-inspect`            ELF metadata, sections, **Shipped** (P0)
                          segments, symbols,      
                          relocations, sizes,     
                          `.comment` producer     
                          metadata                

  `rv-isa`                Declared architecture   **Shipped** (P0)
                          attributes and          
                          statically observed     
                          instruction usage       
                          (RVV 1.0, vendor/draft  
                          RVV 0.7.1 separation)   

  `rv-validate`           Checks against explicit **Shipped** (P0)
                          architecture, ABI, and  
                          tool availability       
                          profiles (`--strict`,   
                          `--format summary`)     

  `rv-bench`              Repeated workload       **Shipped** (P1)
                          execution and benchmark 
                          metadata (`native` vs.  
                          `emulated`)             

  `rv-compare`            Compare `inspect`,      **Shipped** (P1)
                          `isa`, and `bench`      
                          JSON reports            

  `rv-compiler`           DWARF/linker metadata,  **Shipped (`v0.5.0`)**
                          LLVM/GCC build & matrix (P2)
                          wrappers, optional MLIR 
                          integration             

  `rv-runtime`            Interpreter, profiling, **Experimental on `main`**
                          and JIT experiments     (JIT PoC under `research/`)
  -----------------------------------------------------------------------

The `rv-inspect`, `rv-isa`, `rv-validate`, `rv-bench`, `rv-compare`,
`rv-build`, `rv-compiler`, and `doctor` modules are implemented and covered
by automated unit, integration, and regression tests; `rv-runtime`
(`profile`, `step`, `diff`) is implemented on `main` as experimental,
with `research/riscv-jit/` kept isolated from core `rvkit`.

## 6. Proposed user interface

Core CLI commands (see `docs/cli-reference/commands.md` for full flags
and schema details):

``` bash
rvkit inspect application.elf
rvkit inspect application.elf --format json
rvkit isa application.elf
rvkit validate application.elf --profile rv64gc
rvkit validate application.elf --profile banana-pi-f3 --strict --format summary
rvkit bench ./benchmark --warmup 1 --runs 5 --format json
rvkit compare baseline.json candidate.json --format html
rvkit compiler detect
rvkit compiler matrix app.c --profiles rv64gc,rv64gcv --baseline rv64gc --format html
rvkit runtime diff ./app --mode emulated --format summary
rvkit doctor --format summary
```

CLI design requirements:

-   Provide `--help` and `--version`.
-   Use predictable exit codes for success, validation failure, and
    operational errors.
-   Give actionable error messages when files or external tools are
    missing.
-   Support JSON output for automation where a command produces
    structured results.
-   Keep output schemas documented and versioned.
-   Never silently reinterpret missing metadata as proof of
    compatibility.
-   Do not require network access for ordinary local analysis.

## 7. Technical architecture

The initial architecture should be modular without introducing
unnecessary abstraction.

### Logical components

1.  **CLI layer:** argument parsing, command dispatch, help, and exit
    codes.
2.  **Core layer:** configuration, tool discovery, diagnostics, shared
    data models, and orchestration.
3.  **Binary layer:** ELF inspection and integration with established
    inspection utilities.
4.  **ISA layer:** architecture attribute extraction and
    instruction-usage analysis.
5.  **Validation layer:** target profiles, rules, severity levels, and
    validation reports.
6.  **Benchmark layer:** workload execution, repetitions, timing
    summaries, and environment metadata.
7.  **Reporting layer:** terminal presentation and versioned JSON
    output.
8.  **Integrations:** LLVM, GCC, GNU binutils, QEMU, GDB, and
    hardware-specific workflows as optional integrations.

### Proposed repository layout

``` text
openrv-lab/
├── README.md
├── LICENSE
├── CONTRIBUTING.md
├── CODE_OF_CONDUCT.md
├── GOVERNANCE.md
├── SECURITY.md
├── ROADMAP.md
├── docs/
│   ├── architecture/
│   ├── getting-started/
│   ├── cli-reference/
│   ├── hardware/
│   ├── development/
│   └── research/
├── src/
│   └── openrv/
│       ├── cli/
│       ├── core/
│       ├── binary/
│       ├── isa/
│       ├── validation/
│       └── reporting/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── fixtures/
│   └── regression/
├── benchmarks/
├── examples/
├── integrations/
├── scripts/
└── .github/
    ├── ISSUE_TEMPLATE/
    ├── workflows/
    └── PULL_REQUEST_TEMPLATE.md
```

Create directories when there is real content for them; avoid empty
directories that imply unsupported functionality.

### Initial implementation choices

-   **Language:** Python 3 for the first CLI and orchestration layer.
-   **Binary tooling:** LLVM utilities and/or GNU binutils, selected
    based on availability and output reliability.
-   **Emulation:** QEMU user-mode or system-mode workflows as
    appropriate to the test.
-   **Tests:** pytest for the Python project.
-   **CI:** GitHub Actions on documented Linux environments.
-   **Future compiler work:** LLVM and MLIR, likely with C++ and
    CMake/Ninja for compiler components.
-   **Reports:** terminal output and JSON.

External tools must be invoked safely using argument arrays, not
shell-concatenated strings containing user-controlled paths or
arguments. Capture tool versions, standard output, standard error, and
return codes. Validate inputs and handle absent or incompatible tools
explicitly.

## 8. Analysis correctness and limitations

OpenRV Lab must be precise about what its reports mean.

-   ELF architecture attributes describe metadata recorded in the file;
    they do not prove that a particular physical CPU supports every
    required feature.
-   Instruction usage inferred from disassembly is static evidence. It
    is not a dynamic instruction trace and may not cover code generated
    at runtime or code paths not present in the inspected image.
-   A target-profile validation result is only as reliable as the
    profile data and analysis methods used. Reports must identify the
    profile and checks performed.
-   Static instruction counts must not be described as runtime execution
    counts.
-   Assembly appearance or instruction count alone does not prove that
    one build is faster.
-   Benchmark results must include relevant environment and toolchain
    metadata and should disclose noise, limitations, and missing
    information.
-   QEMU execution demonstrates behavior in the configured emulator
    environment, not necessarily on physical hardware.

## 9. Hardware and platform strategy

The Orange Pi RV2 is the initial physical reference system. The project
should document the exact CPU identification, firmware, operating
system, kernel, toolchain, and available ISA information observed on the
tested unit.

Do not infer optional extensions from a board name or product
description. Where possible, record authoritative CPU or platform
documentation and confirm capabilities through appropriate system or
vendor interfaces.

The project should distinguish:

-   Cross-compilation on a host machine.
-   Execution under QEMU.
-   Native execution on a RISC-V Linux system.
-   Future native JIT execution on a RISC-V host.

Machine code generated for RISC-V cannot execute natively on an
unrelated host architecture. A native RISC-V JIT requires a RISC-V
execution environment and careful handling of executable memory
permissions, ABI requirements, and instruction-cache synchronization.

## 10. Development roadmap

Roadmap milestones are capability goals, not fixed delivery promises.

### 0.1.0 --- RISC-V Binary Intelligence (Complete)

-   ELF inspection (`rvkit inspect`).
-   ISA attribute and instruction-usage analysis (`rvkit isa`).
-   Initial target-profile validation (`rvkit validate`).
-   JSON (`schema_version: "1.0"`) and terminal reporting.
-   Tests, documentation, and a reproducible demo.

### 0.2.0 --- RVV 1.0, producer metadata, and report comparison (Complete)

-   RVV 1.0 (`v`, `zve*`, `zvl*`) ISA attribute and disassembly analysis.
-   `.comment` compiler/producer metadata extraction in `rvkit inspect`.
-   `rv64gcv` and `rv64gc_zba_zbb` built-in profiles and custom profile guide.
-   Deterministic `rvkit compare` diffs for `inspect` and `isa` JSON reports.

### 0.3.0 / 0.3.1 --- Hardware and profile expansion (Complete)

-   Built-in hardware and emulator profiles (`orange-pi-rv2`, `qemu-riscv64-virt`,
    `banana-pi-f3`, `visionfive2`, `rva23-baseline`) and `--list-profiles`.
-   Reproducible `rvkit bench` runner with warmups, summary stats, and
    `native` vs. `emulated` metadata, plus `bench` report diffs in `rvkit compare`.
-   Reproducible validation workflow (`scripts/validate_env.sh`), structured
    `validation-reports/` hub, and Cloud-V native RISC-V CI workflow.

### 0.4.0 --- Board profiles, vendor ISA hardening, and CI polish (Complete)

-   Built-in `banana-pi-f3`, `visionfive2`, and `rva23-baseline` profiles (PR #38).
-   Vendor extension & draft RVV 0.7.1 (`XTheadVector`) parsing hardening (PR #39).
-   Real-hardware `rvkit compare` regression tests using archived Cloud-V reports (PR #38).
-   Compact Markdown `--format summary` output and `--strict` CI-gating mode (PR #40).
-   Cloud-V CI expansion (`milkv-jupiter2` RVA23 runner + `$GITHUB_STEP_SUMMARY`) and
    `v0.4.0` release docs (PR #41, PR #42).

### v0.5.0 --- Compiler workflow integration (`rv-compiler`, Complete)

-   Deepen compiler and linker metadata capture (DWARF `DW_AT_producer`,
    `.note.gnu.build-id`, `.note.ABI-tag`, linker producer hints).
-   Add `rvkit compiler detect`, `build`, and `matrix` wrappers for GCC/LLVM.
-   Add optional MLIR-to-RISC-V lowering integration helper (`integrations/mlir/`).
-   Add GCC vs. Clang regression fixtures across target profiles and flags.

### v0.6.0 --- Runtime and research experiments (`rv-runtime`, Planned)

-   Prototype lightweight profiling wrapper and minimal RV64I/RV64IM interpreter
    isolated under `src/openrv/runtime/`.
-   Investigate MLIR/LLVM-based codegen vs. GCC on physical RVV 1.0 hardware.
-   Conduct native RISC-V JIT feasibility study (`W^X`, icache flush, `lp64d` ABI).
-   Keep experimental runtime components separate from stable core
    functionality.

### 1.0 --- Mature engineering toolkit

A 1.0 release should require stable documented interfaces, meaningful
test coverage, supported-platform documentation, reliable reports, and a
contributor/maintainer process. It should not be tied to an arbitrary
date.

## 11. Quality, testing, and release policy

Every feature should include tests appropriate to its risk and scope.

-   Unit tests for parsing, models, validation rules, and report
    formatting.
-   Integration tests for external tool invocation.
-   Fixtures for representative RV32 and RV64 ELF files where supported.
-   Negative tests for malformed files, missing tools, and unsupported
    metadata.
-   Regression tests for previously fixed issues.
-   CI checks for formatting, linting, and test execution as adopted by
    the project.

A release must document tested environments, known limitations, breaking
changes, and installation instructions. JSON schemas and CLI behavior
should be treated as user-facing interfaces.

## 12. Security and responsible execution

OpenRV Lab may inspect untrusted binaries and invoke external tools.
Treat input files as untrusted.

-   Avoid unsafe deserialization and shell injection.
-   Use subprocess argument arrays and controlled environments.
-   Apply timeouts and resource limits where practical.
-   Do not execute inspected binaries unless the user explicitly
    requests execution.
-   Clearly identify when a command will execute a workload, use QEMU,
    or interact with hardware.
-   Report tool errors without exposing secrets or unrelated environment
    data.
-   Publish a security reporting route in `SECURITY.md` before
    encouraging broad adoption.

## 13. Governance and project leadership

OpenRV Lab begins as a founder-led project. The founder is initially
responsible for project direction, architecture, releases, review
standards, and community health.

As the project grows, maintainers may take responsibility for areas such
as:

-   Binary analysis and validation.
-   RISC-V ISA and architecture profiles.
-   Compiler and MLIR integration.
-   Benchmarking and hardware.
-   Runtime research.
-   Documentation and community operations.

Maintainer roles should be earned through sustained, high-quality
contributions and reliable stewardship.

### Decision-making

-   Routine implementation choices can be made by the relevant
    maintainers.
-   Significant architectural or public-interface changes should be
    discussed openly and recorded.
-   Public API and JSON schema changes require compatibility
    consideration and release notes.
-   Community feedback should be considered respectfully, with decisions
    and rationale documented.
-   Sponsorship must not purchase control over technical decisions or
    project governance.

An RFC process may be introduced for significant changes. RFCs should be
written when a real decision needs discussion rather than created as
empty process overhead.

## 14. Contribution strategy

The project welcomes contributions in:

-   Python tooling and test infrastructure.
-   ELF, ABI, and RISC-V ISA analysis.
-   LLVM, GCC, and MLIR integrations.
-   QEMU and hardware validation.
-   Benchmark design and reproducibility.
-   Documentation, examples, and tutorials.

Good first contributions should have a clear problem statement, bounded
scope, acceptance criteria, and a test or documentation expectation. Use
GitHub labels such as `good first issue`, `help wanted`, `riscv`,
`compiler`, `mlir`, `hardware`, and `documentation` when appropriate.

All contributors are expected to follow the project's Code of Conduct
and contribution guidelines.

## 15. Funding and sustainability

The project may later seek individual and organizational sponsorship,
transparent community funding, eligible open-source grants, research
partnerships, or participation through established mentoring programs.

Funding is not guaranteed and should follow demonstrated project value,
public development activity, releases, documentation, and community
participation.

Project updates should report:

-   Features delivered and issues fixed.
-   Contributors, pull requests, and community activity.
-   Hardware and toolchains tested.
-   Benchmark results with methodology and limitations.
-   Known issues and upcoming priorities.
-   Funding received and how project funds are used.

Sponsorship must not compromise open development, user trust, or
technical independence.

## 16. Project identity and naming

"OpenRV Lab" is a working name. Before public launch, check existing
projects, GitHub organizations and repositories, domains, package names,
and relevant trademarks. Do not imply affiliation with RISC-V
International or another organization unless such affiliation exists and
is authorized.

## 17. Definition of project success

Early success means that an engineer who did not create the project can
install it, use it to answer a real question about a RISC-V binary,
understand the report, reproduce the workflow, and contribute a fix or
improvement.

Long-term success means the toolkit is trusted in real engineering
workflows, supports multiple RISC-V environments, attracts sustained
contributors, and provides a credible foundation for compiler and
runtime experimentation.

------------------------------------------------------------------------

**Document maintenance:** Update this document when the project's
mission, scope, architecture, governance, or roadmap materially changes.
Release-specific feature details belong in the corresponding release
document.
