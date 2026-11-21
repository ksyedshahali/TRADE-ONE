import datetime
import pandas as pd
from services.engine_service.indicators import add_sma
from services.engine_service.strategies import apply_sma_strategy, add_listing_month_strategy_features
from services.engine_service.backtester import run_backtest


def _make_df(closes, highs=None, lows=None, opens=None, start=datetime.date(2025, 1, 1)):
    n = len(closes)
    dates = [start + datetime.timedelta(days=i) for i in range(n)]
    return pd.DataFrame(
        {
            "Open": opens if opens is not None else closes,
            "High": highs if highs is not None else [c * 1.01 for c in closes],
            "Low": lows if lows is not None else [c * 0.99 for c in closes],
            "Close": closes,
            "Volume": [10000] * n,
        },
        index=dates,
    )


def test_sma9_crossover_executes_trade_and_computes_metrics():
    # Flat 100 for 10 days, then jumps to 110 (BUY), then drops to 90 (SELL)
    closes = [100.0] * 10 + [110.0, 112.0, 115.0, 90.0, 88.0]
    df = _make_df(closes)
    df = add_sma(df, window=9)
    df = apply_sma_strategy(df, sma_col="SMA_9")

    res = run_backtest(df, ticker="TEST", strategy_name="SMA_9")
    assert res["total_trades"] >= 1
    assert res["trades"][0]["Ticker"] == "TEST"
    assert "sharpe_ratio" in res
    assert "max_drawdown" in res


def test_listing_month_50_percent_profit_target_triggers():
    # Month 1 (Jan): listing month high = 100.0
    # Month 2 (Feb): closes above 100 -> arms buy at 105 -> fills at 102 -> rallies to 160 (>= 50% target)
    dates = [datetime.date(2025, 1, d) for d in range(1, 10)] + [
        datetime.date(2025, 2, 1),
        datetime.date(2025, 2, 2),
        datetime.date(2025, 2, 3),
    ]
    df = pd.DataFrame(
        {
            "Open":  [90]*9 + [98, 102, 110],
            "High":  [100]*9 + [104, 106, 160],
            "Low":   [88]*9 + [97, 100, 108],
            "Close": [95]*9 + [103, 105, 155],
            "Volume":[5000]*12,
        },
        index=dates,
    )
    df = add_listing_month_strategy_features(df)
    res = run_backtest(df, ticker="IPO", strategy_name="Listing_Month")
    assert res["total_trades"] == 1
    assert res["trades"][0]["Status"] == "Target 50% Profit"
    assert res["trades"][0]["P&L (%)"] >= 50.0
