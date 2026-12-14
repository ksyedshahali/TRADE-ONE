locals {
  app_log_groups = {
    gateway      = "/tradeone/v5/gateway"
    auth         = "/tradeone/v5/auth"
    market-data  = "/tradeone/v5/market-data"
    engine       = "/tradeone/v5/engine"
    broker       = "/tradeone/v5/broker"
    ledger       = "/tradeone/v5/ledger"
    ai-assistant = "/tradeone/v5/ai-assistant"
  }
}

resource "aws_cloudwatch_log_group" "app_services" {
  for_each          = local.app_log_groups
  name              = each.value
  retention_in_days = var.log_retention_days
}
