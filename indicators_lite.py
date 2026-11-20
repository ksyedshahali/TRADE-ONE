# indicators_lite.py
import pandas as pd

def add_sma(df: pd.DataFrame, column: str = "Close", window: int = 9) -> pd.DataFrame:
    """Adds a Simple Moving Average to the DataFrame."""
    sma_col_name = f"SMA_{window}"
    df[sma_col_name] = df[column].rolling(window=window).mean()
    return df