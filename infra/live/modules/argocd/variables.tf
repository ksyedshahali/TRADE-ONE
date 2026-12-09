variable "namespace" {
  type        = string
  default     = "argocd"
  description = "Kubernetes namespace for Argo CD"
}

variable "chart_version" {
  type        = string
  default     = "10.20.4"
  description = "Pinned argoproj/argo-helm argo-cd chart version"
}

variable "node_group_ready_id" {
  type        = string
  description = "Managed Node Group ID from modules/eks to order Helm install"
}
