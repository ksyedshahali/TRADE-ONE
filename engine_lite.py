# engine_lite.py
import pandas as pd

def run_backtest(df: pd.DataFrame, ticker: str = "Unknown", strategy_name: str = "SMA_9") -> dict:
    """Runs a backtest based on the selected strategy."""
    if df.empty:
        return {}
        
    df['Daily_Return'] = df['Close'].pct_change()
    df['Position'] = 0
    
    trades = []
    in_trade = False
    entry_date = None
    entry_price = 0
    entry_idx = 0
    
    dates = df.index.tolist()
    
    if strategy_name == "SMA_9":
        if 'Signal' not in df.columns:
            return {}
        df.loc[df['Signal'] == 'BUY', 'Position'] = 1
        
        pos_arr = df['Position'].values
        close_arr = df['Close'].values
        
        for i in range(len(df)):
            pos = pos_arr[i]
            close = close_arr[i]
            date = dates[i]
            
            if pos == 1 and not in_trade:
                in_trade = True
                entry_date = date
                entry_price = close
                entry_idx = i
            elif pos == 0 and in_trade:
                in_trade = False
                exit_date = date
                exit_price = close
                pnl = ((exit_price - entry_price) / entry_price) * 100 if entry_price != 0 else 0.0
                bars_held = i - entry_idx
                
                trades.append({
                    "Ticker": ticker,
                    "Entry Date": entry_date.strftime("%Y-%m-%d") if hasattr(entry_date, 'strftime') else str(entry_date),
                    "Entry Price": round(entry_price, 2),
                    "Exit Date": exit_date.strftime("%Y-%m-%d") if hasattr(exit_date, 'strftime') else str(exit_date),
                    "Exit Price": round(exit_price, 2),
                    "P&L (%)": round(pnl, 2),
                    "Bars Held": bars_held,
                    "Status": "Profit (SMA Cross)" if pnl > 0 else "Loss (SMA Cross)"
                })
                
    elif strategy_name == "Listing_Month":
        pending_buy_price = None
        pending_exit_status = None
        
        close_arr = df['Close'].values
        high_arr = df['High'].values
        low_arr = df['Low'].values
        open_arr = df['Open'].values
        
        # Pre-extract indicators if they exist
        lmh_arr = df['Listing_Month_High'].values if 'Listing_Month_High' in df.columns else [0] * len(df)
        sma9_arr = df['SMA_9'].values if 'SMA_9' in df.columns else [0] * len(df)
        sma50_arr = df['SMA_50'].values if 'SMA_50' in df.columns else [0] * len(df)
        
        for i in range(len(df)):
            close = close_arr[i]
            high = high_arr[i]
            low = low_arr[i]
            date = dates[i]
            listing_month_high = lmh_arr[i]
            sma9 = sma9_arr[i]
            sma50 = sma50_arr[i]
            
            # Execute Pending Exits at Open (from previous day's close signals)
            if in_trade and pending_exit_status:
                in_trade = False
                exit_date = date
                exit_price = open_arr[i]
                pnl = ((exit_price - entry_price) / entry_price) * 100 if entry_price != 0 else 0.0
                bars_held = i - entry_idx
                trades.append({
                    "Ticker": ticker,
                    "Entry Date": entry_date.strftime("%Y-%m-%d") if hasattr(entry_date, 'strftime') else str(entry_date),
                    "Entry Price": round(entry_price, 2),
                    "Exit Date": exit_date.strftime("%Y-%m-%d") if hasattr(exit_date, 'strftime') else str(exit_date),
                    "Exit Price": round(exit_price, 2),
                    "P&L (%)": round(pnl, 2),
                    "Bars Held": bars_held,
                    "Status": pending_exit_status
                })
                pending_exit_status = None
            
            # Check pending order first (Arm Limit Order)
            if not in_trade and pending_buy_price is not None:
                if low <= pending_buy_price:
                    # Order filled
                    in_trade = True
                    entry_date = date
                    open_price = open_arr[i]
                    entry_price = min(pending_buy_price, open_price)
                    entry_idx = i
                # Cancel the order at EOD if not filled (only active for "Tomorrow")
                pending_buy_price = None
            
            if i > 0:
                prev_sma9 = sma9_arr[i-1]
                prev_sma50 = sma50_arr[i-1]
            else:
                prev_sma9 = sma9
                prev_sma50 = sma50
                
            if in_trade:
                current_profit_pct = ((close - entry_price) / entry_price) * 100 if entry_price != 0 else 0.0
                high_profit_pct = ((high - entry_price) / entry_price) * 100 if entry_price != 0 else 0.0
                

                # Check Close-based Exit logic for tomorrow
                if close < listing_month_high:
                    pending_exit_status = "Stop Loss"
                elif (sma9 < sma50 and prev_sma9 >= prev_sma50) and current_profit_pct > 50:
                    pending_exit_status = "Steady Profit (SMA Cross)"
                    
            if not in_trade and pending_buy_price is None:
                # Setup BUY Signal condition: Close Is Greater Than Listing Month High
                if close > listing_month_high and listing_month_high > 0:
                    # Limit entry next day at 5% zone above Listing Month High
                    pending_buy_price = listing_month_high * 1.05
                    
        if in_trade:
            close = close_arr[-1]
            pnl = ((close - entry_price) / entry_price) * 100 if entry_price != 0 else 0.0
            bars_held = len(df) - 1 - entry_idx
            trades.append({
                "Ticker": ticker,
                "Entry Date": entry_date.strftime("%Y-%m-%d") if hasattr(entry_date, 'strftime') else str(entry_date),
                "Entry Price": round(entry_price, 2),
                "Exit Date": "OPEN TRADE",
                "Exit Price": round(close, 2),
                "P&L (%)": round(pnl, 2),
                "Bars Held": bars_held,
                "Status": "Still Holding"
            })
                    
    total_trades = len(trades)
    winning_trades = sum(1 for t in trades if t["P&L (%)"] > 0)
    win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0
    best_trade = max([t["P&L (%)"] for t in trades]) if total_trades > 0 else 0
    
    cum_return = 1.0
    for t in trades:
        cum_return *= (1 + (t["P&L (%)"] / 100.0))
    total_strategy_return = (cum_return - 1) * 100 if trades else 0.0
    
    return {
        'trades': trades,
        'total_trades': total_trades,
        'win_rate': win_rate,
        'cumulative_pnl': total_strategy_return,
        'best_trade': best_trade
    }