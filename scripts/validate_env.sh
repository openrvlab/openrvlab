#!/usr/bin/env bash
# Reproducible host/hardware validation script for OpenRV Lab (rvkit).
# Records OS/CPU/toolchain versions, runs pytest (optional), and executes
# the inspect -> isa -> validate -> bench smoke workflow without modifying
# repository files.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

OUTPUT_DIR=""
FIXTURE="${REPO_ROOT}/tests/fixtures/rv64gc.elf"
PROFILE="rv64gc"
BENCH_CMD=""
SKIP_PYTEST=0

usage() {
  cat <<'EOF'
Usage: scripts/validate_env.sh [options]

Run a non-destructive validation snapshot for OpenRV Lab (rvkit):
  1. Record OS, kernel, CPU, and toolchain versions.
  2. Run pytest (unless --skip-pytest is set).
  3. Run rvkit inspect, isa, validate, and bench smoke checks.
  4. Write validation-report.md and JSON reports to --output-dir.

Options:
  --output-dir DIR   Directory for generated report files (default: temp dir)
  --fixture PATH     ELF fixture to inspect/analyze/validate
                     (default: tests/fixtures/rv64gc.elf)
  --profile NAME     Target profile name or JSON path for rvkit validate
                     (default: rv64gc)
  --bench-cmd PATH   Safe native executable for rvkit bench smoke check
                     (default: /bin/true)
  --skip-pytest      Skip running pytest
  -h, --help         Show this help message and exit
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --output-dir)
      [[ $# -ge 2 ]] || { echo "Error: --output-dir requires a value" >&2; exit 2; }
      OUTPUT_DIR="$2"
      shift 2
      ;;
    --fixture)
      [[ $# -ge 2 ]] || { echo "Error: --fixture requires a value" >&2; exit 2; }
      FIXTURE="$2"
      shift 2
      ;;
    --profile)
      [[ $# -ge 2 ]] || { echo "Error: --profile requires a value" >&2; exit 2; }
      PROFILE="$2"
      shift 2
      ;;
    --bench-cmd)
      [[ $# -ge 2 ]] || { echo "Error: --bench-cmd requires a value" >&2; exit 2; }
      BENCH_CMD="$2"
      shift 2
      ;;
    --skip-pytest)
      SKIP_PYTEST=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "${OUTPUT_DIR}" ]]; then
  OUTPUT_DIR="$(mktemp -d -t openrvlab-validate-XXXXXX)"
else
  mkdir -p "${OUTPUT_DIR}"
fi

if [[ -z "${BENCH_CMD}" ]]; then
  if [[ -x "/bin/true" ]]; then
    BENCH_CMD="/bin/true"
  else
    BENCH_CMD="$(command -v true || true)"
  fi
fi

# Resolve rvkit command (prefer repo .venv, then PATH, then python3 -m openrv).
RVKIT_CMD=()
if [[ -x "${REPO_ROOT}/.venv/bin/rvkit" ]]; then
  RVKIT_CMD=("${REPO_ROOT}/.venv/bin/rvkit")
elif command -v rvkit >/dev/null 2>&1; then
  RVKIT_CMD=("$(command -v rvkit)")
else
  PYTHON_FALLBACK="${REPO_ROOT}/.venv/bin/python3"
  if [[ ! -x "${PYTHON_FALLBACK}" ]]; then
    PYTHON_FALLBACK="$(command -v python3 || true)"
  fi
  if [[ -z "${PYTHON_FALLBACK}" ]]; then
    echo "Error: neither rvkit nor python3 was found." >&2
    exit 2
  fi
  export PYTHONPATH="${REPO_ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"
  RVKIT_CMD=("${PYTHON_FALLBACK}" "-m" "openrv")
fi

# Resolve pytest command.
PYTEST_BIN=""
if [[ -x "${REPO_ROOT}/.venv/bin/pytest" ]]; then
  PYTEST_BIN="${REPO_ROOT}/.venv/bin/pytest"
elif command -v pytest >/dev/null 2>&1; then
  PYTEST_BIN="$(command -v pytest)"
fi

tool_version() {
  local name="$1"
  shift
  if ! command -v "${name}" >/dev/null 2>&1; then
    echo "not found"
    return 0
  fi
  local out=""
  out="$("${name}" "$@" 2>&1 | head -n 1 | tr -d '\r' || true)"
  if [[ -z "${out}" ]]; then
    echo "installed (version output empty)"
  else
    echo "${out}"
  fi
}

rvkit_version() {
  local out=""
  out="$("${RVKIT_CMD[@]}" --version 2>&1 | head -n 1 | tr -d '\r' || true)"
  echo "${out:-unknown}"
}

TIMESTAMP_UTC="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
UNAME_OUT="$(uname -a 2>/dev/null || echo 'unknown')"

OS_RELEASE="unavailable"
if [[ -r /etc/os-release ]]; then
  OS_RELEASE="$(grep -E '^(PRETTY_NAME|NAME|VERSION|VERSION_ID|VERSION_CODENAME)=' /etc/os-release || cat /etc/os-release)"
fi

CPU_INFO="unavailable"
if command -v lscpu >/dev/null 2>&1; then
  CPU_INFO="$(lscpu 2>/dev/null | head -n 25 || echo 'unavailable')"
elif [[ -r /proc/cpuinfo ]]; then
  CPU_INFO="$(head -n 30 /proc/cpuinfo 2>/dev/null || echo 'unavailable')"
fi

REPORT_PATH="${OUTPUT_DIR}/validation-report.md"
OVERALL_FAIL=0

run_smoke() {
  local label="$1"
  local out_file="$2"
  shift 2
  local rc=0
  if "${RVKIT_CMD[@]}" "$@" > "${out_file}"; then
    rc=0
  else
    rc=$?
    OVERALL_FAIL=1
  fi
  printf "| \`%s\` | \`%s\` | \`%s\` |\n" "${label}" "${rc}" "$(basename "${out_file}")"
}

PYTEST_STATUS="skipped"
PYTEST_SUMMARY="Skipped via --skip-pytest."
if [[ "${SKIP_PYTEST}" -eq 0 ]]; then
  if [[ -z "${PYTEST_BIN}" ]]; then
    PYTEST_STATUS="not found"
    PYTEST_SUMMARY="pytest executable not found in .venv or PATH."
    OVERALL_FAIL=1
  else
    PYTEST_LOG="${OUTPUT_DIR}/pytest.txt"
    if (cd "${REPO_ROOT}" && "${PYTEST_BIN}" -q) > "${PYTEST_LOG}" 2>&1; then
      PYTEST_STATUS="pass"
    else
      PYTEST_STATUS="fail"
      OVERALL_FAIL=1
    fi
    PYTEST_SUMMARY="$(tail -n 1 "${PYTEST_LOG}" | tr -d '\r')"
  fi
fi

INSPECT_ROW="$(run_smoke "rvkit inspect" "${OUTPUT_DIR}/inspect.json" inspect "${FIXTURE}" --format json)"
ISA_ROW="$(run_smoke "rvkit isa" "${OUTPUT_DIR}/isa.json" isa "${FIXTURE}" --format json)"
VALIDATE_ROW="$(run_smoke "rvkit validate --profile ${PROFILE}" "${OUTPUT_DIR}/validate.json" validate "${FIXTURE}" --profile "${PROFILE}" --format json)"
BENCH_ROW="$(run_smoke "rvkit bench" "${OUTPUT_DIR}/bench.json" bench "${BENCH_CMD}" --warmup 1 --runs 3 --format json)"

{
  cat <<EOF
# OpenRV Lab Environment Validation Report

- **Timestamp (UTC):** \`${TIMESTAMP_UTC}\`
- **Repository:** \`${REPO_ROOT}\`
- **Fixture:** \`${FIXTURE}\`
- **Profile:** \`${PROFILE}\`
- **Bench target:** \`${BENCH_CMD}\`
- **Overall result:** \`$([[ "${OVERALL_FAIL}" -eq 0 ]] && echo "pass" || echo "fail")\`

## System Information

\`\`\`text
${UNAME_OUT}
\`\`\`

### OS release
\`\`\`text
${OS_RELEASE}
\`\`\`

### CPU summary
\`\`\`text
${CPU_INFO}
\`\`\`

## Toolchain Versions

| Tool | Version |
| --- | --- |
| \`python3\` | $(tool_version python3 --version) |
| \`rvkit\` | $(rvkit_version) |
| \`readelf\` | $(tool_version readelf --version) |
| \`objdump\` | $(tool_version objdump --version) |
| \`llvm-readelf\` | $(tool_version llvm-readelf --version) |
| \`llvm-objdump\` | $(tool_version llvm-objdump --version) |
| \`gcc\` | $(tool_version gcc --version) |
| \`clang\` | $(tool_version clang --version) |
| \`qemu-riscv64\` | $(tool_version qemu-riscv64 --version) |

## Test Suite (\`pytest\`)

- **Status:** \`${PYTEST_STATUS}\`
- **Summary:** ${PYTEST_SUMMARY}

## Smoke Workflow Results

| Command | Exit code | JSON report |
| --- | --- | --- |
${INSPECT_ROW}
${ISA_ROW}
${VALIDATE_ROW}
${BENCH_ROW}

> Note: Confirm whether this run was executed on native RISC-V hardware, an emulated QEMU guest, or an \`x86_64\` host before publishing results. Do not treat static or emulated checks as proof of physical silicon behavior.
EOF
} > "${REPORT_PATH}"

echo "OpenRV Lab validation report written to: ${REPORT_PATH}"
echo "Artifacts directory: ${OUTPUT_DIR}"
echo "pytest: ${PYTEST_STATUS} (${PYTEST_SUMMARY})"
echo "Overall status: $([[ "${OVERALL_FAIL}" -eq 0 ]] && echo "PASS" || echo "FAIL")"

exit "${OVERALL_FAIL}"
