# AGENTS.md

이 문서는 `auction-report` 프로젝트에서 작업하는 AI 코딩 에이전트를 위한 프로젝트 컨텍스트, 실행 명령어, 아키텍처 및 작업 규칙을 정의합니다.

## 1. 프로젝트 개요

- **프로젝트명:** 전국 확장형 주거·수익형 법원경매 모니터링 & 입지·권리분석 리포트 대시보드
- **핵심 기능:**
  - 법원경매 물건(아파트, 빌라/연립다세대, 다가구, 근린주택) 수집 및 주소 정규화(`unique_addr_hash`)
  - 감정가 적정성 검증(토지·건물 분리, 공시지가 비교, 동적 반경 확장 실거래가 비교)
  - 지형·도로·입지 정밀 분석(역세권, 500m 노후도, 정비구역, 경사/형상, 공도/사도) 및 100점 등급화
  - 권리분석(인수권리·불법증축·주의사항 탐지) 및 예상 입찰가 연동 실시간 배당·수익률(ROI/Cap Rate) 시뮬레이터
  - 접이식 Master-Detail 한 페이지 보고서 대시보드 및 PDF/인쇄 출력 지원

## 2. 기술 스택

- **Backend:** Python 3.14 (`.venv`), Django 6.1.4, `django-environ`, `gunicorn`
- **Database:** SQLite (`db.sqlite3`, 로컬 기본값) / PostgreSQL (`psycopg2-binary`, 운영 확장용)
- **Crawler & Parser:** `Playwright`, `httpx`, `BeautifulSoup4`, `lxml`, `PyMuPDF` (`pymupdf`, `pymupdf4llm`, `pymupdf_layout`)
- **Frontend:** Django Templates, Vanilla JS, HTMX, CSS (`@media print` 보고서 레이아웃)

## 3. 자주 쓰는 명령어

모든 Python/Django 명령은 프로젝트 루트의 `.venv/bin/python`을 사용합니다.

```zsh
# 로컬 서버 원클릭 실행 (가상환경/마이그레이션/초기 파이프라인/서버 실행)
./run_local.sh

# 개발 서버 실행
.venv/bin/python manage.py runserver 0.0.0.0:8000

# DB 마이그레이션
.venv/bin/python manage.py makemigrations
.venv/bin/python manage.py migrate

# 전체 테스트 실행
.venv/bin/python manage.py test

# 앱별 테스트 실행 예시
.venv/bin/python manage.py test auctions properties analysis dashboard
```

### 데이터 파이프라인 Management Commands

```zsh
# 통합 파이프라인 실행
.venv/bin/python manage.py run_pipeline --seed-regions --fast

# 단계별 개별 실행
.venv/bin/python manage.py crawl_auctions
.venv/bin/python manage.py enrich_case_details
.venv/bin/python manage.py enrich_properties
.venv/bin/python manage.py analyze_cases
```

## 4. 디렉토리 및 모듈 구조

- `config/`: Django 프로젝트 설정 (`settings.py`, `urls.py`, `wsgi.py`, `asgi.py`)
  - URL 라우팅: `/admin/`, `/api/analysis/` (`analysis.urls`), `/` (`dashboard.urls`)
- `auctions/`: 경매 사건 도메인
  - `models.py`: 경매 사건, 대상 지역, 기일 내역, 임차인, 등기부 권리 등
  - `crawler/`: `collector.py`, `pgj_live_client.py`, `session_manager.py`, `document_parsers.py`, `address_normalizer.py`, `mock_court_feed.py`
- `properties/`: 물건 마스터 및 입지·시세 보강
  - `services/enrichment.py`: 공공데이터(실거래가, 건축물대장), 브이월드(공시지가, 토지이용계획, 노후도), 네이버(지도/지오코딩/POI) 연동
- `analysis/`: 권리·배당·수익률 분석 및 알림
  - `services/rights_and_dividend.py`: 인수권리 판별 및 배당 시뮬레이션
  - `services/roi_calculator.py`: 대출/임대료/비용 반영 연 수익률 계산
  - `services/comprehensive_analysis.py`: 종합 분석 로직
  - `services/court_doc_pdf.py`, `court_original_fetcher.py`: 법원 문건/감정평가서 PDF 처리
  - `services/telegram_notifier.py`: 텔레그램 알림 발송
- `dashboard/`: 대시보드 뷰, 필터링, 정적 페이지 export, 템플릿 태그(`korean_currency.py`)
- `templates/` & `static/`: HTML 템플릿, CSS(`report.css`, `components.css`), JS(`dashboard.js`, `components.js`, `pdf_viewer.js`) — 디자인·레이아웃 상세 규칙은 [templates/AGENTS.md](templates/AGENTS.md) 참고
- `docs/`: 기획(`PRD.md`), 진행 체크리스트(`CHECKLIST.md`), API 키/배포 가이드(`API_KEYS_GUIDE.md`, `DEPLOY_GUIDE.md`, `ORACLE_DEPLOY_GUIDE.md`) 모음
- `media/court_docs/`: 수집/업로드된 법원 문건 및 PDF 파일

## 5. 개발 및 수정 시 주의사항

1. **보안 및 환경변수:**
   - `.env` 파일의 API 키(`DATA_GO_KR_API_KEY`, `VWORLD_API_KEY`, `NCP_MAP_*`, `NAVER_SEARCH_*`, `TELEGRAM_*`)나 `SECRET_KEY`를 코드에 하드코딩하거나 로그/응답에 노출하지 마세요.
   - 새 환경변수를 추가할 때는 `.env.example`과 `config/settings.py`를 함께 업데이트하세요.
2. **크롤링 및 외부 API 안전장치:**
   - `CRAWLER_USE_LIVE_COURTAUCTION` 기본값은 `False`입니다. 테스트나 로컬 검증 시 불필요한 대법원 실서버 요청을 보내지 마세요.
   - 라이브 수집 로직 수정 시 `CRAWLER_MIN_DELAY_SEC` ~ `CRAWLER_MAX_DELAY_SEC` 지연 설정을 유지하세요.
   - 외부 API 호출은 `config/settings.py`의 `CACHES`(`.cache/api_cache`)를 활용해 일일 호출 한도를 보호하세요.
3. **데이터베이스 호환성:**
   - SQLite와 PostgreSQL 모두 지원해야 하므로 특정 DB 벤더에 종속된 raw SQL 대신 표준 Django ORM을 사용하세요.
4. **도메인 표기 일관성:**
   - 한국어 UI/리포트 형식을 유지하세요.
   - 금액(억/만원), 면적($m^2$ 및 평 병기), 권리분석 용어(인수권리, 배당순위, 말소기준권리 등)의 기존 표기 규칙과 `korean_currency` 템플릿 태그를 재사용하세요.
5. **변경 후 검증:**
   - 모델 변경 시 마이그레이션 파일 생성 및 적용 여부를 확인하세요.
   - 코드 수정 후 관련 앱의 `manage.py test`를 실행해 회귀가 없는지 검증하세요.
