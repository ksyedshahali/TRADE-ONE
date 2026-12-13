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


def test_strict_whitelist_rule_parser_and_ticker_validation():
    import pytest
    from shared.rule_parser import parse_rule_expression, validate_ticker_scope, validate_ticker_symbol

    # Reject RCE/code injection, gibberish, unsupported punctuation, and dangling connectors
    bad_rules = [
        "__import__('os').system('rm -rf /')",
        "exec('import os')",
        "eval('1+1')",
        "dsgvSWGBWRS",
        "eafaEvAva",
        "Close > SMA(20), Open > 10",
        "Close > SMA(20) AND",
        "AND Close > SMA(20)",
        "Close > SMA(20) OR ",
        "OR Close < SMA(20)",
        "Close > SMA(20) OR AND Close < SMA(20)",
        "(Close > SMA(20)",
        "Close > SMA(20))",
        "()",
        "!ls",
    ]
    for bad in bad_rules:
        with pytest.raises(ValueError):
            parse_rule_expression(bad, "buy")

    # Valid ticker symbols pass; traversal and injection payloads fail
    assert validate_ticker_symbol("tcs") == "TCS"
    assert validate_ticker_symbol("M&M") == "M&M"
    assert validate_ticker_symbol("bajaj-auto") == "BAJAJ-AUTO"
    assert validate_ticker_scope("tcs, reliance") == "TCS,RELIANCE"
    assert validate_ticker_scope("") == "PORTFOLIO"

    for bad_ticker in ("../../.env", "TCS;rm", "$(whoami)", "TCS/INFY", ""):
        with pytest.raises(ValueError):
            validate_ticker_symbol(bad_ticker)


def test_complex_multi_branch_parentheses_and_flexible_keywords():
    from services.engine_service.custom_strategy import (
        prepare_custom_features,
        run_custom_strategy_backtest,
        validate_custom_rules,
    )

    buy_rule = (
        "(Close Is Greater Than (>) SMA(9) OR Close Is Greater Than (>) EMA(9)) "
        "AND Volume Is Greater Than (>) Volume SMA(5) AND Close Not Equals (!=) Prev Close"
    )
    sell_rule = (
        "Close Is Less Than (<) Listing Month High "
        "OR Lock Ticker on 50% Profit AND Days in Trade Is Less Than (<) 16 "
        "OR Days in Trade Is Greater Than (>) 15 AND SMA(9) Crosses Below SMA(50) "
        "AND Close Is Less Than (<) SMA(9) AND Lock Ticker on 50% Profit"
    )

    buy_b, sell_b = validate_custom_rules(buy_rule, sell_rule)
    assert len(buy_b) == 2  # (A OR B) AND C AND D distributes into 2 branches
    assert len(sell_b) == 3

    dates = [datetime.date(2025, 1, 1) + datetime.timedelta(days=i) for i in range(60)]
    closes = [100.0 + (i * 0.5) for i in range(55)] + [140.0, 145.0, 150.0, 90.0, 88.0]
    df = pd.DataFrame(
        {
            "Open": closes,
            "High": [c * 1.02 for c in closes],
            "Low": [c * 0.98 for c in closes],
            "Close": closes,
            "Volume": [1000 + i * 50 for i in range(60)],
        },
        index=dates,
    )

    df_feat = prepare_custom_features(df, buy_rule, sell_rule)
    assert "VOLUME_SMA_5" in df_feat.columns
    assert "Prev_Close" in df_feat.columns
    assert "Listing_Month_High" in df_feat.columns

    res = run_custom_strategy_backtest(df_feat, ticker="COMPLEX", buy_rule=buy_rule, sell_rule=sell_rule)
    assert res["total_trades"] >= 1


def test_short_date_range_sma50_crossover_warms_up_prior_history(monkeypatch):
    from fastapi.testclient import TestClient
    import services.engine_service.main as engine_main

    # 60 bars before start_date (falling/flat at 100), then rally starting Oct 1 -> SMA(9) crosses above SMA(50)
    all_dates = [datetime.date(2026, 7, 1) + datetime.timedelta(days=i) for i in range(120)]
    start_range = all_dates[70]  # ~2026-09-09, leaving 50 days in range (too short without warmup!)
    end_range = all_dates[-1]
    closes = [120.0] * 40 + [90.0] * 35 + [130.0 + (i * 2.0) for i in range(45)]
    full_df = _make_df(closes, start=all_dates[0])

    captured_starts: list[datetime.date] = []

    async def fake_fetch_ticker_df(client, ticker, start_date=None, end_date=None, **kwargs):
        captured_starts.append(start_date)
        mask = pd.Series(True, index=full_df.index)
        if start_date is not None:
            mask &= pd.Series(full_df.index, index=full_df.index) >= start_date
        if end_date is not None:
            mask &= pd.Series(full_df.index, index=full_df.index) <= end_date
        return full_df.loc[mask].copy()

    monkeypatch.setattr(engine_main, "_fetch_ticker_df", fake_fetch_ticker_df)
    client = TestClient(engine_main.app)

    resp = client.post(
        "/engine/backtest",
        json={
            "tickers": ["TCS"],
            "start_date": start_range.isoformat(),
            "end_date": end_range.isoformat(),
            "strategy_name": "Custom",
            "buy_rule": "SMA(9) Crosses Above SMA(50)",
            "sell_rule": "SMA(9) Crosses Below SMA(50)",
            "market": "NSE",
            "interval": "1d",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert captured_starts and captured_starts[0] < start_range
    assert len(body["all_trades"]) == 1
    assert body["all_trades"][0]["Ticker"] == "TCS"


def test_market_data_empty_nse_falls_back_to_yfinance(tmp_path, monkeypatch):
    import services.market_data_service.provider as provider

    monkeypatch.setattr(provider, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(provider, "_get_redis_client", lambda: None)
    monkeypatch.setattr(provider, "_fetch_from_nse", lambda t, f, e: pd.DataFrame())

    yf_called = {"count": 0}

    def fake_yfinance(ticker, from_date, to_date, suffix=".NS", interval="1d", from_listing=False):
        yf_called["count"] += 1
        return _make_df([100.0, 101.0, 102.0], start=datetime.date(2026, 10, 1))

    monkeypatch.setattr(provider, "_fetch_from_yfinance", fake_yfinance)

    df = provider.get_historical_data(
        "DMART",
        start_date=datetime.date(2026, 10, 1),
        end_date=datetime.date(2026, 10, 5),
        market="NSE",
    )
    assert yf_called["count"] == 1
    assert not df.empty


def test_market_data_uncached_multiyear_nse_resolves_dot_ns_and_engine_returns_errors(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import services.engine_service.main as engine_main
    import services.market_data_service.provider as provider

    monkeypatch.setattr(provider, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(provider, "_get_redis_client", lambda: None)

    captured = {}

    def fake_yfinance(ticker, from_date, to_date, suffix=".NS", interval="1d", from_listing=False):
        captured["ticker"] = ticker
        captured["suffix"] = suffix
        return _make_df([3700.0 + i for i in range(15)], start=datetime.date(2026, 11, 1))

    monkeypatch.setattr(provider, "_fetch_from_yfinance", fake_yfinance)
    monkeypatch.setattr(provider, "_fetch_from_nse", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not block on 20yr jugaad_data")))

    df = provider.get_historical_data("DMART.NS", start_date=None, market="NSE", interval="1d")
    assert not df.empty
    assert captured == {"ticker": "DMART", "suffix": ".NS"}

    # Verify /engine/evaluate-signals never swallows per-ticker lookup errors
    async def fake_fetch(client, ticker, **kwargs):
        if ticker == "BADTICKER":
            raise RuntimeError("upstream 502")
        return _make_df([100.0] * 10 + [120.0], start=datetime.date(2026, 11, 1))

    monkeypatch.setattr(engine_main, "_fetch_ticker_df", fake_fetch)
    eng_client = TestClient(engine_main.app)
    resp = eng_client.post(
        "/engine/evaluate-signals",
        json={"tickers": ["DMART.NS", "BADTICKER"], "strategy_name": "SMA_9", "market": "NSE"},
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert items[0]["ticker"] == "DMART"
    assert items[0]["data_found"] is True
    assert items[0]["entry_met"] is True
    assert items[0]["error"] is None
    assert items[1]["ticker"] == "BADTICKER"
    assert items[1]["data_found"] is False
    assert "upstream 502" in items[1]["error"]


def test_evaluate_signals_syncs_with_backtester_still_holding_state(monkeypatch):
    from fastapi.testclient import TestClient
    import services.engine_service.main as engine_main

    # Build synthetic OHLCV series where SMA(9) crosses above SMA(50) several sessions before the end
    # and stays above SMA(50) through the latest bar -> backtester shows "Still Holding".
    all_dates = [datetime.date(2026, 8, 1) + datetime.timedelta(days=i) for i in range(120)]
    closes = [120.0] * 40 + [90.0] * 35 + [130.0 + (i * 1.5) for i in range(45)]
    full_df = _make_df(closes, start=all_dates[0])

    async def fake_fetch_ticker_df(client, ticker, **kwargs):
        return full_df.copy()

    monkeypatch.setattr(engine_main, "_fetch_ticker_df", fake_fetch_ticker_df)
    eng_client = TestClient(engine_main.app)

    bt_resp = eng_client.post(
        "/engine/backtest",
        json={
            "tickers": ["DMART"],
            "start_date": all_dates[70].isoformat(),
            "end_date": all_dates[-1].isoformat(),
            "strategy_name": "Custom",
            "buy_rule": "SMA(9) Crosses Above SMA(50)",
            "sell_rule": "SMA(9) Crosses Below SMA(50)",
            "market": "NSE",
            "interval": "1d",
        },
    )
    assert bt_resp.status_code == 200
    bt_trades = bt_resp.json()["all_trades"]
    assert len(bt_trades) == 1
    assert bt_trades[0]["Status"] == "Still Holding"
    expected_entry_date = bt_trades[0]["Entry Date"]
    assert expected_entry_date < all_dates[-1].isoformat()

    sig_resp = eng_client.post(
        "/engine/evaluate-signals",
        json={
            "tickers": ["DMART"],
            "strategy_name": "Custom",
            "buy_rule": "SMA(9) Crosses Above SMA(50)",
            "sell_rule": "SMA(9) Crosses Below SMA(50)",
            "market": "NSE",
        },
    )
    assert sig_resp.status_code == 200
    item = sig_resp.json()["items"][0]
    assert item["ticker"] == "DMART"
    assert item["data_found"] is True
    assert item["entry_met"] is True
    assert item["buy_signal"] is True
    assert item["exit_met"] is False
    assert item["sell_signal"] is False
    assert item["still_holding"] is True
    assert item["is_fresh_entry"] is False
    assert item["entry_trigger_date"] == expected_entry_date
    assert f"Holding since {expected_entry_date}" in item["position_status"]
    assert f"Still Holding since {expected_entry_date}" in item["signal_reason"]
