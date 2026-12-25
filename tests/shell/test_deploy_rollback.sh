#!/usr/bin/env bash
#
# tests/shell/test_deploy_rollback.sh - failure path test for deploy.sh.
# Uses fake docker and curl binaries to prove a failed health check rolls back
# non-recursively and never overwrites .previous_revision.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/rsa-deploy-test-XXXXXX")"
trap 'rm -rf "${TMP}"' EXIT

mkdir -p "${TMP}/bin" "${TMP}/deploy"
REV_A="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
REV_B="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
REV_BAD="badbadbadbadbadbadbadbadbadbadbadbadba"
REV_OLD="cccccccccccccccccccccccccccccccccccccccc"

cat > "${TMP}/bin/docker" <<'FAKE'
#!/usr/bin/env bash
echo "$*" >> "$DOCKER_LOG"
if [[ "$1" == "inspect" ]]; then
  cat "$STATE_FILE"
  exit 0
fi
if [[ "$1" == "pull" || "$1" == "image" ]]; then
  exit 0
fi
if [[ "$1" == "compose" ]]; then
  if [[ "$*" == *" up "* && "$*" == *" app"* ]]; then
    if [[ -n "${FAIL_UP_FOR_TAG:-}" && "${IMAGE_TAG:-}" == "${FAIL_UP_FOR_TAG}" ]]; then
      exit 1
    fi
    printf '%s' "${IMAGE_TAG:-}" > "$STATE_FILE"
  fi
  exit 0
fi
exit 0
FAKE
cat > "${TMP}/bin/curl" <<'FAKE'
#!/usr/bin/env bash
rev="$(cat "$STATE_FILE")"
if [[ "$rev" == bad* ]]; then
  exit 22
fi
printf '{"status":"ok","revision":"%s"}\n' "$rev"
FAKE
chmod +x "${TMP}/bin/docker" "${TMP}/bin/curl"

export PATH="${TMP}/bin:${PATH}"
export STATE_FILE="${TMP}/deploy/state"
export DOCKER_LOG="${TMP}/deploy/docker.log"
export DEPLOY_PATH="${TMP}/deploy"

printf '%s' "${REV_A}" > "${STATE_FILE}"
printf '%s' "${REV_A}" > "${DEPLOY_PATH}/.previous_revision"
IMAGE_TAG="${REV_B}" bash "${ROOT}/deploy/deploy.sh" >/dev/null
[[ "$(cat "${STATE_FILE}")" == "${REV_B}" ]]
[[ "$(cat "${DEPLOY_PATH}/.previous_revision")" == "${REV_A}" ]]

printf '%s' "${REV_A}" > "${STATE_FILE}"
printf '%s' "${REV_OLD}" > "${DEPLOY_PATH}/.previous_revision"
if IMAGE_TAG="${REV_BAD}" bash "${ROOT}/deploy/deploy.sh" >/dev/null 2>&1; then
  echo "deploy with failing health unexpectedly succeeded" >&2
  exit 1
fi
[[ "$(cat "${STATE_FILE}")" == "${REV_A}" ]]
[[ "$(cat "${DEPLOY_PATH}/.previous_revision")" == "${REV_OLD}" ]]

: > "${DOCKER_LOG}"
printf '%s' "${REV_A}" > "${STATE_FILE}"
printf '%s' "${REV_OLD}" > "${DEPLOY_PATH}/.previous_revision"
if FAIL_UP_FOR_TAG="${REV_BAD}" IMAGE_TAG="${REV_BAD}"     bash "${ROOT}/deploy/deploy.sh" > "${TMP}/deploy/start.log" 2>&1; then
  echo "deploy with failing start unexpectedly succeeded" >&2
  exit 1
fi
[[ "$(cat "${STATE_FILE}")" == "${REV_A}" ]]
[[ "$(cat "${DEPLOY_PATH}/.previous_revision")" == "${REV_OLD}" ]]
grep -q "app start failed" "${TMP}/deploy/start.log"
grep -q "rolling back to ${REV_A}" "${TMP}/deploy/start.log"

printf '%s' "${REV_A}" > "${STATE_FILE}"
printf '%s' "${REV_OLD}" > "${DEPLOY_PATH}/.previous_revision"
IMAGE_TAG="${REV_B}" UPDATE_PREVIOUS_REVISION=false   bash "${ROOT}/deploy/deploy.sh" >/dev/null 2>&1
[[ "$(cat "${STATE_FILE}")" == "${REV_B}" ]]
[[ "$(cat "${DEPLOY_PATH}/.previous_revision")" == "${REV_OLD}" ]]
echo "deploy rollback failure paths OK"
