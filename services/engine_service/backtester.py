import math
import numpy as np
import pandas as pd


def _compute_portfolio_metrics(trades: list[dict], equity_series: pd.Series) -> dict:
    total_trades = len(trades)
    winning_trades = sum(1 for t in trades if t["P&L (%)"] > 0)
    win_rate = round((winning_trades / total_trades) * 100.0, 2) if total_trades > 0 else 0.0
    best_trade = round(max((t["P&L (%)"] for t in trades), default=0.0), 2)

    cum_return = 1.0
    for t in trades:
        cum_return *= 1.0 + (t["P&L (%)"] / 100.0)
    cumulative_pnl = round((cum_return - 1.0) * 100.0, 2) if trades else 0.0

    max_drawdown = 0.0
    sharpe_ratio = 0.0
    if not equity_series.empty and len(equity_series) > 1:
        running_max = equity_series.cummax()
        drawdowns = (equity_series - running_max) / running_max.replace(0, np.nan)
        min_dd = drawdowns.min()
        if pd.notna(min_dd):
            max_drawdown = round(float(min_dd) * 100.0, 2)

        daily_ret = equity_series.pct_change().dropna()
        if len(daily_ret) > 1 and daily_ret.std() > 0:
            sharpe = (daily_ret.mean() / daily_ret.std()) * math.sqrt(252)
            if math.isfinite(sharpe):
                sharpe_ratio = round(float(sharpe), 2)

    return {
        "trades": trades,
        "total_trades": total_trades,
        "win_rate": win_rate,
        "cumulative_pnl": cumulative_pnl,
        "best_trade": best_trade,
        "max_drawdown": max_drawdown,
        "sharpe_ratio": sharpe_ratio,
    }


def run_backtest(df: pd.DataFrame, ticker: str = "Unknown", strategy_name: str = "SMA_9") -> dict:
    """Executes backtesting for SMA_9 or Listing_Month strategies with aligned exit rules."""
    if df.empty:
        return _compute_portfolio_metrics([], pd.Series(dtype=float))

    work = df.copy()
    work["Daily_Return"] = work["Close"].pct_change().fillna(0.0)
    work["Position"] = 0

    trades: list[dict] = []
    in_trade = False
    entry_date = None
    entry_price = 0.0
    entry_idx = 0

    dates = work.index.tolist()
    close_arr = work["Close"].values
    open_arr = work["Open"].values
    high_arr = work["High"].values
    low_arr = work["Low"].values

    if strategy_name == "SMA_9":
        if "Signal" not in work.columns:
            return _compute_portfolio_metrics([], pd.Series(dtype=float))

        work.loc[work["Signal"] == "BUY", "Position"] = 1
        pos_arr = work["Position"].values

        for i in range(len(work)):
            pos = pos_arr[i]
            close = float(close_arr[i])
            date = dates[i]

            if pos == 1 and not in_trade:
                in_trade = True
                entry_date = date
                entry_price = close
                entry_idx = i
            elif pos == 0 and in_trade:
                in_trade = False
                pnl = ((close - entry_price) / entry_price) * 100.0 if entry_price else 0.0
                trades.append(
                    {
                        "Ticker": ticker,
                        "Entry Date": entry_date.isoformat() if hasattr(entry_date, "isoformat") else str(entry_date),
                        "Entry Price": round(entry_price, 2),
                        "Exit Date": date.isoformat() if hasattr(date, "isoformat") else str(date),
                        "Exit Price": round(close, 2),
                        "P&L (%)": round(pnl, 2),
                        "Bars Held": i - entry_idx,
                        "Status": "Profit (SMA Cross)" if pnl > 0 else "Loss (SMA Cross)",
                    }
                )

        if in_trade:
            last_close = float(close_arr[-1])
            pnl = ((last_close - entry_price) / entry_price) * 100.0 if entry_price else 0.0
            trades.append(
                {
                    "Ticker": ticker,
                    "Entry Date": entry_date.isoformat() if hasattr(entry_date, "isoformat") else str(entry_date),
                    "Entry Price": round(entry_price, 2),
                    "Exit Date": "OPEN TRADE",
                    "Exit Price": round(last_close, 2),
                    "P&L (%)": round(pnl, 2),
                    "Bars Held": len(work) - 1 - entry_idx,
                    "Status": "Still Holding",
                }
            )

        # Shift position by 1 day to avoid look-ahead bias on equity curve
        strat_returns = work["Daily_Return"] * work["Position"].shift(1).fillna(0)
        equity_curve = (1.0 + strat_returns).cumprod() * 10000.0
        return _compute_portfolio_metrics(trades, equity_curve)

    elif strategy_name == "Listing_Month":
        pending_buy_price = None
        pending_exit_status = None

        lmh_arr = work["Listing_Month_High"].values if "Listing_Month_High" in work.columns else np.zeros(len(work))
        sma9_arr = work["SMA_9"].values if "SMA_9" in work.columns else np.zeros(len(work))
        sma50_arr = work["SMA_50"].values if "SMA_50" in work.columns else np.zeros(len(work))
        positions = np.zeros(len(work))

        for i in range(len(work)):
            close = float(close_arr[i])
            open_price = float(open_arr[i])
            high = float(high_arr[i])
            low = float(low_arr[i])
            date = dates[i]
            listing_month_high = float(lmh_arr[i]) if pd.notna(lmh_arr[i]) else 0.0
            sma9 = float(sma9_arr[i]) if pd.notna(sma9_arr[i]) else 0.0
            sma50 = float(sma50_arr[i]) if pd.notna(sma50_arr[i]) else 0.0

            # 1. Execute pending close-triggered exit at next day's open
            if in_trade and pending_exit_status:
                in_trade = False
                pnl = ((open_price - entry_price) / entry_price) * 100.0 if entry_price else 0.0
                trades.append(
                    {
                        "Ticker": ticker,
                        "Entry Date": entry_date.isoformat() if hasattr(entry_date, "isoformat") else str(entry_date),
                        "Entry Price": round(entry_price, 2),
                        "Exit Date": date.isoformat() if hasattr(date, "isoformat") else str(date),
                        "Exit Price": round(open_price, 2),
                        "P&L (%)": round(pnl, 2),
                        "Bars Held": i - entry_idx,
                        "Status": pending_exit_status,
                    }
                )
                pending_exit_status = None

            # 2. Check pending limit BUY order (valid for next trading day only)
            if not in_trade and pending_buy_price is not None:
                if low <= pending_buy_price:
                    in_trade = True
                    entry_date = date
                    entry_price = min(pending_buy_price, open_price)
                    entry_idx = i
                pending_buy_price = None

            prev_sma9 = float(sma9_arr[i - 1]) if i > 0 and pd.notna(sma9_arr[i - 1]) else sma9
            prev_sma50 = float(sma50_arr[i - 1]) if i > 0 and pd.notna(sma50_arr[i - 1]) else sma50

            if in_trade:
                positions[i] = 1.0
                target_price = entry_price * 1.50
                high_profit_pct = ((high - entry_price) / entry_price) * 100.0 if entry_price else 0.0
                current_profit_pct = ((close - entry_price) / entry_price) * 100.0 if entry_price else 0.0

                # Fixed: Honor the 50% Profit Target rule cleanly intraday (aligned with UI rules)
                if high_profit_pct >= 50.0:
                    in_trade = False
                    exit_price = max(open_price, target_price)
                    pnl = ((exit_price - entry_price) / entry_price) * 100.0 if entry_price else 0.0
                    trades.append(
                        {
                            "Ticker": ticker,
                            "Entry Date": entry_date.isoformat() if hasattr(entry_date, "isoformat") else str(entry_date),
                            "Entry Price": round(entry_price, 2),
                            "Exit Date": date.isoformat() if hasattr(date, "isoformat") else str(date),
                            "Exit Price": round(exit_price, 2),
                            "P&L (%)": round(pnl, 2),
                            "Bars Held": i - entry_idx,
                            "Status": "Target 50% Profit",
                        }
                    )
                elif close < listing_month_high:
                    pending_exit_status = "Stop Loss"
                elif (sma9 < sma50 and prev_sma9 >= prev_sma50) and current_profit_pct > 25.0:
                    pending_exit_status = "Trailing Profit (SMA Cross)"

            if not in_trade and pending_buy_price is None:
                if listing_month_high > 0 and close > listing_month_high:
                    pending_buy_price = listing_month_high * 1.05

        if in_trade:
            last_close = float(close_arr[-1])
            pnl = ((last_close - entry_price) / entry_price) * 100.0 if entry_price else 0.0
            trades.append(
                {
                    "Ticker": ticker,
                    "Entry Date": entry_date.isoformat() if hasattr(entry_date, "isoformat") else str(entry_date),
                    "Entry Price": round(entry_price, 2),
                    "Exit Date": "OPEN TRADE",
                    "Exit Price": round(last_close, 2),
                    "P&L (%)": round(pnl, 2),
                    "Bars Held": len(work) - 1 - entry_idx,
                    "Status": "Still Holding",
                }
            )

        pos_series = pd.Series(positions, index=work.index)
        strat_returns = work["Daily_Return"] * pos_series.shift(1).fillna(0)
        equity_curve = (1.0 + strat_returns).cumprod() * 10000.0
        return _compute_portfolio_metrics(trades, equity_curve)

    return _compute_portfolio_metrics([], pd.Series(dtype=float))
