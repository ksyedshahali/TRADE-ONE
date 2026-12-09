# Dependency gate to guarantee EKS Spot worker nodes exist before installing Argo CD
resource "terraform_data" "eks_nodes_ready" {
  input = var.node_group_ready_id
}

resource "helm_release" "argocd" {
  name             = "argocd"
  repository       = "https://argoproj.github.io/argo-helm"
  chart            = "argo-cd"
  version          = var.chart_version
  namespace        = var.namespace
  create_namespace = true
  timeout          = 600

  values = [
    yamlencode({
      fullnameOverride = "argocd"

      crds = {
        install = true
      }

      # Keep Argo CD lightweight for 2x t3.medium Spot nodes
      dex = {
        enabled = false
      }

      notifications = {
        enabled = false
      }

      applicationSet = {
        enabled = false
      }

      # FinOps guardrail: lock to ClusterIP so AWS never bills a 2nd Load Balancer
      server = {
        service = {
          type = "ClusterIP"
        }
        ingress = {
          enabled = false
        }
      }
    })
  ]

  depends_on = [terraform_data.eks_nodes_ready]
}
