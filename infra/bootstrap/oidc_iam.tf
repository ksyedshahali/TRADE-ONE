locals {
  github_repo_parts = split("/", var.github_repo)
  github_owner      = local.github_repo_parts[0]
  github_repo_name  = local.github_repo_parts[1]
  has_immutable_ids = var.github_owner_id != "" && var.github_repo_id != ""
  github_sub_test   = local.has_immutable_ids ? "StringEquals" : "StringLike"
  github_sub_prefixes = local.has_immutable_ids ? [
    "${local.github_owner}@${var.github_owner_id}/${local.github_repo_name}@${var.github_repo_id}"
    ] : [
    var.github_repo,
    "${local.github_owner}@*/${local.github_repo_name}@*"
  ]
}

# 1. GitHub Actions OIDC Identity Provider
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

# ==============================================================================
# Role 1: github-tradeone-ecr-push (main branch -> push to 8 tradeone/* repos)
# ==============================================================================
data "aws_iam_policy_document" "ecr_push_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = local.github_sub_test
      variable = "token.actions.githubusercontent.com:sub"
      values   = [for prefix in local.github_sub_prefixes : "repo:${prefix}:ref:refs/heads/main"]
    }
  }
}

resource "aws_iam_role" "ecr_push" {
  name               = "github-tradeone-ecr-push"
  assume_role_policy = data.aws_iam_policy_document.ecr_push_trust.json
}

data "aws_iam_policy_document" "ecr_push_permissions" {
  statement {
    sid       = "ECRAuthToken"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid    = "TradeOneECRPush"
    effect = "Allow"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:BatchGetImage",
      "ecr:CompleteLayerUpload",
      "ecr:DescribeImages",
      "ecr:DescribeRepositories",
      "ecr:GetDownloadUrlForLayer",
      "ecr:InitiateLayerUpload",
      "ecr:PutImage",
      "ecr:UploadLayerPart"
    ]
    resources = [for repo in aws_ecr_repository.services : repo.arn]
  }
}

resource "aws_iam_role_policy" "ecr_push" {
  name   = "tradeone-ecr-push-policy"
  role   = aws_iam_role.ecr_push.id
  policy = data.aws_iam_policy_document.ecr_push_permissions.json
}

# ==============================================================================
# Role 2: github-tradeone-tf-plan (PRs & main -> read-only + S3 .tflock locking)
# ==============================================================================
data "aws_iam_policy_document" "tf_plan_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = local.github_sub_test
      variable = "token.actions.githubusercontent.com:sub"
      values = flatten([
        for prefix in local.github_sub_prefixes : [
          "repo:${prefix}:pull_request",
          "repo:${prefix}:ref:refs/heads/main"
        ]
      ])
    }
  }
}

resource "aws_iam_role" "tf_plan" {
  name               = "github-tradeone-tf-plan"
  assume_role_policy = data.aws_iam_policy_document.tf_plan_trust.json
}

resource "aws_iam_role_policy_attachment" "tf_plan_readonly" {
  role       = aws_iam_role.tf_plan.name
  policy_arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
}

data "aws_iam_policy_document" "tf_plan_state_lock" {
  statement {
    sid       = "ListStateBucket"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.tfstate.arn]
  }

  statement {
    sid       = "ReadStateObjects"
    effect    = "Allow"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.tfstate.arn}/*"]
  }

  statement {
    sid       = "ManageNativeLockFilesOnly"
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.tfstate.arn}/*.tflock"]
  }
}

resource "aws_iam_role_policy" "tf_plan_state_lock" {
  name   = "tradeone-tf-plan-lock-policy"
  role   = aws_iam_role.tf_plan.id
  policy = data.aws_iam_policy_document.tf_plan_state_lock.json
}

# ==============================================================================
# Role 3: github-tradeone-tf-apply (aws-ephemeral env ONLY -> scoped infra deploy)
# ==============================================================================
data "aws_iam_policy_document" "tf_apply_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = local.github_sub_test
      variable = "token.actions.githubusercontent.com:sub"
      values   = [for prefix in local.github_sub_prefixes : "repo:${prefix}:environment:${var.github_environment}"]
    }
  }
}

resource "aws_iam_role" "tf_apply" {
  name               = "github-tradeone-tf-apply"
  assume_role_policy = data.aws_iam_policy_document.tf_apply_trust.json
}

resource "aws_iam_role_policy_attachment" "tf_apply_poweruser" {
  role       = aws_iam_role.tf_apply.name
  policy_arn = "arn:aws:iam::aws:policy/PowerUserAccess"
}

data "aws_iam_policy_document" "tf_apply_scoped_iam" {
  statement {
    sid       = "ReadIAMAndServiceLinkedRoles"
    effect    = "Allow"
    actions   = ["iam:Get*", "iam:List*", "iam:CreateServiceLinkedRole"]
    resources = ["*"]
  }

  statement {
    sid    = "ManageEKSClusterOIDC"
    effect = "Allow"
    actions = [
      "iam:CreateOpenIDConnectProvider",
      "iam:DeleteOpenIDConnectProvider",
      "iam:TagOpenIDConnectProvider",
      "iam:UpdateOpenIDConnectProviderThumbprint"
    ]
    resources = ["*"]
  }

  statement {
    sid    = "ManageTradeOneAppIAMOnly"
    effect = "Allow"
    actions = [
      "iam:AddRoleToInstanceProfile",
      "iam:AttachRolePolicy",
      "iam:CreateInstanceProfile",
      "iam:CreatePolicy",
      "iam:CreatePolicyVersion",
      "iam:CreateRole",
      "iam:DeleteInstanceProfile",
      "iam:DeletePolicy",
      "iam:DeletePolicyVersion",
      "iam:DeleteRole",
      "iam:DeleteRolePolicy",
      "iam:DetachRolePolicy",
      "iam:PassRole",
      "iam:PutRolePolicy",
      "iam:RemoveRoleFromInstanceProfile",
      "iam:TagInstanceProfile",
      "iam:TagPolicy",
      "iam:TagRole",
      "iam:UntagInstanceProfile",
      "iam:UntagPolicy",
      "iam:UntagRole",
      "iam:UpdateAssumeRolePolicy"
    ]
    resources = [
      "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/tradeone*",
      "arn:aws:iam::${data.aws_caller_identity.current.account_id}:role/trade-one*",
      "arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/tradeone*",
      "arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/trade-one*",
      "arn:aws:iam::${data.aws_caller_identity.current.account_id}:instance-profile/tradeone*",
      "arn:aws:iam::${data.aws_caller_identity.current.account_id}:instance-profile/trade-one*"
    ]
  }
}

resource "aws_iam_role_policy" "tf_apply_scoped_iam" {
  name   = "tradeone-tf-apply-scoped-iam"
  role   = aws_iam_role.tf_apply.id
  policy = data.aws_iam_policy_document.tf_apply_scoped_iam.json
}
