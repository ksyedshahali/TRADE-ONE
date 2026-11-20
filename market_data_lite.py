import pandas as pd
import streamlit as st
import os
import datetime
import time
import random
from jugaad_data.nse import stock_df

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
if not os.path.exists(DATA_DIR):
    os.makedirs(DATA_DIR)

@st.cache_data(ttl=3600, show_spinner=False)
def get_historical_data(ticker="RUBICON", end_date=None):
    """Fetches historical daily data directly from the official NSE backend with local disk caching."""
    try:
        if end_date is None:
            end_date = datetime.date.today()
            
        cache_path = os.path.join(DATA_DIR, f"{ticker}.csv")
        df_cached = pd.DataFrame()
        fetch_start = datetime.date(1999, 1, 1)
        
        # Check local cache first for instant loading
        if os.path.exists(cache_path):
            df_cached = pd.read_csv(cache_path, index_col="DATE", parse_dates=True)
            df_cached.index = df_cached.index.date
            
            if not df_cached.empty:
                last_date = df_cached.index[-1]
                if last_date >= end_date:
                    return df_cached
                else:
                    fetch_start = last_date + datetime.timedelta(days=1)
                    if fetch_start > end_date:
                        return df_cached

        # Network Request Required: Sleep to avoid IP block (1 to 3 seconds)
        time.sleep(random.uniform(1.0, 3.0))
        
        df_new_raw = stock_df(symbol=ticker, from_date=fetch_start, to_date=end_date, series="EQ")
        
        if df_new_raw.empty:
            return df_cached
            
        df_new_raw["DATE"] = pd.to_datetime(df_new_raw["DATE"]).dt.tz_localize("UTC").dt.tz_convert("Asia/Kolkata").dt.date
        df_new_raw = df_new_raw.set_index("DATE")
        df_new_raw = df_new_raw.sort_index(ascending=True) 
        
        df_new_raw = df_new_raw.rename(columns={
            "OPEN": "Open",
            "HIGH": "High",
            "LOW": "Low",
            "CLOSE": "Close",
            "VOLUME": "Volume"
        })
        
        df_new = df_new_raw[["Open", "High", "Low", "Close", "Volume"]]
        df_new = df_new[df_new["Volume"] > 0].dropna()
        
        if not df_cached.empty:
            df_combined = pd.concat([df_cached, df_new])
            df_combined = df_combined[~df_combined.index.duplicated(keep='last')]
            df_combined = df_combined.sort_index(ascending=True)
        else:
            df_combined = df_new
            
        # Save updated data to disk
        df_combined.to_csv(cache_path)
        return df_combined
        
    except Exception as e:
        print(f"Error fetching data from NSE for {ticker}: {e}")
        return df_cached if 'df_cached' in locals() and not df_cached.empty else pd.DataFrame()