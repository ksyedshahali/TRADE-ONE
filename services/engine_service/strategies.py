import numpy as np
import pandas as pd


def apply_sma_strategy(df: pd.DataFrame, sma_col: str = "SMA_9") -> pd.DataFrame:
    """Vectorized SMA crossover signal generator (BUY / SELL / HOLD)."""
    result = df.copy()
    if sma_col not in result.columns:
        return result

    result["Signal"] = np.where(
        result["Close"] > result[sma_col],
        "BUY",
        np.where(result["Close"] < result[sma_col], "SELL", "HOLD"),
    )
    return result


def add_listing_month_strategy_features(df: pd.DataFrame) -> pd.DataFrame:
    """Computes Listing Month High, SMA_9, and SMA_50 features."""
    result = df.copy()
    if result.empty:
        return result

    first_date = result.index[0]
    mask = [(d.month == first_date.month and d.year == first_date.year) for d in result.index]
    listing_month_high = float(result.loc[mask, "High"].max())

    result["Listing_Month_High"] = listing_month_high
    result["SMA_9"] = result["Close"].rolling(window=9).mean()
    result["SMA_50"] = result["Close"].rolling(window=50).mean()
    return result
