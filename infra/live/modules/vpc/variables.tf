variable "name_prefix" {
  type        = string
  description = "Resource name prefix (e.g. tradeone)"
}

variable "aws_region" {
  type        = string
  description = "AWS region for the VPC and S3 Gateway Endpoint"
}

variable "cluster_name" {
  type        = string
  description = "EKS cluster name used for subnet discovery tags"
}

variable "vpc_cidr" {
  type        = string
  default     = "10.0.0.0/16"
  description = "Primary CIDR block for the VPC"
}

variable "azs" {
  type        = list(string)
  default     = ["us-east-2a", "us-east-2b"]
  description = "Two Availability Zones for the VPC"
}

variable "public_subnet_cidrs" {
  type        = list(string)
  default     = ["10.0.101.0/24", "10.0.102.0/24"]
  description = "CIDR blocks for public subnets (ALB and NAT Gateway)"
}

variable "private_subnet_cidrs" {
  type        = list(string)
  default     = ["10.0.1.0/24", "10.0.2.0/24"]
  description = "CIDR blocks for private subnets (EKS worker nodes)"
}