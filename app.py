import streamlit as st
import pandas as pd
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


# ────────────────── 1. 페이지 설정 ──────────────────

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
</style>
""", unsafe_allow_html=True)


# ────────────────── 2. 카카오 API 키 ──────────────────

def get_kakao_key():
    try:
        if "KAKAO_API_KEY" in st.secrets:
            return st.secrets["KAKAO_API_KEY"]
    except Exception:
        pass

    return os.environ.get("KAKAO_API_KEY", "")


KAKAO_API_KEY = str(get_kakao_key()).strip()

if st.button("🔧 API 연결 테스트"):
    try:
        r = requests.get(
            "https://dapi.kakao.com/v2/local/search/address.json",
            headers={
                "Authorization": f"KakaoAK {KAKAO_API_KEY}"
            },
            params={
                "query": "서울특별시 중구 세종대로 110"
            },
            timeout=10
        )

        st.write("HTTP 상태 코드:", r.status_code)
        st.json(r.json())

    except Exception as e:
        st.error(str(e))


# ────────────────── 3. 세션 상태 ──────────────────

defaults = {
    "processed": None,
    "data_signature": None,
    "marker_color": "#FF4757",
    "marker_size": 6,
    "color_mode": "단일 색상",
    "cmap_name": "Reds"
}

for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value


# ────────────────── 4. 지오코딩 함수 ──────────────────

def geocode(address, session):

    url = "https://dapi.kakao.com/v2/local/search/address.json"

    try:
        response = session.get(
            url,
            headers={
                "Authorization": f"KakaoAK {KAKAO_API_KEY}"
            },
            params={
                "query": str(address).strip()
            },
            timeout=10
        )

        if response.status_code in [401, 403]:
            return None, None, "API 인증 오류"

        if response.status_code == 429:
            return None, None, "API 호출 한도 초과"

        if response.status_code != 200:
            return None, None, f"API 오류 ({response.status_code})"

        documents = response.json().get("documents", [])

        if documents:
            lat = float(documents[0]["y"])
            lon = float(documents[0]["x"])

            return lat, lon, "성공"

        return None, None, "검색 결과 없음"

    except requests.Timeout:
        return None, None, "응답 시간 초과"

    except requests.RequestException:
        return None, None, "네트워크 오류"

    except Exception:
        return None, None, "변환 오류"


# ────────────────── 5. 데이터 불러오기 ──────────────────

ADDRESS_NAMES = [
    "주소",
    "address",
    "addr",
    "도로명주소",
    "지번주소",
    "소재지",
    "위치",
    "location",
    "road"
]


def address_col(df):

    for col in df.columns:
        if str(col).strip().lower() in ADDRESS_NAMES:
            return col

    for col in df.columns:
        if any(
            name in str(col).lower()
            for name in ADDRESS_NAMES
        ):
            return col

    return None


def detect_sep(text):

    lines = [
        line for line in text.splitlines()
        if line.strip()
    ][:10]

    best_sep = None
    best_score = 0

    for sep in ["\t", ",", ";", "|", "^"]:

        try:
            rows = list(csv.reader(lines, delimiter=sep))
            lengths = [len(row) for row in rows]

            if not lengths:
                continue

            avg = sum(lengths) / len(lengths)

            consistency = sum(
                abs(length - avg) <= 0.25
                for length in lengths
            ) / len(lengths)

            score = avg * consistency

            if avg > 1 and score > best_score:
                best_sep = sep
                best_score = score

        except Exception:
            continue

    return best_sep


def load_text(
    text,
    sep_choice="자동 감지",
    header_mode="자동 인식"
):

    text = text.strip()

    if not text:
        raise ValueError("입력된 데이터가 없습니다.")

    sep_map = {
        "쉼표 (,)": ",",
        "탭": "\t",
        "세미콜론 (;)": ";",
        "파이프 (|)": "|",
        "주소만 입력 (줄바꿈)": None
    }

    if sep_choice == "자동 감지":
        sep = detect_sep(text)
    else:
        sep = sep_map.get(sep_choice)

    # 주소만 직접 붙여넣는 경우
    if sep is None:

        lines = [
            line.strip()
            for line in text.splitlines()
            if line.strip()
        ]

        if header_mode == "첫 줄이 칼럼명":
            lines = lines[1:]

        elif header_mode == "자동 인식":
            if lines[0].lower().replace(" ", "") in ADDRESS_NAMES:
                lines = lines[1:]

        if not lines:
            raise ValueError("주소 데이터가 없습니다.")

        return pd.DataFrame({"주소": lines})

    # 여러 칼럼으로 구성된 표
    header = None if header_mode == "칼럼명 없음" else 0

    df = pd.read_csv(
        io.StringIO(text),
        sep=sep,
        header=header,
        engine="python",
        dtype=str
    )

    if header is None:
        df.columns = [
            f"칼럼_{i + 1}"
            for i in range(len(df.columns))
        ]

    if df.empty:
        raise ValueError("변환할 데이터가 없습니다.")

    return df


def load_file(uploaded_file):

    name = uploaded_file.name.lower()
    raw = uploaded_file.getvalue()

    if name.endswith((".xlsx", ".xls")):
        return pd.read_excel(io.BytesIO(raw))

    last_error = None

    for encoding in [
        "utf-8-sig",
        "cp949",
        "euc-kr",
        "utf-16",
        "utf-8"
    ]:

        try:
            text = raw.decode(encoding)
            return load_text(text)

        except Exception as e:
            last_error = e

    raise ValueError(f"파일 인식 실패: {last_error}")


# ────────────────── 6. 지도 함수 ──────────────────

def val2hex(value, vmin, vmax, cmap):

    if pd.isna(value):
        return "#808080"

    if vmin == vmax:
        norm = 0.5
    else:
        norm = (value - vmin) / (vmax - vmin)

    norm = max(0, min(1, norm))

    r, g, b = cm.get_cmap(cmap)(norm)[:3]

    return "#{:02X}{:02X}{:02X}".format(
        int(r * 255),
        int(g * 255),
        int(b * 255)
    )


def build_map(df, addr_c, color_col=None):

    valid = df.dropna(
        subset=["위도", "경도"]
    ).copy()

    if valid.empty:
        return None

    m = folium.Map(
        location=[
            valid["위도"].mean(),
            valid["경도"].mean()
        ],
        zoom_start=7,
        tiles=None
    )

    folium.TileLayer(
        tiles="https://{s}.basemaps.cartocdn.com/dark_nolabels/{z}/{x}/{y}{r}.png",
        attr="&copy; OpenStreetMap & CARTO",
        name="Dark Map",
        control=False
    ).add_to(m)

    if color_col:

        valid["_color_value"] = pd.to_numeric(
            valid[color_col],
            errors="coerce"
        )

        values = valid["_color_value"].dropna()

        vmin = values.min() if not values.empty else 0
        vmax = values.max() if not values.empty else 1

    for _, row in valid.iterrows():

        if color_col:
            color = val2hex(
                row["_color_value"],
                vmin,
                vmax,
                st.session_state.cmap_name
            )
        else:
            color = st.session_state.marker_color

        safe_address = escape(str(row[addr_c]))

        folium.CircleMarker(
            location=[row["위도"], row["경도"]],
            radius=st.session_state.marker_size,
            color=color,
            fill=True,
            fill_color=color,
            fill_opacity=0.9,
            weight=2,
            popup=folium.Popup(
                f"<b>{safe_address}</b><br>"
                f"위도: {row['위도']:.6f}<br>"
                f"경도: {row['경도']:.6f}",
                max_width=300
            ),
            tooltip=safe_address
        ).add_to(m)

    bounds = valid[["위도", "경도"]].values.tolist()

    m.fit_bounds(
        bounds,
        padding=(30, 30),
        max_zoom=15
    )

    return m


# ────────────────── 7. 메인 화면 ──────────────────

st.title("📍 주소 → 위도·경도 변환기")

st.markdown(
    "파일을 업로드하거나 텍스트를 붙여넣으면 "
    "주소를 위도/경도로 자동 변환하고 시각화해드립니다! "
    "⸜(๑'ᵕ'๑)⸝"
)

st.markdown("### 📥 데이터 불러오기")

tab_file, tab_paste = st.tabs([
    "📁 파일 업로드 (CSV·Excel·TXT)",
    "📋 텍스트 붙여넣기"
])

file_df = None
pasted_df = None
file_name = None


# ────────────────── 8. 파일 업로드 ──────────────────

with tab_file:

    uploaded_file = st.file_uploader(
        "파일을 업로드하거나 드래그 앤 드롭하세요.",
        type=["csv", "txt", "xlsx", "xls"]
    )

    if uploaded_file is not None:

        try:
            file_df = load_file(uploaded_file)
            file_name = uploaded_file.name

            st.success(
                f"파일 인식 완료 · {len(file_df):,}개 행"
            )

        except Exception as e:
            st.error(f"파일을 읽지 못했습니다: {e}")


# ────────────────── 9. 텍스트 붙여넣기 ──────────────────

with tab_paste:

    st.caption(
        "엑셀에서 표를 복사하거나 주소 목록을 그대로 붙여넣으세요."
    )

    pasted_text = st.text_area(
        "데이터 붙여넣기",
        height=220,
        placeholder=(
            "서울특별시 강남구 테헤란로 231\n"
            "부산광역시 해운대구 센텀중앙로 79\n"
            "대구광역시 중구 공평로 88"
        )
    )

    p1, p2 = st.columns(2)

    with p1:

        sep_choice = st.selectbox(
            "구분자",
            [
                "자동 감지",
                "쉼표 (,)",
                "탭",
                "세미콜론 (;)",
                "파이프 (|)",
                "주소만 입력 (줄바꿈)"
            ]
        )

    with p2:

        header_mode = st.selectbox(
            "칼럼명 설정",
            [
                "자동 인식",
                "첫 줄이 칼럼명",
                "칼럼명 없음"
            ]
        )

    if pasted_text.strip():

        try:
            pasted_df = load_text(
                pasted_text,
                sep_choice,
                header_mode
            )

            st.success(
                f"텍스트 인식 완료 · {len(pasted_df):,}개 행"
            )

        except Exception as e:
            st.error(f"텍스트 인식 오류: {e}")


# ────────────────── 10. 데이터 소스 선택 ──────────────────

df = None
source_label = None

if file_df is not None and pasted_df is not None:

    source = st.radio(
        "사용할 데이터",
        ["업로드 파일", "붙여넣은 텍스트"],
        horizontal=True
    )

    if source == "업로드 파일":
        df = file_df
        source_label = file_name
    else:
        df = pasted_df
        source_label = "붙여넣은 텍스트"

elif file_df is not None:
    df = file_df
    source_label = file_name

elif pasted_df is not None:
    df = pasted_df
    source_label = "붙여넣은 텍스트"


# ────────────────── 11. 데이터 미리보기 ──────────────────

if df is not None and not df.empty:

    df = df.copy()
    df.columns = df.columns.astype(str)

    st.divider()
    st.markdown("### 📋 데이터 미리보기")

    st.caption(
        f"{source_label} · 총 {len(df):,}개 행"
    )

    st.dataframe(
        df.head(20),
        use_container_width=True,
        hide_index=True
    )

    detected_col = address_col(df)

    addr_c = st.selectbox(
        "주소 칼럼 선택",
        options=list(df.columns),
        index=(
            list(df.columns).index(detected_col)
            if detected_col in df.columns
            else 0
        )
    )

    signature = hashlib.sha256(
        (df.to_csv(index=False) + addr_c).encode("utf-8")
    ).hexdigest()

    if st.session_state.data_signature != signature:

        st.session_state.data_signature = signature
        st.session_state.processed = None


    # ────────────────── 12. 지오코딩 실행 ──────────────────

    st.divider()
    st.markdown("### 🚀 지오코딩 실행")

    st.caption(
        f"변환 대상: {len(df):,}개 주소"
    )

    if st.button(
        "📍 지오코딩 실행",
        type="primary",
        use_container_width=True
    ):

        result = df.copy()

        total = len(result)

        progress = st.progress(0)
        status = st.empty()
        current = st.empty()

        latitude = []
        longitude = []
        statuses = []

        cache = {}
        fatal_error = None

        with requests.Session() as session:

            for i, address in enumerate(result[addr_c]):

                if fatal_error:

                    lat, lon, reason = (
                        None,
                        None,
                        f"미처리: {fatal_error}"
                    )

                elif pd.isna(address) or not str(address).strip():

                    lat, lon, reason = (
                        None,
                        None,
                        "주소 없음"
                    )

                else:

                    address = str(address).strip()

                    if address not in cache:

                        cache[address] = geocode(
                            address,
                            session
                        )

                        time.sleep(0.03)

                    lat, lon, reason = cache[address]

                    if reason in [
                        "API 인증 오류",
                        "API 호출 한도 초과"
                    ]:
                        fatal_error = reason

                latitude.append(lat)
                longitude.append(lon)
                statuses.append(reason)

                progress.progress((i + 1) / total)

                status.markdown(
                    f"**변환 중... {i + 1:,} / {total:,} "
                    f"({(i + 1) / total * 100:.0f}%)**"
                )

                current.caption(f"처리 중: {address}")

        result["위도"] = latitude
        result["경도"] = longitude
        result["변환상태"] = statuses

        st.session_state.processed = result

        status.empty()
        current.empty()

        if fatal_error:
            st.error(f"지오코딩 중단: {fatal_error}")
        else:
            st.success("✅ 지오코딩이 완료되었습니다!")


    # ────────────────── 13. 결과 출력 ──────────────────

    if st.session_state.processed is not None:

        result = st.session_state.processed

        total = len(result)

        success = int(
            (result["변환상태"] == "성공").sum()
        )

        failed = total - success
        success_rate = success / total * 100

        st.divider()
        st.markdown("### 📊 변환 결과")

        c1, c2, c3, c4 = st.columns(4)

        c1.metric("전체 주소", f"{total:,}")
        c2.metric("변환 성공", f"{success:,}")
        c3.metric("변환 실패", f"{failed:,}")
        c4.metric("성공률", f"{success_rate:.1f}%")

        result_filter = st.radio(
            "결과 필터",
            ["전체", "성공", "실패"],
            horizontal=True
        )

        if result_filter == "성공":

            display_df = result[
                result["변환상태"] == "성공"
            ]

        elif result_filter == "실패":

            display_df = result[
                result["변환상태"] != "성공"
            ]

        else:
            display_df = result

        st.dataframe(
            display_df,
            use_container_width=True,
            hide_index=True
        )


        # ────────────────── 14. 다운로드 ──────────────────

        st.markdown("### 📥 결과 다운로드")

        d1, d2 = st.columns(2)

        with d1:

            st.download_button(
                label="전체 결과 CSV 다운로드",
                data=result.to_csv(
                    index=False
                ).encode("utf-8-sig"),
                file_name="geocoding_result.csv",
                mime="text/csv",
                use_container_width=True
            )

        with d2:

            success_df = result[
                result["변환상태"] == "성공"
            ]

            st.download_button(
                label="성공 데이터만 CSV 다운로드",
                data=success_df.to_csv(
                    index=False
                ).encode("utf-8-sig"),
                file_name="geocoding_success.csv",
                mime="text/csv",
                disabled=success == 0,
                use_container_width=True
            )

        st.caption(
            "QGIS 설정: EPSG:4326 (WGS 84) · "
            "X 필드 = 경도 · Y 필드 = 위도"
        )


        # ────────────────── 15. 지도 시각화 ──────────────────

        if success > 0:

            st.divider()
            st.markdown("### 🗺️ 지도 시각화")

            with st.expander(
                "🎨 시각화 설정",
                expanded=True
            ):

                m1, m2 = st.columns(2)

                with m1:

                    color_mode = st.radio(
                        "색상 모드",
                        ["단일 색상", "데이터 기반 색상"],
                        key="color_mode",
                        horizontal=True
                    )

                with m2:

                    st.slider(
                        "마커 크기",
                        min_value=2,
                        max_value=20,
                        key="marker_size"
                    )

                color_col = None

                if color_mode == "단일 색상":

                    st.color_picker(
                        "마커 색상",
                        key="marker_color"
                    )

                else:

                    numeric_cols = []

                    for col in result.columns:

                        if col in [
                            "위도",
                            "경도",
                            "변환상태",
                            addr_c
                        ]:
                            continue

                        numeric = pd.to_numeric(
                            result[col],
                            errors="coerce"
                        )

                        if numeric.notna().any():
                            numeric_cols.append(col)

                    if numeric_cols:

                        color_col = st.selectbox(
                            "색상 기준 칼럼",
                            numeric_cols
                        )

                        st.selectbox(
                            "컬러맵",
                            [
                                "Reds",
                                "Blues",
                                "Greens",
                                "Oranges",
                                "Purples",
                                "Viridis",
                                "Plasma",
                                "Inferno",
                                "Magma",
                                "YlOrRd"
                            ],
                            key="cmap_name"
                        )

                    else:

                        st.info(
                            "색상 기준으로 사용할 숫자 칼럼이 없습니다."
                        )

            map_obj = build_map(
                result,
                addr_c,
                color_col
            )

            if map_obj is not None:

                st_folium(
                    map_obj,
                    height=600,
                    use_container_width=True,
                    returned_objects=[]
                )

        else:

            st.warning(
                "변환에 성공한 주소가 없습니다. "
                "API 키와 변환상태를 확인해주세요."
            )

else:

    st.info(
        "파일을 업로드하거나 주소를 붙여넣으면 "
        "지오코딩 실행 버튼이 표시됩니다."
    )
