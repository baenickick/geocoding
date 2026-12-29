import streamlit as st
import pandas as pd
import numpy as np
import requests
import io
import time
import os
import csv
import hashlib
import folium
import matplotlib.cm as cm

from html import escape
from streamlit_folium import st_folium


# ────────────────── 1. 페이지 · 폰트 ──────────────────

st.set_page_config(
    page_title="GEOCODING TOOL",
    page_icon="🐱",
    layout="wide",
    initial_sidebar_state="collapsed"
)

st.markdown("""
<style>
@font-face {
    font-family: 'NanumSquareAc';
    src: url('https://cdn.jsdelivr.net/gh/projectnoonnu/noonfonts_11-01@1.0/NanumSquareAc.woff2') format('woff2');
}
html, body, [class*="css"] {
    font-family: 'NanumSquareAc', sans-serif !important;
}
h1,h2,h3,h4,h5,h6 {
    font-weight: 700 !important;
}
.stButton>button {
    font-weight: 600 !important;
}
.block-container {
    padding-left: 1rem;
    padding-right: 1rem;
}
.stColumn>div {
    padding: 0 !important;
}
</style>
""", unsafe_allow_html=True)


# ────────────────── 2. 카카오 API 키 ──────────────────

def _get_kakao_key():
    try:
        if "KAKAO_API_KEY" in st.secrets:
            return st.secrets["KAKAO_API_KEY"]
    except Exception:
        pass

    return os.environ.get("KAKAO_API_KEY", "")


KAKAO_API_KEY = _get_kakao_key()

if not KAKAO_API_KEY:
    st.error("🔑 카카오 API 키가 설정되지 않았습니다.")

    st.markdown("""
**로컬 실행:** 프로젝트 폴더에 `.streamlit/secrets.toml` 파일을 만들고 아래처럼 입력하세요.

```toml
KAKAO_API_KEY = "발급받은_카카오_REST_API_키"
