import streamlit as st, pandas as pd, numpy as np, requests, io, time, os
import folium, matplotlib.cm as cm
from streamlit_folium import st_folium
from io import BytesIO

# ────────────────── 1. 페이지 · 폰트 ──────────────────
st.set_page_config(page_title="GEOCODING TOOL", page_icon="🐱", layout="wide",
                   initial_sidebar_state="collapsed")

st.markdown("""
<style>
@import url('https://cdn.jsdelivr.net/gh/projectnoonnu/noonfonts_11-01@1.0/NanumSquareAc.woff2');
html, body, [class*="css"] {font-family:'NanumSquareAc',sans-serif!important}
h1,h2,h3,h4,h5,h6{font-weight:700!important}
.stButton>button{font-weight:600!important}
.block-container{padding-left:1rem;padding-right:1rem}
.stColumn>div{padding:0!important}
</style>
""", unsafe_allow_html=True)

# ────────────────── 2. 카카오 API 키 (secrets 기반) ──────────────────
def _get_kakao_key():
    # 1) Streamlit secrets — 로컬: .streamlit/secrets.toml / 배포: Cloud의 Secrets 설정
    try:
        if "KAKAO_API_KEY" in st.secrets:
            return st.secrets["KAKAO_API_KEY"]
    except Exception:
        pass
    # 2) 환경변수 (로컬에서 secrets.toml 없이 실행할 때 대안)
    return os.environ.get("KAKAO_API_KEY", "")

KAKAO_API_KEY = _get_kakao_key()
if not KAKAO_API_KEY:
    st.error("🔑 카카오 API 키가 설정되지 않았습니다.")
    st.markdown("""
**로컬 실행:** 프로젝트 폴더에 `.streamlit/secrets.toml` 파일을 만들고 아래처럼 입력하세요.
```toml
KAKAO_API_KEY = "발급받은_카카오_REST_API_키"
```
**Streamlit Cloud 배포:** 앱 대시보드 → Settings → Secrets 메뉴에 위와 동일한 내용을 붙여넣으세요.
(`.streamlit/secrets.toml`은 반드시 `.gitignore`에 추가해서 깃허브에 올라가지 않게 하세요.)
""")
    st.stop()

# ────────────────── 3. 세션 상태 ──────────────────
keys_defaults = {
    "test_completed": False, "processed": None, "map_obj": None,
    "color_mode": "단일 색상", "marker_color": "#FF4757",
    "color_col": None, "cmap_name": "Reds", "marker_size": 6,
    "data_signature": None, "pasted_df": None, "pasted_source_label": None,
}
for k, v in keys_defaults.items():
    if k not in st.session_state: st.session_state[k] = v

# ────────────────── 4. 함수 ──────────────────
def geocode(addr:str):
    url="https://dapi.kakao.com/v2/local/search/address.json"
    try:
        r=requests.get(url,headers={"Authorization":f"KakaoAK {KAKAO_API_KEY}"},
                       params={"query":addr},timeout=5)
        j=r.json()["documents"]
        if j:
            lon,lat=float(j[0]["x"]),float(j[0]["y"])
            return lat, lon
    except Exception: pass
    return None, None

def detect_sep(raw:bytes):
    txt=raw.decode(errors="ignore"); seps=['\t',',',';','|','^']; best=','
    score=0; lines=txt.split('\n')[:10]
    for s in seps:
        lens=[len(l.split(s)) for l in lines if l.strip()]
        if lens:
            avg=sum(lens)/len(lens); cons=sum(abs(x-avg)<=1 for x in lens)/len(lens)
            sc=avg*cons
            if sc>score and avg>1: best,score=s,sc
    return best

def read_delimited_bytes(raw: bytes):
    """CSV/TXT 바이트를 여러 인코딩으로 시도해 DataFrame으로 변환"""
    sep = detect_sep(raw)
    last_err = None
    for enc in ["utf-8-sig", "cp949", "euc-kr", "utf-16", "utf-8"]:
        try:
            df = pd.read_csv(io.BytesIO(raw), sep=sep, encoding=enc,
                              engine="python", on_bad_lines="skip")
            if df.shape[1] >= 1 and len(df) > 0:
                return df
        except Exception as e:
            last_err = e
            continue
    raise ValueError(f"인코딩/구분자를 인식할 수 없습니다 ({last_err})")

def load_dataframe_from_upload(uploaded_file):
    name = uploaded_file.name.lower()
    raw = uploaded_file.getvalue()
    if name.endswith((".xlsx", ".xls")):
        try:
            return pd.read_excel(io.BytesIO(raw))
        except Exception as e:
            raise ValueError(
                f"엑셀 파일을 읽지 못했습니다: {e}\n"
                "구버전 .xls라면 .xlsx로 다시 저장 후 업로드해보세요."
            )
    return read_delimited_bytes(raw)

def load_dataframe_from_text(text: str, sep_choice: str):
    if sep_choice == "자동 감지":
        sep = detect_sep(text.encode("utf-8"))
    else:
        sep_map = {"쉼표 (,)": ",", "탭": "\t", "세미콜론 (;)": ";", "파이프 (|)": "|"}
        sep = sep_map.get(sep_choice, ",")
    df = pd.read_csv(io.StringIO(text), sep=sep, engine="python", on_bad_lines="skip")
    if df.shape[1] == 0 or len(df) == 0:
        raise ValueError("표로 변환할 데이터가 없습니다. 구분자를 다시 선택해보세요.")
    return df

def address_col(df):
    cands=['주소','address','addr','도로명주소','지번주소','road','소재지','위치','location']
    for c in df.columns:
        if c.lower() in cands: return c
    for c in df.columns:
        if any(k in c.lower() for k in cands): return c
    return None

def val2hex(val,vmin,vmax,cmap):
    if pd.isna(val) or vmin==vmax: return "#808080"
    norm=(val-vmin)/(vmax-vmin); norm=max(0,min(1,norm))
    r,g,b=cm.get_cmap(cmap)(norm)[:3]
    return "#{:02X}{:02X}{:02X}".format(int(r*255),int(g*255),int(b*255))

def build_map(df, addr_c):
    valid_data = df.dropna(subset=['위도','경도'])
    if valid_data.empty:
        return None

    m=folium.Map(location=[valid_data['위도'].mean(),valid_data['경도'].mean()],
                 zoom_start=7, tiles=None, attribution_control=False)
    folium.TileLayer(
        tiles='https://{s}.basemaps.cartocdn.com/dark_nolabels/{z}/{x}/{y}{r}.png',
        attr='&copy;OSM & CARTO', control=False).add_to(m)

    if st.session_state.color_mode=="데이터 기반 색상" and st.session_state.color_col:
        col=st.session_state.color_col
        col_data = valid_data[col].dropna()
        if len(col_data) > 0:
            vmin, vmax = col_data.min(), col_data.max()
        else:
            vmin, vmax = 0, 1
    else:
        col, vmin, vmax = None, None, None

    for _, r in valid_data.iterrows():
        if col and not pd.isna(r[col]):
            c=val2hex(r[col],vmin,vmax,st.session_state.cmap_name)
        else:
            c=st.session_state.marker_color
        folium.CircleMarker(
            [r['위도'],r['경도']],
            radius=st.session_state.marker_size,
            color=c, fillColor=c, fillOpacity=0.9, weight=2,
            popup=folium.Popup(
                f"<b>{str(r[addr_c])[:40]}</b><br>"
                f"위도: {r['위도']:.6f}<br>"
                f"경도: {r['경도']:.6f}",
                max_width=200
            ),
            tooltip=f"{str(r[addr_c])[:25]}..."
        ).add_to(m)
    return m

# ────────────────── 5. UI ──────────────────
st.title("📍 주소 → 위도·경도 변환기")
st.markdown("파일을 업로드하거나 텍스트를 붙여넣으면 주소를 위도/경도로 자동 변환하고 시각화해드립니다! ⸜(๑'ᵕ'๑)⸝ ")

st.markdown("### 📥 데이터 불러오기")
tab_file, tab_paste = st.tabs(["📁 파일 업로드 (CSV·Excel·TXT)", "📋 텍스트 붙여넣기"])

df = None
source_label = None

with tab_file:
    up = st.file_uploader(
        "CSV, Excel(.xlsx/.xls), TXT 파일을 업로드하세요 — 드래그 앤 드롭도 가능합니다",
        type=["csv", "txt", "xlsx", "xls"],
    )
    if up:
        try:
            df = load_dataframe_from_upload(up)
            source_label = up.name
        except Exception as e:
            st.error(f"파일을 읽는 중 오류가 발생했습니다: {e}")
            st.info("파일 첨부가 계속 안 된다면 옆의 '텍스트 붙여넣기' 탭을 이용해보세요.")

with tab_paste:
    st.caption("파일 첨부가 안 될 때, 엑셀/시트에서 표를 복사해 아래에 붙여넣으면 동일하게 처리됩니다.")
    pasted_text = st.text_area(
        "데이터 붙여넣기 (첫 줄은 칼럼명)", height=200,
        placeholder="주소\n서울특별시 강남구 테헤란로 231\n부산광역시 해운대구 センタム중앙로 79"
    )
