data "aws_caller_identity" "current" {}

resource "aws_iam_user" "lightsail_runtime" {
  name = "tradeone-lightsail-runtime"
}

resource "aws_iam_access_key" "lightsail_runtime" {
  user = aws_iam_user.lightsail_runtime.name
}

data "aws_iam_policy_document" "lightsail_runtime" {
  statement {
    sid       = "ECRAuthToken"
    effect    = "Allow"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }

  statement {
    sid    = "ECRPullTradeOneOnly"
    effect = "Allow"
    actions = [
      "ecr:BatchCheckLayerAvailability",
      "ecr:GetDownloadUrlForLayer",
      "ecr:BatchGetImage",
    ]
    resources = [
      "arn:aws:ecr:${var.aws_region}:${data.aws_caller_identity.current.account_id}:repository/tradeone/*"
    ]
  }

  statement {
    sid    = "CloudWatchLogsTradeOneProd"
    effect = "Allow"
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
      "logs:DescribeLogStreams",
      "logs:FilterLogEvents",
      "logs:GetLogEvents",
    ]
    resources = [
      "arn:aws:logs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:log-group:${aws_cloudwatch_log_group.tradeone_prod.name}*"
    ]
  }
}

resource "aws_iam_user_policy" "lightsail_runtime" {
  name   = "TradeOneLightsailRuntimePolicy"
  user   = aws_iam_user.lightsail_runtime.name
  policy = data.aws_iam_policy_document.lightsail_runtime.json
}
