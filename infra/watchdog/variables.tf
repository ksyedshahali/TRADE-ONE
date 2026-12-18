variable "aws_region" {
  description = "AWS region for CloudWatch Logs and IAM resources"
  type        = string
  default     = "us-east-2"
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention period in days"
  type        = number
  default     = 7
}

variable "domain_name" {
  description = "Public domain or IP hostname serving Trade One HTTPS endpoint"
  type        = string
  default     = "3-137-63-199.sslip.io"
}

variable "health_check_path" {
  description = "Public path forwarded by Caddy to gateway /health/deep"
  type        = string
  default     = "/api/health/deep"
}

variable "health_check_token" {
  description = "Shared secret sent in X-Health-Token header to /api/health/deep"
  type        = string
  default     = ""
  sensitive   = true
}

variable "health_check_token_ssm_param" {
  description = "SSM Parameter Store SecureString name holding HEALTH_CHECK_TOKEN"
  type        = string
  default     = "/tradeone/v5/watchdog/health-check-token"
}
variable "lightsail_instance_name" {
  description = "AWS Lightsail instance name hosting Trade One production containers"
  type        = string
  default     = "Ubuntu-1"
}

variable "bedrock_model_id" {
  description = "Primary Bedrock Converse model ID for watchdog incident triage"
  type        = string
  default     = "us.amazon.nova-lite-v1:0"
}

variable "enable_bedrock_agent" {
  description = "Optionally provision Amazon Bedrock Agent + Action Groups alongside Converse loop"
  type        = bool
  default     = false
}

variable "bedrock_agent_model_id" {
  description = "Bedrock-Agent-supported foundation model ID when enable_bedrock_agent is true"
  type        = string
  default     = "anthropic.claude-3-5-sonnet-20241022-v2:0"
}

variable "prometheus_url" {
  description = "Optional reachable Prometheus base URL (empty disables remote PromQL queries cleanly)"
  type        = string
  default     = ""
}

variable "prometheus_auth_header" {
  description = "Optional Authorization header value when querying Prometheus"
  type        = string
  default     = ""
  sensitive   = true
}

variable "discord_webhook_url" {
  description = "Optional Discord webhook URL for incident & recovery alerts"
  type        = string
  default     = ""
  sensitive   = true
}

variable "alert_email" {
  description = "Optional email address for SNS incident alerts and $5/month AWS Budget notifications"
  type        = string
  default     = ""
}

variable "alert_reminder_hours" {
  description = "Minimum hours between reminder alerts while downtime persists"
  type        = number
  default     = 4
}

variable "monthly_budget_usd" {
  description = "Monthly AWS cost budget alert threshold in USD"
  type        = string
  default     = "5.0"
}
