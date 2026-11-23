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


def test_custom_strategy_rule_validation_and_backtest():
    from services.engine_service.custom_strategy import (
        validate_custom_rules,
        prepare_custom_features,
        run_custom_strategy_backtest,
    )
    import pytest

    buy_rule = "Close Is Greater Than (>) Listing Month High AND Arm Limit Order (5% Zone) Tomorrow"
    sell_rule = "Lock Ticker on 50% Profit OR Close Is Less Than (<) Listing Month High"

    buy_b, sell_b = validate_custom_rules(buy_rule, sell_rule)
    assert len(buy_b) == 1
    assert len(sell_b) == 2

    with pytest.raises(ValueError):
        validate_custom_rules("Arm Limit Order (5% Zone) Tomorrow", "Close < 100")

    dates = [datetime.date(2025, 1, d) for d in range(1, 10)] + [
        datetime.date(2025, 2, 1),
        datetime.date(2025, 2, 2),
        datetime.date(2025, 2, 3),
    ]
    df = pd.DataFrame(
        {
            "Open": [90] * 9 + [98, 102, 110],
            "High": [100] * 9 + [104, 106, 160],
            "Low": [88] * 9 + [97, 100, 108],
            "Close": [95] * 9 + [103, 105, 155],
            "Volume": [5000] * 12,
        },
        index=dates,
    )
    df_feat = prepare_custom_features(df, buy_rule, sell_rule)
    assert "Listing_Month_High" in df_feat.columns
    res = run_custom_strategy_backtest(df_feat, ticker="IPO", buy_rule=buy_rule, sell_rule=sell_rule)
    assert res["total_trades"] == 1
    assert res["trades"][0]["Exit Reason"] == "Lock Ticker on 50% Profit"
    assert res["trades"][0]["P&L (%)"] >= 50.0


def test_portfolio_capital_allocation_and_advanced_indicators():
    from services.engine_service.custom_strategy import (
        apply_portfolio_allocation,
        prepare_custom_features,
        validate_custom_rules,
    )

    # 1. Advanced indicators parsing and feature prep
    buy_rule = "MACD_Hist Crosses Above 0 AND RSI(14) Is Less Than (<) 70"
    sell_rule = "Close Is Less Than (<) BB_Lower(20) OR Days in Trade Is Greater Than (>) 5"
    buy_b, sell_b = validate_custom_rules(buy_rule, sell_rule)
    assert len(buy_b) == 1 and len(sell_b) == 2

    dates = [datetime.date(2025, 1, 1) + datetime.timedelta(days=i) for i in range(35)]
    df = pd.DataFrame(
        {
            "Open": [100.0 + i for i in range(35)],
            "High": [102.0 + i for i in range(35)],
            "Low": [99.0 + i for i in range(35)],
            "Close": [101.0 + i for i in range(35)],
            "Volume": [1000] * 35,
        },
        index=dates,
    )
    df_feat = prepare_custom_features(df, buy_rule, sell_rule)
    assert "MACD_Hist" in df_feat.columns
    assert "RSI_14" in df_feat.columns
    assert "BB_LOWER_20" in df_feat.columns

    # 2. Portfolio capital allocation logic
    trades = [
        {"Ticker": "STOCK_A", "Entry Date": "2025-01-01", "Exit Date": "2025-01-05", "P&L (%)": 20.0, "Status": "Closed"},
        {"Ticker": "STOCK_B", "Entry Date": "2025-01-02", "Exit Date": "2025-01-06", "P&L (%)": -10.0, "Status": "Closed"},
    ]
    alloc_trades, summary = apply_portfolio_allocation(
        all_trades=trades,
        allocation_strategy="Equal Split Across All Tickers",
        total_capital=100000.0,
        fixed_limit=None,
        num_tickers=2,
    )
    assert summary["Starting Capital"] == 100000.0
    assert summary["Skip Allocation"] is False
    assert alloc_trades[0]["Allocated ()"] == 50000.0
    assert alloc_trades[0]["P&L ()"] == 10000.0
    assert summary["Net Profit ()"] == 5000.0
