import pandas as pd


def add_sma(df: pd.DataFrame, column: str = "Close", window: int = 9) -> pd.DataFrame:
    """Adds a vectorized Simple Moving Average column to the DataFrame."""
    result = df.copy()
    result[f"SMA_{window}"] = result[column].rolling(window=window).mean()
    return result
