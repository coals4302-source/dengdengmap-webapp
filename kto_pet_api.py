"""한국관광공사 반려동물 동반여행 서비스(KorPetTourService2) 클라이언트.

모든 함수는 공공데이터포털 OpenAPI를 실시간으로 호출한다. 파일 데이터는 사용하지 않는다.
문서: 2026관광데이터/16. 한국관광공사_OpenAPI_활용매뉴얼(반려동물동반여행)_v4.1.docx
"""
import os
import time
import requests
from requests.adapters import HTTPAdapter

BASE_URL = "https://apis.data.go.kr/B551011/KorPetTourService2"
MOBILE_APP = "DengDengMap"

# 장소마다 상세 조회를 수백 번 호출하므로, 호출마다 HTTPS 연결(DNS·TCP·TLS)을 새로 맺으면
# 서버가 해외에 있을 때 왕복 지연이 그대로 쌓인다. 연결을 재사용하는 세션을 공유한다.
_session = requests.Session()
_session.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=32))

# 일일 호출 한도 초과(429) 뒤에는 같은 오퍼레이션을 잠시 호출하지 않는다.
# 한도가 소진된 상태에서 화면을 조작할 때마다 수백 건의 실패 호출을 반복하지 않게 하기 위함이다.
QUOTA_BLOCK_SEC = 300
_quota_block_until: dict[str, float] = {}

CONTENT_TYPES = {
    12: "관광지", 14: "문화시설", 15: "행사공연축제",
    28: "레포츠", 32: "숙박", 38: "쇼핑", 39: "음식점",
}
CONTENT_TYPE_BY_NAME = {v: k for k, v in CONTENT_TYPES.items()}


class KtoApiError(Exception):
    pass


class KtoQuotaError(KtoApiError):
    """공공데이터 일일 요청 한도를 모두 사용한 경우.

    한도는 오퍼레이션별로 따로 적용되고 자정에 초기화된다. 일시적 통신 오류와
    달리 재시도해도 그날은 풀리지 않으므로, 화면에 다른 안내를 보여주기 위해
    별도 예외로 구분한다.
    """


def _block_quota(operation: str) -> None:
    _quota_block_until[operation] = time.monotonic() + QUOTA_BLOCK_SEC


def _get(operation: str, params: dict, service_key: str, timeout: int = 20) -> dict:
    if not service_key:
        raise KtoApiError("장소 조회용 인증키(DATA_API_KEY)가 설정되지 않았습니다.")
    if time.monotonic() < _quota_block_until.get(operation, 0.0):
        raise KtoQuotaError(f"[{operation}] 호출 한도 초과 직후라 잠시 호출을 건너뜁니다.")
    req_params = {
        "serviceKey": service_key,
        "MobileOS": "ETC",
        "MobileApp": MOBILE_APP,
        "_type": "json",
        **params,
    }
    try:
        resp = _session.get(f"{BASE_URL}/{operation}", params=req_params, timeout=timeout)
        if resp.status_code == 429 or "LIMITED_NUMBER_OF_SERVICE_REQUESTS" in resp.text[:600]:
            _block_quota(operation)
            raise KtoQuotaError(f"[{operation}] 일일 호출 한도를 초과했습니다.")
        resp.raise_for_status()
    except KtoQuotaError:
        raise
    except requests.exceptions.RequestException as e:
        if getattr(e.response, "status_code", None) == 429 or "LIMITED_NUMBER_OF_SERVICE_REQUESTS" in getattr(e.response, "text", ""):
            _block_quota(operation)
            raise KtoQuotaError(f"[{operation}] 오늘 조회 한도를 모두 사용했습니다.") from e
        raise KtoApiError(f"[{operation}] 장소 정보 서버 연결에 실패했습니다: {e}") from e
    try:
        data = resp.json()
    except ValueError as e:
        raise KtoApiError(f"[{operation}] 응답을 JSON으로 해석하지 못했습니다: {resp.text[:200]}") from e
    header = data.get("response", {}).get("header", {})
    if header.get("resultCode") != "0000":
        raise KtoApiError(f"[{operation}] {header.get('resultCode')}: {header.get('resultMsg')}")
    return data["response"]["body"]


def _items(body: dict) -> list[dict]:
    items = body.get("items")
    if not items:
        return []
    item = items.get("item", [])
    if isinstance(item, dict):
        return [item]
    return item


def area_based_list(service_key: str, *, l_dong_regn_cd: str | None = None,
                     l_dong_signgu_cd: str | None = None,
                     content_type_id: int | None = None,
                     page_no: int = 1, num_of_rows: int = 100,
                     arrange: str = "O") -> tuple[list[dict], int]:
    """지역 기반 반려동물 동반여행 목록 조회 (areaBasedList2)."""
    params = {"pageNo": page_no, "numOfRows": num_of_rows, "arrange": arrange}
    if l_dong_regn_cd:
        params["lDongRegnCd"] = l_dong_regn_cd
    if l_dong_signgu_cd:
        params["lDongSignguCd"] = l_dong_signgu_cd
    if content_type_id:
        params["contentTypeId"] = content_type_id
    body = _get("areaBasedList2", params, service_key)
    return _items(body), int(body.get("totalCount", 0))


def location_based_list(service_key: str, *, map_x: float, map_y: float,
                         radius: int = 3000, content_type_id: int | None = None,
                         page_no: int = 1, num_of_rows: int = 100,
                         arrange: str = "S") -> tuple[list[dict], int]:
    """위치 기반(내 주변) 반려동물 동반여행 목록 조회 (locationBasedList2)."""
    params = {
        "pageNo": page_no, "numOfRows": num_of_rows, "arrange": arrange,
        "mapX": map_x, "mapY": map_y, "radius": min(radius, 20000),
    }
    if content_type_id:
        params["contentTypeId"] = content_type_id
    body = _get("locationBasedList2", params, service_key)
    return _items(body), int(body.get("totalCount", 0))


def search_keyword(service_key: str, *, keyword: str,
                    content_type_id: int | None = None,
                    page_no: int = 1, num_of_rows: int = 100,
                    arrange: str = "O") -> tuple[list[dict], int]:
    """키워드 검색 조회 (searchKeyword2)."""
    params = {
        "pageNo": page_no, "numOfRows": num_of_rows, "arrange": arrange,
        "keyword": keyword,
    }
    if content_type_id:
        params["contentTypeId"] = content_type_id
    body = _get("searchKeyword2", params, service_key)
    return _items(body), int(body.get("totalCount", 0))


def detail_pet_tour(service_key: str, content_id: str) -> dict | None:
    """반려동물 동반 상세정보 조회 (detailPetTour2) — 동반유형/동반가능동물/필요사항 등."""
    body = _get("detailPetTour2", {"contentId": content_id}, service_key)
    items = _items(body)
    return items[0] if items else None


def detail_common(service_key: str, content_id: str) -> dict | None:
    """공통정보 조회 (detailCommon2) — 개요/전화번호/홈페이지/이미지."""
    body = _get("detailCommon2", {"contentId": content_id}, service_key)
    items = _items(body)
    return items[0] if items else None


def detail_intro(service_key: str, content_id: str, content_type_id: int) -> dict | None:
    """소개정보 조회 (detailIntro2) — 운영시간/휴무일/주차 등 (타입별 필드 상이)."""
    body = _get("detailIntro2", {"contentId": content_id, "contentTypeId": content_type_id}, service_key)
    items = _items(body)
    return items[0] if items else None


def ldong_codes(service_key: str, l_dong_regn_cd: str | None = None) -> list[dict]:
    """법정동 코드 조회 (ldongCode2). regn_cd 없으면 시도 목록, 있으면 해당 시도의 시군구 목록."""
    params = {"numOfRows": 100, "pageNo": 1}
    if l_dong_regn_cd:
        params["lDongRegnCd"] = l_dong_regn_cd
    body = _get("ldongCode2", params, service_key)
    return _items(body)
