#!/usr/bin/env bash
set -euo pipefail

cd /opt/tradeone

git() {
  command git -c safe.directory=/opt/tradeone "$@"
}

PREV_SHA="$(git rev-parse HEAD)"
git fetch origin +refs/heads/main:refs/remotes/origin/main
NEW_SHA="$(git rev-parse origin/main)"

if [[ "${PREV_SHA}" == "${NEW_SHA}" && $# -eq 0 ]]; then
  echo "[ssm-deploy] Already at ${NEW_SHA}; no changes to deploy."
  exit 0
fi

git reset --hard "${NEW_SHA}"

SERVICES=()
COMPOSE_CHANGED=false

add_service() {
  local svc="$1"
  local existing
  for existing in "${SERVICES[@]+"${SERVICES[@]}"}"; do
    if [[ "${existing}" == "${svc}" ]]; then
      return 0
    fi
  done
  SERVICES+=("${svc}")
}

CHANGED_FILES=""
if [[ "${PREV_SHA}" != "${NEW_SHA}" ]]; then
  CHANGED_FILES="$(git diff --name-only "${PREV_SHA}" "${NEW_SHA}")"
fi

if [[ -n "${CHANGED_FILES}" ]]; then
  while IFS= read -r path; do
    [[ -z "${path}" ]] && continue
    case "${path}" in
      docker-compose.prod.yml|docker-compose.lightsail.yml)
        COMPOSE_CHANGED=true
        ;;
    esac
  done <<< "${CHANGED_FILES}"
fi

if [[ $# -gt 0 ]]; then
  for svc in "$@"; do
    add_service "${svc}"
  done
elif [[ -n "${CHANGED_FILES}" ]]; then
  while IFS= read -r path; do
    [[ -z "${path}" ]] && continue
    case "${path}" in
      services/auth_service/*|alembic/*|alembic.ini)
        add_service "auth-service"
        ;;
      services/broker_service/*)
        add_service "broker-service"
        ;;
      services/ledger_service/*)
        add_service "ledger-service"
        ;;
      services/market_data_service/*)
        add_service "market-data-service"
        ;;
      services/engine_service/*)
        add_service "engine-service"
        ;;
      services/ai_assistant/*)
        add_service "ai-assistant"
        ;;
      gateway/*)
        add_service "gateway"
        ;;
      frontend-react/*|Caddyfile)
        add_service "frontend"
        ;;
      shared/*|services/__init__.py)
        add_service "auth-service"
        add_service "broker-service"
        add_service "ledger-service"
        add_service "market-data-service"
        add_service "engine-service"
        add_service "gateway"
        if [[ "${path}" == "services/__init__.py" ]]; then
          add_service "ai-assistant"
        fi
        ;;
    esac
  done <<< "${CHANGED_FILES}"
fi

if (( ${#SERVICES[@]} > 0 )); then
  echo "[ssm-deploy] Building and updating services: ${SERVICES[*]}"
  docker compose -f docker-compose.prod.yml -f docker-compose.lightsail.yml up -d --build --no-deps "${SERVICES[@]}"
fi

if [[ "${COMPOSE_CHANGED}" == "true" ]]; then
  echo "[ssm-deploy] Compose definition changed; reconciling stack without rebuilding."
  docker compose -f docker-compose.prod.yml -f docker-compose.lightsail.yml up -d --no-build
fi

if (( ${#SERVICES[@]} == 0 )) && [[ "${COMPOSE_CHANGED}" == "false" ]]; then
  echo "[ssm-deploy] No application service or Compose changes between ${PREV_SHA} and ${NEW_SHA}."
fi

docker compose -f docker-compose.prod.yml ps
