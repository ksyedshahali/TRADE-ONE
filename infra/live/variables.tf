variable "aws_region" {
  type        = string
  default     = "us-east-2"
  description = "Target AWS region for ephemeral Trade One infrastructure"
}

variable "environment" {
  type        = string
  default     = "prod"
  description = "Environment identifier"
}

variable "cluster_name" {
  type        = string
  default     = "tradeone-eks"
  description = "Amazon EKS cluster name"
}

variable "gemini_api_key" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Optional Gemini API key passed via TF_VAR_gemini_api_key"
}

variable "kite_api_key" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Optional Zerodha Kite API key passed via TF_VAR_kite_api_key"
}

variable "kite_api_secret" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Optional Zerodha Kite API secret passed via TF_VAR_kite_api_secret"
}
