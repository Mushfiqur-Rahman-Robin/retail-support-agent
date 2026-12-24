#!/usr/bin/env bash
#
# rollback.sh - redeploy the previous healthy image tag (ED-05).
# Usage (on the server): ./rollback.sh
# Reads the previous tag from the app's current revision file, or takes an
# explicit tag: TAG=<sha> ./rollback.sh
#
set -euo pipefail

DEPLOY_PATH="${DEPLOY_PATH:-/opt/retail-support-agent}"
REVISION_FILE="${DEPLOY_PATH}/.previous_revision"

TAG="${TAG:-}"
if [[ -z "${TAG}" ]]; then
    if [[ ! -f "${REVISION_FILE}" ]]; then
        echo "[rollback] no previous revision recorded at ${REVISION_FILE}" >&2
        exit 1
    fi
    TAG="$(cat "${REVISION_FILE}")"
fi

echo "[rollback] rolling back to ${TAG}"
IMAGE_TAG="${TAG}" DEPLOY_PATH="${DEPLOY_PATH}" "$(dirname "$0")/deploy.sh"
echo "[rollback] rollback complete, verify /health and the incident log"
