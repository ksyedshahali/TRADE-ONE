variable "aws_region" {
  description = "AWS region locked to your Blank Canvas project"
  type        = string
  default     = "us-east-2"
}

variable "github_repo" {
  description = "GitHub repository allowed to assume OIDC roles (owner/repo)"
  type        = string
  default     = "ksyedshahali/TRADE-ONE"
}

variable "github_owner_id" {
  description = "Immutable GitHub owner numeric ID for strict OIDC sub pinning"
  type        = string
  default     = "237889435"
}

variable "github_repo_id" {
  description = "Immutable GitHub repository numeric ID for strict OIDC sub pinning"
  type        = string
  default     = "1464946957"
}

variable "github_environment" {
  description = "Protected GitHub Environment required for terraform apply/destroy"
  type        = string
  default     = "aws-ephemeral"
}

variable "ecr_repositories" {
  description = "Trade One microservices that need ECR container repositories"
  type        = list(string)
  default = [
    "frontend",
    "gateway",
    "auth",
    "market-data",
    "engine",
    "broker",
    "ledger",
    "ai-assistant"
  ]
}
