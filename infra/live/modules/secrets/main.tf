# Auto-generated cryptographic secrets (zero plaintext values stored in Git)
resource "random_password" "jwt_secret" {
  length  = 48
  special = false
}

resource "random_password" "postgres_password" {
  length  = 24
  special = false
}

resource "random_bytes" "fernet_key" {
  length = 32
}

locals {
  # Convert 32 random bytes to URL-safe base64 required by Python cryptography.fernet.Fernet
  token_encryption_key = replace(replace(random_bytes.fernet_key.base64, "+", "-"), "/", "_")
}

# AWS Secrets Manager container (recovery_window_in_days = 0 for clean ephemeral destroy/re-apply)
resource "aws_secretsmanager_secret" "app" {
  name                    = "${var.name_prefix}/${var.environment}/app-secrets"
  description             = "Trade One application secrets synced to EKS via External Secrets Operator"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "app" {
  secret_id = aws_secretsmanager_secret.app.id
  secret_string = jsonencode({
    JWT_SECRET_KEY       = random_password.jwt_secret.result
    TOKEN_ENCRYPTION_KEY = local.token_encryption_key
    POSTGRES_USER        = "tradeone"
    POSTGRES_PASSWORD    = random_password.postgres_password.result
    POSTGRES_DB          = "tradeone"
    DATABASE_URL         = "postgresql+psycopg2://tradeone:${random_password.postgres_password.result}@postgres:5432/tradeone"
    GEMINI_API_KEY       = var.gemini_api_key != "" ? var.gemini_api_key : "PLACEHOLDER_SET_VIA_TF_VAR"
    KITE_API_KEY         = var.kite_api_key != "" ? var.kite_api_key : "PLACEHOLDER_DRY_RUN"
    KITE_API_SECRET      = var.kite_api_secret != "" ? var.kite_api_secret : "PLACEHOLDER_DRY_RUN"
  })
}

# Dependency gates to guarantee EKS nodes & Pod Identity agent exist before installing ESO
resource "terraform_data" "eks_pod_identity_ready" {
  input = var.pod_identity_addon_id
}

resource "terraform_data" "eks_nodes_ready" {
  input = var.node_group_ready_id
}

resource "aws_eks_pod_identity_association" "eso" {
  cluster_name    = var.cluster_name
  namespace       = "external-secrets"
  service_account = "external-secrets"
  role_arn        = aws_iam_role.eso.arn

  depends_on = [terraform_data.eks_pod_identity_ready]
}

# External Secrets Operator (Helm chart v2.15.0 — stable external-secrets.io/v1 CRDs)
resource "helm_release" "external_secrets" {
  name             = "external-secrets"
  repository       = "https://charts.external-secrets.io"
  chart            = "external-secrets"
  version          = "2.15.0"
  namespace        = "external-secrets"
  create_namespace = true

  set {
    name  = "installCRDs"
    value = "true"
  }

  set {
    name  = "serviceAccount.create"
    value = "true"
  }

  set {
    name  = "serviceAccount.name"
    value = "external-secrets"
  }

  depends_on = [
    terraform_data.eks_nodes_ready,
    aws_eks_pod_identity_association.eso
  ]
}
