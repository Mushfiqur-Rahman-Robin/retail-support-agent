#!/usr/bin/env bash
#
# e2e_implementation_verification.sh
#
# End-to-end implementation verification gate.
#
# Checks the personal-workflow rules (defined in the target project's AGENTS.md)
# and the coding rules from the `coding-rules` skill library. Every check is
# mapped to the skill that governs it, so a red check names the rule it
# enforces. Exit code 0 = green (only non-blocking warnings), 1 = blocking
# failures, 2 = usage error.
#
# Usage:
#   ./e2e_implementation_verification.sh [<project-root>]
#
# This script lives in the coding-rules repo (at its root) and is meant to be
# copied into each project that uses these rules (see the e2e-verification
# skill). It is dependency-light: checks that need a specific tool (ruff,
# pytest, npm audit, ...) are skipped gracefully when the tool is absent.
#
# Skill coverage legend (each check prints the skill that governs it):
#   [personal-workflow]   AGENTS.md workflow: SPEC -> PRD -> TASKS -> tickets
#   [task-decomposition]  docs/tickets/*.md alignment + completion
#   [architecture]        ARCHITECTURE.md maintained
#   [best-practice-advocate] module boundaries / one-change-one-module
#   [framework-best-practices] lint, debug flags, current idioms
#   [type-safety]         static type checking at boundaries
#   [test-runner]         unit/integration test suite green
#   [dependency-stability] / [dependency-management] lock files + audits
#   [security-auditer]    secrets, .env, no hardcoded credentials
#   [error-handling]      no swallowed exceptions, timeouts present
#   [logging-and-tracing] / [observability] structured logging, no bare prints
#   [config-management]   config via env, .env.example documented
#   [database-management] migrations tracked
#   [dockerfile-optimization] multi-stage, non-root, pinned images
#   [documentation-writer] README + docs current
#   [changelog-maintainer] [Unreleased] section present
#   [git-conventions]     clean tree, sane commit subjects
#   [retrospective]       RETRO.md maintained with action items
#   [lighthouse-gates]    Lighthouse >= 95 in every category, mobile + desktop
#   [verify-alignment]    the final release gate this script automates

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
  TRACKED=$(git ls-files '*.py' '*.pyi' '*.ts' '*.tsx' '*.js' '*.jsx' '*.sh' 2>/dev/null || true)
else
  IN_GIT=0
  TRACKED=$(find . -type f \
    \( -name '*.py' -o -name '*.pyi' -o -name '*.ts' -o -name '*.tsx' -o -name '*.js' -o -name '*.jsx' -o -name '*.sh' \) \
    -not -path './node_modules/*' -not -path './.venv/*' -not -path './venv/*' -not -path './.git/*' 2>/dev/null || true)
fi

# ---------------------------------------------------------------------------
# A. Personal-workflow files (AGENTS.md of the target project)
# ---------------------------------------------------------------------------
section "A. Personal-workflow files"

if file_exists AGENTS.md; then
  report PASS "[personal-workflow] present: AGENTS.md"
else
  report FAIL "[personal-workflow] missing: AGENTS.md" "(required workflow contract in every project)"
fi
for f in SPEC.md PRD.md ARCHITECTURE.md CHANGELOG.md; do
  if file_exists "$f"; then
    report PASS "[personal-workflow] present: $f"
  else
    report FAIL "[personal-workflow] missing: $f" "(create it; see documentation-writer / architecture skills)"
  fi
done
if [[ -f TASKS.md || -f TASK.md ]]; then
  report PASS "[personal-workflow] task list present (TASKS.md / TASK.md)"
  TASK_FILE="$ROOT/TASKS.md"; [[ -f "$TASK_FILE" ]] || TASK_FILE="$ROOT/TASK.md"
else
  TASK_FILE=""
  report FAIL "[personal-workflow] missing task list" "(expected TASKS.md or TASK.md)"
fi

# ---------------------------------------------------------------------------
# B. Subtask coverage (task-decomposition)
# ---------------------------------------------------------------------------
section "B. Ticket coverage (task-decomposition)"

if dir_exists docs/tickets; then
  report PASS "[task-decomposition] docs/tickets/ exists"
  if file_exists docs/tickets/README.md; then
    report PASS "[task-decomposition] docs/tickets/README.md coverage map present"
  else
    report FAIL "[task-decomposition] docs/tickets/README.md missing" "(coverage map is required for 100% alignment)"
  fi
  n_tickets=$(find docs/tickets -maxdepth 1 -name '*.md' ! -name 'README.md' | wc -l | tr -d ' ')
  report PASS "[task-decomposition] ticket files found: $n_tickets"
  # No unchecked boxes left = no unfinished subtickets.
  unchecked=$(grep -Rl '^\- \[ \]' docs/tickets --include='*.md' 2>/dev/null | wc -l | tr -d ' ')
  if [[ "$unchecked" -gt 0 ]]; then
    report FAIL "[task-decomposition] $unchecked ticket file(s) still have unchecked subtickets" "(work is not done until all subtickets are checked)"
  else
    report PASS "[task-decomposition] all subticket checkboxes are checked"
  fi
  # Every task in TASKS.md must have a ticket file (surjective coverage).
  if [[ -n "$TASK_FILE" && "$n_tickets" -gt 0 ]]; then
    # Heuristic: TASKS.md tasks are usually listed as '- [ ] <title>' or '## <title>'.
    task_titles=$(grep -E '^[-*]\s+\[.\]?\s+|^#{2,3}\s+' "$TASK_FILE" | sed -E 's/^[-*]\s+(\[.\]?\s+)?//; s/^#{2,3}\s+//' | tr '[:upper:]' '[:lower:]' | tr -cs '[:alnum:]' '-' | sed -E 's/^-+|-+$//g' | grep -v '^$' || true)
    orphans=0
    if [[ -n "$task_titles" ]]; then
      while IFS= read -r t; do
        matched=$(grep -rilF "$t" docs/tickets --include='*.md' | grep -v '/README.md' | head -1 || true)
        [[ -z "$matched" ]] && orphans=$((orphans+1))
      done <<< "$task_titles"
    fi
    if [[ "$orphans" -gt 0 ]]; then
      report FAIL "[task-decomposition] $orphans task(s) have no ticket file" "(nothing may be skipped)"
    else
      report PASS "[task-decomposition] all tasks have a corresponding ticket file"
    fi
  fi
else
  if [[ -n "$TASK_FILE" ]]; then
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
  report SKIP "no source files to scan for markers"
else
  markers=$(grep -nE '(TODO|FIXME|XXX|HACK)\b' $TRACKED 2>/dev/null || true)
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
    prints=$(grep -nE '^\s*print\(' $py_files 2>/dev/null || true)
    if [[ -n "$prints" ]]; then
      report WARN "[logging-and-tracing] bare print() in Python source" "($(echo "$prints" | wc -l | tr -d ' ') occurrence(s); use the logging module)"
    else
      report PASS "[logging-and-tracing] no bare print() in Python source"
    fi
  fi

  js_files=$(printf '%s\n' $TRACKED | grep -E '\.(ts|tsx|js|jsx)$' || true)
  if [[ -n "$js_files" ]]; then
    logs=$(grep -nE 'console\.log\(' $js_files 2>/dev/null || true)
    if [[ -n "$logs" ]]; then
      report WARN "[logging-and-tracing] console.log() in JS/TS source" "($(echo "$logs" | wc -l | tr -d ' ') occurrence(s); use a structured logger)"
    else
      report PASS "[logging-and-tracing] no console.log() in JS/TS source"
    fi
  fi
fi

# ---------------------------------------------------------------------------
# D. Error handling (error-handling skill)
# ---------------------------------------------------------------------------
section "D. Error handling (error-handling)"

if [[ -z "$TRACKED" ]]; then
  report SKIP "no source files to scan for error handling"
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
    # External HTTP calls must carry a timeout.
    no_timeout=$(grep -nE 'requests\.(get|post|put|delete|patch|request)\(' $py_files 2>/dev/null | grep -v 'timeout=' || true)
    if [[ -n "$no_timeout" ]]; then
      report WARN "[error-handling] HTTP calls without an explicit timeout" "($(echo "$no_timeout" | wc -l | tr -d ' ') occurrence(s); add timeout=)"
    else
      report PASS "[error-handling] HTTP calls have explicit timeouts (where requests.* is used)"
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
  secrets=$(grep -nEi '(api[_-]?key|secret|password|passwd|token|private[_-]?key|BEGIN (RSA|EC|OPENSSH) PRIVATE KEY)\s*[:=]\s*["'\''][A-Za-z0-9_\-./+]{8,}' $TRACKED 2>/dev/null || true)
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

if file_exists .env.example || file_exists .env.sample; then
  report PASS "[deployment] .env.example documents required environment variables"
else
  report WARN "[deployment] no .env.example" "(document required env vars, never their values)"
fi

# ---------------------------------------------------------------------------
# F. Language & tooling: lint, type, tests, audits
# ---------------------------------------------------------------------------
section "F. Language & tooling checks"

PY_PROJECT=0; JS_PROJECT=0
[[ -f pyproject.toml || -f setup.py || -f setup.cfg || -f requirements.txt || -f Pipfile ]] && PY_PROJECT=1
[[ -f package.json ]] && JS_PROJECT=1

if [[ "$PY_PROJECT" -eq 1 ]]; then
  if command -v ruff >/dev/null 2>&1; then
    if ruff check --quiet . 2>/dev/null; then report PASS "[framework-best-practices] ruff lint"; else report FAIL "[framework-best-practices] ruff lint" "(run: ruff check)"; fi
  else
    report SKIP "[framework-best-practices] ruff not installed"
  fi
  if command -v mypy >/dev/null 2>&1; then
    if mypy --ignore-missing-imports . >/dev/null 2>&1; then report PASS "[type-safety] mypy"; else report FAIL "[type-safety] mypy" "(run: mypy)"; fi
  elif command -v pyright >/dev/null 2>&1; then
    if pyright . >/dev/null 2>&1; then report PASS "[type-safety] pyright"; else report FAIL "[type-safety] pyright" "(run: pyright)"; fi
  else
    report SKIP "[type-safety] no Python type checker installed (mypy/pyright)"
  fi
  if command -v pytest >/dev/null 2>&1; then
    if pytest -q >/dev/null 2>&1; then report PASS "[test-runner] pytest"; else report FAIL "[test-runner] pytest" "(run: pytest)"; fi
  else
    report SKIP "[test-runner] pytest not installed"
  fi
  if command -v pip-audit >/dev/null 2>&1; then
    if pip-audit --quiet >/dev/null 2>&1; then report PASS "[dependency-stability] pip-audit (no known vulns)"; else report FAIL "[dependency-stability] pip-audit found vulnerabilities" "(run: pip-audit)"; fi
  else
    report SKIP "[dependency-stability] pip-audit not installed"
  fi
fi

if [[ "$JS_PROJECT" -eq 1 ]]; then
  if [[ -f node_modules/.bin/eslint ]]; then
    if npx eslint . --quiet >/dev/null 2>&1; then report PASS "[framework-best-practices] eslint"; else report FAIL "[framework-best-practices] eslint" "(run: npx eslint .)"; fi
  else
    report SKIP "[framework-best-practices] eslint not installed"
  fi
  if [[ -f tsconfig.json ]]; then
    if command -v tsc >/dev/null 2>&1; then
      if tsc --noEmit >/dev/null 2>&1; then report PASS "[type-safety] tsc --noEmit"; else report FAIL "[type-safety] tsc --noEmit" "(run: npx tsc --noEmit)"; fi
    else
      report SKIP "[type-safety] tsc not installed"
    fi
  fi
  if [[ -f node_modules/.bin/jest || -f node_modules/.bin/vitest ]]; then
    if [[ -f node_modules/.bin/vitest ]]; then TEST_CMD="vitest run"; else TEST_CMD="jest"; fi
    if npx $TEST_CMD >/dev/null 2>&1; then report PASS "[test-runner] $TEST_CMD"; else report FAIL "[test-runner] $TEST_CMD" "(run: npx $TEST_CMD)"; fi
  else
    report SKIP "[test-runner] no JS test runner installed"
  fi
  if [[ -f package-lock.json ]]; then
    if npm audit --omit=dev --audit-level=high >/dev/null 2>&1; then
      report PASS "[dependency-stability] npm audit (no high/critical)"
    else
      report FAIL "[dependency-stability] npm audit found high/critical vulnerabilities" "(run: npm audit)"
    fi
  else
    report SKIP "[dependency-stability] npm audit skipped (no package-lock.json)"
  fi
fi

if [[ "$PY_PROJECT" -eq 0 && "$JS_PROJECT" -eq 0 ]]; then
  report SKIP "no Python or JS project detected"
fi

# ---------------------------------------------------------------------------
# G. Dependency stability: lock file must be committed
# ---------------------------------------------------------------------------
section "G. Dependency lock files (dependency-stability)"

if [[ "$PY_PROJECT" -eq 1 || "$JS_PROJECT" -eq 1 ]]; then
  lock_found=""
  for lf in package-lock.json yarn.lock pnpm-lock.yaml poetry.lock uv.lock Pipfile.lock requirements.lock requirements.txt; do
    file_exists "$lf" && lock_found="$lf"
  done
  if [[ -n "$lock_found" ]]; then
    report PASS "[dependency-stability] lock file present: $lock_found"
    if [[ "$IN_GIT" -eq 1 ]]; then
      if git ls-files --error-unmatch "$lock_found" >/dev/null 2>&1; then
        report PASS "[dependency-stability] lock file committed"
      else
        report FAIL "[dependency-stability] lock file NOT committed" "($lock_found is ignored; commit it so CI installs identical versions)"
      fi
    fi
  else
    report FAIL "[dependency-stability] no lock file found" "(pin exact versions and commit a lock file)"
  fi
else
  report SKIP "[dependency-stability] no dependency-managed project detected"
fi

# ---------------------------------------------------------------------------
# H. Database migrations (database-management)
# ---------------------------------------------------------------------------
section "H. Database migrations (database-management)"

if [[ "$PY_PROJECT" -eq 1 ]]; then
  if dir_exists alembic || dir_exists migrations || dir_exists db/migrations || grep -rqiE 'alembic|django\.db' pyproject.toml requirements.txt Pipfile 2>/dev/null; then
    report PASS "[database-management] migration directory present"
  else
    report WARN "[database-management] no migration tooling detected" "(add Alembic/Django migrations for schema changes)"
  fi
else
  report SKIP "[database-management] not a Python project"
fi

# ---------------------------------------------------------------------------
# I. Dockerfile checks (dockerfile-optimization)
# ---------------------------------------------------------------------------
section "I. Dockerfile checks (dockerfile-optimization)"

dockerfiles=$(find . -maxdepth 2 -iname 'Dockerfile*' -not -path './node_modules/*' 2>/dev/null || true)
if [[ -z "$dockerfiles" ]]; then
  report SKIP "[dockerfile-optimization] no Dockerfile found"
else
  for df in $dockerfiles; do
    if grep -qE '^\s*FROM\s+[^:]+:[^@]*latest' "$df"; then
      report WARN "[dockerfile-optimization] $df uses 'latest' base image tag" "(pin to a specific digest/tag for reproducibility)"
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

if file_exists CHANGELOG.md; then
  if grep -qiE 'unreleased' CHANGELOG.md; then
    report PASS "[changelog-maintainer] CHANGELOG.md has an [Unreleased] section"
  else
    report WARN "[changelog-maintainer] CHANGELOG.md has no [Unreleased] section" "(add one for user-facing changes)"
  fi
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
# M. Retrospective (retrospective skill)
# ---------------------------------------------------------------------------
section "M. Retrospective (retrospective)"

if file_exists RETRO.md; then
  if grep -qE '^##\s+[0-9]{4}-[0-9]{2}-[0-9]{2}' RETRO.md; then
    report PASS "[retrospective] RETRO.md present with dated entries"
  else
    report WARN "[retrospective] RETRO.md has no dated entries" "(add an entry with a YYYY-MM-DD heading)"
  fi
  open_actions=$(grep -cE '^\- \[ \].*\(owner:' RETRO.md 2>/dev/null || true)
  if [[ "${open_actions:-0}" -gt 0 ]]; then
    report WARN "[retrospective] $open_actions open action item(s) in RETRO.md" "(close or explicitly defer them)"
  else
    report PASS "[retrospective] no open action items in RETRO.md"
  fi
else
  report WARN "[retrospective] RETRO.md missing" "(run the retrospective skill to capture learnings)"
fi

# ---------------------------------------------------------------------------
# N. Lighthouse (lighthouse-gates)
# ---------------------------------------------------------------------------
section "N. Lighthouse (lighthouse-gates)"

LH_MIN_SCORE="${LIGHTHOUSE_MIN_SCORE:-95}"

if [[ -f package.json ]] && command -v npx >/dev/null 2>&1; then
  LH_URL="${LIGHTHOUSE_URL:-}"
  if [[ -z "$LH_URL" ]]; then
    report SKIP "[lighthouse-gates] no LIGHTHOUSE_URL set" "(set LIGHTHOUSE_URL to the built page to audit)"
  else
    for FORM in mobile desktop; do
      OUT_JSON="/tmp/lighthouse-${FORM}.json"
      LH_ARGS=(--output=json --output-path="$OUT_JSON" --quiet --chrome-flags="--headless")
      [[ "$FORM" == "desktop" ]] && LH_ARGS+=(--preset=desktop)
      if npx -y lighthouse "$LH_URL" "${LH_ARGS[@]}" >/dev/null 2>&1 && file_exists "$OUT_JSON"; then
        scores=$(node -e '
          const r = require(process.argv[1]);
          const c = r.categories || {};
          for (const id of ["performance", "accessibility", "best-practices", "seo"]) {
            if (c[id]) console.log(id + "=" + Math.round((c[id].score || 0) * 100));
          }
        ' "$OUT_JSON" 2>/dev/null || true)
        if [[ -z "$scores" ]]; then
          report FAIL "[lighthouse-gates] could not parse lighthouse results ($FORM)" "(verify the URL loads in headless Chrome)"
        else
          while IFS='=' read -r k v; do
            if [[ "$v" -ge "$LH_MIN_SCORE" ]]; then
              report PASS "[lighthouse-gates] $FORM $k: $v"
            else
              report FAIL "[lighthouse-gates] $FORM $k: $v" "(below the $LH_MIN_SCORE minimum)"
            fi
          done <<< "$scores"
        fi
        rm -f "$OUT_JSON"
      else
        report FAIL "[lighthouse-gates] lighthouse audit failed ($FORM)" "(verify the URL loads in headless Chrome)"
      fi
    done
  fi
else
  report SKIP "[lighthouse-gates] not a web project (no package.json)"
fi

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
  printf '%sVERDICT: FAIL%s — %d blocking check(s) must be fixed.\n' "$c_red" "$c_reset" "$FAIL"
  exit 1
elif [[ "$WARN" -gt 0 ]]; then
  printf '%sVERDICT: PASS (with warnings)%s — %d non-blocking item(s) to address.\n' "$c_yellow" "$c_reset" "$WARN"
  exit 0
else
  printf '%sVERDICT: PASS%s — all checks green.\n' "$c_green" "$c_reset"
  exit 0
fi