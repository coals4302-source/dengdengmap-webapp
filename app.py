import streamlit as st
import streamlit.components.v1 as components
import difflib
import json
import os
import re
import html
import time
import urllib.parse
from pathlib import Path
from datetime import datetime, timedelta
import requests
from dotenv import load_dotenv
from streamlit_geolocation import streamlit_geolocation

import kto_pet_api as api
import pet_places as pp

BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / ".env", override=True)

def _get_secret(key: str, default: str = "") -> str:
    try:
        return st.secrets[key]
    except Exception:
        return os.environ.get(key, default)

KAKAO_JS_KEY      = _get_secret("KAKAO_JS_KEY")
KMA_API_KEY       = _get_secret("KMA_API_KEY")
DATA_API_KEY      = _get_secret("DATA_API_KEY")  # 반려동물 동반여행 OpenAPI(KorPetTourService2) 인증키
OPENROUTER_API_KEY = _get_secret("OPENROUTER_API_KEY")
# 순서대로 시도할 모델. OPENROUTER_MODEL(쉼표로 여러 개 가능)을 먼저, 그다음 아래 무료 모델을 이어서 쓴다.
_DEFAULT_AI_MODELS = [
    "nvidia/nemotron-3-super-120b-a12b:free",
    "poolside/laguna-s-2.1:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
]
_user_models = [m.strip() for m in str(_get_secret("OPENROUTER_MODEL", "")).split(",") if m.strip()]
OPENROUTER_MODELS = _user_models + [m for m in _DEFAULT_AI_MODELS if m not in _user_models]
GEMINI_API_KEY = _get_secret("GEMINI_API_KEY")
GEMINI_MODELS = [
    m.strip() for m in str(_get_secret("GEMINI_MODEL", "gemini-3.5-flash-lite,gemini-3.1-flash-lite")).split(",")
    if m.strip()
]
AI_AVAILABLE = bool(GEMINI_API_KEY or OPENROUTER_API_KEY)
AI_TIME_BUDGET_SEC = 70   # 이 시간 안에 성공 못 하면 규칙 기반 추천으로 전환
SUPABASE_URL      = _get_secret("SUPABASE_URL")
SUPABASE_ANON_KEY = _get_secret("SUPABASE_ANON_KEY")


_SECRET_IN_URL = re.compile(r"(servicekey|apikey|key)=[^&\s]+", re.IGNORECASE)


def _log_err(where: str, err) -> None:
    """오류 원문은 화면에 노출하지 않고 서버 로그에만 남긴다 (요청 URL의 인증키는 가린다)."""
    masked = _SECRET_IN_URL.sub(r"\1=***", str(err))
    print("[" + where + "] " + masked, flush=True)

st.set_page_config(page_title="🐾 댕댕맵", page_icon="🐾", layout="wide")

# ── 파스텔 테마 CSS ────────────────────────────────────────────────
st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Nunito:wght@400;600;700;800&display=swap');
html, body, [class*="css"] { font-family: 'Nunito', 'Malgun Gothic', sans-serif !important; }
[data-testid="stAppViewContainer"] > .main {
    background: linear-gradient(135deg, #FFF0F5 0%, #F8F0FF 50%, #F0F8FF 100%);
}
[data-testid="stSidebar"] > div:first-child {
    background: linear-gradient(180deg, #FFE8F2 0%, #EDE8FF 55%, #E8F2FF 100%);
}
[data-testid="metric-container"] {
    background: white !important;
    border-radius: 18px !important;
    border: 2px solid #FFD6E7 !important;
    box-shadow: 0 4px 16px rgba(255,143,171,0.18) !important;
}
[data-testid="stMetricLabel"] p { color: #C06080 !important; font-weight: 700 !important; font-size:0.85rem !important; }
[data-testid="stMetricValue"]   { color: #7B4F8A !important; font-weight: 800 !important; }
.stButton > button {
    border-radius: 22px !important; border: none !important;
    font-weight: 700 !important; font-size: 0.93rem !important;
    transition: transform 0.15s, box-shadow 0.15s !important;
}
.stButton > button:hover { transform: scale(1.04) !important; box-shadow: 0 6px 20px rgba(255,100,150,0.28) !important; }
.stButton > button[kind="primary"] {
    background: linear-gradient(135deg, #FF8FAB 0%, #C084D4 100%) !important;
    color: white !important; box-shadow: 0 4px 15px rgba(255,100,150,0.30) !important;
}
.stButton > button[kind="secondary"] { background: #F0EAF8 !important; color: #8B6BB8 !important; }
[data-testid="stExpander"] { border-radius: 14px !important; border: 2px solid #E8D5F5 !important; background: white !important; }
hr { border-color: #FFD6E7 !important; border-width: 1.5px !important; }
[data-testid="stVerticalBlockBorderWrapper"] {
    border-radius: 18px !important; border: 2px solid #FFE0ED !important; background: white !important;
}
[data-testid="stSidebar"] h1, [data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3 { color: #C06080 !important; }
.stAlert { border-radius: 12px !important; }
iframe[src*="streamlit_geolocation"] {
    width: 32px !important;
    height: 30px !important;
}
/* 추천 카드: 같은 행의 카드 높이를 맞추고, 링크 줄을 카드 하단에 정렬 */
.st-key-dd_course_cards [data-testid="stColumn"] > [data-testid="stVerticalBlock"] { height: 100%; }
.st-key-dd_course_cards [data-testid="stElementContainer"]:has(.dd-card),
.st-key-dd_course_cards [data-testid="stElementContainer"]:has(.dd-card) [data-testid="stMarkdown"],
.st-key-dd_course_cards [data-testid="stElementContainer"]:has(.dd-card) [data-testid="stMarkdown"] > div,
.st-key-dd_course_cards [data-testid="stElementContainer"]:has(.dd-card) [data-testid="stMarkdownContainer"] {
    flex: 1 1 auto; display: flex; flex-direction: column; align-items: stretch;
}
.dd-card { flex: 1 1 auto; display: flex; flex-direction: column; align-items: flex-start;
           word-break: keep-all; overflow-wrap: break-word; }
.dd-card > * { max-width: 100%; }
.dd-card .dd-clamp { display: -webkit-box; -webkit-box-orient: vertical; overflow: hidden; }
</style>""", unsafe_allow_html=True)

# ── 상수 ────────────────────────────────────────────────────────────
SIZE_COMPAT   = pp.SIZE_COMPAT
SIZE_COLORS   = pp.SIZE_COLORS
CAT_COLORS    = pp.CAT_COLORS
COURSE_ORDER  = pp.COURSE_ORDER
CONTENT_TYPES = pp.CONTENT_TYPES
ACCOMPANY_SCOPE_LABELS = pp.ACCOMPANY_SCOPE_LABELS
SIZE_ICONS = {
    "전체 (필터 없음)":   "🐾 전체",
    "소형견 (10kg 미만)": "🐩 소형",
    "중형견 (25kg 미만)": "🐕 중형",
    "대형견":            "🦮 대형",
}
CARD_STYLES  = [
    {"bg": "#FFF0F5", "border": "#FFB7C5", "num": "①"},
    {"bg": "#F0FFF8", "border": "#A8D5BA", "num": "②"},
    {"bg": "#F5F0FF", "border": "#C7CEEA", "num": "③"},
    {"bg": "#FFF8F0", "border": "#FFDAC1", "num": "④"},
]
# 식품위생법 시행규칙(2026.3.1 시행)상 반려동물 동반출입 위생기준 적용 대상 업종.
# 공공데이터의 "동반 가능" 표시가 이 기준 통과를 보증하지 않으므로 주의 배지를 띄운다.
FOOD_LAW_CATS = {"음식점", "카페", "애견카페"}

# 법정동 시도명(전체) → 기상청 조회용 축약형 (REGION_GRID 키와 일치)
PROV_SHORTEN = {
    "서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구",
    "인천광역시": "인천", "광주광역시": "광주", "대전광역시": "대전",
    "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기",
    "강원특별자치도": "강원", "강원도": "강원",
    "충청북도": "충북", "충청남도": "충남",
    "전북특별자치도": "전북", "전라북도": "전북",
    "전라남도": "전남", "경상북도": "경북",
    "경상남도": "경남", "제주특별자치도": "제주",
}

# ── 기상청 격자 좌표 (시도 대표점) ────────────────────────────────────
REGION_GRID = {
    "서울": (60, 127), "부산": (98, 76),  "대구": (89, 90),
    "인천": (55, 124), "광주": (58, 74),  "대전": (67, 100),
    "울산": (102, 84), "세종": (66, 103), "경기": (60, 121),
    "강원": (73, 134), "충북": (69, 107), "충남": (68, 100),
    "전북": (63, 89),  "전남": (51, 67),  "경북": (87, 106),
    "경남": (91, 77),  "제주": (52, 38),
}
SKY_LABEL = {"1": "맑음", "3": "구름많음", "4": "흐림"}
PTY_LABEL = {"0": "없음", "1": "비", "2": "비/눈", "3": "눈", "4": "소나기"}
SKY_ICON  = {"1": "☀️", "3": "⛅", "4": "☁️"}
PTY_ICON  = {"0": "", "1": "🌧️", "2": "🌨️", "3": "❄️", "4": "🌦️"}

@st.cache_data(ttl=1800, show_spinner=False)
def get_weather(nx: int, ny: int) -> dict | None:
    now = datetime.now()
    if now.minute < 30:
        now -= timedelta(hours=1)
    base_date = now.strftime("%Y%m%d")
    base_time = now.strftime("%H") + "30"
    try:
        resp = requests.get(
            "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getUltraSrtFcst",
            params={
                "serviceKey": KMA_API_KEY,
                "pageNo": 1, "numOfRows": 60,
                "dataType": "JSON",
                "base_date": base_date, "base_time": base_time,
                "nx": nx, "ny": ny,
            },
            timeout=10,
        )
        resp.raise_for_status()
        body = resp.json().get("response", {})
        result_code = body.get("header", {}).get("resultCode", "00")
        if result_code != "00":
            result_msg = body.get("header", {}).get("resultMsg", "알 수 없는 오류")
            _log_err("weather", f"[{result_code}] {result_msg}")
            return None
        items = body["body"]["items"]["item"]
    except Exception as e:
        _log_err("weather", e)
        return None
    result = {}
    for item in items:
        cat, val = item["category"], item["fcstValue"]
        if cat not in result:
            result[cat] = val
    return result

def get_walk_suitability(weather: dict) -> tuple[str, str]:
    pty = weather.get("PTY", "0")
    tmp = float(weather.get("T1H", 20))
    wsd = float(weather.get("WSD", 0))
    if pty != "0":
        return "⛔ 산책 비추천", "#EF4444"
    if tmp <= 0 or tmp >= 33:
        return "⚠️ 온도 주의", "#F97316"
    if wsd >= 9:
        return "⚠️ 강풍 주의", "#F97316"
    if tmp >= 28:
        return "⚠️ 더위 주의", "#F97316"
    return "✅ 산책하기 좋아요", "#10B981"

# ── 카카오맵 HTML (클러스터링 + 범례 + 코스 마커 + 운영시간/홈페이지) ──
def build_map_html(places: list[dict], key: str, course_places: list[dict] = None) -> str:
    places_js = json.dumps(places,          ensure_ascii=False)
    course_js = json.dumps(course_places or [], ensure_ascii=False)
    cat_js    = json.dumps(CAT_COLORS,      ensure_ascii=False)
    size_js   = json.dumps(SIZE_COLORS,     ensure_ascii=False)
    # 카카오 SDK 로더는 자기 자신의 <script src="..."> 쿼리스트링(appkey/autoload)을
    # document 안에서 스스로 찾아 읽는 방식이라, 서버에서 미리 fetch해 <script> 태그로
    # 인라인하면 src가 없어 appkey를 못 읽고 조용히 깨진다(=LatLng 등 정의 안 됨).
    # 반드시 src가 있는 일반 <script> 태그로 로드해야 한다.
    #
    # 또한 로더는 실제 지도 라이브러리(main/*.js)를 불러올 때 자신이 실행 중인
    # document의 location.protocol을 보고 http/https를 스스로 결정하는데,
    # Streamlit components.html은 srcdoc iframe으로 렌더링되어 그 안에서는
    # location이 페이지의 실제 https가 아니라 about:srcdoc으로 보여, 로더가
    # http://로 라이브러리를 요청하다가 HTTPS 페이지의 mixed-content 차단에
    # 걸려 kakao.maps.LatLng 등이 끝내 정의되지 않는 문제가 있었다. 로더가
    # <head>에 스크립트를 주입하는 지점(appendChild/document.write)을 가로채
    # http:// 를 https:// 로 강제 교정해서 우회한다.
    https_shim = """
    <script>
    (function(){
      var head = document.head;
      var origAppend = head.appendChild.bind(head);
      head.appendChild = function(node){
        try {
          if (node && node.tagName === 'SCRIPT' && node.src && node.src.indexOf('http://') === 0) {
            node.src = node.src.replace('http://', 'https://');
          }
        } catch(e) {}
        return origAppend(node);
      };
      var origWrite = document.write.bind(document);
      document.write = function(html){
        if (typeof html === 'string') { html = html.replace(/http:\\/\\//g, 'https://'); }
        return origWrite(html);
      };
    })();
    </script>
    """
    sdk_loader = (
        https_shim +
        '<script src="https://dapi.kakao.com/v2/maps/sdk.js?'
        f'appkey={urllib.parse.quote(key)}&autoload=false" '
        'onload="initKakaoMap()" onerror="handleKakaoMapLoadError()"></script>'
    )

    if course_places:
        legend_html = (
            '<span style="display:inline-flex;align-items:center;margin:2px 10px 2px 0;font-size:11px;color:#7B4F8A;font-weight:700">'
            '<span style="width:16px;height:16px;border-radius:50%;background:linear-gradient(135deg,#FFB7C5,#C7CEEA);'
            'display:inline-block;margin-right:5px;flex-shrink:0;border:2px solid rgba(255,255,255,0.95);'
            'box-shadow:0 2px 8px rgba(192,132,212,0.22)"></span>추천 장소</span>'
            '<span style="display:inline-flex;align-items:center;margin:2px 10px 2px 0;font-size:11px;color:#4C6FAE;font-weight:700">'
            '<span style="width:10px;height:14px;border-radius:8px 8px 8px 2px;background:#4C86E8;'
            'display:inline-block;margin-right:5px;flex-shrink:0;border:2px solid white;'
            'box-shadow:0 2px 7px rgba(76,134,232,0.28);transform:rotate(-45deg)"></span>전체 장소</span>'
        )
    else:
        legend_items = [
            ("시도별 그룹 마커", "linear-gradient(135deg,#FFD6E7,#E9D5FF)", "12px"),
            ("소규모", "#FFD6E7", "10px"),
            ("중규모", "#E9D5FF", "12px"),
            ("대규모", "#C084D4", "14px"),
        ]
        legend_html = "".join(
            f'<span style="display:inline-flex;align-items:center;margin:2px 10px 2px 0;font-size:11px;color:#7B4F8A;font-weight:700">'
            f'<span style="width:{size};height:{size};border-radius:50%;background:{bg};'
            f'display:inline-block;margin-right:5px;flex-shrink:0;border:2px solid rgba(255,255,255,0.95);'
            f'box-shadow:0 2px 8px rgba(192,132,212,0.22)"></span>{label}</span>'
            for label, bg, size in legend_items
        )

    return f"""<!DOCTYPE html><html><head>
<meta charset="utf-8">
<style>
  body{{margin:0;padding:0;font-family:'Malgun Gothic',sans-serif;background:transparent}}
  #map{{width:100%;height:520px}}
  .legend{{
    position:absolute;bottom:24px;left:10px;
    background:rgba(255,255,255,0.95);
    padding:8px 12px;border-radius:12px;z-index:5;
    box-shadow:0 2px 12px rgba(180,100,140,0.18);
    display:flex;flex-wrap:wrap;max-width:calc(100% - 24px)
  }}
  .iw{{padding:12px;min-width:190px;max-width:240px;font-family:'Malgun Gothic',sans-serif}}
  .iw-title{{font-size:14px;font-weight:700;color:#222;margin-bottom:5px}}
  .iw-addr{{font-size:11px;color:#888;margin-bottom:7px;line-height:1.5}}
  .tag{{display:inline-block;padding:2px 8px;border-radius:10px;font-size:11px;margin-right:3px;margin-bottom:3px;color:#fff}}
  .iw-row{{font-size:11px;color:#666;margin-top:4px;line-height:1.5}}
  .iw-row a{{color:#8B5CF6;text-decoration:none}}
  .cp-wrap{{
    position:relative;display:flex;flex-direction:column;align-items:center;
    transform:translateY(-10px);cursor:pointer;user-select:none
  }}
  .cp{{
    width:46px;height:46px;border-radius:50%;
    background:radial-gradient(circle at 35% 28%,var(--cp-light),var(--cp-main) 52%,var(--cp-deep) 92%);
    color:var(--cp-text);font-weight:900;font-size:22px;
    display:flex;align-items:center;justify-content:center;
    border:3px solid rgba(255,255,255,0.96);
    box-shadow:0 10px 24px rgba(180,100,140,0.22),0 0 0 7px rgba(255,255,255,0.55)
  }}
  .cp-label{{
    margin-top:5px;max-width:116px;padding:4px 8px;border-radius:999px;
    background:rgba(255,255,255,0.94);color:var(--cp-text);
    font-size:11px;font-weight:800;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
    box-shadow:0 3px 10px rgba(180,100,140,0.16);
    border:1px solid var(--cp-deep)
  }}
  .prov-wrap{{
    position:relative;display:flex;flex-direction:column;align-items:center;
    transform:translateY(-8px);cursor:pointer;user-select:none
  }}
  .prov-bubble{{
    min-width:44px;height:44px;padding:0 10px;border-radius:999px;
    background:linear-gradient(135deg,#FFD6E7 0%,#E9D5FF 100%);
    color:#7B4F8A;font-size:15px;font-weight:900;
    display:flex;align-items:center;justify-content:center;
    border:3px solid rgba(255,255,255,0.96);
    box-shadow:0 8px 22px rgba(192,132,212,0.28),0 2px 8px rgba(255,143,171,0.2)
  }}
  .prov-label{{
    margin-top:5px;padding:3px 8px;border-radius:999px;
    background:rgba(255,255,255,0.92);color:#8B5CF6;
    font-size:11px;font-weight:800;white-space:nowrap;
    box-shadow:0 2px 8px rgba(180,100,140,0.16)
  }}
  .list-group{{
    min-width:24px;height:24px;padding:0 6px;border-radius:999px;
    background:#4C86E8;color:white;font-size:11px;font-weight:900;
    display:flex;align-items:center;justify-content:center;
    border:2px solid white;box-shadow:0 4px 12px rgba(76,134,232,0.28)
  }}
  .list-group-label{{
    margin-top:3px;padding:2px 6px;border-radius:999px;
    background:rgba(255,255,255,0.9);color:#4C6FAE;
    font-size:10px;font-weight:800;white-space:nowrap;
    box-shadow:0 2px 8px rgba(76,134,232,0.15)
  }}
  .mw{{position:relative;width:100%;height:520px}}
  .map-error{{
    position:absolute;inset:0;display:none;align-items:center;justify-content:center;
    text-align:center;color:#7B4F8A;background:#FFF7FB;border:2px dashed #FFD6E7;
    border-radius:16px;font-size:14px;font-weight:700;line-height:1.6;padding:24px
  }}
</style>
</head><body>
<div class="mw">
  <div id="map"></div>
  <div id="map-error" class="map-error"></div>
  <div class="legend">{legend_html}</div>
</div>
<script>
(function(){{
  function showMapError(message){{
    var err=document.getElementById('map-error');
    if(err){{
      err.style.display='flex';
      err.innerHTML=message;
    }}
  }}

  window.handleKakaoMapLoadError=function(){{
    showMapError('카카오 지도 SDK를 불러오지 못했습니다.<br>JavaScript 키와 도메인 등록을 확인해 주세요.');
  }};

  window.initKakaoMap=function(){{
    try{{
      if(!window.kakao||!kakao.maps){{
        throw new Error('Kakao Maps SDK is not available.');
      }}

      kakao.maps.load(function(){{
        var map=new kakao.maps.Map(document.getElementById('map'),{{center:new kakao.maps.LatLng(35.9,127.8),level:13}});
        var iw=new kakao.maps.InfoWindow({{zIndex:1}});
        var C={cat_js};
        var S={size_js};
        var places={places_js};
        var markers=[];
        var markerItems=[];
        var smallBlueMarkerSvg='<svg xmlns="http://www.w3.org/2000/svg" width="18" height="24" viewBox="0 0 18 24"><path d="M9 23s7-7.1 7-14A7 7 0 1 0 2 9c0 6.9 7 14 7 14z" fill="#4C86E8" stroke="white" stroke-width="2"/><circle cx="9" cy="9" r="3" fill="white" opacity=".95"/></svg>';
        var smallBlueMarkerImage=new kakao.maps.MarkerImage(
          'data:image/svg+xml;charset=UTF-8,'+encodeURIComponent(smallBlueMarkerSvg),
          new kakao.maps.Size(18,24),
          {{offset:new kakao.maps.Point(9,24)}}
        );
        places.forEach(function(p){{
          if(!p.mapy||!p.mapx)return;
          var pos=new kakao.maps.LatLng(p.mapy,p.mapx);
          var m=new kakao.maps.Marker({{position:pos,title:p.title}});
          m.setImage(smallBlueMarkerImage);
          var cc=C[p.content_type_name]||'#6B7280';
          var sc=S[p.dog_size_category]||'#9CA3AF';
          var html='<div class="iw">'
            +'<div class="iw-title">'+p.title+'</div>'
            +'<div class="iw-addr">'+(p.addr1||'')+'</div>'
            +'<div>'
            +'<span class="tag" style="background:'+cc+'">'+p.content_type_name+'</span>'
            +'<span class="tag" style="background:'+sc+'">'+p.dog_size_category+'</span>'
            +'</div>'
            +(p.acmpyTypeCd&&p.acmpyTypeCd!=='정보없음'?'<div class="iw-row">🐾 '+p.acmpyTypeCd+'</div>':'')
            +(p.opertime&&p.opertime!=='정보없음'?'<div class="iw-row">🕐 '+p.opertime+'</div>':'')
            +(p.tel&&p.tel!=='정보없음'?'<div class="iw-row">📞 '+p.tel+'</div>':'')
            +(p.homepage&&p.homepage!=='정보없음'?'<div class="iw-row"><a href="'+p.homepage+'" target="_blank">🔗 홈페이지</a></div>':'')
            +'<div class="iw-row"><a href="https://map.kakao.com/link/map/'+encodeURIComponent(p.title)+','+p.mapy+','+p.mapx+'" target="_blank">🗺️ 카카오맵에서 보기</a></div>'
            +'</div>';
          kakao.maps.event.addListener(m,'click',(function(mk,c){{return function(){{iw.setContent(c);iw.open(map,mk);}};}})(m,html));
          markers.push(m);
          markerItems.push({{marker:m,province:p.province||'정보없음',gu:p.gu_name||'정보없음',position:pos}});
        }});
        var listOverlays=[];
        function clearListOverlays(){{
          listOverlays.forEach(function(o){{o.setMap(null);}});
          listOverlays=[];
        }}
        function showListMarkers(selectedProvince, fitToBounds){{
          var bounds=new kakao.maps.LatLngBounds();
          var shown=0;
          var singlePos=null;
          var selected=[];
          clearListOverlays();
          markerItems.forEach(function(item){{item.marker.setMap(null);}});
          markerItems.forEach(function(item){{
            var visible=!selectedProvince||item.province===selectedProvince;
            if(visible){{
              selected.push(item);
              bounds.extend(item.position);
              singlePos=item.position;
              shown++;
            }}
          }});
          if(selected.length<=180){{
            selected.forEach(function(item){{item.marker.setMap(map);}});
          }}else{{
            var groups={{}};
            selected.forEach(function(item){{
              var name=item.gu&&item.gu!=='정보없음'?item.gu:item.province;
              if(!groups[name]){{groups[name]={{count:0,lat:0,lng:0}};}}
              groups[name].count++;
              groups[name].lat+=item.position.getLat();
              groups[name].lng+=item.position.getLng();
            }});
            Object.keys(groups).forEach(function(name){{
              var g=groups[name];
              var pos=new kakao.maps.LatLng(g.lat/g.count,g.lng/g.count);
              var el=document.createElement('div');
              el.className='prov-wrap';
              el.innerHTML='<div class="list-group">'+formatCount(g.count)+'</div><div class="list-group-label">'+name+'</div>';
              var overlay=new kakao.maps.CustomOverlay({{position:pos,content:el,yAnchor:0.85,zIndex:6}});
              listOverlays.push(overlay);
              overlay.setMap(map);
            }});
          }}
          if(fitToBounds&&shown===1){{map.setCenter(singlePos);map.setLevel(6);}}
          else if(fitToBounds&&shown>1){{map.setBounds(bounds,60);}}
        }}
        var provinceOverlays=[];
        function hideProvinceOverlays(){{
          provinceOverlays.forEach(function(o){{o.setMap(null);}});
        }}
        function formatCount(count){{
          if(count>=1000){{
            var value=(count/1000).toFixed(1);
            return value.replace(/\\.0$/,'')+'k';
          }}
          return String(count);
        }}
        var cp={course_js};
        var nums=['①','②','③','④','⑤','⑥','⑦','⑧'];
        var cpPalette=[
          {{light:'#FFF0F5',main:'#FFB7C5',deep:'#E879A0',text:'#8A4E67'}},
          {{light:'#F0FFF8',main:'#A8D5BA',deep:'#6FB28A',text:'#4F7D61'}},
          {{light:'#F5F0FF',main:'#C7CEEA',deep:'#9B8BD3',text:'#66548E'}},
          {{light:'#FFF8F0',main:'#FFDAC1',deep:'#E9B57C',text:'#8A6540'}}
        ];
        if(cp.length>0){{
          showListMarkers(null,false);
          var courseBounds=new kakao.maps.LatLngBounds();
          var courseShown=0;
          cp.forEach(function(p,i){{
    if(!p.mapy||!p.mapx)return;
    var coursePos=new kakao.maps.LatLng(p.mapy,p.mapx);
    courseBounds.extend(coursePos);
    courseShown++;
    var el=document.createElement('div');
    el.className='cp-wrap';
    var color=cpPalette[i%cpPalette.length];
    el.style.setProperty('--cp-light',color.light);
    el.style.setProperty('--cp-main',color.main);
    el.style.setProperty('--cp-deep',color.deep);
    el.style.setProperty('--cp-text',color.text);
    var label=(p.title||'추천 장소');
    el.innerHTML='<div class="cp">'+(nums[i]||(i+1))+'</div><div class="cp-label">'+label+'</div>';
    new kakao.maps.CustomOverlay({{position:coursePos,content:el,yAnchor:1.15,zIndex:10}}).setMap(map);
  }});
  if(courseShown>1){{
    map.setBounds(courseBounds,80);
  }}else if(courseShown===1){{
    map.setCenter(new kakao.maps.LatLng(cp[0].mapy,cp[0].mapx));
    map.setLevel(8);
  }}
}}else if(markerItems.length>0){{
  var groups={{}};
  places.forEach(function(p){{
    var lat=parseFloat(p.mapy), lng=parseFloat(p.mapx);
    if(!lat||!lng)return;
    var prov=p.province||'정보없음';
    if(!groups[prov]){{groups[prov]={{province:prov,count:0,lat:0,lng:0}};}}
    groups[prov].count++;
    groups[prov].lat+=lat;
    groups[prov].lng+=lng;
  }});
  var provinceBounds=new kakao.maps.LatLngBounds();
  var provinceNames=Object.keys(groups);
  var singleProvincePos=null;
  provinceNames.forEach(function(name){{
    var g=groups[name];
    var pos=new kakao.maps.LatLng(g.lat/g.count,g.lng/g.count);
    singleProvincePos=pos;
    var el=document.createElement('div');
    el.className='prov-wrap';
    el.innerHTML='<div class="prov-bubble">'+formatCount(g.count)+'</div><div class="prov-label">'+name+'</div>';
    el.addEventListener('click',(function(prov){{return function(){{
      hideProvinceOverlays();
      iw.close();
      showListMarkers(prov,true);
      map.setLevel(Math.min(map.getLevel(),9));
    }};}})(name));
    var overlay=new kakao.maps.CustomOverlay({{position:pos,content:el,yAnchor:0.85,zIndex:7}});
    provinceOverlays.push(overlay);
    overlay.setMap(map);
    provinceBounds.extend(pos);
  }});
  if(provinceNames.length===1){{map.setCenter(singleProvincePos);map.setLevel(9);}}
  else if(provinceOverlays.length>0){{map.setBounds(provinceBounds,80);}}
}}
      }});
    }}catch(e){{
      showMapError('카카오 지도를 초기화하지 못했습니다.<br>'+String(e.message||e));
      console.error(e);
    }}
  }};
}})();
</script>
{sdk_loader}
</body></html>"""

# ── 동반 시 준비물 체크리스트 ─────────────────────────────────────
def parse_checklist(need_mtr: str, etc_info: str) -> list[str]:
    """acmpyNeedMtr(동반시 필요사항)·etcAcmpyInfo(기타 동반정보) 자유 텍스트를
    짧은 항목 목록으로 쪼개 방문 전 준비물을 한눈에 보여준다."""
    items, seen = [], set()
    for field in (need_mtr, etc_info):
        if not field or field in ("정보없음", "nan"):
            continue
        for line in field.split("\n"):
            for chunk in re.split(r"[,/·;]", line):
                chunk = chunk.strip(" -•*\t")
                if chunk and chunk not in seen:
                    seen.add(chunk)
                    items.append(chunk)
    return items[:6]


# ── 정보 제보 (자체 폼 → Supabase 데이터베이스 자동 적재) ──────────────
def submit_feedback(content_id: str | None, title: str, issue_type: str, detail: str, map_link: str) -> bool:
    """카드의 제보 폼 제출 내용을 Supabase reports 테이블에 새 행으로 저장한다.
    구글폼 대신 앱 안에서 바로 수집하고, 앱이 다시 조회해 카드에 경고 배지로 보여준다.

    content_id(KTO contentid)로 장소를 식별한다 — 이름만으로 연결하면 이름이 같은
    다른 지점(체인점 등)에도 배지가 잘못 붙기 때문이다."""
    if not SUPABASE_URL or not SUPABASE_ANON_KEY:
        return False
    try:
        resp = requests.post(
            f"{SUPABASE_URL}/rest/v1/reports",
            headers={
                "apikey": SUPABASE_ANON_KEY,
                "Authorization": f"Bearer {SUPABASE_ANON_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "content_id": content_id,
                "place_title": (title or "정보없음")[:200],
                "issue_type": issue_type,
                "detail": (detail or "")[:1900],
                "map_link": map_link or None,
            },
            timeout=10,
        )
        return resp.status_code == 201
    except requests.exceptions.RequestException:
        return False


@st.cache_data(ttl=120, show_spinner=False)
def get_report_counts(content_ids: tuple[str, ...]) -> dict[str, int]:
    """화면에 보이는 장소들 중 미확인 제보가 있는 장소의 건수를 content_id 기준으로 조회한다."""
    if not SUPABASE_URL or not SUPABASE_ANON_KEY or not content_ids:
        return {}
    try:
        quoted = ",".join('"' + c.replace('"', '') + '"' for c in content_ids)
        resp = requests.get(
            f"{SUPABASE_URL}/rest/v1/reports",
            headers={"apikey": SUPABASE_ANON_KEY, "Authorization": f"Bearer {SUPABASE_ANON_KEY}"},
            params={"content_id": f"in.({quoted})", "status": "eq.미확인", "select": "content_id"},
            timeout=10,
        )
        if resp.status_code != 200:
            return {}
        counts: dict[str, int] = {}
        for row in resp.json():
            counts[row["content_id"]] = counts.get(row["content_id"], 0) + 1
        return counts
    except requests.exceptions.RequestException:
        return {}


# ── 규칙 기반 코스 추천 ────────────────────────────────────────────
def recommend_course(places: list[dict]) -> list[dict]:
    if not places:
        return []
    result, used_titles = [], set()

    def _course_item(place, cat=None):
        return {
            "cat": cat or place["content_type_name"], "title": place["title"],
            "content_id": place.get("contentid"),
            "addr": place["addr1"], "prov": place.get("province", ""),
            "size": place["dog_size_category"], "info": place.get("acmpyTypeCd", "정보없음"),
            "mapx": place.get("mapx"), "mapy": place.get("mapy"),
            "homepage": place.get("homepage", "정보없음"), "tel": place.get("tel", "정보없음"),
            "need_mtr": place.get("acmpyNeedMtr", "정보없음"), "etc_info": place.get("etcAcmpyInfo", "정보없음"),
            "time": "", "reason": "",
        }

    for cat in COURSE_ORDER:
        pool = [p for p in places if p["content_type_name"] == cat and p["title"] not in used_titles]
        if not pool:
            continue
        import random
        place = random.choice(pool)
        result.append(_course_item(place, cat))
        used_titles.add(place["title"])
        if len(result) >= 4:
            break
    if len(result) < min(4, len(places)):
        import random
        fill_pool = [p for p in places if p["title"] not in used_titles]
        for place in random.sample(fill_pool, min(4 - len(result), len(fill_pool))):
            result.append(_course_item(place))
            used_titles.add(place["title"])
    return result

# ── AI 코스 추천 (OpenRouter, 자체 연동) ────────────────────────────
def ai_recommend_course(dog_name: str, dog_size: str, places: list[dict],
                        weather_ctx: str = "") -> list[dict]:
    sample = places[:20]
    places_text = "\n".join(
        f"- {p['title']} | 유형: {p['content_type_name']}"
        f" | 주소: {p.get('addr1') or '정보없음'}"
        f" | 동반형태: {p.get('acmpyTypeCd') or '정보없음'}"
        f" | 입장가능견종: {p['dog_size_category']}"
        for p in sample
    )
    n_courses = min(4, len(sample))
    time_labels = ["오전", "점심", "오후1", "오후2"][:n_courses]
    example_items = "\n".join(
        f'  {{"title": "목록에 있는 장소명 그대로", "time": "{t}", "reason": "선정 이유 1~2줄"}}{"," if i < n_courses - 1 else ""}'
        for i, t in enumerate(time_labels)
    )
    weather_line = f"\n날씨 정보: {weather_ctx}" if weather_ctx else ""
    prompt = (
        f"강아지 이름: {dog_name} | 크기: {dog_size}{weather_line}\n\n"
        f"[반려동물 동반 가능 장소 목록]\n{places_text}\n\n"
        f"[규칙]\n"
        f"- 위 목록에서 서로 다른 {n_courses}곳을 골라 오전→점심→오후 순서로 자연스러운 코스를 구성하세요.\n"
        f"- 유형(content_type_name)이 같거나 유사한 장소는 2곳 이상 선택하지 마세요.\n"
        f"- reason에 {dog_name}의 이름을 부르며 친근한 말투로, 이 장소만의 특징이나 꿀팁을 1~2줄 이내로 작성하세요.\n"
        f"- 좌표·URL·링크는 절대 생성하지 마세요.\n\n"
        f"반드시 아래 JSON 배열 형식으로만 응답하세요 (JSON 외 텍스트 없음, 항목 수 정확히 {n_courses}개):\n"
        f'[\n{example_items}\n]'
    )
    # 무료 모델은 거절(429)하거나 빈/깨진 응답을 주는 일이 있어, 순서대로 시도해 성공하는 첫 결과를 쓴다.
    titles = {p["title"] for p in sample}
    started = time.monotonic()
    last_err: Exception | None = None
    for provider, model in _ai_attempts():
        remaining = AI_TIME_BUDGET_SEC - (time.monotonic() - started)
        if remaining < 5:
            break
        try:
            call = _call_gemini if provider == "gemini" else _call_openrouter
            items = call(model, prompt, timeout=min(30, remaining))
            if sum(1 for it in items if it.get("title") in titles) < max(1, n_courses - 1):
                raise ValueError("목록에 없는 장소를 추천함")
            return items
        except Exception as e:
            last_err = e
            _log_err(f"ai_course:{provider}:{model}", e)
    raise last_err or RuntimeError("사용 가능한 AI 모델이 없습니다.")


def _ai_attempts() -> list[tuple[str, str]]:
    """시도 순서: Gemini(빠르고 안정적) → OpenRouter 무료 모델. 키가 있는 공급자만 쓴다."""
    attempts: list[tuple[str, str]] = []
    if GEMINI_API_KEY:
        attempts += [("gemini", m) for m in GEMINI_MODELS]
    if OPENROUTER_API_KEY:
        attempts += [("openrouter", m) for m in OPENROUTER_MODELS]
    return attempts


def _parse_items(content: str) -> list[dict]:
    content = (content or "").strip()
    start, end = content.find("["), content.rfind("]")
    if start < 0 or end < start:
        raise ValueError("JSON 배열 응답이 아님")
    items = json.loads(content[start:end + 1])
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise ValueError("예상과 다른 JSON 구조")
    return items


def _call_gemini(model: str, prompt: str, timeout: float) -> list[dict]:
    resp = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.7, "maxOutputTokens": 1500,
                "responseMimeType": "application/json",
            },
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    parts = resp.json()["candidates"][0]["content"]["parts"]
    return _parse_items("".join(p.get("text", "") for p in parts))


def _call_openrouter(model: str, prompt: str, timeout: float) -> list[dict]:
    resp = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7,
            # 무료 모델은 추론에 토큰을 쓰다 JSON이 잘리는 일이 있어 여유를 준다(비용 없음).
            "max_tokens": 1500 if model.endswith(":free") else 800,
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    return _parse_items(resp.json()["choices"][0]["message"].get("content"))


def enrich_ai_course(ai_items: list[dict], places: list[dict]) -> list[dict]:
    """AI가 반환한 제목을 실제 조회된 장소와 매칭한다.

    정확히 일치하지 않으면, 존재하지 않는 좌표로 안내하는 것을 막기 위해
    전체 문자열 유사도가 충분히 높은 경우에만(오탈자 수준) 보정하고,
    그렇지 않으면 좌표 없이("기타") 표시해 잘못된 위치로 연결되지 않게 한다.
    """
    by_title = {p["title"]: p for p in places}
    result = []
    for item in ai_items:
        title = item.get("title", "")
        row = by_title.get(title)
        if row is None:
            close = difflib.get_close_matches(title, by_title.keys(), n=1, cutoff=0.8)
            if close:
                row = by_title[close[0]]
        if row is not None:
            result.append({
                "cat": row.get("content_type_name", "기타"), "title": row["title"],
                "content_id": row.get("contentid"),
                "addr": row.get("addr1", "정보없음"), "prov": row.get("province", ""),
                "size": row.get("dog_size_category", "정보없음"),
                "info": row.get("acmpyTypeCd", "정보없음"),
                "mapx": row.get("mapx"), "mapy": row.get("mapy"),
                "homepage": row.get("homepage", "정보없음"), "tel": row.get("tel", "정보없음"),
                "need_mtr": row.get("acmpyNeedMtr", "정보없음"), "etc_info": row.get("etcAcmpyInfo", "정보없음"),
                "time": item.get("time", ""), "reason": item.get("reason", ""),
            })
        else:
            result.append({
                "cat": "기타", "title": title, "content_id": None, "addr": "정보없음", "prov": "",
                "size": "정보없음", "info": "정보없음",
                "mapx": None, "mapy": None, "homepage": "정보없음", "tel": "정보없음",
                "need_mtr": "정보없음", "etc_info": "정보없음",
                "time": item.get("time", ""), "reason": item.get("reason", ""),
            })
    return result

def build_filter_map_picks(places: list[dict], limit: int = 4) -> list[dict]:
    if not places:
        return []
    rank = {cat: idx for idx, cat in enumerate(COURSE_ORDER)}
    picks = sorted(places, key=lambda p: (rank.get(p["content_type_name"], len(COURSE_ORDER)), p["title"]))[:limit]
    return [
        {
            "title": p["title"], "content_id": p.get("contentid"),
            "cat": p["content_type_name"], "addr": p.get("addr1", "정보없음"),
            "prov": p.get("province", ""), "size": p["dog_size_category"], "info": p.get("acmpyTypeCd", "정보없음"),
            "mapx": p["mapx"], "mapy": p["mapy"], "homepage": p.get("homepage", "정보없음"),
            "tel": p.get("tel", "정보없음"),
            "need_mtr": p.get("acmpyNeedMtr", "정보없음"), "etc_info": p.get("etcAcmpyInfo", "정보없음"),
            "time": "", "reason": "",
        }
        for p in picks if p.get("mapx") and p.get("mapy")
    ]

# ── 세션 상태 초기화 ───────────────────────────────────────────────
for _k, _v in [("course_cards", []), ("course_ai_text", ""),
               ("course_map_places", []), ("course_name", ""), ("course_is_ai", False),
               ("nearby_active", False), ("nearby_x", None), ("nearby_y", None)]:
    if _k not in st.session_state:
        st.session_state[_k] = _v

if not DATA_API_KEY:
    st.error("⚠️ .env 파일에 DATA_API_KEY(장소 조회용 인증키)를 추가해주세요.")
    st.stop()

try:
    _regions_preload = pp.get_regions(DATA_API_KEY)
except api.KtoApiError as e:
    _log_err("regions", e)
    st.error("⚠️ 장소 정보 서버에 일시적으로 연결할 수 없습니다. 잠시 후 새로고침해 주세요.")
    if st.button("🔄 다시 시도"):
        st.cache_data.clear()
        st.rerun()
    st.stop()

# ── 사이드바 ───────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("""
    <div style="text-align:center;padding:10px 0 4px 0">
      <span style="font-size:1.9rem;font-weight:800;
           background:linear-gradient(135deg,#FF8FAB,#C084D4);
           -webkit-background-clip:text;-webkit-text-fill-color:transparent;
           background-clip:text;color:transparent">🐾 댕댕맵</span>
    </div>""", unsafe_allow_html=True)

    st.header("🐶 우리 강아지")
    dog_name    = st.text_input("이름", placeholder="예: 초코, 댕댕이, 뭉치")
    _icon_labels = list(SIZE_ICONS.values())
    _size_label  = st.radio("크기", _icon_labels, horizontal=True)
    dog_size     = {v: k for k, v in SIZE_ICONS.items()}[_size_label]

    st.divider()
    st.header("🔍 지역·카테고리")

    regions = _regions_preload
    region_options = ["전국"] + [r["name"] for r in regions]
    sel_region_name = st.selectbox("시도", region_options, index=1 if len(region_options) > 1 else 0)
    sel_region_code = None
    if sel_region_name != "전국":
        sel_region_code = next((r["code"] for r in regions if r["name"] == sel_region_name), None)

    sel_signgu_code = None
    if sel_region_code:
        try:
            signgu_list = pp.get_signgu(DATA_API_KEY, sel_region_code)
        except api.KtoApiError:
            signgu_list = []
            st.caption("⚠️ 시군구 목록을 불러오지 못했습니다.")
        signgu_options = ["전체"] + [s["name"] for s in signgu_list]
        sel_signgu_name = st.selectbox("시군구", signgu_options)
        if sel_signgu_name != "전체":
            sel_signgu_code = next((s["code"] for s in signgu_list if s["name"] == sel_signgu_name), None)

    sel_keyword = st.text_input(
        "장소명 검색", key="sel_keyword", placeholder="예: 북촌한옥마을",
        help="현재 조회된 장소 중 이름에 포함된 장소만 찾아줘요.",
    )

    all_cats = COURSE_ORDER
    sel_cats = st.multiselect("카테고리", all_cats, key="sel_cats")
    sel_accompany = st.multiselect(
        "동반형태", ACCOMPANY_SCOPE_LABELS, key="sel_accompany",
        help="일부구역만 동반 가능한 곳을 전체 동반 가능으로 오인해 헛걸음하는 걸 막기 위한 필터예요.",
    )

    with st.expander("📍 내 위치 주변에서 찾기", expanded=st.session_state.nearby_active):
        with st.container(border=True):
            _col_icon, _col_text = st.columns([1, 4], gap="small", vertical_alignment="center")
            with _col_icon:
                _loc = streamlit_geolocation()
            with _col_text:
                st.caption("🐾 버튼을 눌러\n위치 권한을 허용해 주세요")
        _nearby_radius = st.slider("반경(m)", 500, 5000, 2000, step=500)
        if _loc and _loc.get("latitude") is not None:
            _new_coords = (_loc["latitude"], _loc["longitude"])
            # 컴포넌트는 마지막 클릭 값을 계속 반환하므로, 실제로 값이 바뀐
            # 경우에만 활성화한다 (그렇지 않으면 '해제'/'필터 초기화' 후에도
            # 다음 재실행에서 같은 값이 되돌아와 다시 켜지는 문제가 생김).
            if st.session_state.get("_last_geoloc") != _new_coords:
                st.session_state._last_geoloc = _new_coords
                st.session_state.nearby_active = True
                st.session_state.nearby_x = _loc["longitude"]
                st.session_state.nearby_y = _loc["latitude"]
                st.session_state.nearby_radius = _nearby_radius
        if st.session_state.nearby_active:
            st.caption(f"📍 현재 위치 기준 반경 {st.session_state.get('nearby_radius', 2000)}m 내 검색 중")
            if st.button("❌ 내 위치 검색 해제", width="stretch"):
                st.session_state.nearby_active = False
                st.session_state.nearby_x = None
                st.session_state.nearby_y = None

    def _reset_filters():
        st.session_state["sel_cats"] = []
        st.session_state["sel_accompany"] = []
        st.session_state["sel_keyword"] = ""
        st.session_state.course_cards      = []
        st.session_state.course_ai_text    = ""
        st.session_state.course_map_places = []
        st.session_state.course_name       = ""
        st.session_state.course_is_ai      = False
        st.session_state.nearby_active     = False
        st.session_state.nearby_x          = None
        st.session_state.nearby_y          = None
    st.button("🔄 필터 초기화", on_click=_reset_filters, width="stretch", type="secondary")

    st.divider()
    st.header("🌤️ 날씨")
    _wx_region = PROV_SHORTEN.get(sel_region_name, "서울") if sel_region_name != "전국" else "서울"
    _nx, _ny   = REGION_GRID.get(_wx_region, (60, 127))
    if KMA_API_KEY:
        _wx = get_weather(_nx, _ny)
        if _wx:
            _sky      = _wx.get("SKY", "1")
            _pty      = _wx.get("PTY", "0")
            _tmp      = _wx.get("T1H", "--")
            _reh      = _wx.get("REH", "--")
            _wsd      = _wx.get("WSD", "--")
            _icon     = PTY_ICON.get(_pty, "") or SKY_ICON.get(_sky, "🌤️")
            _sky_text = PTY_LABEL.get(_pty, "없음") if _pty != "0" else SKY_LABEL.get(_sky, "맑음")
            _wt, _wc  = get_walk_suitability(_wx)
            st.markdown(f"""
            <div style="background:white;border-radius:16px;border:2px solid #FFD6E7;
                        padding:14px 16px;margin-bottom:4px">
              <div style="font-size:0.76rem;color:#999;margin-bottom:6px">
                📍 {_wx_region} 현재 날씨
              </div>
              <div style="display:flex;align-items:center;gap:10px;margin-bottom:8px">
                <span style="font-size:2rem">{_icon}</span>
                <div>
                  <span style="font-size:1.5rem;font-weight:800;color:#333">{_tmp}°C</span>
                  <span style="font-size:0.8rem;color:#888;margin-left:6px">{_sky_text}</span>
                </div>
              </div>
              <div style="font-size:0.78rem;color:#777;margin-bottom:8px">
                💧 습도 {_reh}% &nbsp;|&nbsp; 💨 풍속 {_wsd}m/s
              </div>
              <div style="background:{_wc}22;border:1.5px solid {_wc}66;
                          border-radius:10px;padding:5px 10px;
                          font-size:0.82rem;font-weight:700;color:{_wc}">
                {_wt}
              </div>
            </div>""", unsafe_allow_html=True)
        else:
            st.caption("날씨 정보를 잠시 불러올 수 없어요.")
    else:
        st.caption("⚠️ .env에 KMA_API_KEY를 추가해주세요.")

    st.divider()
    use_ai    = st.toggle("🤖 AI 코스 추천 사용",
                          value=AI_AVAILABLE, disabled=not AI_AVAILABLE,
                          help="AI 키가 설정되지 않으면 규칙 기반으로 추천됩니다.")
    do_course = st.button("✨ 코스 추천", type="primary", width="stretch")

# ── 데이터 조회 (실시간 OpenAPI) ──────────────────────────────────
content_type_ids = tuple(
    {"카페": 39, "애견카페": 39}.get(c, next((k for k, v in CONTENT_TYPES.items() if v == c), None))
    for c in sel_cats
) if sel_cats else tuple()
content_type_ids = tuple(c for c in content_type_ids if c)

nearby_mode = st.session_state.nearby_active and st.session_state.nearby_x is not None

try:
    with st.spinner("🐾 장소를 불러오는 중..."):
        if nearby_mode:
            raw_places = pp.fetch_nearby(
                DATA_API_KEY, st.session_state.nearby_x, st.session_state.nearby_y,
                st.session_state.get("nearby_radius", 2000), content_type_ids,
            )
        else:
            raw_places = pp.fetch_places(DATA_API_KEY, sel_region_code, sel_signgu_code, content_type_ids)
        places = pp.enrich_with_details(DATA_API_KEY, raw_places)
except api.KtoApiError as e:
    _log_err("places", e)
    st.error("⚠️ 장소 정보 서버에 일시적으로 연결할 수 없습니다. 잠시 후 다시 시도해 주세요.")
    if st.button("🔄 다시 시도", key="retry_fetch_places"):
        st.cache_data.clear()
        st.rerun()
    places = []

# 동반조건 조회가 막히면 화면에는 '정보없음'으로만 보여서, 데이터가 원래 없는 것인지
# 조회가 실패한 것인지 구분되지 않는다. 실패한 장소가 있으면 이유를 알려준다.
_detail_reason, _detail_failed = pp.detail_failure(places)
if _detail_failed:
    if _detail_reason == "quota":
        st.warning(
            f"⚠️ 오늘 조회 한도를 모두 사용해서 {_detail_failed}곳의 견종 크기·동반형태를 불러오지 못했습니다. "
            "자정 이후 다시 확인해 주세요. (장소 목록과 지도는 정상입니다)"
        )
    else:
        st.warning(
            f"⚠️ {_detail_failed}곳의 견종 크기·동반형태를 일시적으로 불러오지 못했습니다. "
            "잠시 후 새로고침하면 다시 표시됩니다."
        )

_region_name_by_code = {r["code"]: r["name"] for r in regions}
_signgu_cache: dict[str, dict] = {}
for p in places:
    prov_full = _region_name_by_code.get(p.get("lDongRegnCd"), "정보없음")
    p["province"] = PROV_SHORTEN.get(prov_full, prov_full)
    p["gu_name"]  = "정보없음"
    _rcode = p.get("lDongRegnCd") if nearby_mode else sel_region_code
    if _rcode and p.get("lDongSignguCd"):
        if _rcode not in _signgu_cache:
            try:
                _signgu_cache[_rcode] = {s["code"]: s["name"] for s in pp.get_signgu(DATA_API_KEY, _rcode)}
            except api.KtoApiError:
                _signgu_cache[_rcode] = {}
        p["gu_name"] = _signgu_cache[_rcode].get(p["lDongSignguCd"], "정보없음")

# 강아지 크기 + 카테고리(카페 세분류) 필터링
df = [p for p in places if p["dog_size_category"] in SIZE_COMPAT[dog_size]]
if sel_cats:
    df = [p for p in df if p["content_type_name"] in sel_cats]
if sel_accompany:
    df = [p for p in df if p.get("accompany_scope", "정보없음") in sel_accompany]
if sel_keyword.strip():
    df = [p for p in df if sel_keyword.strip() in p["title"]]

# 코스 추천 후보: 관광열차처럼 여러 지역을 가로지르는 노선 상품은 뺀다.
# 지도와 전체 목록(df)에는 그대로 두고, 코스로 묶어 안내할 때만 제외한다.
course_df = [p for p in df if not pp.is_course_unfit(p)]

display_name = dog_name.strip() if dog_name.strip() else "반려견"
filters_active = bool(sel_cats) or bool(sel_keyword.strip())

# ── 코스 추천 처리 ─────────────────────────────────────────────────
if do_course:
    if len(df) == 0:
        st.sidebar.warning("조건에 맞는 장소가 없습니다.")
    elif len(course_df) == 0:
        st.sidebar.warning(
            "코스로 안내할 만한 장소가 없습니다. "
            "관광열차처럼 여러 지역을 가로질러 이동하는 상품은 코스 추천에서 제외하고 있어요. "
            "(지도와 전체 장소 목록에서는 그대로 보실 수 있어요.)"
        )
    elif use_ai:
        with st.spinner(f"🤖 댕댕맵이 {display_name}를 위한 코스를 추천 중... 잠시만 기다려 주세요!"):
            _weather_ctx = ""
            if KMA_API_KEY:
                _wx = get_weather(_nx, _ny)
                if _wx:
                    _pty = _wx.get("PTY", "0")
                    _sky = _wx.get("SKY", "1")
                    _tmp = _wx.get("T1H", "--")
                    _desc = PTY_LABEL.get(_pty, "") if _pty != "0" else SKY_LABEL.get(_sky, "맑음")
                    _weather_ctx = f"{_tmp}°C, {_desc}"
                    if _pty != "0":
                        _weather_ctx += " → 실내 위주 코스 권장"
                    elif float(_tmp) >= 28:
                        _weather_ctx += " → 그늘·실내 장소 우선 권장"
            _ai_failed = False
            try:
                ai_items = ai_recommend_course(display_name, dog_size, course_df, _weather_ctx)
                course   = enrich_ai_course(ai_items, df)
            except Exception as e:
                _ai_failed = True
                course = recommend_course(course_df)
                _log_err("ai_course", e)
                st.sidebar.info("🤖 AI 추천이 지금은 혼잡해서, 규칙 기반 추천으로 대신 안내해 드려요.")
        st.session_state.course_cards      = course
        st.session_state.course_map_places = [
            {"title": p["title"], "mapx": p["mapx"], "mapy": p["mapy"]}
            for p in course if p.get("mapx") and p.get("mapy")
        ]
        st.session_state.course_ai_text    = ""
        st.session_state.course_name       = display_name
        st.session_state.course_is_ai      = not _ai_failed
    else:
        course = recommend_course(course_df)
        st.session_state.course_cards      = course
        st.session_state.course_map_places = [
            {"title": p["title"], "mapx": p["mapx"], "mapy": p["mapy"]}
            for p in course if p.get("mapx") and p.get("mapy")
        ]
        st.session_state.course_ai_text    = ""
        st.session_state.course_name       = display_name
        st.session_state.course_is_ai      = False

# ── 타이틀 ────────────────────────────────────────────────────────
st.markdown("""
<div style="text-align:center;padding:6px 0 18px 0">
  <div style="font-size:2.8rem;font-weight:800;line-height:1.2;
       background:linear-gradient(135deg,#FF8FAB 0%,#C084D4 50%,#7BA7E8 100%);
       -webkit-background-clip:text;-webkit-text-fill-color:transparent;
       background-clip:text;color:transparent">
    🐾 댕댕맵
  </div>
  <div style="color:#C06080;font-size:0.9rem;margin-top:6px;font-weight:600;letter-spacing:0.3px">
    전국 반려견 동반 관광 맞춤 추천 플랫폼
  </div>
</div>""", unsafe_allow_html=True)

with st.expander("❓ 처음이신가요? 이용 방법 보기"):
    st.markdown("""
1. **왼쪽 사이드바**에서 우리 강아지 크기와 가고 싶은 **지역·카테고리**를 선택하세요 (또는 "📍 내 위치 주변에서 찾기"로 현재 위치 기준 검색)
2. 지도와 카드에서 장소별 **동반형태 배지**(전구역 동반가능 / 일부구역 동반가능 등)로 정확한 조건을 확인하세요 — 사이드바의 **"동반형태" 필터**로 전구역 동반가능한 곳만 미리 골라볼 수도 있어요
3. **"✨ 코스 추천"** 버튼을 누르면 오늘 날씨를 반영한 하루 코스를 바로 받아볼 수 있어요
4. ⚠️ 음식점의 "동반 가능" 표시는 **식품위생법 시행규칙(2026.3.1 시행)에 따른 위생·안전기준 통과 여부와는 별개**입니다. 기준을 통과해 지자체 현장점검까지 마친 업소만 합법적으로 운영 중이므로, 방문 전 매장에 직접 전화로 확인하는 것을 권장해요.
""")

# ── 통계 ──────────────────────────────────────────────────────────
_provinces_shown = {p["province"] for p in df}
_cats_shown = {p["content_type_name"] for p in df}
c1, c2, c3 = st.columns(3)
if nearby_mode:
    c1.metric("🗺️ 검색된 장소", f"{len(df)}곳")
    c2.metric("📍 검색 방식", "내 위치 주변")
    c3.metric("📏 반경", f"{st.session_state.get('nearby_radius', 2000)}m")
else:
    c1.metric("🗺️ 검색된 장소", f"{len(df)}곳")
    c2.metric("📍 시도",        f"{len(_provinces_shown)}개")
    c3.metric("🏷️ 카테고리",    f"{len(_cats_shown)}개")

# ── 결과 없음 안내 ─────────────────────────────────────────────────
if len(df) == 0:
    st.warning("🔍 조건에 맞는 장소가 없습니다. 지역·카테고리 필터를 조정해보세요.")

# ── 지도 (클러스터링 + 코스 마커 + 범례) ──────────────────────────
filter_map_picks = []
if not KAKAO_JS_KEY:
    st.warning("⚠️ .env 파일에 KAKAO_JS_KEY를 추가해주세요.")
else:
    filter_map_picks = build_filter_map_picks(course_df) if filters_active else []
    map_focus_places = (
        st.session_state.course_map_places
        if st.session_state.course_map_places
        else filter_map_picks
    )
    components.html(
        build_map_html(df, KAKAO_JS_KEY, map_focus_places),
        height=550,
    )

def card_text(value) -> str:
    """카드 HTML에 넣을 공공데이터 문자열을 안전하게 정리한다.

    공공데이터에는 줄바꿈이나 따옴표가 섞여 들어오는 값이 있고(예: 홈페이지 주소
    두 개가 줄바꿈으로 이어진 경우), 그대로 넣으면 카드 HTML이 깨져 태그가
    그대로 노출된다."""
    return html.escape(" ".join(str(value or "").split()))


# ── 코스 추천 결과 ─────────────────────────────────────────────────
recommendation_cards = st.session_state.course_cards or filter_map_picks
if recommendation_cards:
    ai_label = "🤖 AI " if st.session_state.course_is_ai else ""
    _num_labels = ["①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧"]
    _marker_str = "".join(_num_labels[:len(recommendation_cards)])
    _heading = "🗺️ 오늘의 추천 코스" if st.session_state.course_cards else "💗 추천 장소"
    st.markdown(f"""
    <div style="margin:20px 0 10px 0">
      <span style="font-size:1.1rem;font-weight:800;color:#8B5CF6">
        {_heading}
      </span>
      <span style="font-size:0.8rem;color:#AAA;margin-left:10px">
        지도의 {_marker_str} 마커를 확인하세요
      </span>
    </div>""", unsafe_allow_html=True)

    _report_counts = get_report_counts(tuple(
        p["content_id"] for p in recommendation_cards if p.get("content_id")
    ))
    _per_row = min(4, len(recommendation_cards))
    _cards_box = st.container(key="dd_course_cards")
    for i, p in enumerate(recommendation_cards):
        if i % _per_row == 0:
            with _cards_box:
                cols = st.columns(_per_row)
        col = cols[i % _per_row]
        cs = CARD_STYLES[i % len(CARD_STYLES)]
        reason_text  = card_text(p.get("reason") or (p["info"] if p["info"] != "정보없음" else ""))
        title_text   = card_text(p["title"])
        addr_text    = card_text(p["addr"])
        info_line    = (f'<div style="font-size:0.72rem;color:#666;margin-top:6px;line-height:1.5;'
                        f'display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden" '
                        f'title="{reason_text}">'
                        f'{reason_text}</div>') if reason_text else ""
        time_badge   = (f'<span style="background:#E8D5F5;color:#7B4F8A;padding:2px 8px;'
                        f'border-radius:10px;font-size:0.7rem;margin-left:4px">{card_text(p["time"])}</span>') \
                       if p.get("time") else ""
        map_link     = (
            f'https://map.kakao.com/link/map/{urllib.parse.quote(p["title"])},{p["mapy"]},{p["mapx"]}'
            if p.get("mapx") and p.get("mapy") else ""
        )
        _ls = 'font-size:0.7rem;text-decoration:none;border-radius:8px;padding:2px 8px;white-space:nowrap;'
        map_btn  = (f'<a href="{map_link}" target="_blank" '
                    f'style="{_ls}color:#8B5CF6;border:1px solid #C4B5FD">🗺️ 카카오맵</a>') \
                   if map_link else ""
        homepage = p.get("homepage", "정보없음")
        home_btn = (f'<a href="{card_text(homepage)}" target="_blank" '
                    f'style="{_ls}color:#059669;border:1px solid #A7F3D0">🔗 홈페이지</a>') \
                   if homepage and homepage not in ("정보없음", "nan") else ""
        tel = p.get("tel", "정보없음")
        tel_btn  = (f'<a href="tel:{card_text(tel).replace(" ", "")}" '
                    f'style="{_ls}color:#DC2626;border:1px solid #FCA5A5">📞 전화문의</a>') \
                   if tel and tel not in ("정보없음", "nan") else ""
        links_row = (f'<div style="margin-top:auto;padding-top:8px;display:flex;gap:6px;flex-wrap:wrap">'
                     f'{tel_btn}{map_btn}{home_btn}</div>') \
                    if (tel_btn or map_btn or home_btn) else ""
        law_badge = (
            '<div style="margin-top:7px;font-size:0.68rem;color:#C2410C;background:#FFF3E0;'
            'border-radius:8px;padding:3px 8px;display:inline-block;line-height:1.4">'
            '⚠️ 동반 가능 표시는 참고용 · 위생기준 충족 여부는 방문 전 확인</div>'
        ) if p.get("cat") in FOOD_LAW_CATS else ""
        _rc = _report_counts.get(p.get("content_id"), 0)
        report_badge = (
            f'<div style="margin-top:7px;font-size:0.68rem;color:#B91C1C;background:#FEF2F2;'
            f'border-radius:8px;padding:3px 8px;display:inline-block;line-height:1.4">'
            f'🚩 최근 제보 {_rc}건 — 방문 전 확인 권장</div>'
        ) if _rc > 0 else ""
        checklist_items = parse_checklist(p.get("need_mtr", "정보없음"), p.get("etc_info", "정보없음"))
        checklist_html = (
            '<details style="margin-top:7px;font-size:0.72rem;color:#555">'
            '<summary style="cursor:pointer;font-weight:700;color:#7B4F8A">🎒 방문 전 준비물 확인</summary>'
            '<ul style="margin:4px 0 0 0;padding-left:16px;line-height:1.5">'
            + "".join(f"<li>{card_text(item)}</li>" for item in checklist_items) +
            '</ul></details>'
        ) if checklist_items else ""
        with col:
            st.markdown(f"""
            <div class="dd-card" style="background:{cs['bg']};border:2px solid {cs['border']};
                        border-radius:18px;padding:16px;min-height:158px">
              <div style="font-size:1.6rem;margin-bottom:6px">{cs['num']}</div>
              <div class="dd-clamp" title="{title_text}" style="font-weight:800;font-size:0.92rem;color:#333;margin-bottom:4px;line-height:1.3;-webkit-line-clamp:2">
                {title_text}
              </div>
              <div class="dd-clamp" title="{addr_text}" style="font-size:0.74rem;color:#888;margin-bottom:9px;line-height:1.4;-webkit-line-clamp:2">
                📍 {addr_text}
              </div>
              <div><span style="background:{cs['border']};color:white;padding:2px 9px;
                           border-radius:10px;font-size:0.7rem;font-weight:700">{card_text(p['cat'])}</span>
              <span style="background:#EEE;color:#666;padding:2px 8px;
                           border-radius:10px;font-size:0.7rem;margin-left:4px">{card_text(p['size'])}</span>
              {time_badge}</div>
              {info_line}
              {law_badge}
              {report_badge}
              {checklist_html}
              {links_row}
            </div>""", unsafe_allow_html=True)
            if SUPABASE_URL and SUPABASE_ANON_KEY:
                with st.popover("🚩 정보 제보", width="stretch"):
                    st.caption(f"'{p['title']}'에 대해 제보해 주세요")
                    issue_type = st.selectbox(
                        "어떤 점이 다른가요?",
                        ["폐업함", "위치가 다름", "동반조건이 다름", "기타"],
                        key=f"issue_type_{i}",
                    )
                    issue_detail = st.text_area("상세 내용 (선택)", key=f"issue_detail_{i}", height=80)
                    if st.button("제출", key=f"issue_submit_{i}", type="primary"):
                        if submit_feedback(p.get("content_id"), p["title"], issue_type, issue_detail, map_link):
                            get_report_counts.clear()  # 방금 제보가 카드 배지에 바로 반영되도록
                            st.success("제보 감사합니다! 확인 후 반영할게요.")
                        else:
                            st.error("제출에 실패했습니다. 잠시 후 다시 시도해 주세요.")

    st.markdown(
        '<div style="margin-top:10px;font-size:0.78rem;color:#999;text-align:center;line-height:1.6;word-break:keep-all">'
        '⚠️ 폐업했거나 공공데이터의 좌표 오류로 실제 위치와 다르게 표시되는 장소가 드물게 있을 수 있으니, 방문 전 반드시 링크와 상호명을 대조해 확인해 주세요.<br>'
        '⚠️ 음식점의 반려동물 동반 가능 여부는 공공데이터 기준이며, 식품위생법 시행규칙상 위생·안전기준 통과 여부와는 무관할 수 있습니다. 방문 전 매장에 꼭 확인해 주세요.'
        '</div>',
        unsafe_allow_html=True,
    )

# ── 전체 장소 목록 ──────────────────────────────────────────────────
with st.expander("📋 전체 장소 목록 보기"):
    if len(df) > 0:
        import pandas as pd
        show_df = pd.DataFrame(df)[["title", "province", "gu_name", "content_type_name",
                                     "dog_size_category", "acmpyTypeCd", "addr1"]]
        st.dataframe(
            show_df.rename(columns={
                "title": "장소명", "province": "시도", "gu_name": "자치구",
                "content_type_name": "카테고리", "dog_size_category": "견종크기",
                "acmpyTypeCd": "동반형태", "addr1": "주소",
            }),
            width="stretch",
            height=320,
            column_config={
                "장소명":  st.column_config.TextColumn("🏠 장소명",   width="medium"),
                "시도":    st.column_config.TextColumn("📍 시도",     width="small"),
                "자치구":  st.column_config.TextColumn("🏘️ 자치구",   width="small"),
                "카테고리":st.column_config.TextColumn("🏷️ 카테고리", width="small"),
                "견종크기":st.column_config.TextColumn("🐾 견종크기", width="small"),
                "동반형태":st.column_config.TextColumn("ℹ️ 동반형태", width="medium"),
                "주소":    st.column_config.TextColumn("📌 주소",     width="large"),
            },
        )
    else:
        st.info("검색 조건에 맞는 장소가 없습니다.")
