output "cluster_name" {
  description = "Name of the EKS cluster"
  value       = aws_eks_cluster.this.name
}

output "cluster_endpoint" {
  description = "Kubernetes API server endpoint"
  value       = aws_eks_cluster.this.endpoint
}

output "cluster_certificate_authority_data" {
  description = "Base64-encoded CA certificate for the EKS cluster"
  value       = aws_eks_cluster.this.certificate_authority[0].data
}

output "node_group_ready_id" {
  description = "Managed Node Group ID (used to order downstream Helm installs)"
  value       = aws_eks_node_group.spot.id
}

output "pod_identity_addon_id" {
  description = "EKS Pod Identity Agent add-on ID (used by modules/secrets)"
  value       = aws_eks_addon.pod_identity.id
}
