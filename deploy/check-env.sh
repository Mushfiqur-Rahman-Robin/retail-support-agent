#!/usr/bin/env bash
#
# check-env.sh - verify required environment keys exist without ever printing
# their values (U-14 secret rule, security-auditer skill).
# Usage (on the server, from the deploy path): ./check-env.sh [path-to-env-file]
#
set -euo pipefail

ENV_FILE="${1:-.env.production}"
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
    OPENROUTER_API_KEY
    OPENROUTER_MODEL
    GEMINI_API_KEY
    GEMINI_MODEL
    REFUND_AUTO_LIMIT_BDT
    STAFF_USERS_JSON
    STAFF_SESSION_SECRET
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

if [[ "${missing}" -ne 0 ]]; then
    echo "[check-env] FAIL: fill the missing keys in ${ENV_FILE} (values never printed)" >&2
    exit 1
fi

echo "[check-env] OK: all required keys present"
