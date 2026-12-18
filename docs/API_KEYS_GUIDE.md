# 외부 API 상세 발급 및 환경변수(`.env`) 등록 가이드

본 프로젝트(`auction-report`)에서 사용하는 모든 외부 API의 **단계별 발급 절차, 활용목적 작성 예시, `.env` 파일 등록·적용 방법**을 정리한 가이드입니다.  
API 키가 없는 상태에서도 내부 Fallback 로직으로 모든 기능이 동작하며, 아래 절차대로 키를 발급받아 `.env`에 등록하면 실데이터 연동으로 자동 전환됩니다.

---

## 1. 한눈에 보는 API · 환경변수 매핑표

| 구분 | API / 서비스명 | 발급처 | 짝이 되는 `.env` 환경변수 | 키 미설정 시 동작 (Fallback) | 주요 사용 위치 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **공공데이터포털** | 실거래가(매매·전월세) + 건축HUB 건축물대장(ID `15134735`) | [data.go.kr](https://www.data.go.kr/) | `DATA_GO_KR_API_KEY` | 시세 동적 확장 규칙 기반 산출 / 층수 기반 승강기·호실 추정 | [settings.py](../config/settings.py#L107-L110)<br>[enrichment.py](../properties/services/enrichment.py#L136) |
| **브이월드** | 개별공시지가 + 토지이용계획·토지특성 + GIS 건물노후도 | [vworld.kr](https://www.vworld.kr/) | `VWORLD_API_KEY` | 토지 감정가 기반 공시지가 추정 / 지역 해시 기반 노후도 추정 | [settings.py](../config/settings.py#L108-L113)<br>[enrichment.py](../properties/services/enrichment.py#L55) |
| **지도·지오코딩** | 네이버 클라우드 플랫폼 Maps<br>(Web Dynamic Map v3, 지적편집도, 거리뷰, Geocoding) | [ncloud.com](https://www.ncloud.com/) | `NCP_MAP_CLIENT_ID`<br>`NCP_MAP_CLIENT_SECRET` | 미니맵 영역을 네이버 지도·부동산 직결 카드로 대체, 기존 좌표 유지 | [enrichment.py](../properties/services/enrichment.py#L275)<br>[base.html](../templates/base.html#L12-L14) |
| **주변 POI 검색** | 네이버 개발자센터 지역 검색 API<br>(지하철역, 편의점 등 생활편의시설) | [developers.naver.com](https://developers.naver.com/) | `NAVER_SEARCH_CLIENT_ID`<br>`NAVER_SEARCH_CLIENT_SECRET` | 결정론적 거리/점수 Fallback | [enrichment.py](../properties/services/enrichment.py#L318)<br>[enrichment.py](../properties/services/enrichment.py#L381) |
| **알림 발송** | 텔레그램 Bot API | [@BotFather](https://t.me/BotFather) | `TELEGRAM_BOT_TOKEN`<br>`TELEGRAM_CHAT_ID` | 콘솔 로그/DB 발송 기록만 남기고 실제 전송 생략 | [telegram_notifier.py](../analysis/services/telegram_notifier.py#L68-L69) |

---

## 2. API별 상세 발급 방법 (활용목적 예시 포함)

### 2.1 공공데이터포털 (`data.go.kr`) — 실거래가 & 건축물대장

1. **회원가입 및 로그인**: [공공데이터포털(data.go.kr)](https://www.data.go.kr/) 접속 → 로그인.
2. **필수 오픈API 검색 및 `활용신청`**:
   * **실거래가 (매매)**:
     * `국토교통부 아파트 매매 실거래가 자료` (기본)
     * `국토교통부 아파트 매매 실거래가 상세 자료` *(도로명주소·거래유형 포함 — 함께 신청 권장)*
     * `국토교통부 연립다세대 매매 실거래가 자료`, `단독/다가구 매매 실거래가 자료`, `상업업무용 부동산 매매 실거래가 자료`
   * **실거래가 (전월세 — 추후 ROI 예상 임대료 자동 산출용 권장)**:
     * `국토교통부 아파트 전월세 실거래가 자료`, `연립다세대 전월세 실거래가 자료`, `단독/다가구 전월세 실거래가 자료`
   * **건축물대장**:
     * **`국토교통부_건축HUB_건축물대장정보 서비스`** (데이터 ID: `15134735` — 표제부·승강기·층별개요·전유부 포함)
3. **활용목적 작성 예시** *(활용유형: `웹 서비스` 또는 `기타(개인 연구/분석)` 선택)*:
   * **간단 버전 (한 줄 입력란용)**:
     > 부동산 경매 물건의 시세, 입지, 건물 스펙 분석을 위한 개인용 웹 대시보드 개발
   * **상세 버전 (서술형 입력란용)**:
     > 법원 경매 부동산 물건의 객관적인 입지 및 시세 분석을 위한 개인용 웹 대시보드(`auction-report`)를 개발하고 있습니다. 대상 물건의 주변 실거래가, 건축물대장(층별·호실별 면적 및 승강기 유무) 정보를 조회하여 정량적 가치 평가와 수익률 시뮬레이션에 활용하고자 합니다. (상업적 재판매 목적 없음)
4. **인증키 확인 및 `.env` 매핑**:
   * `마이페이지` → `데이터 활용` → `오픈API` → `활용신청 현황`에서 **`Decoding` 인증키** 복사.
   * **`DATA_GO_KR_API_KEY` 하나만 입력**하면 실거래가·건축물대장에 공통 적용됩니다.

```env
DATA_GO_KR_API_KEY=발급받은_data_go_kr_Decoding_인증키
```

---

### 2.2 브이월드 (`vworld.kr`) — 공시지가 · 토지이용계획 · GIS 노후도
> 기존 국가공간정보포털(NSDI) API가 브이월드로 통합 이전되었습니다. `VWORLD_API_KEY` 하나만 입력하면 공시지가·토지이용계획·GIS 노후도에 공통 적용됩니다.

1. **회원가입 및 로그인**: [브이월드 오픈API(vworld.kr)](https://www.vworld.kr/) 접속 → 로그인.
2. **오픈API 인증키 발급 신청** *(브이월드는 API별 개별 '활용신청' 버튼이 없으며, 아래에서 **개발키 1개만 발급**받으면 모든 속성 API를 호출할 수 있습니다)*:
   * 상단 메뉴 **`오픈API` → `인증키 발급`** 이동 후 아래 항목을 입력·선택합니다.
   * **서비스명**: `경매 물건 입지·시세 분석 대시보드`
   * **서비스분류**: `국토관리` (`SCL002`)
   * **서비스유형**: `웹사이트`
   * **서비스URL**: `http://127.0.0.1:8000` *(포트 입력 제한 시 `http://localhost` 또는 저장소 URL 입력 가능, 추후 배포 도메인으로 수정)*
   * **활용API 체크**: **`국가중점 API`**, **`2D데이터 API`** 2개 선택 *(개별공시지가속성조회 `getIndvdLandPriceAttr`, 토지이용계획, GIS건물통합정보 포함)*
   * **사용기관**: 기관분류 `개인` / 기관명 `개인` / 활용사례공개 `미동의(비공개)` 선택 가능
3. **서비스설명(활용목적) 작성 예시**:
   ```text
   - 개요 : 법원 경매 부동산 물건의 입지·토지 가치·시세를 정량적으로 분석하는 개인용 웹 대시보드(auction-report)
   - 서비스대상 : 개인 연구 및 부동산 경매 물건 분석 용도 (비상업적·비공개 내부 활용)
   - 목적 : 대상 필지의 개별공시지가, 토지이용계획·용도지역, 주변 건물 노후도(GIS) 데이터를 조회하여 감정가 적정성 검증 및 입지 점수 산출에 활용
   ```
4. **`.env` 매핑** *(발급된 브이월드 개발키 **1개**를 `VWORLD_API_KEY`에 입력)*:

```env
VWORLD_API_KEY=발급받은_브이월드_개발키
```

---

### 2.3 네이버 클라우드 플랫폼 Maps (`ncloud.com`)
> 리포트 섹션 3의 **내장 네이버 미니맵, 지적편집도 켜기, 내장 거리뷰 파노라마, 주소 → 위경도 정밀 지오코딩**에 사용됩니다.

1. **콘솔 접속 및 결제수단 등록**: [네이버 클라우드 플랫폼(ncloud.com)](https://www.ncloud.com/) 로그인 → `마이페이지`에서 결제수단 등록 후 **`콘솔(Console)`** 이동 (`https://console.ncloud.com`).
2. **Application 등록** *(무료 한도 적용을 위해 반드시 신규 `Maps` 메뉴에서 등록)*:
   * **`Services` → `Application Services` → `Maps` → `Application` → `Application 등록`**
   * **Application 이름**: `auction-report`
   * **API 선택**: **`Dynamic Map`**, **`Geocoding`** 필수 체크 *(필요 시 `Static Map`, `Reverse Geocoding`, `Directions 5` 추가 선택 가능 — 미호출 시 과금 없음)*
   * **Web 서비스 URL 등록** ⚠️ *미등록 시 지도 로딩 실패*:
     * `http://127.0.0.1:8000`
     * `http://localhost:8000`
     * (추후 배포 도메인 추가)
3. **활용목적 / 설명 작성 예시**:
   * **간단 버전**:
     > 경매 부동산 물건 위치 시각화 및 주소 좌표 변환(지오코딩)용 웹 대시보드
   * **상세 버전**:
     > 부동산 경매 물건 분석 웹 애플리케이션에서 대상 물건의 도로명주소를 위·경도 좌표로 변환(Geocoding)하고, 대시보드 화면 내에 위치 지도·지적편집도·거리뷰를 표시하여 입지 조건을 확인하는 용도로 사용합니다.
4. **인증 정보 확인 및 `.env` 매핑**:
   * **`Maps` → `Application`** 목록에서 등록한 앱 우측 **`인증 정보`** 클릭 후 아래 2개 값 복사.

```env
NCP_MAP_CLIENT_ID=발급받은_NCP_Client_ID
NCP_MAP_CLIENT_SECRET=발급받은_NCP_Client_Secret
```

---

### 2.4 네이버 클라우드 `NAVER API HUB` 지역 검색 API (`ncloud.com`)
> 리포트 섹션 3의 **최인접 지하철역 도보거리** 및 **편의점 거리/점수(입지 점수 개편)** 실조회에 사용됩니다.  
> *(참고: 기존 `developers.naver.com`의 검색 API가 **네이버 클라우드 플랫폼 `NAVER API HUB`**로 이관되어 `ncloud.com` 콘솔에서 발급받습니다.)*

1. **콘솔 메뉴 이동**: [네이버 클라우드 콘솔(console.ncloud.com)](https://console.ncloud.com/) → **`Services` → `Application Services` → `NAVER API HUB`** (또는 상단 검색창에 `NAVER API HUB` 검색).
2. **Application 등록**:
   * **Application 이름**: `auction-report-search`
   * **API 선택**: **`검색` → `지역` (Local Search)** 체크.
   * **Web 서비스 URL**: `http://127.0.0.1:8000`
3. **활용목적 / 설명 작성 예시**:
   * **간단 버전**:
     > 경매 물건 주변 지하철역·편의점 등 생활편의시설 거리 분석용
   * **상세 버전**:
     > 부동산 경매 물건 분석 대시보드에서 대상 물건 반경 내 최인접 지하철역과 편의점 등 생활편의시설 위치를 검색하여 도보 거리 및 입지 점수를 산출하는 데 활용합니다.
4. **인증 정보 확인 및 `.env` 매핑**:
   * 등록한 앱의 **`인증 정보`**에서 `Client ID`, `Client Secret` 복사.

```env
NAVER_SEARCH_CLIENT_ID=발급받은_API_HUB_Client_ID
NAVER_SEARCH_CLIENT_SECRET=발급받은_API_HUB_Client_Secret
```

---

### 2.5 텔레그램 알림 봇 (`Telegram Bot API`)
> 관심 지역·최대 낙찰가율·최소 입지등급 조건을 만족하는 경매 물건 수집 시 실시간 알림을 받을 때 사용합니다.

1. **봇 토큰(`TELEGRAM_BOT_TOKEN`) 발급**:
   * 텔레그램에서 **`@BotFather`** 검색 → `/start` → `/newbot` 입력.
   * 봇 표시 이름 및 아이디(`..._bot`으로 끝나는 영문) 입력 후 발급되는 HTTP API 토큰 복사.
2. **채팅 ID(`TELEGRAM_CHAT_ID`) 확인**:
   * 만든 봇에게 **`시작(Start)`** 후 아무 메시지나 **1회 전송**.
   * 브라우저에서 `https://api.telegram.org/bot<토큰>/getUpdates` 접속 → `"chat":{"id": 123456789}` 숫자 확인.

```env
TELEGRAM_BOT_TOKEN=7123456789:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TELEGRAM_CHAT_ID=123456789
```

---

## 3. `.env` 파일 생성 및 등록 방법

### 3.1 `.env` 파일 만들기
```bash
cd /Users/kimhyosang/Desktop/web_project/auction-report
cp .env.example .env
```

### 3.2 작성 시 주의사항
* `=` 앞뒤에 **공백을 넣지 마세요.** (`KEY = value` ❌ → `KEY=value` ✅)
* 값 양쪽에 **따옴표(`"`, `'`)를 감싸지 마세요.**
* 사용하지 않을 키는 빈 값(`KEY=`)으로 두면 자동으로 Fallback 모드로 동작합니다.

### 3.3 전체 `.env` 작성 예시
```env
# Django 기본 설정
SECRET_KEY=django-insecure-change-me-in-production
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1,0.0.0.0
DATABASE_URL=sqlite:///db.sqlite3
TIME_ZONE=Asia/Seoul

# 1. 공공데이터포털 (data.go.kr Decoding 키 - 실거래가·건축HUB 건축물대장)
DATA_GO_KR_API_KEY=여기에_data_go_kr_Decoding_키_입력

# 2. 브이월드 (vworld.kr 개발키 - 공시지가·토지이용계획·GIS 노후도)
VWORLD_API_KEY=여기에_브이월드_개발키_입력

# 3. 네이버 클라우드 플랫폼 Maps
NCP_MAP_CLIENT_ID=여기에_NCP_Client_ID
NCP_MAP_CLIENT_SECRET=여기에_NCP_Client_Secret

# 4. 네이버 개발자센터 지역 검색 API
NAVER_SEARCH_CLIENT_ID=여기에_Naver_Search_Client_ID
NAVER_SEARCH_CLIENT_SECRET=여기에_Naver_Search_Client_Secret

# 5. 텔레그램 알림 봇
TELEGRAM_BOT_TOKEN=여기에_텔레그램_봇_토큰
TELEGRAM_CHAT_ID=여기에_채팅_ID

# 6. 알림 임계치 및 크롤러 동작 설정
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
   .venv/bin/python manage.py shell -c "from django.conf import settings; print('DATA_GO_KR:', bool(settings.DATA_GO_KR_API_KEY), 'VWORLD:', bool(settings.VWORLD_API_KEY), 'NCP:', bool(settings.NCP_MAP_CLIENT_ID), 'NAVER:', bool(settings.NAVER_SEARCH_CLIENT_ID), 'TG:', bool(settings.TELEGRAM_BOT_TOKEN))"
   ```
2. **기존 DB 물건에 실데이터 반영**
   ```bash
   .venv/bin/python manage.py enrich_properties
   ```
3. **개발 서버 재시작**
   ```bash
   .venv/bin/python manage.py runserver 0.0.0.0:8000
   ```
