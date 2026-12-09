variable "name_prefix" {
  type        = string
  description = "Prefix for Lambda, EventBridge, and IAM resources (must start with tradeone)"
}

variable "app_secret_arn" {
  type        = string
  description = "ARN of the Trade One AWS Secrets Manager secret from modules/secrets"
}

variable "app_secret_name" {
  type        = string
  description = "Name of the Trade One AWS Secrets Manager secret from modules/secrets"
}

variable "schedule_expression" {
  type        = string
  default     = "cron(10 3 ? * MON-FRI *)"
  description = "EventBridge Scheduler UTC cron expression (03:10 UTC = 08:40 AM IST Mon-Fri)"
}

variable "watchlist" {
  type        = string
  default     = "RELIANCE.NS,TCS.NS,INFY.NS"
  description = "Comma-separated NSE watchlist scanned during pre-market dry-run"
}
