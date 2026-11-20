# strategies_lite.py
import pandas as pd

def apply_sma_strategy(df: pd.DataFrame, sma_col: str = "SMA_9") -> pd.DataFrame:
    """Applies the SMA strategy to generate BUY/SELL/HOLD signals."""
    if sma_col not in df.columns:
        return df
        
    df['Signal'] = 'HOLD'
    df.loc[df['Close'] > df[sma_col], 'Signal'] = 'BUY'
    df.loc[df['Close'] < df[sma_col], 'Signal'] = 'SELL'
    return df

def add_listing_month_strategy_features(df: pd.DataFrame) -> pd.DataFrame:
    """Calculates features for Listing Month strategy without generating a static Signal column."""
    if df.empty:
        return df
        
    # Listing month high calculation (highest high in the first calendar month of trading)
    first_date = df.index[0]
    listing_month_data = df[[d.month == first_date.month and d.year == first_date.year for d in df.index]]
    listing_month_high = listing_month_data['High'].max()
    df['Listing_Month_High'] = listing_month_high
    
    # Calculate SMA 9 and SMA 50
    df['SMA_9'] = df['Close'].rolling(window=9).mean()
    df['SMA_50'] = df['Close'].rolling(window=50).mean()
    
    return df
