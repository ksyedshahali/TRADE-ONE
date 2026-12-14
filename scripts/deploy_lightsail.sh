#!/usr/bin/env bash
set -euo pipefail

# Trade One v5 - Idempotent Ubuntu 24.04 Lightsail Production Bootstrap & Deploy
# Run on the Lightsail host as root or with sudo:
#   sudo bash scripts/deploy_lightsail.sh

if [[ "${EUID}" -ne 0 ]]; then
  exec sudo -E bash "$0" "$@"
fi

AWS_REGION="us-east-2"
ECR_REGISTRY="338115406494.dkr.ecr.${AWS_REGION}.amazonaws.com"
DEPLOY_DIR="${DEPLOY_DIR:-/opt/tradeone}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${DEPLOY_DIR}/.env"

log() {
  printf '[tradeone-deploy] %s\n' "$*"
}

gen_hex32() {
  openssl rand -hex 32
}

gen_fernet_key() {
  python3 - <<'PY'
import base64, os
print(base64.urlsafe_b64encode(os.urandom(32)).decode("ascii"))
PY
}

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

get_env_val() {
  local key="$1"
  if [[ -f "${ENV_FILE}" ]]; then
    grep -E "^${key}=" "${ENV_FILE}" | tail -n 1 | cut -d '=' -f 2- || true
  fi
}

log "1/7 Ensuring 2 GB swapfile safety net..."
if ! swapon --show | grep -q '/swapfile'; then
  if [[ ! -f /swapfile ]]; then
    fallocate -l 2G /swapfile || dd if=/dev/zero of=/swapfile bs=1M count=2048
    chmod 600 /swapfile
    mkswap /swapfile
  fi
  swapon /swapfile
  if ! grep -q '^/swapfile ' /etc/fstab; then
    echo '/swapfile none swap sw 0 0' >> /etc/fstab
  fi
fi

log "2/7 Installing Docker Engine, Docker Compose v2, and prerequisites..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y ca-certificates curl gnupg openssl python3 unzip

if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
  install -m 0755 -d /etc/apt/keyrings
  if [[ ! -f /etc/apt/keyrings/docker.asc ]]; then
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
  fi
  . /etc/os-release
  echo \
    "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker
fi

if ! command -v aws >/dev/null 2>&1; then
  log "Installing AWS CLI v2..."
  ARCH="$(uname -m)"
  TMP_AWS="$(mktemp -d)"
  curl -fsSL "https://awscli.amazonaws.com/awscli-exe-linux-${ARCH}.zip" -o "${TMP_AWS}/awscliv2.zip"
  unzip -q "${TMP_AWS}/awscliv2.zip" -d "${TMP_AWS}"
  "${TMP_AWS}/aws/install" --update
  rm -rf "${TMP_AWS}"
fi

log "3/7 Preparing deployment directory ${DEPLOY_DIR}..."
mkdir -p "${DEPLOY_DIR}"
if [[ "${REPO_DIR}" != "${DEPLOY_DIR}" ]]; then
  cp "${REPO_DIR}/docker-compose.prod.yml" "${DEPLOY_DIR}/docker-compose.prod.yml"
  rm -rf "${DEPLOY_DIR}/monitoring"
  cp -R "${REPO_DIR}/monitoring" "${DEPLOY_DIR}/monitoring"
fi
cd "${DEPLOY_DIR}"

if [[ ! -f "${DEPLOY_DIR}/docker-compose.prod.yml" ]]; then
  echo "ERROR: ${DEPLOY_DIR}/docker-compose.prod.yml not found." >&2
  exit 1
fi

log "4/7 Generating/verifying ${ENV_FILE} (chmod 600)..."
touch "${ENV_FILE}"
chmod 600 "${ENV_FILE}"

DETECTED_IP="$(curl -fsS --max-time 3 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || curl -fsS --max-time 5 https://checkip.amazonaws.com | tr -d '[:space:]' || true)"
DEFAULT_DOMAIN=""
if [[ -n "${DETECTED_IP}" ]]; then
  DEFAULT_DOMAIN="${DETECTED_IP//./-}.sslip.io"
fi

TRADEONE_DOMAIN="${TRADEONE_DOMAIN:-$(get_env_val TRADEONE_DOMAIN)}"
if [[ -z "${TRADEONE_DOMAIN}" ]]; then
  if [[ -n "${DEFAULT_DOMAIN}" ]]; then
    TRADEONE_DOMAIN="${DEFAULT_DOMAIN}"
  else
    read -rp "Enter domain (e.g. 1-2-3-4.sslip.io): " TRADEONE_DOMAIN
  fi
fi

IMAGE_TAG_CUR="${IMAGE_TAG:-$(get_env_val IMAGE_TAG)}"
if [[ -z "${IMAGE_TAG_CUR}" ]]; then
  if command -v git >/dev/null 2>&1 && git -C "${REPO_DIR}" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    IMAGE_TAG_CUR="$(git -C "${REPO_DIR}" log -n 1 --grep='\[skip ci\]' --invert-grep --format=%H || echo "latest")"
  else
    IMAGE_TAG_CUR="latest"
  fi
fi

POSTGRES_PASSWORD_CUR="${POSTGRES_PASSWORD:-$(get_env_val POSTGRES_PASSWORD)}"
[[ -n "${POSTGRES_PASSWORD_CUR}" ]] || POSTGRES_PASSWORD_CUR="$(gen_hex32)"

GRAFANA_ADMIN_PASSWORD_CUR="${GRAFANA_ADMIN_PASSWORD:-$(get_env_val GRAFANA_ADMIN_PASSWORD)}"
[[ -n "${GRAFANA_ADMIN_PASSWORD_CUR}" ]] || GRAFANA_ADMIN_PASSWORD_CUR="$(gen_hex32)"

JWT_SECRET_KEY_CUR="${JWT_SECRET_KEY:-$(get_env_val JWT_SECRET_KEY)}"
[[ -n "${JWT_SECRET_KEY_CUR}" ]] || JWT_SECRET_KEY_CUR="$(gen_hex32)"

TOKEN_ENCRYPTION_KEY_CUR="${TOKEN_ENCRYPTION_KEY:-$(get_env_val TOKEN_ENCRYPTION_KEY)}"
[[ -n "${TOKEN_ENCRYPTION_KEY_CUR}" ]] || TOKEN_ENCRYPTION_KEY_CUR="$(gen_fernet_key)"

BOOTSTRAP_ADMIN_USERNAME_CUR="${BOOTSTRAP_ADMIN_USERNAME:-$(get_env_val BOOTSTRAP_ADMIN_USERNAME)}"
[[ -n "${BOOTSTRAP_ADMIN_USERNAME_CUR}" ]] || BOOTSTRAP_ADMIN_USERNAME_CUR="admin"

BOOTSTRAP_ADMIN_EMAIL_CUR="${BOOTSTRAP_ADMIN_EMAIL:-$(get_env_val BOOTSTRAP_ADMIN_EMAIL)}"
if [[ -z "${BOOTSTRAP_ADMIN_EMAIL_CUR}" ]]; then
  read -rp "Enter BOOTSTRAP_ADMIN_EMAIL: " BOOTSTRAP_ADMIN_EMAIL_CUR
fi

BOOTSTRAP_ADMIN_PASSWORD_CUR="${BOOTSTRAP_ADMIN_PASSWORD:-$(get_env_val BOOTSTRAP_ADMIN_PASSWORD)}"
if [[ -z "${BOOTSTRAP_ADMIN_PASSWORD_CUR}" ]]; then
  read -rsp "Enter BOOTSTRAP_ADMIN_PASSWORD (hidden): " BOOTSTRAP_ADMIN_PASSWORD_CUR
  echo
fi

GEMINI_API_KEY_CUR="${GEMINI_API_KEY:-$(get_env_val GEMINI_API_KEY)}"
if [[ -z "${GEMINI_API_KEY_CUR}" ]]; then
  read -rsp "Enter GEMINI_API_KEY (hidden): " GEMINI_API_KEY_CUR
  echo
fi

AWS_ACCESS_KEY_ID_CUR="${AWS_ACCESS_KEY_ID:-$(get_env_val AWS_ACCESS_KEY_ID)}"
if [[ -z "${AWS_ACCESS_KEY_ID_CUR}" ]]; then
  read -rsp "Enter lightsail_runtime AWS_ACCESS_KEY_ID (hidden): " AWS_ACCESS_KEY_ID_CUR
  echo
fi

AWS_SECRET_ACCESS_KEY_CUR="${AWS_SECRET_ACCESS_KEY:-$(get_env_val AWS_SECRET_ACCESS_KEY)}"
if [[ -z "${AWS_SECRET_ACCESS_KEY_CUR}" ]]; then
  read -rsp "Enter lightsail_runtime AWS_SECRET_ACCESS_KEY (hidden): " AWS_SECRET_ACCESS_KEY_CUR
  echo
fi

for required_var in \
  TRADEONE_DOMAIN IMAGE_TAG_CUR POSTGRES_PASSWORD_CUR GRAFANA_ADMIN_PASSWORD_CUR \
  JWT_SECRET_KEY_CUR TOKEN_ENCRYPTION_KEY_CUR BOOTSTRAP_ADMIN_USERNAME_CUR \
  BOOTSTRAP_ADMIN_EMAIL_CUR BOOTSTRAP_ADMIN_PASSWORD_CUR GEMINI_API_KEY_CUR \
  AWS_ACCESS_KEY_ID_CUR AWS_SECRET_ACCESS_KEY_CUR; do
  if [[ -z "${!required_var}" ]]; then
    echo "ERROR: Required configuration '${required_var}' cannot be empty." >&2
    exit 1
  fi
done

upsert_env_kv "APP_ENV" "production"
upsert_env_kv "LOG_LEVEL" "INFO"
upsert_env_kv "ENABLE_METRICS" "true"
upsert_env_kv "IMAGE_TAG" "${IMAGE_TAG_CUR}"
upsert_env_kv "TRADEONE_DOMAIN" "${TRADEONE_DOMAIN}"
upsert_env_kv "FRONTEND_URL" "https://${TRADEONE_DOMAIN}"
upsert_env_kv "ALLOWED_ORIGINS" "https://${TRADEONE_DOMAIN},http://localhost:5173"
upsert_env_kv "POSTGRES_USER" "tradeone"
upsert_env_kv "POSTGRES_DB" "tradeone_db"
upsert_env_kv "POSTGRES_PASSWORD" "${POSTGRES_PASSWORD_CUR}"
upsert_env_kv "GRAFANA_ADMIN_USER" "admin"
upsert_env_kv "GRAFANA_ADMIN_PASSWORD" "${GRAFANA_ADMIN_PASSWORD_CUR}"
upsert_env_kv "JWT_SECRET_KEY" "${JWT_SECRET_KEY_CUR}"
upsert_env_kv "JWT_ALGORITHM" "HS256"
upsert_env_kv "JWT_EXPIRE_MINUTES" "60"
upsert_env_kv "TOKEN_ENCRYPTION_KEY" "${TOKEN_ENCRYPTION_KEY_CUR}"
upsert_env_kv "ALLOW_SEED" "false"
upsert_env_kv "BOOTSTRAP_ADMIN_USERNAME" "${BOOTSTRAP_ADMIN_USERNAME_CUR}"
upsert_env_kv "BOOTSTRAP_ADMIN_EMAIL" "${BOOTSTRAP_ADMIN_EMAIL_CUR}"
upsert_env_kv "BOOTSTRAP_ADMIN_PASSWORD" "${BOOTSTRAP_ADMIN_PASSWORD_CUR}"
upsert_env_kv "GEMINI_API_KEY" "${GEMINI_API_KEY_CUR}"
upsert_env_kv "GEMINI_MODEL" "gemini-3.5-flash-lite"
upsert_env_kv "PROMETHEUS_URL" "http://prometheus:9090"
upsert_env_kv "CLOUDWATCH_LOG_GROUP" "/tradeone/prod"
upsert_env_kv "AWS_DEFAULT_REGION" "${AWS_REGION}"
upsert_env_kv "AWS_REGION" "${AWS_REGION}"
upsert_env_kv "AWS_ACCESS_KEY_ID" "${AWS_ACCESS_KEY_ID_CUR}"
upsert_env_kv "AWS_SECRET_ACCESS_KEY" "${AWS_SECRET_ACCESS_KEY_CUR}"
upsert_env_kv "ENABLE_AUTO_TRADE_SCHEDULER" "true"

AWS_LOGS_ACCESS_KEY_ID_CUR="${AWS_LOGS_ACCESS_KEY_ID:-$(get_env_val AWS_LOGS_ACCESS_KEY_ID)}"
AWS_LOGS_SECRET_ACCESS_KEY_CUR="${AWS_LOGS_SECRET_ACCESS_KEY:-$(get_env_val AWS_LOGS_SECRET_ACCESS_KEY)}"
AWSLOGS_CONF="/etc/systemd/system/docker.service.d/awslogs.conf"

log "5/7 Configuring dockerd systemd awslogs credentials (chmod 600)..."
mkdir -p /etc/systemd/system/docker.service.d
if [[ -n "${AWS_LOGS_ACCESS_KEY_ID_CUR}" && -n "${AWS_LOGS_SECRET_ACCESS_KEY_CUR}" ]]; then
  upsert_env_kv "AWS_LOGS_ACCESS_KEY_ID" "${AWS_LOGS_ACCESS_KEY_ID_CUR}"
  upsert_env_kv "AWS_LOGS_SECRET_ACCESS_KEY" "${AWS_LOGS_SECRET_ACCESS_KEY_CUR}"
  cat > "${AWSLOGS_CONF}" <<EOF
[Service]
Environment="AWS_ACCESS_KEY_ID=${AWS_LOGS_ACCESS_KEY_ID_CUR}"
Environment="AWS_SECRET_ACCESS_KEY=${AWS_LOGS_SECRET_ACCESS_KEY_CUR}"
Environment="AWS_DEFAULT_REGION=${AWS_REGION}"
EOF
  chmod 600 "${AWSLOGS_CONF}"
  systemctl daemon-reload
  systemctl restart docker
elif [[ -f "${AWSLOGS_CONF}" ]]; then
  log "Preserving existing ${AWSLOGS_CONF} (skipping overwrite)."
  chmod 600 "${AWSLOGS_CONF}"
else
  cat > "${AWSLOGS_CONF}" <<EOF
[Service]
Environment="AWS_ACCESS_KEY_ID=${AWS_ACCESS_KEY_ID_CUR}"
Environment="AWS_SECRET_ACCESS_KEY=${AWS_SECRET_ACCESS_KEY_CUR}"
Environment="AWS_DEFAULT_REGION=${AWS_REGION}"
EOF
  chmod 600 "${AWSLOGS_CONF}"
  systemctl daemon-reload
  systemctl restart docker
fi

log "6/7 Authenticating to ECR (${AWS_REGION}), pulling images, and running Alembic migrations..."
export AWS_ACCESS_KEY_ID="${AWS_ACCESS_KEY_ID_CUR}"
export AWS_SECRET_ACCESS_KEY="${AWS_SECRET_ACCESS_KEY_CUR}"
export AWS_DEFAULT_REGION="${AWS_REGION}"
aws ecr get-login-password --region "${AWS_REGION}" | docker login --username AWS --password-stdin "${ECR_REGISTRY}"

docker compose -f docker-compose.prod.yml --profile observability pull
docker compose -f docker-compose.prod.yml up -d postgres

log "Waiting for PostgreSQL readiness..."
for _ in $(seq 1 30); do
  if docker compose -f docker-compose.prod.yml exec -T postgres pg_isready -U tradeone -d tradeone_db >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

docker compose -f docker-compose.prod.yml run --rm auth-service alembic upgrade head

log "7/7 Starting Trade One v5 stack with observability profile..."
docker compose -f docker-compose.prod.yml --profile observability up -d

docker compose -f docker-compose.prod.yml ps
log "Deployment complete! Live URL: https://${TRADEONE_DOMAIN}"
