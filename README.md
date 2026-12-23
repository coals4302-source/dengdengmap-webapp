# 댕댕맵 (DengDengMap)

반려견과 함께 갈 수 있는 여행지를 지도에서 찾고, 장소별 동반 조건을 확인하는 **반려견 동반 여행 지도 서비스**입니다. Streamlit으로 만든 웹앱입니다.

- 배포 주소: https://dengdengmap-webapp.streamlit.app/
- 무료 호스팅이라 일정 시간 접속이 없으면 앱이 잠들 수 있고, 처음 접속하면 실행되는 데 약 1분이 걸릴 수 있습니다.

## 주요 기능

- **지역·카테고리 검색**: 시도/시군구, 카테고리, 장소명 검색, 동반 형태(전 구역/일부 구역) 필터
- **내 위치 주변 찾기**: 브라우저 위치 권한을 허용하면 현재 위치 주변의 장소를 검색
- **지도 표시**: Kakao Maps JS SDK로 장소를 마커·클러스터로 표시하고 인포윈도우로 상세 정보 확인
- **동반 조건 정리**: 공공 API의 자유 텍스트 동반 조건을 견종 크기(전견종/소형견/중형견 이하 등)와 동반 형태로 분류해 카드에 표시
- **준비물 체크리스트**: 장소별 동반 시 필요 사항(`acmpyNeedMtr`, `etcAcmpyInfo`)을 정리해 표시
- **날씨·산책 적합도**: 기상청 초단기예보 기반 현재 날씨와 산책 적합도 안내
- **정보 제보**: 장소 정보가 실제와 다를 때 제보를 남기면 Supabase에 저장되고, 해당 장소 카드에 제보 배지가 표시됨
- **코스 추천**: AI(Gemini → OpenRouter 무료 모델)로 추천하고, 모두 실패하면 규칙 기반 추천으로 대체

## 아키텍처와 처리 흐름

1. 사용자가 시도/시군구·카테고리를 고르거나 브라우저 위치를 허용하면, 한국관광공사 **반려동물 동반여행 API**(`KorPetTourService2`)의 `areaBasedList` / `locationBasedList` / `searchKeyword`로 목록을 조회합니다.
2. 목록을 `contentid` 기준으로 중복 제거하고 좌표를 숫자로 변환해 dict로 정규화한 뒤, 카테고리를 재분류합니다(애견카페/카페 등).
3. 화면에 보이는 장소에 대해서만 상세 3종(`detailPetTour2`, `detailCommon2`, `detailIntro2`)을 `ThreadPoolExecutor`(최대 16 스레드)로 병렬 조회하고, 동반 조건·전화·홈페이지·운영시간을 합쳐 견종 크기와 동반 형태를 분류합니다.
4. 지도는 `components.html` iframe 안에서 Kakao Maps JS SDK로 그립니다.
5. 날씨는 기상청 초단기예보(`VilageFcstInfoService_2.0/getUltraSrtFcst`)를 30분 캐시로 조회하며, 실패하면 안내 문구를 보여줍니다.
6. 제보는 Supabase REST API(`reports` 테이블)에 저장하고, 카드의 제보 배지는 KTO `contentid`로 연결해 조회합니다.
7. 코스 추천은 **Gemini → OpenRouter 무료 모델 → 규칙 기반** 순서로 시도합니다. 전체 시간 예산(70초) 안에 유효한 응답을 못 받으면 규칙 기반 추천으로 전환합니다.

```
사용자 ─ Streamlit UI(app.py)
          ├─ pet_places.py ─ kto_pet_api.py ─ 한국관광공사 반려동물 동반여행 API
          ├─ 기상청 초단기예보 API
          ├─ Kakao Maps JS SDK (iframe)
          ├─ Supabase REST (제보 저장·조회)
          └─ 코스 추천: Gemini → OpenRouter 무료 모델 → 규칙 기반
```

## 모듈 구조

| 파일 | 역할 |
|---|---|
| `app.py` | Streamlit UI, 기상청 날씨(`get_weather`), 카카오 지도 HTML(`build_map_html`), 제보(`submit_feedback`, `get_report_counts`), 코스 추천(`recommend_course`, `ai_recommend_course`, `enrich_ai_course`), 오류 로그 마스킹(`_log_err`) |
| `pet_places.py` | API 응답 정규화·분류·캐시·병렬 상세 조회(`fetch_places`, `fetch_nearby`, `enrich_with_details`, `classify_dog_size`, `classify_accompany_scope`, `is_course_unfit`, `detail_failure`) |
| `kto_pet_api.py` | 반려동물 동반여행 API 클라이언트(공유 `requests.Session`, 한도 초과 구분 `KtoQuotaError`) |
| `requirements.txt` | 의존성(버전 고정) |
| `.streamlit/config.toml` | Streamlit 테마 설정(light) |

## 설계 결정과 오류 해결 사례

- **실패 결과는 캐시하지 않기** — `st.cache_data`는 함수가 정상 반환한 값을 저장하므로, 실패 시 `None`/빈 목록을 반환하면 그 실패가 캐시에 남습니다. 전체 카테고리 조회 실패가 "0건"으로 10분간 캐시되던 문제(`1bbdf98`)와 상세 조회 실패가 1시간 캐시되던 문제(`37de911`)를, 실패 시 예외를 그대로 올리도록 바꿔 해결했습니다.
- **일일 한도 초과를 구분해 안내** — 배포본에서 동반 조건이 모든 장소에 "정보없음"으로 나온 원인이 공공데이터 일일 요청 한도 초과(오퍼레이션별 적용)였습니다. 한도 초과를 `KtoQuotaError`로 구분하고, 실패한 장소 수와 사유(한도 초과/일시 오류)를 화면에 안내하도록 했습니다(`0b5a739`). 이후 HTTP 연결 재사용과, 한도 초과 시 해당 오퍼레이션 호출을 300초간 건너뛰는 처리를 추가했습니다(`98418a8`).
- **상세 조회 병렬화** — 화면에 보이는 장소만 상세 조회하고 스레드풀로 병렬 호출해, 커밋 본문 기준 응답 시간을 약 45초에서 약 2초로 줄였습니다(`8a2316f`).
- **"대형견 제외" 표현 오분류 수정** — "맹견 및 대형견 제외 동반 가능" 같은 문구가 전견종으로 분류되던 문제입니다. 하나의 정규식이 앞의 '맹견'만 잡고 겹친 '대형'을 놓치던 것이 원인이어서, 제외 표현을 크기별로 따로 검사하도록 바꿨습니다(`dfdbf52`). 분류 우선순위는 체중 상한(kg 이하/미만) → 제외 표현 → 전견종 표현 → 크기 단어 순입니다.
- **HTTPS 배포본의 mixed-content 차단** — `components.html`의 srcdoc iframe에서는 `location`이 `about:srcdoc`으로 보여 카카오 SDK가 일부 리소스를 `http://`로 요청했고, HTTPS 배포본에서 브라우저가 이를 차단했습니다. 스크립트 주입 지점을 가로채 `https://`로 교정하는 shim을 SDK 앞에 추가했습니다(`bfc601e`).
- **AI 응답 검증** — 프롬프트에서 후보 목록의 장소명을 그대로 쓰고 좌표·URL을 만들지 않도록 지시합니다. 응답은 JSON 배열인지 검사하고, 후보(상위 20곳)에 정확히 있는 제목이 일정 개수 미만이면 거부하고 다음 모델로 넘어갑니다. 제목 매칭은 정확 일치 또는 유사도 0.8 이상(`difflib`)만 허용하고, 매칭되지 않으면 좌표 없이 표시해 잘못된 위치 연결을 막습니다(`af4e309`, `895bce4`, `2ceaa4d`, `03cdce5`).
- **인증키 노출 차단** — 오류 원문에는 요청 URL의 `serviceKey`가 섞일 수 있어, 화면에는 안내 문구만 표시하고 원문은 서버 로그에만 남깁니다. 로그에서도 `serviceKey`/`apikey`/`key=` 값은 `***`로 마스킹합니다(`f55e0a5`).
- **제보 배지 연결 기준** — 제보를 장소명이 아닌 `contentid`로 연결해 같은 이름의 체인점에 잘못 표시되는 것을 막았습니다(`895bce4`). 제보 저장소는 Notion에서 Supabase로 바꿨습니다(`ed6045a`).

캐시 TTL: 지역·시군구 코드 24시간, 장소 목록·주변 검색 10분, 장소 상세 1시간, 날씨 30분, 제보 건수 2분.

## 기술 스택

- Python, Streamlit 1.58.0, pandas 3.0.1, requests 2.32.5, python-dotenv 1.2.2, streamlit-geolocation 0.0.10
- 외부 서비스: 한국관광공사 반려동물 동반여행 API, 기상청 단기예보 API, Kakao Maps JS SDK, Supabase(REST), Google Gemini API, OpenRouter
- 배포: Streamlit Community Cloud

## 로컬 실행 방법

```bash
pip install -r requirements.txt
streamlit run app.py
```

키는 `.streamlit/secrets.toml`(git 제외) 또는 환경변수/`.env`로 설정합니다. `app.py`의 `_get_secret`은 `st.secrets` → 환경변수 순으로 읽습니다. 값은 저장소에 넣지 않습니다.

| 이름 | 용도 |
|---|---|
| `DATA_API_KEY` | 반려동물 동반여행 API 인증키(공공데이터포털) |
| `KMA_API_KEY` | 기상청 초단기예보 인증키 |
| `KAKAO_JS_KEY` | Kakao Maps JavaScript 키 |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | 제보 저장·조회(Supabase) |
| `GEMINI_API_KEY` | AI 코스 추천 1순위(선택) |
| `GEMINI_MODEL` | 사용할 Gemini 모델 목록, 쉼표 구분(선택, 기본값 있음) |
| `OPENROUTER_API_KEY` | AI 코스 추천 예비(선택) |
| `OPENROUTER_MODEL` | 사용할 OpenRouter 모델 목록, 쉼표 구분(선택, 기본값 있음) |

AI 키가 없거나 모두 실패하면 규칙 기반 코스 추천이 동작합니다.

## 데이터 출처

- 한국관광공사 반려동물 동반여행 서비스(공공데이터포털 제공 OpenAPI)
- 기상청 단기예보(공공데이터포털 제공 OpenAPI)
- 이 서비스는 위 공공데이터를 활용해 만들었으며, 공공데이터포털에서 제공하는 데이터를 이용합니다.

## 한계

- 장소별 동반 조건은 공공 데이터의 자유 텍스트를 규칙으로 분류한 결과라 실제와 다를 수 있습니다. 방문 전 시설에 확인하는 것을 권장합니다.
- 공공 데이터 자체에 주소와 좌표가 맞지 않는 장소가 있어, 지도 위치가 실제와 다를 수 있습니다.
- 공공 API의 일일 호출 한도에 걸리면 동반 조건을 일시적으로 가져오지 못할 수 있습니다(이 경우 화면에 안내합니다).
- AI 코스 추천은 무료 모델에 의존해 응답 품질과 가용성이 일정하지 않으며, 실패하면 규칙 기반으로 대체됩니다.
- 실제 이용자 수나 성능 지표는 측정하지 않았습니다.

## 팀

2인 팀 **유채**가 만들었습니다. 개발에는 Claude Code 등 AI 코딩 도구를 활용했고, 해당 커밋에는 `Co-Authored-By` 공동 작성자 표기가 남아 있습니다.
