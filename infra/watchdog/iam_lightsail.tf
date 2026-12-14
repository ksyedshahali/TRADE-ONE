data "aws_caller_identity" "current" {}

resource "aws_iam_user" "lightsail_logs" {
  name = "tradeone-lightsail-logs"
}

resource "aws_iam_access_key" "lightsail_logs" {
  user = aws_iam_user.lightsail_logs.name
}

data "aws_iam_policy_document" "lightsail_logs" {
  statement {
    sid    = "WriteTradeOneV5LogsOnly"
    effect = "Allow"
    actions = [
      "logs:CreateLogStream",
      "logs:PutLogEvents",
      "logs:DescribeLogStreams",
    ]
    resources = [
      "arn:aws:logs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:log-group:/tradeone/v5/*",
      "arn:aws:logs:${var.aws_region}:${data.aws_caller_identity.current.account_id}:log-group:/tradeone/v5/*:*",
    ]
  }
}

resource "aws_iam_user_policy" "lightsail_logs" {
  name   = "TradeOneLightsailLogsPolicy"
  user   = aws_iam_user.lightsail_logs.name
  policy = data.aws_iam_policy_document.lightsail_logs.json
}
