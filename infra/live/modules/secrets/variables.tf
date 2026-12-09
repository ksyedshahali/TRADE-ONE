variable "name_prefix" {
  type        = string
  description = "Prefix for IAM roles and Secrets Manager resources (must start with tradeone)"
}

variable "environment" {
  type        = string
  description = "Environment identifier (e.g. prod)"
}

variable "cluster_name" {
  type        = string
  description = "EKS cluster name for Pod Identity association"
}

variable "node_group_ready_id" {
  type        = string
  description = "Managed Node Group ID from modules/eks to order Helm install"
}

variable "pod_identity_addon_id" {
  type        = string
  description = "EKS Pod Identity add-on ID from modules/eks"
}

variable "gemini_api_key" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Optional Gemini API key injected via TF_VAR_gemini_api_key"
}

variable "kite_api_key" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Optional Zerodha Kite API key injected via TF_VAR_kite_api_key"
}

variable "kite_api_secret" {
  type        = string
  default     = ""
  sensitive   = true
  description = "Optional Zerodha Kite API secret injected via TF_VAR_kite_api_secret"
}
