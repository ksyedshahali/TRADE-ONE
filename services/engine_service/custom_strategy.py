from typing import Optional

import numpy as np
import pandas as pd

from shared.rule_parser import (
    Comparison,
    Operand,
    RuleBranch,
    parse_rule_expression,
    rules_use_listing_month,
    validate_custom_rules,
)


def _compute_rsi(series: pd.Series, window: int) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0.0).rolling(window=window).mean()
    loss = (-delta.clip(upper=0.0)).rolling(window=window).mean()
    rs = gain / loss.replace(0.0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))


def _compute_atr(df: pd.DataFrame, window: int) -> pd.Series:
    prev_close = df["Close"].shift(1)
    tr = pd.concat(
        [
            df["High"] - df["Low"],
            (df["High"] - prev_close).abs(),
            (df["Low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.rolling(window=window).mean()


def _apply_required_indicators(df_full: pd.DataFrame, branches: list[RuleBranch]) -> pd.DataFrame:
    """Computes only the technical indicators referenced by the parsed rule branches."""
    result = df_full.copy()
    if result.empty:
        return result

    needed_cols: set[str] = set()
    needed_indicators: set[tuple[str, int]] = set()

    for branch in branches:
        for comp in branch.comparisons:
            for operand in (comp.left, comp.right):
                if operand.col_name:
                    needed_cols.add(operand.col_name)
                if operand.indicator:
                    needed_indicators.add(operand.indicator)

    if "Listing_Month_High" in needed_cols:
        idx_ts = pd.to_datetime(result.index)
        first_ts = idx_ts[0]
        mask = (idx_ts.month == first_ts.month) & (idx_ts.year == first_ts.year)
        result["Listing_Month_High"] = float(result.loc[mask, "High"].max())

    if "Prev_Close" in needed_cols:
        result["Prev_Close"] = result["Close"].shift(1)
    if "Prev_High" in needed_cols:
        result["Prev_High"] = result["High"].shift(1)
    if "Prev_Low" in needed_cols:
        result["Prev_Low"] = result["Low"].shift(1)
    if "Prev_Volume" in needed_cols:
        result["Prev_Volume"] = result["Volume"].shift(1)

    if needed_cols & {"MACD_Line", "MACD_Signal", "MACD_Hist"}:
        ema12 = result["Close"].ewm(span=12, adjust=False).mean()
        ema26 = result["Close"].ewm(span=26, adjust=False).mean()
        result["MACD_Line"] = ema12 - ema26
        result["MACD_Signal"] = result["MACD_Line"].ewm(span=9, adjust=False).mean()
        result["MACD_Hist"] = result["MACD_Line"] - result["MACD_Signal"]

    for ind_type, window in needed_indicators:
        col = f"{ind_type}_{window}"
        if col in result.columns:
            continue
        if ind_type == "SMA":
            result[col] = result["Close"].rolling(window=window).mean()
        elif ind_type == "EMA":
            result[col] = result["Close"].ewm(span=window, adjust=False).mean()
        elif ind_type == "RSI":
            result[col] = _compute_rsi(result["Close"], window)
        elif ind_type == "ATR":
            result[col] = _compute_atr(result, window)
        elif ind_type == "HIGH":
            result[col] = result["High"].rolling(window=window).max()
        elif ind_type == "LOW":
            result[col] = result["Low"].rolling(window=window).min()
        elif ind_type == "VOLUME_SMA":
            result[col] = result["Volume"].rolling(window=window).mean()
        elif ind_type in {"BB_UPPER", "BB_LOWER"}:
            mid = result["Close"].rolling(window=window).mean()
            std = result["Close"].rolling(window=window).std()
            result[f"BB_UPPER_{window}"] = mid + 2.0 * std
            result[f"BB_LOWER_{window}"] = mid - 2.0 * std

    return result


def prepare_custom_features(df_full: pd.DataFrame, buy_rule: str, sell_rule: str) -> pd.DataFrame:
    """Computes only the indicators referenced in the custom BUY/SELL rules on full history."""
    buy_branches, sell_branches = validate_custom_rules(buy_rule, sell_rule)
    return _apply_required_indicators(df_full, buy_branches + sell_branches)


def evaluate_latest_custom_signals(
    df_full: pd.DataFrame,
    buy_rule: Optional[str],
    sell_rule: Optional[str],
    entry_price: Optional[float] = None,
    entry_date=None,
) -> dict:
    """Evaluate parsed custom BUY and SELL branches on the latest bar without eval()."""
    buy_branches = parse_rule_expression(buy_rule, "buy") if (buy_rule and buy_rule.strip()) else []
    sell_branches = parse_rule_expression(sell_rule, "sell") if (sell_rule and sell_rule.strip()) else []
    if not buy_branches and not sell_branches:
        raise ValueError("At least one of buy_rule or sell_rule must be provided.")

    df = _apply_required_indicators(df_full, buy_branches + sell_branches)
    if df.empty:
        return {
            "buy_signal": False,
            "sell_signal": False,
            "limit_price": None,
            "signal_date": None,
            "buy_reason": "",
            "sell_reason": "",
            "reason": "No market data",
        }

    curr_row = df.iloc[-1]
    curr_date = df.index[-1]
    prev_row = df.iloc[-2] if len(df) >= 2 else None
    prev_date = df.index[-2] if len(df) >= 2 else None

    close_p = float(curr_row["Close"])
    high_p = float(curr_row["High"])
    signal_date = _fmt_dt(curr_date, False)

    buy_signal = False
    sell_signal = False
    limit_price: Optional[float] = round(close_p, 2)
    buy_reason = ""
    sell_reason = ""
    reasons: list[str] = []

    for branch in buy_branches:
        if all(_eval_comparison(c, curr_row, prev_row, None, None, curr_date, prev_date) for c in branch.comparisons):
            buy_signal = True
            if branch.limit_zone_pct is not None:
                ref_price = (
                    float(curr_row["Listing_Month_High"])
                    if _branch_uses_listing_month(branch) and pd.notna(curr_row.get("Listing_Month_High"))
                    else close_p
                )
                limit_price = round(ref_price * (1.0 + branch.limit_zone_pct / 100.0), 2)
            buy_reason = branch.raw
            reasons.append(f"BUY: {branch.raw}")
            break

    for branch in sell_branches:
        if branch.lock_profit_pct is not None:
            if entry_price is not None and entry_price > 0:
                target_price = entry_price * (1.0 + branch.lock_profit_pct / 100.0)
                hit_target = high_p >= target_price or close_p >= target_price
                other_ok = all(
                    _eval_comparison(c, curr_row, prev_row, entry_price, entry_date, curr_date, prev_date)
                    for c in branch.comparisons
                )
                if hit_target and other_ok:
                    sell_signal = True
                    sell_reason = f"Lock Ticker on {branch.lock_profit_pct:g}% Profit"
                    reasons.append(f"SELL: {sell_reason}")
                    break
        elif branch.comparisons and all(
            _eval_comparison(c, curr_row, prev_row, entry_price, entry_date, curr_date, prev_date)
            for c in branch.comparisons
        ):
            sell_signal = True
            sell_reason = branch.raw
            reasons.append(f"SELL: {branch.raw}")
            break

    return {
        "buy_signal": buy_signal,
        "sell_signal": sell_signal,
        "limit_price": limit_price,
        "signal_date": signal_date,
        "buy_reason": buy_reason,
        "sell_reason": sell_reason,
        "reason": "; ".join(reasons) if reasons else "No signal",
    }


def _match_sell_branches(
    sell_branches: list[RuleBranch],
    curr_row: pd.Series,
    prev_row: Optional[pd.Series],
    entry_price: Optional[float],
    entry_date,
    curr_date,
    prev_date,
) -> tuple[Optional[float], Optional[str], bool]:
    """Evaluate SELL branches against current bar; returns (exit_price, exit_reason, should_lock)."""
    open_p = float(curr_row["Open"])
    high_p = float(curr_row["High"])
    close_p = float(curr_row["Close"])
    for branch in sell_branches:
        if branch.lock_profit_pct is not None:
            if entry_price is not None and entry_price > 0:
                target_price = entry_price * (1.0 + branch.lock_profit_pct / 100.0)
                hit_target = high_p >= target_price or close_p >= target_price
                other_ok = all(
                    _eval_comparison(c, curr_row, prev_row, entry_price, entry_date, curr_date, prev_date)
                    for c in branch.comparisons
                )
                if hit_target and other_ok:
                    exit_price = open_p if open_p >= target_price else target_price
                    return exit_price, f"Lock Ticker on {branch.lock_profit_pct:g}% Profit", True
        elif branch.comparisons and all(
            _eval_comparison(c, curr_row, prev_row, entry_price, entry_date, curr_date, prev_date)
            for c in branch.comparisons
        ):
            return close_p, branch.raw, False
    return None, None, False


def evaluate_custom_strategy_state(
    df_full: pd.DataFrame,
    buy_rule: Optional[str],
    sell_rule: Optional[str],
    entry_price: Optional[float] = None,
    entry_date=None,
) -> dict:
    """Run custom BUY/SELL rules across df_full (matching backtester state) and evaluate the latest bar."""
    buy_branches = parse_rule_expression(buy_rule, "buy") if (buy_rule and buy_rule.strip()) else []
    sell_branches = parse_rule_expression(sell_rule, "sell") if (sell_rule and sell_rule.strip()) else []
    if not buy_branches and not sell_branches:
        raise ValueError("At least one of buy_rule or sell_rule must be provided.")

    df = _apply_required_indicators(df_full, buy_branches + sell_branches)
    if df.empty:
        return {
            "buy_signal": False,
            "sell_signal": False,
            "entry_met": False,
            "exit_met": False,
            "is_fresh_entry": False,
            "still_holding": False,
            "entry_trigger_date": None,
            "position_status": "Data Lookup Failed",
            "limit_price": None,
            "signal_date": None,
            "buy_reason": "",
            "sell_reason": "",
            "signal_reason": "No market data",
            "reason": "No market data",
        }

    dates = list(df.index)
    rows = [df.iloc[i] for i in range(len(df))]
    last_idx = len(rows) - 1

    in_position = False
    sim_entry_price = 0.0
    sim_entry_date = None
    sim_entry_reason = ""
    sim_limit_price: Optional[float] = None
    armed_limit: Optional[dict] = None
    ticker_locked = False

    entered_on_last_bar = False
    armed_on_last_bar = False
    exited_on_last_bar = False
    last_exit_reason = ""

    for i, (curr_date, curr_row) in enumerate(zip(dates, rows)):
        prev_row = rows[i - 1] if i > 0 else None
        prev_date = dates[i - 1] if i > 0 else None
        open_p = float(curr_row["Open"])
        low_p = float(curr_row["Low"])
        close_p = float(curr_row["Close"])
        entered_at_close = False

        if armed_limit is not None and not in_position and not ticker_locked:
            ceiling = armed_limit["limit_ceiling"]
            if open_p <= ceiling:
                in_position = True
                sim_entry_price = open_p
                sim_entry_date = curr_date
                sim_entry_reason = armed_limit["reason"]
                sim_limit_price = round(ceiling, 2)
            elif low_p <= ceiling:
                in_position = True
                sim_entry_price = ceiling
                sim_entry_date = curr_date
                sim_entry_reason = armed_limit["reason"]
                sim_limit_price = round(ceiling, 2)
            if in_position and i == last_idx:
                entered_on_last_bar = True
            armed_limit = None

        if not in_position and not ticker_locked:
            for branch in buy_branches:
                if all(
                    _eval_comparison(c, curr_row, prev_row, None, None, curr_date, prev_date)
                    for c in branch.comparisons
                ):
                    if branch.limit_zone_pct is not None:
                        ref_price = (
                            float(curr_row["Listing_Month_High"])
                            if _branch_uses_listing_month(branch) and pd.notna(curr_row.get("Listing_Month_High"))
                            else close_p
                        )
                        limit_ceiling = round(ref_price * (1.0 + branch.limit_zone_pct / 100.0), 2)
                        armed_limit = {"limit_ceiling": limit_ceiling, "reason": branch.raw}
                        if i == last_idx:
                            armed_on_last_bar = True
                    else:
                        in_position = True
                        sim_entry_price = close_p
                        sim_entry_date = curr_date
                        sim_entry_reason = branch.raw
                        sim_limit_price = round(close_p, 2)
                        entered_at_close = True
                        if i == last_idx:
                            entered_on_last_bar = True
                    break

        if in_position and not entered_at_close:
            exit_price, exit_reason, should_lock = _match_sell_branches(
                sell_branches,
                curr_row,
                prev_row,
                sim_entry_price,
                sim_entry_date,
                curr_date,
                prev_date,
            )
            if exit_price is not None:
                in_position = False
                sim_entry_price = 0.0
                sim_entry_date = None
                if should_lock:
                    ticker_locked = True
                if i == last_idx:
                    exited_on_last_bar = True
                    last_exit_reason = exit_reason or ""

    curr_row = rows[-1]
    curr_date = dates[-1]
    prev_row = rows[-2] if len(rows) >= 2 else None
    prev_date = dates[-2] if len(dates) >= 2 else None
    close_p = round(float(curr_row["Close"]), 2)
    signal_date = _fmt_dt(curr_date, False)

    # Also evaluate latest bar against explicit open TradeLog position (or stateless sell rule when flat)
    external_exit_reason = ""
    if entry_price is not None and entry_price > 0:
        ext_exit_p, ext_reason, _ = _match_sell_branches(
            sell_branches, curr_row, prev_row, entry_price, entry_date, curr_date, prev_date
        )
        if ext_exit_p is not None:
            external_exit_reason = ext_reason or ""
    elif not in_position and not exited_on_last_bar and not armed_on_last_bar and sell_branches:
        ext_exit_p, ext_reason, _ = _match_sell_branches(
            sell_branches, curr_row, prev_row, None, None, curr_date, prev_date
        )
        if ext_exit_p is not None:
            external_exit_reason = ext_reason or ""

    if exited_on_last_bar or external_exit_reason:
        sell_reason = last_exit_reason if exited_on_last_bar else external_exit_reason
        return {
            "buy_signal": False,
            "sell_signal": True,
            "entry_met": False,
            "exit_met": True,
            "is_fresh_entry": False,
            "still_holding": False,
            "entry_trigger_date": _fmt_dt(sim_entry_date, False) if sim_entry_date is not None else None,
            "position_status": "SELL Ready",
            "limit_price": close_p,
            "signal_date": signal_date,
            "buy_reason": "",
            "sell_reason": sell_reason,
            "signal_reason": sell_reason,
            "reason": f"SELL: {sell_reason}",
        }

    if armed_on_last_bar or entered_on_last_bar:
        buy_reason = armed_limit["reason"] if armed_on_last_bar else sim_entry_reason
        limit_p = armed_limit["limit_ceiling"] if armed_on_last_bar else (sim_limit_price or close_p)
        signal_reason = f"{buy_reason} (Triggered {signal_date})"
        return {
            "buy_signal": True,
            "sell_signal": False,
            "entry_met": True,
            "exit_met": False,
            "is_fresh_entry": True,
            "still_holding": False,
            "entry_trigger_date": signal_date,
            "position_status": "BUY Ready (Fresh)",
            "limit_price": limit_p,
            "signal_date": signal_date,
            "buy_reason": buy_reason,
            "sell_reason": "",
            "signal_reason": signal_reason,
            "reason": f"BUY: {signal_reason}",
        }

    if in_position and sim_entry_date is not None:
        entry_dt_str = _fmt_dt(sim_entry_date, False)
        signal_reason = f"{sim_entry_reason} — Still Holding since {entry_dt_str}"
        return {
            "buy_signal": True,
            "sell_signal": False,
            "entry_met": True,
            "exit_met": False,
            "is_fresh_entry": False,
            "still_holding": True,
            "entry_trigger_date": entry_dt_str,
            "position_status": f"BUY Ready (Holding since {entry_dt_str})",
            "limit_price": close_p,
            "signal_date": signal_date,
            "buy_reason": signal_reason,
            "sell_reason": "",
            "signal_reason": signal_reason,
            "reason": f"BUY: {signal_reason}",
        }

    return {
        "buy_signal": False,
        "sell_signal": False,
        "entry_met": False,
        "exit_met": False,
        "is_fresh_entry": False,
        "still_holding": False,
        "entry_trigger_date": None,
        "position_status": "Watching",
        "limit_price": close_p,
        "signal_date": signal_date,
        "buy_reason": "",
        "sell_reason": "",
        "signal_reason": "No signal",
        "reason": "No signal",
    }


def _days_between(start_dt, end_dt) -> int:
    s = pd.Timestamp(start_dt)
    e = pd.Timestamp(end_dt)
    return max(0, int((e - s).days))


def _eval_operand(
    operand: Operand,
    row: pd.Series,
    entry_price: Optional[float],
    entry_date,
    curr_date,
) -> Optional[float]:
    if operand.kind == "number":
        return operand.value
    if operand.kind == "profit_pct":
        if entry_price is None or entry_price <= 0:
            return None
        return ((float(row["Close"]) - entry_price) / entry_price) * 100.0
    if operand.kind == "loss_pct":
        if entry_price is None or entry_price <= 0:
            return None
        return ((entry_price - float(row["Close"])) / entry_price) * 100.0
    if operand.kind == "days_in_trade":
        if entry_date is None:
            return None
        return float(_days_between(entry_date, curr_date))
    val = row.get(operand.col_name)
    if val is None or pd.isna(val):
        return None
    return float(val)


def _eval_comparison(
    comp: Comparison,
    curr_row: pd.Series,
    prev_row: Optional[pd.Series],
    entry_price: Optional[float],
    entry_date,
    curr_date,
    prev_date,
) -> bool:
    curr_l = _eval_operand(comp.left, curr_row, entry_price, entry_date, curr_date)
    curr_r = _eval_operand(comp.right, curr_row, entry_price, entry_date, curr_date)
    if curr_l is None or curr_r is None:
        return False

    if comp.op == ">":
        return curr_l > curr_r
    if comp.op == ">=":
        return curr_l >= curr_r
    if comp.op == "<":
        return curr_l < curr_r
    if comp.op == "<=":
        return curr_l <= curr_r
    if comp.op == "==":
        return abs(curr_l - curr_r) < 1e-9
    if comp.op == "!=":
        return abs(curr_l - curr_r) >= 1e-9

    if prev_row is None:
        return False
    prev_l = _eval_operand(comp.left, prev_row, entry_price, entry_date, prev_date)
    prev_r = _eval_operand(comp.right, prev_row, entry_price, entry_date, prev_date)
    if prev_l is None or prev_r is None:
        return False

    if comp.op == "crosses_above":
        return prev_l <= prev_r and curr_l > curr_r
    if comp.op == "crosses_below":
        return prev_l >= prev_r and curr_l < curr_r
    return False


def _branch_uses_listing_month(branch: RuleBranch) -> bool:
    return any(
        c.left.col_name == "Listing_Month_High" or c.right.col_name == "Listing_Month_High"
        for c in branch.comparisons
    )


def _fmt_dt(dt, is_intraday: bool) -> str:
    if is_intraday and hasattr(dt, "strftime"):
        return dt.strftime("%Y-%m-%d %H:%M")
    if hasattr(dt, "isoformat"):
        return dt.isoformat()[:10]
    return str(dt)


def run_custom_strategy_backtest(
    df: pd.DataFrame,
    ticker: str,
    buy_rule: str,
    sell_rule: str,
    is_intraday: bool = False,
    initial_prev_row: Optional[pd.Series] = None,
    initial_prev_date=None,
) -> dict:
    """Executes parsed custom BUY/SELL strategies and returns trades + per-ticker metrics."""
    buy_branches, sell_branches = validate_custom_rules(buy_rule, sell_rule)

    trades: list[dict] = []
    in_position = False
    entry_price = 0.0
    entry_date = None
    armed_limit: Optional[dict] = None
    ticker_locked = False

    cash_equity = 1.0
    equity_curve: list[float] = []

    dates = list(df.index)
    rows = [df.iloc[i] for i in range(len(df))]

    for i, (curr_date, curr_row) in enumerate(zip(dates, rows)):
        prev_row = rows[i - 1] if i > 0 else initial_prev_row
        prev_date = dates[i - 1] if i > 0 else initial_prev_date
        open_p = float(curr_row["Open"])
        high_p = float(curr_row["High"])
        low_p = float(curr_row["Low"])
        close_p = float(curr_row["Close"])

        entered_at_close = False

        # 1. Check armed next-day limit order first
        if armed_limit is not None and not in_position and not ticker_locked:
            ceiling = armed_limit["limit_ceiling"]
            if open_p <= ceiling:
                in_position = True
                entry_price = open_p
                entry_date = curr_date
            elif low_p <= ceiling:
                in_position = True
                entry_price = ceiling
                entry_date = curr_date
            armed_limit = None

        # 2. Evaluate BUY branches if flat & unlocked
        if not in_position and not ticker_locked:
            for branch in buy_branches:
                if all(
                    _eval_comparison(c, curr_row, prev_row, None, None, curr_date, prev_date)
                    for c in branch.comparisons
                ):
                    if branch.limit_zone_pct is not None:
                        ref_price = (
                            float(curr_row["Listing_Month_High"])
                            if _branch_uses_listing_month(branch) and pd.notna(curr_row.get("Listing_Month_High"))
                            else close_p
                        )
                        armed_limit = {
                            "limit_ceiling": ref_price * (1.0 + branch.limit_zone_pct / 100.0),
                        }
                    else:
                        in_position = True
                        entry_price = close_p
                        entry_date = curr_date
                        entered_at_close = True
                    break

        # 3. Evaluate SELL branches if holding
        if in_position and not entered_at_close:
            exit_price, exit_reason, should_lock = _match_sell_branches(
                sell_branches,
                curr_row,
                prev_row,
                entry_price,
                entry_date,
                curr_date,
                prev_date,
            )

            if exit_price is not None:
                pnl_pct = ((exit_price - entry_price) / entry_price) * 100.0
                cash_equity *= exit_price / entry_price
                trades.append(
                    {
                        "Ticker": ticker,
                        "Entry Date": _fmt_dt(entry_date, is_intraday),
                        "Entry Price": round(entry_price, 2),
                        "Exit Date": _fmt_dt(curr_date, is_intraday),
                        "Exit Price": round(exit_price, 2),
                        "Exit Reason": exit_reason,
                        "Status": "Closed",
                        "Allocated ()": 0.0,
                        "P&L ()": 0.0,
                        "P&L (%)": round(pnl_pct, 2),
                        "Return (%)": round(pnl_pct, 2),
                    }
                )
                in_position = False
                entry_price = 0.0
                entry_date = None
                if should_lock:
                    ticker_locked = True

        # 4. Daily equity curve
        equity_curve.append(cash_equity * (close_p / entry_price) if (in_position and entry_price > 0) else cash_equity)

    # Mark-to-market open holding on final bar
    if in_position and rows:
        last_date = dates[-1]
        last_close = float(rows[-1]["Close"])
        pnl_pct = ((last_close - entry_price) / entry_price) * 100.0
        trades.append(
            {
                "Ticker": ticker,
                "Entry Date": _fmt_dt(entry_date, is_intraday),
                "Entry Price": round(entry_price, 2),
                "Exit Date": _fmt_dt(last_date, is_intraday),
                "Exit Price": round(last_close, 2),
                "Exit Reason": "Still Holding",
                "Status": "Still Holding",
                "Allocated ()": 0.0,
                "P&L ()": 0.0,
                "P&L (%)": round(pnl_pct, 2),
                "Return (%)": round(pnl_pct, 2),
            }
        )

    total_trades = len(trades)
    wins = sum(1 for t in trades if t["P&L (%)"] > 0)
    win_rate = (wins / total_trades) * 100.0 if total_trades > 0 else 0.0

    eq_series = pd.Series(equity_curve, dtype=float)
    if eq_series.empty:
        return {
            "total_trades": 0,
            "win_rate": 0.0,
            "cumulative_pnl": 0.0,
            "max_drawdown": 0.0,
            "sharpe_ratio": 0.0,
            "trades": [],
        }

    cumulative_pnl = (float(eq_series.iloc[-1]) - 1.0) * 100.0
    drawdown = ((eq_series / eq_series.cummax()) - 1.0) * 100.0
    max_drawdown = float(drawdown.min())
    daily_returns = eq_series.pct_change().dropna()
    std = float(daily_returns.std()) if len(daily_returns) > 1 else 0.0
    sharpe_ratio = float((daily_returns.mean() / std) * np.sqrt(252)) if std > 0 else 0.0

    return {
        "total_trades": total_trades,
        "win_rate": round(win_rate, 2),
        "cumulative_pnl": round(cumulative_pnl, 2),
        "max_drawdown": round(max_drawdown, 2),
        "sharpe_ratio": round(sharpe_ratio, 2),
        "trades": trades,
    }


def apply_portfolio_allocation(
    all_trades: list[dict],
    allocation_strategy: str,
    total_capital: float,
    fixed_limit: Optional[float],
    num_tickers: int,
) -> tuple[list[dict], dict]:
    """Chronologically allocates capital across multi-stock trades and builds the portfolio scorecard."""
    skip_alloc = allocation_strategy == "Skip Capital Allocation" or total_capital <= 0
    sorted_trades = sorted([dict(t) for t in all_trades], key=lambda x: str(x.get("Entry Date", "")))

    if skip_alloc:
        for t in sorted_trades:
            t["Allocated ()"] = 0.0
            t["P&L ()"] = 0.0
        return sorted_trades, {
            "Skip Allocation": True,
            "Starting Capital": 0.0,
            "Ending Portfolio Value": 0.0,
            "Net Profit ()": 0.0,
            "Unrealized P&L ()": 0.0,
            "Portfolio Return (%)": 0.0,
            "Idle Cash": 0.0,
        }

    idle_cash = float(total_capital)
    pending_exits: list[tuple[str, float]] = []

    if allocation_strategy == "Equal Split Across All Tickers":
        target_alloc = float(total_capital) / max(num_tickers, 1)
    else:
        target_alloc = float(fixed_limit) if (fixed_limit and fixed_limit > 0) else float(total_capital)

    for t in sorted_trades:
        entry_dt = str(t.get("Entry Date", ""))

        # Release cash from trades that already exited on or before this entry
        still_pending: list[tuple[str, float]] = []
        for ex_dt, proceeds in pending_exits:
            if ex_dt <= entry_dt:
                idle_cash += proceeds
            else:
                still_pending.append((ex_dt, proceeds))
        pending_exits = still_pending

        if idle_cash < 1.0:
            t["Status"] = "Skipped (No Cash)"
            t["Allocated ()"] = 0.0
            t["P&L ()"] = 0.0
            continue

        allocated = min(target_alloc, idle_cash)
        idle_cash -= allocated
        pnl_pct = float(t.get("P&L (%)", 0.0))
        pnl_rs = allocated * (pnl_pct / 100.0)

        t["Allocated ()"] = round(allocated, 2)
        t["P&L ()"] = round(pnl_rs, 2)

        if t.get("Status") != "Still Holding":
            pending_exits.append((str(t.get("Exit Date", "")), max(0.0, allocated + pnl_rs)))

    # Release remaining closed trades at end of backtest
    for _, proceeds in pending_exits:
        idle_cash += proceeds

    open_trades = [t for t in sorted_trades if t.get("Status") == "Still Holding"]
    open_cost = sum(float(t["Allocated ()"]) for t in open_trades)
    unrealized_pnl = sum(float(t["P&L ()"]) for t in open_trades)

    ending_value = idle_cash + open_cost + unrealized_pnl
    net_profit = ending_value - float(total_capital)
    portfolio_return_pct = (net_profit / float(total_capital)) * 100.0 if total_capital > 0 else 0.0

    summary = {
        "Skip Allocation": False,
        "Starting Capital": round(float(total_capital), 2),
        "Ending Portfolio Value": round(ending_value, 2),
        "Net Profit ()": round(net_profit, 2),
        "Unrealized P&L ()": round(unrealized_pnl, 2),
        "Portfolio Return (%)": round(portfolio_return_pct, 2),
        "Idle Cash": round(idle_cash, 2),
    }
    return sorted_trades, summary
