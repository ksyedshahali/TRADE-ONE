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
