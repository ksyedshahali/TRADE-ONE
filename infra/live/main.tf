locals {
  name_prefix = "tradeone"
  tags = {
    Environment = var.environment
    Project     = "TradeOne"
  }
}

data "aws_caller_identity" "current" {}

module "vpc" {
  source = "./modules/vpc"

  name_prefix  = local.name_prefix
  aws_region   = var.aws_region
  cluster_name = var.cluster_name
}

module "eks" {
  source = "./modules/eks"

  name_prefix        = local.name_prefix
  aws_region         = var.aws_region
  cluster_name       = var.cluster_name
  kubernetes_version = "1.36"
  vpc_id             = module.vpc.vpc_id
  public_subnet_ids  = module.vpc.public_subnet_ids
  private_subnet_ids = module.vpc.private_subnet_ids

  admin_principal_arns = [
    "arn:aws:iam::${data.aws_caller_identity.current.account_id}:user/tradeone-admin-ssak",
    "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/github-tradeone-tf-apply"
  ]
}

module "secrets" {
  source = "./modules/secrets"

  name_prefix           = local.name_prefix
  environment           = var.environment
  cluster_name          = module.eks.cluster_name
  node_group_ready_id   = module.eks.node_group_ready_id
  pod_identity_addon_id = module.eks.pod_identity_addon_id
  gemini_api_key        = var.gemini_api_key
  kite_api_key          = var.kite_api_key
  kite_api_secret       = var.kite_api_secret
}

module "argocd" {
  source = "./modules/argocd"

  node_group_ready_id = module.eks.node_group_ready_id
}

module "premarket_lambda" {
  source = "./modules/premarket_lambda"

  name_prefix     = local.name_prefix
  app_secret_arn  = module.secrets.app_secret_arn
  app_secret_name = module.secrets.app_secret_name
}




