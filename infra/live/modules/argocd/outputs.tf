output "namespace" {
  description = "Namespace where Argo CD is installed"
  value       = var.namespace
}

output "release_name" {
  description = "Helm release name for Argo CD"
  value       = helm_release.argocd.name
}

output "port_forward_command" {
  description = "Local command to open Argo CD UI securely via ClusterIP"
  value       = "kubectl port-forward svc/argocd-server -n ${var.namespace} 8080:443"
}
