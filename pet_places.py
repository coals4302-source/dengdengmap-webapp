"""댕댕맵 데이터 계층 — 한국관광공사 반려동물 동반여행 OpenAPI를 실시간으로 호출한다.

설계 원칙(파일 데이터 미인정 규정 대응):
1) 목록은 지역(시도/시군구)·카테고리로 좁힌 뒤 areaBasedList2를 그때그때 호출한다.
2) 반려동물 동반 조건(acmpyPsblCpam 등)은 화면에 실제로 표시되는 장소에 한해
   detailPetTour2/detailCommon2를 그 자리에서 호출한다. (전국 사전 캐시 없음)
3) st.cache_data는 TTL을 두어 같은 장소를 반복 호출하지 않도록 최적화할 뿐,
   데이터의 원천은 항상 OpenAPI 실시간 응답이다.
"""
import re
from concurrent.futures import ThreadPoolExecutor
import streamlit as st
import kto_pet_api as api

CONTENT_TYPES = api.CONTENT_TYPES  # {12:'관광지', 14:'문화시설', ...}

CAT_COLORS = {
    "관광지": "#3B82F6", "문화시설": "#8B5CF6", "행사공연축제": "#DB2777",
    "음식점": "#F97316", "숙박": "#10B981", "레포츠": "#EF4444",
    "쇼핑": "#EC4899", "애견카페": "#E879A0", "카페": "#F59E0B",
}
COURSE_ORDER = ["관광지", "애견카페", "카페", "음식점", "문화시설", "레포츠", "숙박", "쇼핑", "행사공연축제"]

SIZE_LABELS = ["전견종", "소형견", "소형/중형견", "중형견이하", "정보없음"]
SIZE_COMPAT = {
    "전체 (필터 없음)":   ["전견종", "소형견", "소형/중형견", "중형견이하", "정보없음"],
    "소형견 (10kg 미만)": ["전견종", "소형견", "소형/중형견", "중형견이하", "정보없음"],
    "중형견 (25kg 미만)": ["전견종", "소형/중형견", "중형견이하", "정보없음"],
    "대형견":            ["전견종", "정보없음"],
}
SIZE_COLORS = {
    "전견종": "#059669", "소형견": "#0284C7", "소형/중형견": "#7C3AED",
    "중형견이하": "#B45309", "정보없음": "#9CA3AF",
}

_DOG_CAFE_PAT = re.compile(
    r'애견.*카페|카페.*애견|도그.*카페|카페.*도그|펫.*카페|카페.*펫'
    r'|강아지.*카페|카페.*강아지|퍼피.*카페|반려.*카페', re.IGNORECASE)
_CAFE_PAT = re.compile(r'카페|cafe', re.IGNORECASE)

_INTRO_FIELD_MAP = {
    12: {"usetime": "usetime", "restdate": "restdate", "parking": "parking"},
    14: {"usetime": "usetimeculture", "restdate": "restdateculture", "parking": "parkingculture"},
    15: {"usetime": "playtime", "restdate": None, "parking": None},
    28: {"usetime": "usetimeleports", "restdate": "restdateleports", "parking": "parkingleports"},
    32: {"usetime": "checkintime", "restdate": None, "parking": "parkinglodging"},
    38: {"usetime": "opentime", "restdate": "restdateshopping", "parking": "parkingshopping"},
    39: {"usetime": "opentimefood", "restdate": "restdatefood", "parking": "parkingfood"},
}


_ALL_BREED_PAT = re.compile(r'전견종|전견동|모든견종|견종무관|견종제한없음|제한없음|전종')
# '맹견 및 대형견 제외', '대형견 불가'처럼 특정 크기를 빼는 표현.
# 크기별로 따로 찾는다 — 하나의 정규식으로 훑으면 '맹견 및 대형견 제외'에서
# 앞의 '맹견'만 잡히고 그 안에 겹쳐 있는 '대형'을 놓친다.
_EXCL_SUFFIX = r'[^,./·]{0,8}?(?:제외|불가|금지|안됨|입장제한|출입제한)'


def _excluded_sizes(t: str) -> set[str]:
    return {s for s in ("대형", "중형", "소형") if re.search(s + _EXCL_SUFFIX, t)}


# '9kg 이하 동반 가능'처럼 체중 상한이 적힌 표현
_WEIGHT_PAT = re.compile(r'(\d+(?:\.\d+)?)kg(?:이하|미만)')


def classify_dog_size(acmpy_psbl_cpam: str) -> str:
    """acmpyPsblCpam(동반가능동물) 자유서술 텍스트를 견종 크기 구간으로 정규화.

    KTO OpenAPI는 이 항목을 코드가 아닌 자유 텍스트로 제공하므로,
    '모호한 반려동물 출입 조건' 문제(지정과제 6) 해결을 위해 댕댕맵이
    직접 정규화한다.

    주의: '맹견 및 대형견 제외 동반 가능'처럼 특정 크기를 빼는 표현을
    놓치면 대형견 보호자에게 입장 가능하다고 잘못 안내하게 된다.
    이는 이 서비스가 막으려는 헛걸음을 오히려 만드는 것이므로,
    제외 표현을 크기 판정보다 먼저 확인한다.
    """
    t = (acmpy_psbl_cpam or "").replace(" ", "")
    if not t:
        return "정보없음"

    excluded = _excluded_sizes(t)

    # 1) 체중 상한이 가장 구체적인 정보이므로 우선한다.
    w = _WEIGHT_PAT.search(t)
    if w:
        kg = float(w.group(1))
        if kg <= 10:
            return "소형견"
        return "중형견이하" if kg <= 25 else "전견종"

    # 2) 특정 크기를 제외한 경우. '전 견종'이라고 적혀 있어도
    #    대형견을 따로 뺐다면 전견종으로 보면 안 된다.
    if "대형" in excluded:
        return "중형견이하"
    if "중형" in excluded:
        return "소형견"

    # 3) '전 견종' 류 표현 (오타 '전 견동' 포함).
    #    맹견 제한은 크기 구간이 아니라 견종 제한이므로 여기서 걸러내지 않고
    #    화면의 '필요사항'(acmpyNeedMtr)으로 따로 안내한다.
    if _ALL_BREED_PAT.search(t):
        return "전견종"

    if "대형" in t:
        return "전견종"
    if "소형" in t and "중형" in t:
        return "소형/중형견"
    if "중형" in t:
        return "중형견이하"
    if "소형" in t:
        return "소형견"
    return "정보없음"


ACCOMPANY_SCOPE_LABELS = ["전구역 동반가능", "일부구역 동반가능", "정보없음"]


def classify_accompany_scope(acmpy_type_cd: str) -> str:
    """acmpyTypeCd(동반유형코드) 텍스트를 동반 허용 범위로 정규화.

    이 필드도 코드값이 아니라 자유 서술 텍스트("전구역 동반가능" 등)로 내려오므로,
    "일부 구역만 동반 가능한데 전체 동반 가능으로 오인해 헛걸음하는" 문제를
    줄이기 위해 검색 단계에서부터 필터링할 수 있도록 정규화한다.
    """
    t = (acmpy_type_cd or "").replace(" ", "")
    if not t:
        return "정보없음"
    if "일부" in t:
        return "일부구역 동반가능"
    if "전구역" in t or "전체" in t or "전지역" in t:
        return "전구역 동반가능"
    return "정보없음"


# 관광열차는 주소가 출발역일 뿐 실제로는 여러 시도를 가로질러 이동하는 노선 상품이라,
# "가까운 곳들을 묶어 도는" 코스에 넣으면 동선이 성립하지 않는다
# (예: 서해금빛열차 contentid 1987566 — 주소는 서울 용산이지만 익산까지 간다).
#
# 유람선·선착장·나루터는 빼지 않는다. 공공데이터상 실제로 반려견 동반이 가능하고
# (이랜드크루즈 '켄넬에 들어가는 전 견종', 킹카누 나루터 '대형견 4~5마리 탑승 가능'),
# 한 지점에서 출발해 돌아오는 지역 내 장소이므로 코스에 넣어도 동선이 유지된다.
_COURSE_UNFIT_TITLE = re.compile(r'열차|트레인')
_COURSE_UNFIT_TYPES = {12, 28}  # 관광지·레포츠에만 적용 (상점 이름 오탐 방지)


def is_course_unfit(place: dict) -> bool:
    """코스 추천 후보에서 빼야 할 노선형 이동 상품인지 판단한다.

    지도와 전체 목록에서는 빼지 않는다 — 공공데이터 조회 결과 자체를 숨기지 않고,
    코스로 묶어 안내할 때만 제외한다.
    """
    if place.get("contenttypeid") not in _COURSE_UNFIT_TYPES:
        return False
    return bool(_COURSE_UNFIT_TITLE.search(place.get("title") or ""))


def reclassify_category(title: str, content_type_name: str) -> str:
    if _DOG_CAFE_PAT.search(title or ""):
        return "애견카페"
    if _CAFE_PAT.search(title or "") and content_type_name in ("음식점", "관광지"):
        return "카페"
    return content_type_name


@st.cache_data(ttl=86400, show_spinner=False)
def get_regions(service_key: str) -> list[dict]:
    """시도 목록 (법정동 코드) — 하루 1회 정도만 갱신되면 충분."""
    return api.ldong_codes(service_key)


@st.cache_data(ttl=86400, show_spinner=False)
def get_signgu(service_key: str, regn_cd: str) -> list[dict]:
    """특정 시도의 시군구 목록."""
    return api.ldong_codes(service_key, l_dong_regn_cd=regn_cd)


@st.cache_data(ttl=600, show_spinner=False)
def fetch_places(service_key: str, regn_cd: str | None, signgu_cd: str | None,
                  content_type_ids: tuple[int, ...], max_rows: int = 150) -> list[dict]:
    """지역·카테고리로 좁힌 반려동물 동반여행 장소 목록을 실시간으로 조회한다."""
    types = content_type_ids or tuple(CONTENT_TYPES.keys())
    places, seen = [], set()
    last_error = None
    for ctid in types:
        try:
            items, _total = api.area_based_list(
                service_key, l_dong_regn_cd=regn_cd, l_dong_signgu_cd=signgu_cd,
                content_type_id=ctid, num_of_rows=min(max_rows, 100),
            )
        except api.KtoApiError as e:
            last_error = e
            continue
        for it in items:
            cid = it.get("contentid")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            base_cat = CONTENT_TYPES.get(int(it.get("contenttypeid", ctid)), "기타")
            places.append({
                "contentid": cid,
                "contenttypeid": int(it.get("contenttypeid", ctid)),
                "title": it.get("title", ""),
                "content_type_name": reclassify_category(it.get("title", ""), base_cat),
                "addr1": it.get("addr1") or "정보없음",
                "mapx": float(it["mapx"]) if it.get("mapx") else None,
                "mapy": float(it["mapy"]) if it.get("mapy") else None,
                "lcls3": it.get("lclsSystm3"),
                "lDongRegnCd": it.get("lDongRegnCd"),
                "lDongSignguCd": it.get("lDongSignguCd"),
            })
        if len(places) >= max_rows:
            break
    if not places and last_error is not None:
        # 모든 카테고리 호출이 실패한 경우: "결과 0건"이 아니라 API 장애이므로
        # 빈 리스트를 그대로 캐싱하지 않고 에러를 올려 앱이 재시도 UI를 보여주게 한다.
        raise last_error
    return places[:max_rows]


@st.cache_data(ttl=600, show_spinner=False)
def fetch_nearby(service_key: str, map_x: float, map_y: float, radius: int,
                  content_type_ids: tuple[int, ...], max_rows: int = 150) -> list[dict]:
    """브라우저 GPS 좌표 기준 반경 내 반려동물 동반여행 장소를 실시간으로 조회한다 (locationBasedList2)."""
    types = content_type_ids or tuple(CONTENT_TYPES.keys())
    places, seen = [], set()
    last_error = None
    for ctid in types:
        try:
            items, _total = api.location_based_list(
                service_key, map_x=map_x, map_y=map_y, radius=radius,
                content_type_id=ctid, num_of_rows=min(max_rows, 100),
            )
        except api.KtoApiError as e:
            last_error = e
            continue
        for it in items:
            cid = it.get("contentid")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            base_cat = CONTENT_TYPES.get(int(it.get("contenttypeid", ctid)), "기타")
            places.append({
                "contentid": cid,
                "contenttypeid": int(it.get("contenttypeid", ctid)),
                "title": it.get("title", ""),
                "content_type_name": reclassify_category(it.get("title", ""), base_cat),
                "addr1": it.get("addr1") or "정보없음",
                "mapx": float(it["mapx"]) if it.get("mapx") else None,
                "mapy": float(it["mapy"]) if it.get("mapy") else None,
                "lcls3": it.get("lclsSystm3"),
                "lDongRegnCd": it.get("lDongRegnCd"),
                "lDongSignguCd": it.get("lDongSignguCd"),
                "dist": float(it["dist"]) if it.get("dist") else None,
            })
        if len(places) >= max_rows:
            break
    if not places and last_error is not None:
        raise last_error
    places.sort(key=lambda p: p.get("dist") if p.get("dist") is not None else 1e18)
    return places[:max_rows]


# 아래 세 함수는 API 오류(호출 한도 초과·일시 장애)를 예외로 그대로 올린다.
# st.cache_data는 예외가 난 결과를 저장하지 않으므로, 실패가 1시간 동안 "정보없음"으로
# 굳어지지 않고 다음 조회 때 다시 시도된다. (정상 응답인데 데이터가 없는 경우의 None만 캐시)
@st.cache_data(ttl=3600, show_spinner=False)
def _cached_pet_detail(service_key: str, content_id: str) -> dict | None:
    return api.detail_pet_tour(service_key, content_id)


@st.cache_data(ttl=3600, show_spinner=False)
def _cached_common_detail(service_key: str, content_id: str) -> dict | None:
    return api.detail_common(service_key, content_id)


@st.cache_data(ttl=3600, show_spinner=False)
def _cached_intro_detail(service_key: str, content_id: str, content_type_id: int) -> dict | None:
    return api.detail_intro(service_key, content_id, content_type_id)


def _safe(fn, *args) -> tuple[dict, str]:
    """상세 조회 한 건을 실행하고 (결과, 실패사유)를 돌려준다.

    세 종류의 상세 조회를 서로 독립적으로 처리하기 위해 호출마다 감싼다.
    하나가 막혀도 나머지는 그대로 시도된다. 실패사유는 화면 안내 문구를
    한도 초과("quota")와 일시적 오류("error")로 나누는 데 쓴다.
    """
    try:
        return (fn(*args) or {}), ""
    except api.KtoQuotaError:
        return {}, "quota"
    except api.KtoApiError:
        return {}, "error"


def _enrich_one(service_key: str, p: dict) -> dict:
    cid = p["contentid"]
    pet, pet_err = _safe(_cached_pet_detail, service_key, cid)
    common, common_err = _safe(_cached_common_detail, service_key, cid)
    intro, intro_err = _safe(_cached_intro_detail, service_key, cid, p["contenttypeid"])
    errs = [e for e in (pet_err, common_err, intro_err) if e]
    detail_error = "quota" if "quota" in errs else (errs[0] if errs else "")
    fmap = _INTRO_FIELD_MAP.get(p["contenttypeid"], {})
    opertime = intro.get(fmap.get("usetime") or "", "") or "정보없음"

    acmpy_psbl_cpam = pet.get("acmpyPsblCpam", "")
    acmpy_type_cd = pet.get("acmpyTypeCd", "")
    return {
        **p,
        "dog_size_category": classify_dog_size(acmpy_psbl_cpam),
        "accompany_scope": classify_accompany_scope(acmpy_type_cd),
        "acmpyTypeCd": acmpy_type_cd or "정보없음",
        "acmpyPsblCpam": acmpy_psbl_cpam or "정보없음",
        "acmpyNeedMtr": pet.get("acmpyNeedMtr") or "정보없음",
        "etcAcmpyInfo": pet.get("etcAcmpyInfo") or "정보없음",
        "tel": common.get("tel") or "정보없음",
        "homepage": _strip_homepage_html(common.get("homepage")),
        "overview": common.get("overview") or "",
        "opertime": opertime,
        "detail_error": detail_error,
    }


def enrich_with_details(service_key: str, places: list[dict], max_workers: int = 16) -> list[dict]:
    """화면에 실제로 보여줄 장소들에 한해 반려동물 동반조건·연락처를 실시간 조회한다.

    항목당 3건(반려동물/공통/소개)의 OpenAPI 호출이 필요해 순차 처리 시 느리므로
    스레드풀로 병렬 호출한다 (Streamlit st.cache_data는 각 contentid 단위로
    캐시되므로, 동일 장소를 반복 조회할 때는 이후 호출이 즉시 반환된다).
    """
    if not places:
        return []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        return list(ex.map(lambda p: _enrich_one(service_key, p), places))


def detail_failure(places: list[dict]) -> tuple[str, int]:
    """동반조건 상세 조회에 실패한 장소 수와 그 사유를 돌려준다.

    실패해도 화면에는 '정보없음'으로만 보여서, 데이터가 원래 없는 것인지
    조회가 막힌 것인지 구분되지 않는다. 안내 문구를 띄우기 위해 집계한다.
    """
    failed = [p for p in places if p.get("detail_error")]
    if not failed:
        return "", 0
    reason = "quota" if any(p["detail_error"] == "quota" for p in failed) else "error"
    return reason, len(failed)


def _strip_homepage_html(raw: str | None) -> str:
    """공공데이터의 homepage 값에서 실제 주소 하나만 뽑아낸다.

    이 필드는 <a href="..."> 형태로 오고, href 안에 주소가 줄바꿈으로 여러 개
    들어있는 경우도 있다(예: 선음재 contentid 3102210). 주소를 그대로 쓰면
    카드 HTML이 깨지므로, 첫 번째 http(s) 주소만 사용한다."""
    if not raw:
        return "정보없음"
    m = re.search(r'href="([^"]+)"', raw)
    candidate = m.group(1) if m else raw
    url = re.search(r"""https?://[^\s"'<>]+""", candidate)
    return url.group(0) if url else "정보없음"
