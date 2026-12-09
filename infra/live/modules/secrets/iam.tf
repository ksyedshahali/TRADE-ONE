# Keyless EKS Pod Identity trust policy for External Secrets Operator
data "aws_iam_policy_document" "eso_pod_identity_trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole", "sts:TagSession"]

    principals {
      type        = "Service"
      identifiers = ["pods.eks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "eso" {
  name               = "${var.name_prefix}-eso-role"
  assume_role_policy = data.aws_iam_policy_document.eso_pod_identity_trust.json
}

# Least-privilege read access scoped strictly to Trade One's single app secret ARN
data "aws_iam_policy_document" "eso_secrets_read" {
  statement {
    sid    = "ReadTradeOneAppSecretsOnly"
    effect = "Allow"
    actions = [
      "secretsmanager:GetResourcePolicy",
      "secretsmanager:GetSecretValue",
      "secretsmanager:DescribeSecret",
      "secretsmanager:ListSecretVersionIds"
    ]
    resources = [aws_secretsmanager_secret.app.arn]
  }
}

resource "aws_iam_policy" "eso" {
  name        = "${var.name_prefix}-eso-secrets-policy"
  description = "Least-privilege Secrets Manager read policy for External Secrets Operator"
  policy      = data.aws_iam_policy_document.eso_secrets_read.json
}

resource "aws_iam_role_policy_attachment" "eso" {
  role       = aws_iam_role.eso.name
  policy_arn = aws_iam_policy.eso.arn
}
