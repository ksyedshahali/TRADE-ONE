from concurrent.futures import ThreadPoolExecutor
import streamlit as st


@st.cache_resource
def get_bg_executor() -> ThreadPoolExecutor:
    """Persistent thread pool so AI Analyst and Engine HTTP calls run concurrently without blocking UI."""
    return ThreadPoolExecutor(max_workers=6, thread_name_prefix="tradeone-bg")
