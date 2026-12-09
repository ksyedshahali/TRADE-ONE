variable "name_prefix" {
  type        = string
  description = "Prefix for IAM roles and EKS resources (must start with tradeone)"
}

variable "aws_region" {
  type        = string
  description = "AWS region for the EKS cluster"
}

variable "cluster_name" {
  type        = string
  description = "Name of the Amazon EKS cluster"
}

variable "kubernetes_version" {
  type        = string
  default     = "1.36"
  description = "Pinned EKS Standard Support Kubernetes version ($0.10/hr)"
}

variable "vpc_id" {
  type        = string
  description = "VPC ID from modules/vpc"
}

variable "public_subnet_ids" {
  type        = list(string)
  description = "Public subnet IDs for EKS control plane ENIs and ALBs"
}

variable "private_subnet_ids" {
  type        = list(string)
  description = "Private subnet IDs for EKS Spot worker nodes"
}

variable "node_instance_types" {
  type        = list(string)
  default     = ["t3.medium", "t3a.medium"]
  description = "Spot instance types for the Managed Node Group (2 vCPU / 4 GB RAM)"
}

variable "admin_principal_arns" {
  type        = list(string)
  description = "IAM user/role ARNs granted EKS cluster-admin access via Access Entries"
}
