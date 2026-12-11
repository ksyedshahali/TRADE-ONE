variable "aws_region" {
  description = "AWS region for the always-on Lightsail stack"
  type        = string
  default     = "us-east-2"
}

variable "environment" {
  description = "Deployment environment label"
  type        = string
  default     = "prod"
}

variable "availability_zone" {
  description = "Lightsail availability zone"
  type        = string
  default     = "us-east-2a"
}

variable "instance_name" {
  description = "AWS Lightsail instance name"
  type        = string
  default     = "tradeone-always-on"
}

variable "blueprint_id" {
  description = "OS blueprint ID for the Lightsail instance"
  type        = string
  default     = "ubuntu_24_04"
}

variable "lightsail_bundle_id" {
  description = "Lightsail instance bundle (size/pricing tier)"
  type        = string
  default     = "medium_3_0"
}

variable "admin_ssh_cidr" {
  description = "Your static public IP CIDR allowed to SSH on port 22 (e.g. 203.0.113.10/32)"
  type        = string

  validation {
    condition     = can(cidrhost(var.admin_ssh_cidr, 0)) && var.admin_ssh_cidr != "0.0.0.0/0"
    error_message = "admin_ssh_cidr must be a valid IPv4 CIDR (not 0.0.0.0/0), such as YOUR_IP/32."
  }
}

variable "key_pair_name" {
  description = "Optional Lightsail SSH key pair name (null uses Lightsail default key pair)"
  type        = string
  default     = null
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention period in days for /tradeone/prod"
  type        = number
  default     = 7
}
