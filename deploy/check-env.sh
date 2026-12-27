#!/usr/bin/env bash
#
# check-env.sh - verify required environment keys exist without ever printing
# their values (U-14 secret rule, security-auditer skill).
# Usage (on the server, from the deploy path): ./check-env.sh [path-to-env-file]
#
set -euo pipefail

ENV_FILE="${1:-.env}"
if [[ ! -f "${ENV_FILE}" ]]; then
    echo "[check-env] ${ENV_FILE} not found" >&2
    exit 1
fi

REQUIRED_KEYS=(
    POSTGRES_USER
    POSTGRES_PASSWORD
    POSTGRES_DB
    REDIS_URL
    DEFAULT_LLM_PROVIDER
    OPENROUTER_MODEL
    GEMINI_API_KEY
    GEMINI_MODEL
    REFUND_AUTO_LIMIT_BDT
    STAFF_USERS_JSON
    STAFF_SESSION_SECRET
    SITE_ACCESS_USERNAME
    SITE_ACCESS_PASSWORD
    CORS_ALLOWED_ORIGINS
)

missing=0
for key in "${REQUIRED_KEYS[@]}"; do
    if grep -qE "^${key}=..*" "${ENV_FILE}"; then
        echo "[check-env] ${key}: present"
    else
        echo "[check-env] ${key}: MISSING"
        missing=1
    fi
done

# Either the primary OpenRouter key or the fallback credential satisfies the
# provider requirement; both are accepted, neither value is ever printed.
if grep -qE "^OPENROUTER_(FALLBACK_)?API_KEY=..*" "${ENV_FILE}"; then
    echo "[check-env] OPENROUTER API credential: present"
else
    echo "[check-env] OPENROUTER API credential: MISSING (set OPENROUTER_API_KEY or OPENROUTER_FALLBACK_API_KEY)"
    missing=1
fi

if [[ "${missing}" -ne 0 ]]; then
    echo "[check-env] FAIL: fill the missing keys in ${ENV_FILE} (values never printed)" >&2
    exit 1
fi

echo "[check-env] OK: all required keys present"
