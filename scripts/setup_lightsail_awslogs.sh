#!/usr/bin/env bash
set -euo pipefail

# Configure Docker Engine systemd awslogs credentials on the Lightsail host
# using the dedicated least-privilege tradeone-lightsail-logs IAM user.
# Run on the Lightsail host as root or with sudo:
#   sudo bash scripts/setup_lightsail_awslogs.sh

if [[ "${EUID}" -ne 0 ]]; then
  exec sudo -E bash "$0" "$@"
fi

DEPLOY_DIR="${DEPLOY_DIR:-/opt/tradeone}"
ENV_FILE="${DEPLOY_DIR}/.env"
AWS_REGION="${AWS_REGION:-us-east-2}"
AWSLOGS_CONF_DIR="/etc/systemd/system/docker.service.d"
AWSLOGS_CONF="${AWSLOGS_CONF_DIR}/awslogs.conf"

upsert_env_kv() {
  local key="$1"
  local val="$2"
  local tmp
  tmp="$(mktemp)"
  if [[ -f "${ENV_FILE}" ]]; then
    grep -v -E "^${key}=" "${ENV_FILE}" > "${tmp}" || true
  fi
  printf '%s=%s\n' "${key}" "${val}" >> "${tmp}"
  mv "${tmp}" "${ENV_FILE}"
  chmod 600 "${ENV_FILE}"
}

AWS_LOGS_ACCESS_KEY_ID="${AWS_LOGS_ACCESS_KEY_ID:-}"
AWS_LOGS_SECRET_ACCESS_KEY="${AWS_LOGS_SECRET_ACCESS_KEY:-}"

if [[ -z "${AWS_LOGS_ACCESS_KEY_ID}" ]]; then
  read -rsp "Enter tradeone-lightsail-logs AWS_LOGS_ACCESS_KEY_ID (hidden): " AWS_LOGS_ACCESS_KEY_ID
  echo
fi

if [[ -z "${AWS_LOGS_SECRET_ACCESS_KEY}" ]]; then
  read -rsp "Enter tradeone-lightsail-logs AWS_LOGS_SECRET_ACCESS_KEY (hidden): " AWS_LOGS_SECRET_ACCESS_KEY
  echo
fi

if [[ -z "${AWS_LOGS_ACCESS_KEY_ID}" || -z "${AWS_LOGS_SECRET_ACCESS_KEY}" ]]; then
  echo "ERROR: Both AWS_LOGS_ACCESS_KEY_ID and AWS_LOGS_SECRET_ACCESS_KEY are required." >&2
  exit 1
fi

if [[ -f "${ENV_FILE}" ]]; then
  upsert_env_kv "AWS_LOGS_ACCESS_KEY_ID" "${AWS_LOGS_ACCESS_KEY_ID}"
  upsert_env_kv "AWS_LOGS_SECRET_ACCESS_KEY" "${AWS_LOGS_SECRET_ACCESS_KEY}"
  upsert_env_kv "AWS_REGION" "${AWS_REGION}"
  printf '[awslogs-setup] Persisted AWS_LOGS_* credentials into %s (chmod 600)\n' "${ENV_FILE}"
fi

mkdir -p "${AWSLOGS_CONF_DIR}"
cat > "${AWSLOGS_CONF}" <<EOF
[Service]
Environment="AWS_ACCESS_KEY_ID=${AWS_LOGS_ACCESS_KEY_ID}"
Environment="AWS_SECRET_ACCESS_KEY=${AWS_LOGS_SECRET_ACCESS_KEY}"
Environment="AWS_DEFAULT_REGION=${AWS_REGION}"
EOF
chmod 600 "${AWSLOGS_CONF}"

systemctl daemon-reload
systemctl restart docker

printf '[awslogs-setup] Configured %s for region %s and restarted docker.\n' "${AWSLOGS_CONF}" "${AWS_REGION}"
