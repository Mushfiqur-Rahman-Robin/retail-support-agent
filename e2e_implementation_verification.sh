#!/usr/bin/env bash
#
# e2e_implementation_verification.sh
#
# End-to-end implementation verification gate for the Retail Support Agent.
# Customized for this repository (ED-30): doc paths under docs/, root src/
# layout, the two required compose files, the v1 ticket tree, and two recorded
# deviations that stay visible in the output:
#   * RETRO.md is written after delivery (ED-31), the check stays tolerant
#     until the After delivery task is ticked.
#   * The Lighthouse check is skipped (ED-13, product owner decision).
# Exit code 0 = green (only non-blocking warnings), 1 = blocking failures,
# 2 = usage error.
#
# Usage:
#   ./e2e_implementation_verification.sh [<project-root>]
#
set -uo pipefail

# ---------------------------------------------------------------------------
# Resolve the project root (default: current directory)
# ---------------------------------------------------------------------------
ROOT="${1:-$PWD}"
if [[ ! -d "$ROOT" ]]; then
  printf 'ERROR: project root does not exist: %s\n' "$ROOT" >&2
  exit 2
fi
cd "$ROOT" || exit 2

# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------
if [[ -t 1 ]]; then
  c_red=$'\033[31m'; c_green=$'\033[32m'; c_yellow=$'\033[33m'
  c_gray=$'\033[90m'; c_reset=$'\033[0m'; c_bold=$'\033[1m'
else
  c_red=''; c_green=''; c_yellow=''; c_gray=''; c_reset=''; c_bold=''
fi

PASS=0; FAIL=0; WARN=0; SKIP=0

report() {
  local status="$1" label="$2" detail="${3:-}"
  case "$status" in
    PASS) PASS=$((PASS+1)); printf '%s[PASS]%s %s\n' "$c_green" "$c_reset" "$label" ;;
    FAIL) FAIL=$((FAIL+1)); printf '%s[FAIL]%s %s%s%s\n' "$c_red" "$c_reset" "$label" "$c_red" " $detail" ;;
    WARN) WARN=$((WARN+1)); printf '%s[WARN]%s %s%s%s\n' "$c_yellow" "$c_reset" "$label" "$c_yellow" " $detail" ;;
    SKIP) SKIP=$((SKIP+1)); printf '%s[SKIP]%s %s%s%s\n' "$c_gray" "$c_reset" "$label" "$c_gray" " $detail" ;;
  esac
}

section() {
  printf '\n%s%s%s\n' "$c_bold" "$1" "$c_reset"
}

file_exists() { [[ -f "$1" ]]; }
dir_exists()  { [[ -d "$1" ]]; }

# Source files from git if available, else a safe find.
if command -v git >/dev/null 2>&1 && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  IN_GIT=1
  TRACKED=$(git ls-files '*.py' '*.pyi' '*.sh' 2>/dev/null || true)
else
  IN_GIT=0
  TRACKED=$(find . -type f \
    \( -name '*.py' -o -name '*.pyi' -o -name '*.sh' \) \
    -not -path './.venv/*' -not -path './venv/*' -not -path './.git/*' -not -path './data/*' 2>/dev/null || true)
fi

DOCS_MD=$(find docs -maxdepth 3 -name '*.md' 2>/dev/null | sort || true)

# ---------------------------------------------------------------------------
# A. Personal-workflow files (this project's layout)
# ---------------------------------------------------------------------------
section "A. Personal-workflow files"

if file_exists AGENTS.md; then
  report PASS "[personal-workflow] present: AGENTS.md"
else
  report FAIL "[personal-workflow] missing: AGENTS.md" "(required workflow contract)"
fi
for f in docs/PRD.md docs/SPEC.md docs/ARCHITECTURE.md docs/PLANNING.md docs/ENGINEERING_DECISIONS.md docs/MUST_DO_CHECKS.md docs/SYSTEM_DESIGN.md docs/TRACEABILITY_MATRIX.md docs/RUNBOOK.md docs/CHANGELOG.md docs/TASKS.md docs/AI_TOOLING.md; do
  if file_exists "$f"; then
    report PASS "[personal-workflow] present: $f"
  else
    report FAIL "[personal-workflow] missing: $f" "(create it; see documentation-writer / architecture skills)"
  fi
done

if file_exists AGENTS.md && file_exists CLAUDE.md; then
  if diff -q AGENTS.md CLAUDE.md >/dev/null 2>&1; then
    report PASS "[personal-workflow] AGENTS.md and CLAUDE.md identical (U-13)"
  else
    report FAIL "[personal-workflow] AGENTS.md and CLAUDE.md differ" "(U-13 requires identical content)"
  fi
fi

# ---------------------------------------------------------------------------
# B. Ticket coverage (task-decomposition)
# ---------------------------------------------------------------------------
section "B. Ticket coverage (task-decomposition)"

TASK_FILE="docs/TASKS.md"
if dir_exists docs/tickets; then
  report PASS "[task-decomposition] docs/tickets/ exists"
  if file_exists docs/tickets/v1/README.md; then
    report PASS "[task-decomposition] docs/tickets/v1/README.md coverage map present"
  else
    report FAIL "[task-decomposition] docs/tickets/v1/README.md missing" "(coverage map is required for 100 percent alignment)"
  fi
  n_tickets=$(find docs/tickets/v1 -maxdepth 1 -name 't-*.md' 2>/dev/null | wc -l | tr -d ' ')
  report PASS "[task-decomposition] ticket files found: $n_tickets"

  # Unchecked boxes are allowed only in tickets whose phase is still pending.
  # A ticket of a started or completed phase must be fully ticked.
  pending_phase_tickets=0; stale_tickets=0; owner_gated=0
  for tf in docs/tickets/v1/t-*.md; do
    [[ -f "$tf" ]] || continue
    if grep -qE '^\- \[ \]' "$tf"; then
      if grep -qE '^Phase: .*pending' "$tf"; then
        pending_phase_tickets=$((pending_phase_tickets+1))
      else
        # Unchecked boxes with a named "(owner gate:" marker are visible
        # blockers that belong to the product owner, not forgotten work.
        stale=$(grep -cE '^\- \[ \]' "$tf")
        gated=$(grep -cE '^\- \[ \].*\(owner gate' "$tf")
        owner_gated=$((owner_gated+gated))
        if [[ "$stale" -gt "$gated" ]]; then
          stale_tickets=$((stale_tickets+1))
          report FAIL "[task-decomposition] $(basename "$tf") has $((stale-gated)) unchecked box(es) that are not owner gated" "(tick with evidence or fix the phase marker)"
        fi
      fi
    fi
  done
  if [[ "$stale_tickets" -eq 0 ]]; then
    if [[ "$owner_gated" -gt 0 ]]; then
      report WARN "[task-decomposition] every started-phase ticket is ticked except $owner_gated owner-gated box(es), each with a named blocker"
    else
      report PASS "[task-decomposition] every started-phase ticket is fully ticked ($pending_phase_tickets ticket(s) in pending phases are honestly unticked)"
    fi
  fi

  # Every TASKS.md task must map to a ticket file (t-v1-* reference).
  if [[ -f "$TASK_FILE" && "$n_tickets" -gt 0 ]]; then
    ticket_refs=$(grep -oE 't-v1-[a-z0-9-]+' "$TASK_FILE" | sort -u)
    orphans=0
    while IFS= read -r tid; do
      [[ -z "$tid" ]] && continue
      if ! file_exists "docs/tickets/v1/${tid}.md"; then
        orphans=$((orphans+1))
        report FAIL "[task-decomposition] TASKS.md references missing ticket: ${tid}.md"
      fi
    done <<< "$ticket_refs"
    if [[ "$orphans" -eq 0 ]]; then
      report PASS "[task-decomposition] all TASKS.md tickets exist as files"
    fi
  fi
else
  if file_exists "$TASK_FILE"; then
    report FAIL "[task-decomposition] docs/tickets/ missing" "(run task-decomposition before implementing)"
  else
    report SKIP "[task-decomposition] no TASKS.md -> no tickets expected"
  fi
fi

# ---------------------------------------------------------------------------
# C. Code hygiene: debug flags, markers, bare prints (framework + logging)
# ---------------------------------------------------------------------------
section "C. Code hygiene (debug / markers / logging)"

if [[ -z "$TRACKED" ]]; then
  report SKIP "no source files yet (documentation phase)"
else
  # The gate script is excluded: its own check labels contain the marker words.
  marker_targets=$(printf '%s\n' $TRACKED | grep -v 'e2e_implementation_verification' || true)
  # The marker scan excludes X run continuations so the standard mktemp
  # placeholder syntax (XXX inside a longer X run) never reads as a marker.
  markers=$(grep -nP '(?<![X])(TODO|FIXME|XXX|HACK)(?![X])' $marker_targets 2>/dev/null || true)
  if [[ -n "$markers" ]]; then
    report WARN "[dead-code-removal] TODO/FIXME/XXX/HACK markers present" "($(echo "$markers" | wc -l | tr -d ' ') occurrence(s); track or remove)"
  else
    report PASS "[dead-code-removal] no TODO/FIXME/XXX/HACK markers"
  fi

  debug=$(grep -nE 'DEBUG\s*=\s*True|debug:\s*true|app\.debug\s*=\s*True' $TRACKED 2>/dev/null || true)
  if [[ -n "$debug" ]]; then
    report FAIL "[framework-best-practices] debug mode enabled in committed code" "($(echo "$debug" | wc -l | tr -d ' ') occurrence(s))"
  else
    report PASS "[framework-best-practices] no debug-mode flags in source"
  fi

  py_files=$(printf '%s\n' $TRACKED | grep '\.py$' || true)
  if [[ -n "$py_files" ]]; then
    # Frozen seed inputs (ED-06: byte identical, unmodifiable) are excluded:
    # the bundled provider mock legitimately uses print().
    py_files=$(printf '%s\n' $py_files | grep -v '^data/seed/' || true)
    if [[ -n "$py_files" ]]; then
      prints=$(grep -nE '^\s*print\(' $py_files 2>/dev/null || true)
      if [[ -n "$prints" ]]; then
        report WARN "[logging-and-tracing] bare print() in Python source" "($(echo "$prints" | wc -l | tr -d ' ') occurrence(s); use structlog)"
      else
        report PASS "[logging-and-tracing] no bare print() in Python source"
      fi
    fi
  fi
fi

# ---------------------------------------------------------------------------
# D. Error handling (error-handling skill)
# ---------------------------------------------------------------------------
section "D. Error handling (error-handling)"

if [[ -z "$TRACKED" ]]; then
  report SKIP "no source files yet"
else
  py_files=$(printf '%s\n' $TRACKED | grep '\.py$' || true)
  if [[ -n "$py_files" ]]; then
    swallowed=$(grep -nA1 -E 'except\s*(Exception)?\s*:' $py_files 2>/dev/null | grep -E '^\s*[0-9]+-\s*(pass|\.\.\.)\s*$|^\s*[0-9]+:\s*(pass|\.\.\.)\s*$' || true)
    bare=$(grep -nE 'except\s*:$' $py_files 2>/dev/null || true)
    if [[ -n "$bare" ]]; then
      report FAIL "[error-handling] bare 'except:' clauses found" "($(echo "$bare" | wc -l | tr -d ' ') occurrence(s); never swallow all exceptions)"
    elif [[ -n "$swallowed" ]]; then
      report WARN "[error-handling] possible swallowed exceptions (except + pass)" "($(echo "$swallowed" | wc -l | tr -d ' ') occurrence(s); log or re-raise)"
    else
      report PASS "[error-handling] no bare/empty except clauses"
    fi
    # httpx calls must carry a timeout (ED-21, error-handling skill).
    no_timeout=$(grep -nE 'httpx\.(get|post|put|delete|patch|request)\(' $py_files 2>/dev/null | grep -v 'timeout' || true)
    client_calls=$(grep -nE '\.post\(|\.get\(' $py_files 2>/dev/null | grep -v 'timeout' | grep -E 'client\.|adapter\.|provider\.' || true)
    if [[ -n "$no_timeout" ]]; then
      report FAIL "[error-handling] httpx module calls without an explicit timeout" "($(echo "$no_timeout" | wc -l | tr -d ' ') occurrence(s))"
    elif [[ -n "$client_calls" ]]; then
      report WARN "[error-handling] possible client calls without a timeout, verify the adapter" "($(echo "$client_calls" | wc -l | tr -d ' ') occurrence(s))"
    else
      report PASS "[error-handling] external calls carry timeouts"
    fi
    # Vendor SDK imports are forbidden in feature code (ED-21).
    sdk_imports=$(grep -nE '^\s*(import|from)\s+(openai|anthropic|google\.generativeai|cohere|litellm|langchain|langgraph)' $py_files 2>/dev/null || true)
    if [[ -n "$sdk_imports" ]]; then
      report FAIL "[llm-development] provider or agent SDK imported in feature code" "($(echo "$sdk_imports" | wc -l | tr -d ' ') occurrence(s); ED-21 and ED-22 forbid this)"
    else
      report PASS "[llm-development] no provider or agent SDK imports (ED-21, ED-22)"
    fi
  fi
fi

# ---------------------------------------------------------------------------
# E. Security: secrets, .env (security-auditer, config-management)
# ---------------------------------------------------------------------------
section "E. Security (security-auditer / config-management)"

if [[ -z "$TRACKED" ]]; then
  report SKIP "no tracked source files to scan for secrets"
else
  secrets=$(grep -nEi '(api[_-]?key|secret|password|passwd|token|private[_-]?key)\s*[:=]\s*["'\''][A-Za-z0-9_\-./+]{16,}' $TRACKED 2>/dev/null | grep -viE 'placeholder|example|ci-' || true)
  if [[ -n "$secrets" ]]; then
    report FAIL "[security-auditer] possible hardcoded secrets detected" "($(echo "$secrets" | wc -l | tr -d ' ') occurrence(s); rotate any exposed secrets)"
  else
    report PASS "[security-auditer] no obvious hardcoded secrets"
  fi
fi

if [[ "$IN_GIT" -eq 1 ]]; then
  env_committed=$(git ls-files | grep -E '(^|/)\.env$|(^|/)\.env\.local$|(^|/)\.env\.prod' || true)
  if [[ -n "$env_committed" ]]; then
    report FAIL "[config-management] .env files committed to version control" "($(echo "$env_committed" | tr '\n' ' '))"
  else
    report PASS "[config-management] no .env files committed"
  fi
fi

if file_exists .env.example; then
  report PASS "[deployment] .env.example documents required environment variables"
  # Placeholders must be inert (U-09 guardrail): no key may carry a value.
  populated=$(grep -cE '^[A-Z_][A-Z0-9_]+=..+' .env.example 2>/dev/null || true)
  if [[ "${populated:-0}" -gt 0 ]]; then
    report FAIL "[config-management] .env.example has populated values" "(${populated} key(s); placeholders must stay empty)"
  else
    report PASS "[config-management] .env.example placeholders are inert"
  fi
else
  report FAIL "[deployment] no .env.example" "(document required env vars, never their values)"
fi

# Publishable repository rule (U-19): no engagement origin anywhere tracked.
# The gate script itself is excluded: it contains the detector pattern as text,
# which is not an engagement reference.
if [[ "$IN_GIT" -eq 1 ]]; then
  engagement=$(git grep -ilE 'markopolo|take-home|forward deployed|\bFDE\b|\bgrader\b|\brubric\b|\bsubmission\b' -- . ':!e2e_implementation_verification.sh' ':!.agents' 2>/dev/null | head -5 || true)
  if [[ -n "$engagement" ]]; then
    report FAIL "[security-auditer] engagement-origin reference found (U-19)" "($(echo "$engagement" | tr '\n' ' '))"
  else
    report PASS "[security-auditer] no engagement-origin references in tracked files (U-19)"
  fi
fi

# Secrets baseline check (security-auditer / config-management). The hook form
# is non-mutating: `detect-secrets scan --baseline` rewrites the baseline file
# on every run (timestamp churn), so the gate never uses it.
if command -v detect-secrets-hook >/dev/null 2>&1; then
  if git ls-files >/dev/null 2>&1 && detect-secrets-hook --baseline .secrets.baseline $(git ls-files) >/dev/null 2>&1; then
    report PASS "[security-auditer] detect-secrets baseline: zero new findings"
  else
    report FAIL "[security-auditer] detect-secrets baseline has new findings" "(run: detect-secrets-hook --baseline .secrets.baseline \$(git ls-files))"
  fi
else
  report SKIP "[security-auditer] detect-secrets-hook not installed"
fi

# Style gates on the documentation (standing instruction).
if [[ -n "$DOCS_MD" ]]; then
  bad_chars=$(grep -lP '[\x{2013}\x{2014}]' $DOCS_MD 2>/dev/null || true)
  if [[ -n "$bad_chars" ]]; then
    report FAIL "[documentation-writer] em or en dash in docs" "($(echo "$bad_chars" | tr '\n' ' '))"
  else
    report PASS "[documentation-writer] no em or en dashes in docs"
  fi
  ui_bad_chars=$(grep -lP '[\x{2013}\x{2014}]' frontend/templates/*.html frontend/static/* 2>/dev/null || true)
  if [[ -n "$ui_bad_chars" ]]; then
    report FAIL "[documentation-writer] em or en dash in frontend source" "($(echo "$ui_bad_chars" | tr '\n' ' '))"
  else
    report PASS "[documentation-writer] no em or en dashes in frontend source"
  fi
  semi_files=""
  for md in $DOCS_MD; do
    # Strip fenced code blocks first: code syntax (SQL, Python) legitimately
    # uses semicolons. The style rule covers prose only. The Python program
    # signals via exit status: 0 means a semicolon was found in prose.
    if python3 - "$md" <<'PYEOF' 2>/dev/null
import re, sys
text = open(sys.argv[1], encoding="utf-8").read()
text = re.sub(r"```.*?```", "", text, flags=re.S)
sys.exit(0 if ";" in text else 1)
PYEOF
    then
      semi_files="$semi_files $md"
    fi
  done
  if [[ -n "$semi_files" ]]; then
    report WARN "[documentation-writer] semicolon found in prose docs" "(${semi_files})"
  else
    report PASS "[documentation-writer] no semicolons in prose docs"
  fi
fi

# ---------------------------------------------------------------------------
# F. Language & tooling: lint, type, tests, audits
# ---------------------------------------------------------------------------
section "F. Language & tooling checks"

PY_PROJECT=0
[[ -f pyproject.toml || -f requirements.txt ]] && PY_PROJECT=1

if [[ "$PY_PROJECT" -eq 1 ]]; then
  if command -v ruff >/dev/null 2>&1; then
    if ruff check --quiet . 2>/dev/null; then report PASS "[framework-best-practices] ruff lint"; else report FAIL "[framework-best-practices] ruff lint" "(run: ruff check)"; fi
    if ruff format --check . >/dev/null 2>&1; then report PASS "[framework-best-practices] ruff format"; else report FAIL "[framework-best-practices] ruff format" "(run: ruff format)"; fi
  else
    report SKIP "[framework-best-practices] ruff not installed"
  fi
  if dir_exists src && command -v mypy >/dev/null 2>&1; then
    if mypy src tests >/dev/null 2>&1; then report PASS "[type-safety] mypy (strict)"; else report FAIL "[type-safety] mypy" "(run: mypy src tests)"; fi
  elif dir_exists src && command -v pyright >/dev/null 2>&1; then
    report SKIP "[type-safety] mypy not installed, checking pyright below"
  else
    report SKIP "[type-safety] no src package yet or no type checker installed"
  fi
  if dir_exists src && command -v pyright >/dev/null 2>&1; then
    if pyright >/dev/null 2>&1; then report PASS "[type-safety] pyright (strict)"; else report FAIL "[type-safety] pyright" "(run: pyright)"; fi
  elif dir_exists src && command -v mypy >/dev/null 2>&1; then
    report SKIP "[type-safety] pyright not installed, mypy already checked"
  fi
  if dir_exists tests && [[ -n "$(find tests -maxdepth 3 -name 'test_*.py' 2>/dev/null | head -1)" ]] && command -v pytest >/dev/null 2>&1; then
    if pytest -q >/dev/null 2>&1; then report PASS "[test-runner] pytest (coverage gate from pyproject)"; else report FAIL "[test-runner] pytest" "(run: pytest)"; fi
    CORE_COVERAGE_MODULES='src/workers/*,src/staff/*,src/agents/handlers/refund.py,src/infrastructure/action_repository.py,src/infrastructure/payments_adapter.py,src/domain/language.py,src/domain/phone.py,src/domain/confirmation.py,src/observability/masking.py,src/config/settings.py'
    if command -v coverage >/dev/null 2>&1 && file_exists .coverage; then
      if coverage report --include="$CORE_COVERAGE_MODULES" --fail-under=85 >/dev/null 2>&1; then report PASS "[test-runner] core money and identity coverage >= 85%"; else report FAIL "[test-runner] core money and identity coverage below 85%" "(run: coverage report --include=\"$CORE_COVERAGE_MODULES\" --fail-under=85)"; fi
    else
      report SKIP "[test-runner] coverage CLI or .coverage missing for core coverage gate"
    fi
  else
    report SKIP "[test-runner] no test files yet (documentation phase)"
  fi
  if file_exists tests/shell/test_deploy_rollback.sh; then
    if bash tests/shell/test_deploy_rollback.sh >/dev/null 2>&1; then report PASS "[deployment] deploy health failure rollback path"; else report FAIL "[deployment] deploy health failure rollback path" "(run: bash tests/shell/test_deploy_rollback.sh)"; fi
  fi
  if command -v pip-audit >/dev/null 2>&1 && file_exists requirements.txt; then
    # --no-deps --disable-pip audits the locked pins portably: the default -r
    # mode needs ensurepip, which uv-managed Pythons do not ship. CI runs the
    # full resolution mode (ED-29).
    if pip-audit -r requirements.txt --no-deps --disable-pip >/dev/null 2>&1 && pip-audit -r requirements.dev.txt --no-deps --disable-pip >/dev/null 2>&1; then report PASS "[dependency-stability] pip-audit (no known vulns in both groups)"; else report FAIL "[dependency-stability] pip-audit found vulnerabilities" "(run: pip-audit -r requirements.txt --no-deps --disable-pip)"; fi
  else
    report SKIP "[dependency-stability] pip-audit not installed"
  fi
  if command -v mkdocs >/dev/null 2>&1 && file_exists mkdocs.yml; then
    if mkdocs build --strict >/dev/null 2>&1; then report PASS "[documentation-writer] mkdocs build --strict"; else report FAIL "[documentation-writer] mkdocs build --strict" "(run: mkdocs build --strict)"; fi
  else
    report SKIP "[documentation-writer] mkdocs not installed"
  fi
else
  report SKIP "no Python project detected"
fi

# ---------------------------------------------------------------------------
# G. Dependency stability: lock files must be committed
# ---------------------------------------------------------------------------
section "G. Dependency lock files (dependency-stability)"

if [[ "$PY_PROJECT" -eq 1 ]]; then
  lock_ok=1
  for lf in requirements.txt requirements.dev.txt; do
    if file_exists "$lf"; then
      report PASS "[dependency-stability] lock file present: $lf"
      if [[ "$IN_GIT" -eq 1 ]] && ! git ls-files --error-unmatch "$lf" >/dev/null 2>&1; then
        report FAIL "[dependency-stability] lock file NOT committed: $lf"
        lock_ok=0
      fi
    else
      report FAIL "[dependency-stability] missing lock file: $lf" "(generate with uv pip compile, U-11)"
      lock_ok=0
    fi
  done
  if [[ "$lock_ok" -eq 1 && "$IN_GIT" -eq 1 ]]; then
    report PASS "[dependency-stability] both requirement groups committed (U-11)"
  fi
else
  report SKIP "[dependency-stability] no dependency-managed project detected"
fi

# ---------------------------------------------------------------------------
# H. Database migrations (database-management)
# ---------------------------------------------------------------------------
section "H. Database migrations (database-management)"

if [[ "$PY_PROJECT" -eq 1 ]]; then
  if dir_exists src/alembic || dir_exists migrations || grep -rqiE 'alembic' pyproject.toml requirements.txt 2>/dev/null; then
    report PASS "[database-management] migration tooling present"
  else
    report WARN "[database-management] no migration tooling detected" "(add Alembic migrations for schema changes)"
  fi
else
  report SKIP "[database-management] not a Python project"
fi

# ---------------------------------------------------------------------------
# I. Dockerfile checks (dockerfile-optimization)
# ---------------------------------------------------------------------------
section "I. Dockerfile checks (dockerfile-optimization)"

dockerfiles=$(find . -maxdepth 2 -iname 'Dockerfile*' -not -path './.venv/*' -not -path './.git/*' 2>/dev/null || true)
if [[ -z "$dockerfiles" ]]; then
  report SKIP "[dockerfile-optimization] no Dockerfile found"
else
  for df in $dockerfiles; do
    if grep -qE '^\s*FROM\s+[^:]+:[^@]*latest' "$df"; then
      report WARN "[dockerfile-optimization] $df uses 'latest' base image tag" "(pin to a specific tag for reproducibility)"
    fi
    if grep -qE '^\s*FROM.*\sAS\s|^\s*FROM.*\sas\s' "$df"; then
      report PASS "[dockerfile-optimization] $df uses multi-stage builds"
    else
      report WARN "[dockerfile-optimization] $df is not multi-stage" "(prefer multi-stage to keep the image lean)"
    fi
    if grep -qE '^\s*USER\s' "$df"; then
      report PASS "[dockerfile-optimization] $df runs as a non-root USER"
    else
      report WARN "[dockerfile-optimization] $df runs as root" "(add a non-root USER)"
    fi
  done
fi

# ---------------------------------------------------------------------------
# I2. Compose files and seed data (U-11, ED-06)
# ---------------------------------------------------------------------------
section "I2. Compose files and seed data (U-11, ED-06)"

for cf in docker-compose.dev.yml docker-compose.prod.yml; do
  if file_exists "$cf"; then
    report PASS "[deployment] required compose file present: $cf"
  else
    report FAIL "[deployment] required compose file missing: $cf" "(U-11: exactly these two files)"
  fi
done

for sf in data/seed/orders.csv data/seed/events.jsonl data/seed/mock_payments.py data/seed/policies/aurora.md data/seed/incident/worker.log; do
  if file_exists "$sf"; then
    report PASS "[deployment] seed data present: $sf"
  else
    report SKIP "[deployment] seed data not committed yet: $sf" "(lands with t-v1-seed-ingestion, ED-06)"
  fi
done

# ---------------------------------------------------------------------------
# J. Documentation (documentation-writer)
# ---------------------------------------------------------------------------
section "J. Documentation (documentation-writer)"

if file_exists README.md; then
  report PASS "[documentation-writer] README.md present"
else
  report WARN "[documentation-writer] README.md missing"
fi

# ---------------------------------------------------------------------------
# K. Changelog (changelog-maintainer)
# ---------------------------------------------------------------------------
section "K. Changelog (changelog-maintainer)"

if file_exists docs/CHANGELOG.md; then
  if grep -qiE 'unreleased' docs/CHANGELOG.md; then
    report PASS "[changelog-maintainer] docs/CHANGELOG.md has an [Unreleased] section"
  else
    report WARN "[changelog-maintainer] docs/CHANGELOG.md has no [Unreleased] section" "(add one for user-facing changes)"
  fi
else
  report SKIP "[changelog-maintainer] no docs/CHANGELOG.md"
fi

# ---------------------------------------------------------------------------
# L. Git state & commit conventions (git-conventions)
# ---------------------------------------------------------------------------
section "L. Git state & conventions (git-conventions)"

if [[ "$IN_GIT" -eq 1 ]]; then
  if [[ -z "$(git status --porcelain)" ]]; then
    report PASS "[git-conventions] working tree clean"
  else
    report WARN "[git-conventions] uncommitted changes present" "(commit or stash before release)"
  fi
  subject=$(git log -1 --pretty=%s 2>/dev/null || true)
  if [[ -n "$subject" ]]; then
    if grep -qiE '^wip|^tmp|^fix me|^update$|^\[skip ci\]' <<< "$subject"; then
      report WARN "[git-conventions] last commit subject looks like a draft: '$subject'"
    elif [[ ${#subject} -gt 72 ]]; then
      report WARN "[git-conventions] last commit subject over 72 chars" "(${#subject} chars)"
    else
      report PASS "[git-conventions] last commit subject is conventional length"
    fi
  fi
else
  report SKIP "[git-conventions] not a git repository"
fi

# ---------------------------------------------------------------------------
# M. Retrospective (retrospective skill, ED-31 deviation)
# ---------------------------------------------------------------------------
section "M. Retrospective (retrospective, ED-31)"

if file_exists docs/TASKS.md && grep -qE '^\- \[x\] \*\*RET-1\*\*' docs/TASKS.md; then
  # Delivery happened: RETRO.md is now required.
  if file_exists docs/RETRO.md; then
    report PASS "[retrospective] RETRO.md present after delivery"
  else
    report FAIL "[retrospective] RETRO.md missing after delivery (ED-31)" "(write it before repository handover)"
  fi
else
  report SKIP "[retrospective] RETRO.md is written after delivery (ED-31), the After delivery task is not ticked yet"
fi

# ---------------------------------------------------------------------------
# N. Lighthouse (lighthouse-gates, ED-13 deviation)
# ---------------------------------------------------------------------------
section "N. Lighthouse (ED-13)"

report SKIP "[lighthouse-gates] skipped by product owner decision (ED-13): server rendered pages with no Node toolchain"

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
section "Summary"
printf '  %sPASS%s  %d\n' "$c_green" "$c_reset" "$PASS"
printf '  %sFAIL%s  %d\n' "$c_red" "$c_reset" "$FAIL"
printf '  %sWARN%s  %d\n' "$c_yellow" "$c_reset" "$WARN"
printf '  %sSKIP%s  %d\n' "$c_gray" "$c_reset" "$SKIP"

echo
if [[ "$FAIL" -gt 0 ]]; then
  printf '%sVERDICT: FAIL%s - %d blocking check(s) must be fixed.\n' "$c_red" "$c_reset" "$FAIL"
  exit 1
elif [[ "$WARN" -gt 0 ]]; then
  printf '%sVERDICT: PASS (with warnings)%s - %d non-blocking item(s) to address.\n' "$c_yellow" "$c_reset" "$WARN"
  exit 0
else
  printf '%sVERDICT: PASS%s - all checks green.\n' "$c_green" "$c_reset"
  exit 0
fi
