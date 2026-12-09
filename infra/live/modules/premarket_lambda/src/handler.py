import json
import logging
import os
from datetime import datetime, timedelta, timezone

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def _verify_app_secret(secret_name: str) -> dict:
    """Confirm Secrets Manager access without ever logging secret values."""
    client = boto3.client("secretsmanager")
    try:
        response = client.get_secret_value(SecretId=secret_name)
        payload = json.loads(response.get("SecretString", "{}"))
        return {
            "reachable": True,
            "keys_present": sorted(payload.keys()),
            "kite_configured": not payload.get("KITE_API_KEY", "").startswith("PLACEHOLDER"),
        }
    except ClientError as exc:
        logger.error("Failed to read Secrets Manager secret %s: %s", secret_name, exc)
        raise


def lambda_handler(event, context):
    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc + timedelta(hours=5, minutes=30)

    secret_name = os.environ["APP_SECRET_NAME"]
    execution_mode = os.environ.get("EXECUTION_MODE", "DRY_RUN")
    watchlist = [
        ticker.strip()
        for ticker in os.environ.get("WATCHLIST", "RELIANCE.NS,TCS.NS,INFY.NS").split(",")
        if ticker.strip()
    ]

    secret_check = _verify_app_secret(secret_name)

    simulated_orders = [
        {
            "symbol": symbol,
            "order_type": "LIMIT_AMO",
            "action": "SCAN_HOLD",
            "mode": execution_mode,
        }
        for symbol in watchlist
    ]

    result = {
        "service": "tradeone-premarket-autotrader",
        "status": "SUCCESS",
        "execution_mode": execution_mode,
        "trigger_source": event.get("source", "manual-cli") if isinstance(event, dict) else "manual-cli",
        "timestamp_utc": now_utc.isoformat(),
        "timestamp_ist": now_ist.strftime("%Y-%m-%d %H:%M:%S IST"),
        "secrets_check": secret_check,
        "watchlist_count": len(watchlist),
        "simulated_orders": simulated_orders,
    }

    logger.info(json.dumps(result))
    return {
        "statusCode": 200,
        "body": json.dumps(result),
    }
