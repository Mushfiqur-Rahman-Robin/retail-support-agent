#!/usr/bin/env bash
#
# deploy.sh - deploy an immutable image tag to the VPS (ED-05, ED-29).
# Usage (on the server, from the deploy path):
#   IMAGE_TAG=<40-char-sha> ./deploy.sh
# Steps: pull, migrate, (re)create payments, start the new app, health check,
# switch, verify. Health failure after switch triggers a non-recursive rollback
# to the previous tag without overwriting the recorded rollback target.
# Migration failure aborts before any switch happens.
#
set -euo pipefail

IMAGE_TAG="${IMAGE_TAG:?IMAGE_TAG is required (40-char commit sha)}"
PROJECT="retail-support-agent"
DEPLOY_PATH="${DEPLOY_PATH:-/opt/retail-support-agent}"
COMPOSE="docker compose --project-name ${PROJECT} --env-file ${DEPLOY_PATH}/.env.production -f ${DEPLOY_PATH}/docker-compose.prod.yml"
HEALTH_URL="http://127.0.0.1:18000/health"

log() { printf '[deploy] %s\n' "$*"; }

previous_tag() {
    # The currently running tag, read from the running app's label, or empty.
    docker inspect rsa-prod-app --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' 2>/dev/null || true
}

wait_health() {
    local expected="$1"
    local attempt
    for attempt in $(seq 1 20); do
        if curl -fsS "${HEALTH_URL}" 2>/dev/null | grep -q "${expected:0:7}"; then
            return 0
        fi
        sleep 2
    done
    return 1
}

start_app() {
    local tag="$1"
    IMAGE_TAG="${tag}" ${COMPOSE} up -d --no-deps --wait app
}

UPDATE_PREVIOUS_REVISION="${UPDATE_PREVIOUS_REVISION:-true}"
PREVIOUS="$(previous_tag | tr -d '\r\n')"
log "deploying ${IMAGE_TAG} (previous: ${PREVIOUS:-none})"

log "pulling image"
docker pull "ghcr.io/mushfiqur-rahman-robin/retail-support-agent:${IMAGE_TAG}"

log "starting postgres and redis first (migrations need the database)"
${COMPOSE} up -d --wait postgres redis

log "running database migrations (expand-then-contract: app rollback never needs schema rollback)"
${COMPOSE} run --rm --no-deps app alembic upgrade head

log "starting payments mock"
${COMPOSE} up -d --wait mock-payments

rollback_previous() {
    if [[ -n "${PREVIOUS}" && "${PREVIOUS}" != "${IMAGE_TAG}" ]]; then
        log "rolling back to ${PREVIOUS}"
        start_app "${PREVIOUS}" || true
        if wait_health "${PREVIOUS}"; then
            log "rolled back to ${PREVIOUS}; keeping the recorded rollback target unchanged"
        else
            log "rollback health check failed for ${PREVIOUS}; operator action required"
        fi
    fi
}

log "starting app at ${IMAGE_TAG}"
if ! start_app "${IMAGE_TAG}"; then
    log "app start failed"
    rollback_previous
    exit 1
fi

log "health check"
if ! wait_health "${IMAGE_TAG}"; then
    log "health check failed or revision mismatch"
    rollback_previous
    exit 1
fi

log "recording the previous revision for one command rollback"
if [[ "${UPDATE_PREVIOUS_REVISION}" != "false" && -n "${PREVIOUS}" ]]; then
    printf '%s' "${PREVIOUS}" > "${DEPLOY_PATH}/.previous_revision"
fi

log "pruning old images for this project only"
docker image prune -f --filter "label=org.opencontainers.image.source=retail-support-agent" >/dev/null 2>&1 || true

log "deployed ${IMAGE_TAG} and healthy"
