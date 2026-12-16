# 외부 API 상세 발급 및 환경변수(`.env`) 등록 가이드

본 프로젝트(`auction-report`)에서 사용하는 모든 외부 API의 **단계별 발급 절차**와 **`.env` 파일 등록·적용 방법**을 정리한 가이드입니다.  
API 키가 없는 상태에서도 내부 Fallback 로직으로 모든 기능이 동작하며, 아래 절차대로 키를 발급받아 `.env`에 등록하면 실데이터 연동으로 자동 전환됩니다.

---

## 1. 한눈에 보는 API · 환경변수 매핑표

| 구분 | API / 서비스명 | 발급처 | 짝이 되는 `.env` 환경변수 | 키 미설정 시 동작 (Fallback) | 주요 사용 위치 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **공공데이터 통합** | 공공데이터포털 통합 서비스키 | [data.go.kr](https://www.data.go.kr/) | `DATA_GO_KR_API_KEY` | 아래 5개 개별 키가 비어 있으면 이 키를 공통으로 사용 | [settings.py](config/settings.py#L107-L112) |
| **실거래가** | 국토교통부 실거래가 공개시스템 API<br>(아파트·연립다세대·단독/다가구·상업업무용) | data.go.kr | `MOLIT_REAL_TRADE_API_KEY` | 반경/기간 동적 확장 규칙 기반 시세 산출 | [enrichment.py](properties/services/enrichment.py#L136) |
| **건축물대장** | 국토교통부 건축물대장 정보 서비스<br>(표제부·전유부·층별개요·승강기) | data.go.kr | `MOLIT_BUILDING_LEDGER_API_KEY` | 층수·준공연도 기반 승강기 추정 & 임차인/유형 기반 호실 구성 | [enrichment.py](properties/services/enrichment.py#L502) |
| **개별공시지가** | 국토교통부 개별공시지가 정보 서비스 | data.go.kr | `MOLIT_LAND_PRICE_API_KEY` | 토지 감정가 기반 공시지가 추정 | [enrichment.py](properties/services/enrichment.py#L55) |
| **토지이용계획** | 국토교통부 토지이용계획·토지특성정보 | data.go.kr | `MOLIT_LAND_PLAN_API_KEY` | 감정평가서 텍스트 교차검증 및 지역 해시 기반 판별 | [settings.py](config/settings.py#L111) |
| **노후도/GIS** | 국가공간정보포털(NSDI) GIS 건물통합정보 | data.go.kr | `NSDI_GIS_AGING_API_KEY` | 반경 500m 건물 유형별 노후도(%) 추정 | [settings.py](config/settings.py#L112) |
| **지도·지오코딩** | 네이버 클라우드 플랫폼 Maps<br>(Web Dynamic Map v3, 지적편집도, 거리뷰, Geocoding) | [ncloud.com](https://www.ncloud.com/) | `NCP_MAP_CLIENT_ID`<br>`NCP_MAP_CLIENT_SECRET` | 미니맵 영역을 네이버 지도·부동산 직결 카드로 대체, 기존 좌표 유지 | [enrichment.py](properties/services/enrichment.py#L275)<br>[base.html](templates/base.html#L12-L14) |
| **주변 POI 검색** | 네이버 개발자센터 지역 검색 API<br>(지하철역, 편의점 등 생활편의시설) | [developers.naver.com](https://developers.naver.com/) | `NAVER_SEARCH_CLIENT_ID`<br>`NAVER_SEARCH_CLIENT_SECRET` | 결정론적 거리/점수 Fallback | [enrichment.py](properties/services/enrichment.py#L318)<br>[enrichment.py](properties/services/enrichment.py#L381) |
| **알림 발송** | 텔레그램 Bot API | [@BotFather](https://t.me/BotFather) | `TELEGRAM_BOT_TOKEN`<br>`TELEGRAM_CHAT_ID` | 콘솔 로그/DB 발송 기록만 남기고 실제 전송 생략 | [telegram_notifier.py](analysis/services/telegram_notifier.py#L68-L69) |

---

## 2. API별 상세 발급 방법

### 2.1 공공데이터포털 (`data.go.kr`)

1. **회원가입 및 로그인**
   * [공공데이터포털(data.go.kr)](https://www.data.go.kr/) 접속 → 로그인(간편인증/공동인증서 등).
2. **필수 오픈API 검색 및 활용신청 (총 5종)**
   * 상단 검색창에서 아래 API를 각각 검색한 뒤 상세 페이지에서 **`활용신청`** 버튼을 클릭합니다.
   * 활용 목적에는 `웹 서비스` / `부동산 경매 입지·시세 분석 대시보드 개발` 정도로 입력하면 대부분 즉시 자동 승인됩니다.
     1. **실거래가**: `국토교통부 아파트 매매 실거래가 자료` (필요 시 `연립다세대`, `단독/다가구`, `상업업무용` 추가 신청)
     2. **건축물대장**: `국토교통부 건축물대장정보 서비스`
     3. **개별공시지가**: `국토교통부 개별공시지가정보 서비스`
     4. **토지이용계획**: `국토교통부 토지이용계획정보 서비스` (또는 `토지특성정보`)
     5. **노후도 GIS**: `국가공간정보포털 GIS건물통합정보조회서비스`
3. **인증키 확인 방법**
   * 우측 상단 **`마이페이지` → `데이터 활용` → `오픈API` → `활용신청 현황`** 이동.
   * 승인된 API 중 하나를 클릭하면 **일반 인증키(Encoding)**와 **일반 인증키(Decoding)**가 표시됩니다.
   * ⚠️ **중요**: Python `httpx` 요청 시 파라미터가 자동 URL 인코딩되므로 **`Decoding` 키**를 복사해 넣는 것을 권장합니다. (승인 직후 1~2시간 동안은 게이트웨이 동기화로 `SERVICE_KEY_IS_NOT_REGISTERED_ERROR`가 날 수 있으니 잠시 후 재시도하세요.)
4. **`.env` 매핑**
   * 보통 한 계정의 모든 API가 동일한 인증키를 공유하므로 **`DATA_GO_KR_API_KEY` 하나만 입력**하면 5개 개별 변수에 자동 상속됩니다([settings.py](config/settings.py#L107-L112)).
   * 특정 API만 다른 키를 발급받은 경우에만 해당 `MOLIT_*` 또는 `NSDI_*` 변수에 별도로 입력합니다.

```env
DATA_GO_KR_API_KEY=발급받은_Decoding_인증키

# (선택) 개별 키가 다를 때만 입력
MOLIT_REAL_TRADE_API_KEY=
MOLIT_BUILDING_LEDGER_API_KEY=
MOLIT_LAND_PRICE_API_KEY=
MOLIT_LAND_PLAN_API_KEY=
NSDI_GIS_AGING_API_KEY=
```

---

### 2.2 네이버 클라우드 플랫폼 Maps (`ncloud.com`)
> 리포트 섹션 3의 **내장 네이버 미니맵, 지적편집도 켜기, 내장 거리뷰 파노라마, 주소 → 위경도 정밀 지오코딩**에 사용됩니다.

1. **콘솔 접속 및 결제수단 등록**
   * [네이버 클라우드 플랫폼(ncloud.com)](https://www.ncloud.com/) 로그인 → **`콘솔(Console)`** 이동.
   * (최초 이용 시 무료 한도 내 사용이라도 카드 등 결제수단 등록이 필요할 수 있습니다.)
2. **Application 등록**
   * 좌측 메뉴 **`Services` → `AI·NAVER API` → `Application`** 클릭 → **`Application 등록`** 버튼 클릭.
   * **Application 이름**: 예) `auction-report`
   * **Service 선택**: 아래 2개를 반드시 체크합니다.
     * `Maps` → **`Web Dynamic Map`** (지적편집도·거리뷰 파노라마 포함)
     * `Maps` → **`Geocoding`** (도로명주소를 위경도로 변환)
3. **서비스 환경(Web 서비스 URL) 등록** ⚠️ *미등록 시 지도 로딩 실패*
   * 하단 **`Web 서비스 URL`** 입력란에 로컬 및 운영 주소를 한 줄씩 추가합니다.
     * `http://127.0.0.1:8000`
     * `http://localhost:8000`
     * (추후 서버 배포 시 해당 도메인/IP 추가)
4. **인증 정보 확인 및 `.env` 매핑**
   * 등록 완료 후 Application 목록에서 **`인증 정보`** 클릭.
   * **`Client ID`** → `NCP_MAP_CLIENT_ID`
   * **`Client Secret`** → `NCP_MAP_CLIENT_SECRET`

```env
NCP_MAP_CLIENT_ID=발급받은_NCP_Client_ID
NCP_MAP_CLIENT_SECRET=발급받은_NCP_Client_Secret
```

---

### 2.3 네이버 개발자센터 지역 검색 API (`developers.naver.com`)
> 리포트 섹션 3의 **최인접 지하철역 도보거리** 및 **편의점 거리/점수(입지 점수 개편)** 실조회에 사용됩니다.  
> *(주의: 2.2의 네이버 클라우드 플랫폼 키와 별개 사이트에서 발급합니다.)*

1. **로그인 및 애플리케이션 등록**
   * [네이버 개발자센터(developers.naver.com)](https://developers.naver.com/) 로그인.
   * 상단 **`Application` → `애플리케이션 등록`** 클릭.
2. **API 및 환경 설정**
   * **애플리케이션 이름**: 예) `auction-report-search`
   * **사용 API**: **`검색`** 체크 (지역 검색 포함)
   * **비로그인 오픈 API 서비스 환경**: **`WEB 설정`** 선택 → 웹 서비스 URL에 `http://127.0.0.1:8000` 입력.
3. **키 확인 및 `.env` 매핑**
   * 등록 후 **`내 애플리케이션` → `애플리케이션 정보`**에서 확인.
   * **`Client ID`** → `NAVER_SEARCH_CLIENT_ID`
   * **`Client Secret`** → `NAVER_SEARCH_CLIENT_SECRET`

```env
NAVER_SEARCH_CLIENT_ID=발급받은_Naver_Client_ID
NAVER_SEARCH_CLIENT_SECRET=발급받은_Naver_Client_Secret
```

---

### 2.4 텔레그램 알림 봇 (`Telegram Bot API`)
> 관심 지역·최대 낙찰가율·최소 입지등급 조건을 만족하는 경매 물건 수집 시 실시간 알림을 받을 때 사용합니다.

1. **봇 토큰(`TELEGRAM_BOT_TOKEN`) 발급**
   * 텔레그램 앱에서 **`@BotFather`** 검색 후 대화 시작 (`/start`).
   * `/newbot` 명령 입력.
   * 봇 표시 이름 입력 (예: `내 경매 알림 봇`).
   * 봇 아이디(`username`) 입력 — 반드시 `bot`으로 끝나야 함 (예: `my_auction_alert_bot`).
   * 완료 메시지에 나오는 **`Use this token to access the HTTP API:`** 아래 문자열이 `TELEGRAM_BOT_TOKEN`입니다.
     * 예) `7123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxx`
2. **채팅 ID(`TELEGRAM_CHAT_ID`) 확인**
   * 방금 만든 봇(`@my_auction_alert_bot`)을 검색해 **`시작(Start)`**을 누르고 아무 메시지(예: `안녕`)를 **1회 전송**합니다.
   * 웹 브라우저 주소창에 아래 URL을 입력해 접속합니다 (`<토큰>` 부분을 본인 토큰으로 교체).
     ```text
     https://api.telegram.org/bot<토큰>/getUpdates
     ```
   * 응답 JSON 안의 `"chat":{"id": 123456789, ...}` 에서 **`id` 숫자값**이 `TELEGRAM_CHAT_ID`입니다.
     *(만약 `result: []`가 나오면 봇에게 메시지를 한 번 더 보낸 뒤 새로고침하세요.)*

```env
TELEGRAM_BOT_TOKEN=7123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TELEGRAM_CHAT_ID=123456789
```

---

## 3. `.env` 파일 생성 및 등록 방법

### 3.1 `.env` 파일 만들기
프로젝트 루트(`/Users/kimhyosang/Desktop/web_project/auction-report`)에서 터미널로 `.env.example`을 복사합니다.

```bash
cd /Users/kimhyosang/Desktop/web_project/auction-report
cp .env.example .env
```

이후 편집기로 `.env` 파일을 엽니다. (예: `open -e .env` 또는 VS Code / `nano .env`)

### 3.2 작성 시 주의사항
* `=` 앞뒤에 **공백을 넣지 마세요.** (`KEY = value` ❌ → `KEY=value` ✅)
* 값 양쪽에 **따옴표(`"`, `'`)를 굳이 감싸지 마세요.**
* 사용하지 않을 키는 빈 값(`KEY=`)으로 두면 자동으로 Fallback 모드로 동작합니다.

### 3.3 전체 `.env` 작성 예시

```env
# Django 기본 설정
SECRET_KEY=django-insecure-change-me-in-production
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1,0.0.0.0
DATABASE_URL=sqlite:///db.sqlite3
TIME_ZONE=Asia/Seoul

# 1. 공공데이터포털 (Decoding 키)
DATA_GO_KR_API_KEY=여기에_공공데이터_Decoding_키_입력
MOLIT_REAL_TRADE_API_KEY=
MOLIT_BUILDING_LEDGER_API_KEY=
MOLIT_LAND_PRICE_API_KEY=
MOLIT_LAND_PLAN_API_KEY=
NSDI_GIS_AGING_API_KEY=

# 2. 네이버 클라우드 플랫폼 Maps
NCP_MAP_CLIENT_ID=여기에_NCP_Client_ID
NCP_MAP_CLIENT_SECRET=여기에_NCP_Client_Secret

# 3. 네이버 개발자센터 지역 검색 API
NAVER_SEARCH_CLIENT_ID=여기에_Naver_Search_Client_ID
NAVER_SEARCH_CLIENT_SECRET=여기에_Naver_Search_Client_Secret

# 4. 텔레그램 알림 봇
TELEGRAM_BOT_TOKEN=여기에_텔레그램_봇_토큰
TELEGRAM_CHAT_ID=여기에_채팅_ID

# 5. 알림 임계치 및 크롤러 동작 설정
ALERT_DEFAULT_MAX_PRICE_RATIO=80.0
ALERT_DEFAULT_MIN_LOCATION_GRADE=B
CRAWLER_MIN_DELAY_SEC=1.5
CRAWLER_MAX_DELAY_SEC=3.5
CRAWLER_USE_LIVE_COURTAUCTION=False
```

---

## 4. 등록 후 적용 및 확인 방법

1. **환경변수 로드 확인**
   ```bash
   .venv/bin/python manage.py shell -c "from django.conf import settings; print('DATA_GO_KR:', bool(settings.DATA_GO_KR_API_KEY), 'NCP:', bool(settings.NCP_MAP_CLIENT_ID), 'NAVER:', bool(settings.NAVER_SEARCH_CLIENT_ID), 'TG:', bool(settings.TELEGRAM_BOT_TOKEN))"
   ```
   * 입력한 항목이 `True`로 출력되면 정상 인식된 것입니다.

2. **기존 DB 물건에 실데이터 반영**
   ```bash
   .venv/bin/python manage.py enrich_properties
   ```

3. **개발 서버 재시작**
   * 실행 중인 `runserver`를 중지(`Ctrl+C`)한 뒤 다시 실행하면 `.env` 변경사항과 지도/API 키가 즉시 반영됩니다.
   ```bash
   .venv/bin/python manage.py runserver 0.0.0.0:8000
   ```
