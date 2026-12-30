#!/usr/bin/env bash
# Reproducible host/hardware validation script for OpenRV Lab (rvkit).
# Records OS/CPU/toolchain versions, runs pytest (optional), and executes
# the inspect -> isa -> validate -> bench smoke workflow into a structured
# validation-reports/ directory without modifying tracked repository files.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

REPORTS_DIR="${REPO_ROOT}/validation-reports"
PUBLISHED_DIR="${REPO_ROOT}/docs/hardware/reports"
OUTPUT_DIR=""
OUTPUT_DIR_EXPLICIT=0
LABEL=""
EXEC_MODE="unspecified"
IF_EXISTS=""
FIXTURE="${REPO_ROOT}/tests/fixtures/rv64gc.elf"
PROFILE="rv64gc"
BENCH_CMD=""
SKIP_PYTEST=0
LIST_REPORTS=0
NO_PROMPT=0
AUTO_PR=0

usage() {
  cat <<'EOF'
Usage: scripts/validate_env.sh [options]

Run a non-destructive validation snapshot for OpenRV Lab (rvkit):
  1. Record OS, kernel, CPU, and toolchain versions.
  2. Run pytest (unless --skip-pytest is set).
  3. Run rvkit inspect, isa, validate, and bench smoke checks.
  4. Save validation-report.md and JSON reports in a self-named folder under
     --reports-dir (default: ./validation-reports/) and update INDEX.md.

Options:
  --reports-dir DIR     Root directory storing all validation runs
                        (default: ./validation-reports)
  --published-dir DIR   Tracked directory checked for existing machine reports
                        (default: ./docs/hardware/reports)
  --output-dir DIR      Explicit folder for this run instead of auto-naming
                        inside --reports-dir
  --label NAME          Short label for this environment (e.g. orange-pi-rv2,
                        qemu-riscv64-virt; default: auto-detected machine model
                        from device-tree/DMI, falling back to uname -m)
  --mode MODE           Execution mode label: host | emulated | native | unspecified
                        (default: unspecified)
  --if-exists POLICY    What to do if the target directory already exists and
                        is non-empty: error | suffix | overwrite
                        (default: suffix for auto-named runs, error for --output-dir)
  --fixture PATH        ELF fixture to inspect/analyze/validate
                        (default: tests/fixtures/rv64gc.elf)
  --profile NAME        Target profile name or JSON path for rvkit validate
                        (default: rv64gc)
  --bench-cmd PATH      Safe native executable for rvkit bench smoke check
                        (default: /bin/true)
  --skip-pytest         Skip running pytest
  --auto-pr             If no published report exists for --label, create a draft
                        PR automatically (requires clean git tree and gh auth)
  --no-prompt           Do not ask interactively to stage or open a draft PR
  --list-reports        List all validation runs stored in --reports-dir and exit 0
  -h, --help            Show this help message and exit
EOF
}

sanitize_name() {
  local val
  val="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]' | tr -cs 'a-z0-9._-' '-' | sed 's/^[.-]*//; s/[.-]*$//')"
  if [[ "${val}" == "." || "${val}" == ".." ]]; then
    val=""
  fi
  printf '%s' "${val}"
}

strip_newlines() {
  printf '%s' "$1" | tr -d '\r\n'
}

is_placeholder_model() {
  local val
  val="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]' | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
  case "${val}" in
    ""|"default string"|"to be filled by o.e.m."|"system product name"|"system manufacturer"|"none"|"unknown"|"not specified"|"n/a"|"invalid"|"0")
      return 0
      ;;
  esac
  return 1
}

detect_machine_label() {
  local arch_fallback="$1"
  local candidate=""

  # 1. Device tree board model (common on RISC-V/ARM SBCs and QEMU virt).
  if [[ -r /proc/device-tree/model ]]; then
    candidate="$(tr -d '\0' < /proc/device-tree/model 2>/dev/null | head -n 1 | tr -d '\r' || true)"
    if ! is_placeholder_model "${candidate}"; then
      printf '%s' "${candidate}"
      return 0
    fi
  fi

  # 2. DMI vendor + product name (common on x86/ARM/server/VM Linux hosts).
  local vendor="" product=""
  if [[ -r /sys/class/dmi/id/sys_vendor ]]; then
    vendor="$(head -n 1 /sys/class/dmi/id/sys_vendor 2>/dev/null | tr -d '\r' || true)"
  fi
  if [[ -r /sys/class/dmi/id/product_name ]]; then
    product="$(head -n 1 /sys/class/dmi/id/product_name 2>/dev/null | tr -d '\r' || true)"
  fi
  if is_placeholder_model "${vendor}"; then
    vendor=""
  fi
  if is_placeholder_model "${product}"; then
    product=""
  fi
  if [[ -n "${product}" ]]; then
    local v_low p_low
    v_low="$(printf '%s' "${vendor}" | tr '[:upper:]' '[:lower:]')"
    p_low="$(printf '%s' "${product}" | tr '[:upper:]' '[:lower:]')"
    if [[ -n "${vendor}" && "${p_low}" != "${v_low}"* ]]; then
      candidate="${vendor} ${product}"
    else
      candidate="${product}"
    fi
    printf '%s' "${candidate}"
    return 0
  fi

  # 3. Fallback to machine architecture (never leaks hostname).
  if [[ -n "${arch_fallback}" ]]; then
    printf '%s' "${arch_fallback}"
  else
    printf 'unknown-machine'
  fi
}

rebuild_index() {
  local dir="$1"
  local index_file="${dir}/INDEX.md"
  local tmp_index
  tmp_index="$(mktemp)"

  {
    cat <<'EOF'
# OpenRV Lab — Validation Reports Index

| Timestamp (UTC) | Label | Arch | Mode | pytest | Result | Folder |
| --- | --- | --- | --- | --- | --- | --- |
EOF
    local found=0
    local meta_file
    # Sort newest first by directory name
    while IFS= read -r meta_file; do
      [[ -f "${meta_file}" ]] || continue
      found=1
      local run_dir run_name ts lbl arch mode py_stat res
      run_dir="$(dirname "${meta_file}")"
      run_name="$(basename "${run_dir}")"
      ts="unknown"; lbl="unknown"; arch="unknown"; mode="unspecified"; py_stat="unknown"; res="unknown"
      while IFS='=' read -r k v; do
        case "${k}" in
          timestamp_utc) ts="${v}" ;;
          label) lbl="${v}" ;;
          arch) arch="${v}" ;;
          mode) mode="${v}" ;;
          pytest_status) py_stat="${v}" ;;
          overall_result) res="${v}" ;;
        esac
      done < "${meta_file}"
      printf '| `%s` | `%s` | `%s` | `%s` | `%s` | `%s` | [%s](%s/validation-report.md) |\n' \
        "${ts}" "${lbl}" "${arch}" "${mode}" "${py_stat}" "${res}" "${run_name}" "${run_name}"
    done < <(find "${dir}" -mindepth 2 -maxdepth 2 -name "meta.env" 2>/dev/null | sort -r)

    if [[ "${found}" -eq 0 ]]; then
      echo "| *(none yet)* | - | - | - | - | - | - |"
    fi
  } > "${tmp_index}"

  mv "${tmp_index}" "${index_file}"
}

list_reports() {
  local dir="$1"
  if [[ ! -d "${dir}" ]]; then
    echo "No validation reports directory found at: ${dir}"
    return 0
  fi
  local count=0
  local meta_file
  echo "Validation reports in ${dir}:"
  while IFS= read -r meta_file; do
    [[ -f "${meta_file}" ]] || continue
    count=$((count + 1))
    local run_dir run_name ts lbl arch mode res
    run_dir="$(dirname "${meta_file}")"
    run_name="$(basename "${run_dir}")"
    ts="unknown"; lbl="unknown"; arch="unknown"; mode="unspecified"; res="unknown"
    while IFS='=' read -r k v; do
      case "${k}" in
        timestamp_utc) ts="${v}" ;;
        label) lbl="${v}" ;;
        arch) arch="${v}" ;;
        mode) mode="${v}" ;;
        overall_result) res="${v}" ;;
      esac
    done < "${meta_file}"
    printf '  - %s  [result=%s, label=%s, arch=%s, mode=%s, ts=%s]\n' \
      "${run_name}" "${res}" "${lbl}" "${arch}" "${mode}" "${ts}"
  done < <(find "${dir}" -mindepth 2 -maxdepth 2 -name "meta.env" 2>/dev/null | sort -r)

  if [[ "${count}" -eq 0 ]]; then
    echo "  (no validation runs recorded yet)"
  fi
  if [[ -f "${dir}/INDEX.md" ]]; then
    echo "Index: ${dir}/INDEX.md"
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --reports-dir)
      [[ $# -ge 2 ]] || { echo "Error: --reports-dir requires a value" >&2; exit 2; }
      REPORTS_DIR="$2"
      shift 2
      ;;
    --published-dir)
      [[ $# -ge 2 ]] || { echo "Error: --published-dir requires a value" >&2; exit 2; }
      PUBLISHED_DIR="$2"
      shift 2
      ;;
    --output-dir)
      [[ $# -ge 2 ]] || { echo "Error: --output-dir requires a value" >&2; exit 2; }
      OUTPUT_DIR="$2"
      OUTPUT_DIR_EXPLICIT=1
      shift 2
      ;;
    --label)
      [[ $# -ge 2 ]] || { echo "Error: --label requires a value" >&2; exit 2; }
      LABEL="$2"
      shift 2
      ;;
    --mode)
      [[ $# -ge 2 ]] || { echo "Error: --mode requires a value" >&2; exit 2; }
      case "$2" in
        host|emulated|native|unspecified) EXEC_MODE="$2" ;;
        *) echo "Error: --mode must be one of: host, emulated, native, unspecified" >&2; exit 2 ;;
      esac
      shift 2
      ;;
    --if-exists)
      [[ $# -ge 2 ]] || { echo "Error: --if-exists requires a value" >&2; exit 2; }
      case "$2" in
        error|suffix|overwrite) IF_EXISTS="$2" ;;
        *) echo "Error: --if-exists must be one of: error, suffix, overwrite" >&2; exit 2 ;;
      esac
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
    --auto-pr)
      AUTO_PR=1
      shift
      ;;
    --no-prompt)
      NO_PROMPT=1
      shift
      ;;
    --list-reports)
      LIST_REPORTS=1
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

if [[ "${LIST_REPORTS}" -eq 1 ]]; then
  list_reports "${REPORTS_DIR}"
  exit 0
fi

TIMESTAMP_UTC="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
TIMESTAMP_SLUG="$(date -u '+%Y-%m-%d_%H%M%SZ')"
ARCH="$(uname -m 2>/dev/null || echo 'unknown')"
if [[ -z "${LABEL}" ]]; then
  LABEL="$(detect_machine_label "${ARCH}")"
fi
SAFE_LABEL="$(sanitize_name "${LABEL}")"
if [[ -z "${SAFE_LABEL}" ]]; then
  SAFE_LABEL="$(sanitize_name "${ARCH}")"
fi
if [[ -z "${SAFE_LABEL}" ]]; then
  SAFE_LABEL="unknown-machine"
fi
SAFE_ARCH="$(sanitize_name "${ARCH}")"
if [[ -z "${SAFE_ARCH}" ]]; then
  SAFE_ARCH="unknown"
fi

# Determine target output directory and collision policy.
if [[ "${OUTPUT_DIR_EXPLICIT}" -eq 0 ]]; then
  mkdir -p "${REPORTS_DIR}"
  OUTPUT_DIR="${REPORTS_DIR}/${TIMESTAMP_SLUG}_${SAFE_LABEL}_${SAFE_ARCH}"
  if [[ -z "${IF_EXISTS}" ]]; then
    IF_EXISTS="suffix"
  fi
else
  if [[ -z "${IF_EXISTS}" ]]; then
    IF_EXISTS="error"
  fi
fi

# Handle already-existing non-empty target directory safely.
if [[ -e "${OUTPUT_DIR}" ]]; then
  if [[ ! -d "${OUTPUT_DIR}" ]]; then
    echo "Error: target path exists and is not a directory: ${OUTPUT_DIR}" >&2
    exit 2
  fi
  if [[ -n "$(ls -A "${OUTPUT_DIR}" 2>/dev/null || true)" ]]; then
    case "${IF_EXISTS}" in
      error)
        echo "Error: output directory already exists and is not empty: ${OUTPUT_DIR}" >&2
        echo "Hint: pass --if-exists suffix to keep both runs, or --if-exists overwrite to replace it." >&2
        exit 2
        ;;
      suffix)
        base_dir="${OUTPUT_DIR}"
        idx=2
        while [[ -e "${base_dir}-${idx}" ]]; do
          idx=$((idx + 1))
        done
        OUTPUT_DIR="${base_dir}-${idx}"
        ;;
      overwrite)
        rm -f "${OUTPUT_DIR}/validation-report.md" \
              "${OUTPUT_DIR}/meta.env" \
              "${OUTPUT_DIR}/inspect.json" \
              "${OUTPUT_DIR}/isa.json" \
              "${OUTPUT_DIR}/validate.json" \
              "${OUTPUT_DIR}/bench.json" \
              "${OUTPUT_DIR}/pytest.txt"
        ;;
    esac
  fi
fi
mkdir -p "${OUTPUT_DIR}"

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
META_PATH="${OUTPUT_DIR}/meta.env"
OVERALL_FAIL=0
SMOKE_ROWS=""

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
  SMOKE_ROWS+="$(printf "| \`%s\` | \`%s\` | \`%s\` |" "${label}" "${rc}" "$(basename "${out_file}")")"$'\n'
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

run_smoke "rvkit inspect" "${OUTPUT_DIR}/inspect.json" inspect "${FIXTURE}" --format json
run_smoke "rvkit isa" "${OUTPUT_DIR}/isa.json" isa "${FIXTURE}" --format json
run_smoke "rvkit validate --profile ${PROFILE}" "${OUTPUT_DIR}/validate.json" validate "${FIXTURE}" --profile "${PROFILE}" --format json
run_smoke "rvkit bench" "${OUTPUT_DIR}/bench.json" bench "${BENCH_CMD}" --warmup 1 --runs 3 --format json

OVERALL_RESULT="$([[ "${OVERALL_FAIL}" -eq 0 ]] && echo "pass" || echo "fail")"

cat > "${META_PATH}" <<EOF
timestamp_utc=$(strip_newlines "${TIMESTAMP_UTC}")
label=$(strip_newlines "${SAFE_LABEL}")
arch=$(strip_newlines "${ARCH}")
mode=$(strip_newlines "${EXEC_MODE}")
profile=$(strip_newlines "${PROFILE}")
pytest_status=$(strip_newlines "${PYTEST_STATUS}")
overall_result=$(strip_newlines "${OVERALL_RESULT}")
EOF

{
  cat <<EOF
# OpenRV Lab Environment Validation Report

- **Timestamp (UTC):** \`${TIMESTAMP_UTC}\`
- **Label:** \`${SAFE_LABEL}\`
- **Execution mode:** \`${EXEC_MODE}\`
- **Repository:** \`${REPO_ROOT}\`
- **Fixture:** \`${FIXTURE}\`
- **Profile:** \`${PROFILE}\`
- **Bench target:** \`${BENCH_CMD}\`
- **Overall result:** \`${OVERALL_RESULT}\`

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
${SMOKE_ROWS}
> Note: Confirm whether this run was executed on native RISC-V hardware, an emulated QEMU guest, or an \`x86_64\` host before publishing results. Do not treat static or emulated checks as proof of physical silicon behavior.
EOF
} > "${REPORT_PATH}"

# Update INDEX.md when the run lives directly under REPORTS_DIR.
ABS_REPORTS="$(cd "${REPORTS_DIR}" 2>/dev/null && pwd || true)"
ABS_OUT_PARENT="$(cd "$(dirname "${OUTPUT_DIR}")" 2>/dev/null && pwd || true)"
if [[ -n "${ABS_REPORTS}" && "${ABS_OUT_PARENT}" == "${ABS_REPORTS}" ]]; then
  rebuild_index "${REPORTS_DIR}"
fi

echo ""
echo "=== OpenRV Lab Validation Summary ==="
echo "Report:         ${REPORT_PATH}"
echo "Artifacts dir:  ${OUTPUT_DIR}"
if [[ -n "${ABS_REPORTS}" && "${ABS_OUT_PARENT}" == "${ABS_REPORTS}" && -f "${REPORTS_DIR}/INDEX.md" ]]; then
  echo "Reports index:  ${REPORTS_DIR}/INDEX.md"
fi
echo "Label / Arch:   ${SAFE_LABEL} / ${ARCH} (mode: ${EXEC_MODE})"
echo "pytest:         ${PYTEST_STATUS} (${PYTEST_SUMMARY})"
echo "Smoke checks:"
printf '%s' "${SMOKE_ROWS}" | sed 's/^/  /'
echo "Overall status: $([[ "${OVERALL_FAIL}" -eq 0 ]] && echo "PASS" || echo "FAIL")"

# Check whether a published report for this machine type already exists
# (includes known label aliases for previously published board snapshots).
RUN_FOLDER_NAME="$(basename "${OUTPUT_DIR}")"
MACHINE_PUBLISHED_DIR="${PUBLISHED_DIR}/${SAFE_LABEL}"
EXISTING_PUBLISHED=0
EXISTING_MATCH_DIR="${MACHINE_PUBLISHED_DIR}"
ALIAS_LABELS=("${SAFE_LABEL}")
case "${SAFE_LABEL}" in
  visionfive2) ALIAS_LABELS+=("starfive-visionfive-2-v1.3b") ;;
  starfive-visionfive-2-v1.3b) ALIAS_LABELS+=("visionfive2") ;;
esac
for cand_label in "${ALIAS_LABELS[@]}"; do
  cand_dir="${PUBLISHED_DIR}/${cand_label}"
  if [[ -d "${cand_dir}" ]] && find "${cand_dir}" -mindepth 2 -maxdepth 2 -name "validation-report.md" 2>/dev/null | grep -q .; then
    EXISTING_PUBLISHED=1
    EXISTING_MATCH_DIR="${cand_dir}"
    break
  fi
done

echo ""
if [[ "${EXISTING_PUBLISHED}" -eq 1 ]]; then
  echo "Published report status: A report for '${SAFE_LABEL}' already exists in ${EXISTING_MATCH_DIR}."
else
  echo "Help us grow OpenRV Lab!"
  echo "We don't have a validation report for machine type '${SAFE_LABEL}' (${ARCH}) yet."
  echo "Can you help us by sharing this report in a PR (or GitHub issue)?"

  stage_commands() {
    local dest_root="$1"
    local run_name="$2"
    local lbl="$3"
    cat <<EOF
Next steps to submit a PR:
  1. Review '${dest_root}/${run_name}/validation-report.md' and remove any private paths/hostnames.
  2. git checkout -b docs/report-${lbl}
  3. git add '${dest_root}/${run_name}'
  4. git commit -m "docs(hardware): add ${lbl} validation report"
  5. git push -u origin docs/report-${lbl}
  6. Open a PR on https://github.com/openrvlab/openrvlab/pulls
     (Or paste validation-report.md into an issue: https://github.com/openrvlab/openrvlab/issues/new/choose)
EOF
  }

  create_draft_pr() {
    local dest_root="$1"
    local run_name="$2"
    local lbl="$3"
    local target_dir="${dest_root}/${run_name}"

    if [[ ! -e "${target_dir}" ]]; then
      mkdir -p -- "${dest_root}"
      cp -r -- "${OUTPUT_DIR}" "${target_dir}"
      echo "Copied report to: ${target_dir}"
    else
      echo "Note: ${target_dir} already exists; keeping existing copy."
    fi

    # Pre-flight checks before touching git or GitHub (report remains staged for manual submission).
    if ! command -v git >/dev/null 2>&1 || ! command -v gh >/dev/null 2>&1; then
      echo "Cannot open a draft PR automatically (requires both 'git' and GitHub CLI 'gh')."
      stage_commands "${dest_root}" "${run_name}" "${lbl}"
      return 0
    fi
    if ! (cd "${REPO_ROOT}" && gh auth status >/dev/null 2>&1); then
      echo "GitHub CLI ('gh') is not authenticated. Run 'gh auth login' first, or submit manually:"
      stage_commands "${dest_root}" "${run_name}" "${lbl}"
      return 0
    fi

    # Ensure we don't sweep unrelated local modifications into the report PR.
    local dirty_other
    if [[ "${target_dir}" == "${REPO_ROOT}/"* ]]; then
      dirty_other="$(cd "${REPO_ROOT}" && git status --porcelain -- . ":(exclude)${target_dir#${REPO_ROOT}/}" 2>/dev/null || true)"
    else
      dirty_other="$(cd "${REPO_ROOT}" && git status --porcelain 2>/dev/null || true)"
    fi
    if [[ -n "${dirty_other}" ]]; then
      echo "Working tree has other uncommitted changes; skipping automatic branch/PR creation."
      stage_commands "${dest_root}" "${run_name}" "${lbl}"
      return 0
    fi

    local orig_branch pr_branch pr_url pr_body
    orig_branch="$(cd "${REPO_ROOT}" && git rev-parse --abbrev-ref HEAD)"
    pr_branch="docs/report-${lbl}"
    if (cd "${REPO_ROOT}" && git show-ref --verify --quiet "refs/heads/${pr_branch}"); then
      pr_branch="docs/report-${lbl}-${TIMESTAMP_SLUG}"
    fi

    pr_body="$(cat <<PR_EOF
Validation report generated by \`scripts/validate_env.sh\`.

- **Label:** \`${lbl}\`
- **Arch:** \`${ARCH}\`
- **Mode:** \`${EXEC_MODE}\`
- **Overall result:** \`${OVERALL_RESULT}\`

> Please review \`validation-report.md\` for any private paths/hostnames before marking this PR ready for review.
PR_EOF
)"

    (
      cd "${REPO_ROOT}"
      git checkout -b "${pr_branch}"
      git add "${target_dir}"
      git commit -m "docs(hardware): add ${lbl} validation report"
      if ! git push -u origin "${pr_branch}"; then
        echo "Push to origin failed (if you don't have push access, fork the repo and push to your fork)."
        exit 1
      fi
      pr_url="$(gh pr create \
        --draft \
        --base main \
        --head "${pr_branch}" \
        --title "docs(hardware): add ${lbl} validation report" \
        --body "${pr_body}")"
      echo ""
      echo "Draft PR created: ${pr_url}"
      echo "Please review the report diff on GitHub (remove any private paths/hostnames if needed), then click 'Ready for review' to submit!"
      git checkout "${orig_branch}" >/dev/null 2>&1 || true
    ) || {
      echo "Automatic draft PR creation did not complete. Falling back to manual steps:"
      (cd "${REPO_ROOT}" && git checkout "${orig_branch}" >/dev/null 2>&1 || true)
      stage_commands "${dest_root}" "${run_name}" "${lbl}"
    }
  }

  if [[ "${AUTO_PR}" -eq 1 ]]; then
    create_draft_pr "${MACHINE_PUBLISHED_DIR}" "${RUN_FOLDER_NAME}" "${SAFE_LABEL}"
  elif [[ "${NO_PROMPT}" -eq 0 && -t 0 ]]; then
    printf "Create a draft PR with this report for you to review and submit? [y/N]: "
    read -r REPLY || REPLY=""
    if [[ "${REPLY}" =~ ^[Yy]$ ]]; then
      create_draft_pr "${MACHINE_PUBLISHED_DIR}" "${RUN_FOLDER_NAME}" "${SAFE_LABEL}"
    else
      echo "No problem! You can still contribute later by copying '${OUTPUT_DIR}' into '${MACHINE_PUBLISHED_DIR}/'."
    fi
  else
    echo "To submit a PR later, copy it into the tracked reports folder:"
    echo "  mkdir -p '${MACHINE_PUBLISHED_DIR}' && cp -r '${OUTPUT_DIR}' '${MACHINE_PUBLISHED_DIR}/${RUN_FOLDER_NAME}'"
    stage_commands "${MACHINE_PUBLISHED_DIR}" "${RUN_FOLDER_NAME}" "${SAFE_LABEL}"
  fi
fi

exit "${OVERALL_FAIL}"
