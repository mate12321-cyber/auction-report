# 디자인 · 레이아웃 가이드 (`templates/` & `static/`)

이 문서는 `auction-report` 대시보드의 UI, 디자인 토큰, 반응형 레이아웃, 인쇄 스타일 및 프론트엔드 인터랙션 수정 시 준수해야 할 규칙을 정의합니다.

---

## 1. 디자인 철학 및 시각적 원칙

- **시인성 최우선 (고대비 · 저피로도):** 눈부심을 줄인 따뜻한 한지/크림 톤 배경(`#f5f2eb`, `#fffefa`) 위에 진한 먹색 본문(`#18181b`)과 네이비 계열 브랜드 컬러(`#172554`, `#1d4ed8`)를 사용합니다.
- **직관적 신호등 상태 컬러:** 권리·위험·적정성 판단 결과는 안전(초록), 주의(황색), 위험(적색) 3단계 토큰으로 일관되게 표현합니다.
- **한국어 가독성:** `Pretendard` 우선 폰트 스택, 기본 본문 `16px`, `line-height: 1.6`, `word-break: keep-all`, `overflow-wrap: anywhere`를 유지해 단어 잘림과 가로 스크롤을 방지합니다.

---

## 2. 디자인 토큰 (`static/css/report.css` `:root`)

새로운 UI 요소를 추가할 때는 임의의 HEX 색상을 하드코딩하지 말고 `:root`에 정의된 CSS 변수를 재사용하세요.

| 구분 | CSS 변수 | 기본값 | 용도 |
| :--- | :--- | :--- | :--- |
| 배경 | `--bg-page` | `#f5f2eb` | 전체 페이지 배경 |
| 배경 | `--bg-surface` | `#fffefa` | 카드, 헤더, 사이드바 표면 |
| 배경 | `--bg-subtle` | `#f8f6f0` | 보조 영역, 테이블 헤더/줄무늬 |
| 테두리 | `--border-color` | `#d6d1c4` | 기본 구분선 및 카드 외곽선 |
| 테두리 | `--border-strong` | `#b8b1a0` | 강조 구분선 및 입력창 테두리 |
| 텍스트 | `--text-primary` | `#18181b` | 제목 및 핵심 본문 |
| 텍스트 | `--text-secondary` | `#3f3d38` | 보조 본문 및 레이블 |
| 텍스트 | `--text-muted` | `#57534e` | 부가 설명, 단위, 힌트 |
| 브랜드 | `--brand-primary` | `#172554` | 헤더 타이틀, 주요 강조 |
| 브랜드 | `--brand-accent` | `#1d4ed8` | 활성 탭, 포커스, 액션 포인트 |
| 상태(안전) | `--safe-bg` / `--safe-text` / `--safe-border` | `#ecfdf5` / `#14532d` / `#6ee7b7` | 안전 물건, 인수권리 없음 |
| 상태(주의) | `--warn-bg` / `--warn-text` / `--warn-border` | `#fffbeb` / `#92400e` / `#fcd34d` | 확인 필요, 경계 지표 |
| 상태(위험) | `--danger-bg` / `--danger-text` / `--danger-border` | `#fef2f2` / `#991b1b` / `#fca5a5` | 인수권리, 위반건축물, Red Flag |

---

## 3. 핵심 레이아웃 구조

### 3.1 상단 스티키 헤더 (`.top-header`)
- `position: sticky; top: 0; z-index: 40;`으로 스크롤 시에도 상단에 고정됩니다.
- 좌측 목록 토글(`#sidebar-toggle-btn`), 드롭다운 필터 패널(`#top-filter-form`), 활성 필터 요약 바(`#active-filter-bar`)로 구성됩니다.
- 헤더 높이는 `--header-height` CSS 변수와 연동되므로 헤더 내부 여백이나 줄바꿈 구조를 변경할 때 사이드바 `max-height` 및 `top` 계산이 어긋나지 않는지 확인하세요.

### 3.2 접이식 Master-Detail 워크스페이스 (`#workspace-layout.workspace-layout`)
- **기본(데스크탑):** `grid-template-columns: 460px minmax(0, 1fr);`
  - 좌측 `.master-sidebar` (`#master-case-list-container`): `460px` 고정 폭, 내부 스크롤(`max-height: calc(100vh - var(--header-height, 124px))`), 동일 사건번호 아코디언 그룹 및 3줄 핵심 카드 레이아웃.
  - 우측 `.detail-report-pane` (`#report-detail-container`): 1페이지 종합 분석 보고서 영역 (`minmax(0, 1fr)`로 그리드 넘침 방지).
- **접힘 상태(`.sidebar-collapsed`):** `grid-template-columns: 0px minmax(0, 1fr);`로 전환되어 보고서를 전체 화면으로 확장합니다.

---

## 4. 반응형 브레이크포인트

`static/css/report.css`와 `static/css/components.css`의 미디어 쿼리 기준을 따릅니다.

- **`@media (max-width: 1080px)`:** 좁은 데스크탑·태블릿 가로 화면 대응 (그리드 열 축소 및 패딩 조정).
- **`@media (max-width: 900px)`:** 중간 뷰포트(2열 카드/테이블 재배치).
- **`@media (max-width: 768px)` (모바일 전환 기준):**
  - 좌측 `.master-sidebar`가 시트/드로어 형태로 전환되고 `.mobile-sidebar-topbar`, `.mobile-sidebar-quickbar`가 활성화됩니다.
  - 하단 고정 내비게이션(`.mobile-bottom-bar`)과 배경 딤(`.mobile-sheet-backdrop`)이 표시됩니다.
  - `components.css`의 커스텀 드롭다운(`CustomSelect`)이 화면 하단 바텀시트(Bottom Sheet)로 전환됩니다.
  - 모바일 시트가 열릴 때 `html.mobile-scroll-locked` / `body.mobile-scroll-locked`로 배경 스크롤을 잠급니다.

---

## 5. 인쇄 및 PDF 출력 규칙 (`@media print`)

- 화면 전용 UI(상단 헤더, 필터, 좌측 목록 패널, 토글 버튼, 모바일 하단 바, 맨 위로 버튼, 토스트 등)에는 반드시 `.no-print` 클래스를 부여해 인쇄 시 숨깁니다.
- `report.css` 및 `components.css` 하단의 `@media print` 블록에서 A4 용지 출력 시 여백, 테두리, 툴팁 숨김, 섹션 끊김 방지가 적용됩니다. 보고서 섹션 마크업을 수정한 뒤에는 브라우저 인쇄 미리보기로 레이아웃이 깨지지 않는지 확인하세요.

---

## 6. 파일별 역할 및 수정 가이드

### 템플릿 (`templates/`)
- [base.html](file:///Users/kimhyosang/Desktop/web_project/auction-report/templates/base.html): HTML 골격, HTMX(`1.9.12`), Chart.js(`4.4.4`), 네이버 지도 JS v3(조건부), CSS/JS 로드. 정적 파일 수정 시 `?v=YYYYMMDD_N` 캐시 버스팅 파라미터를 함께 올려주세요.
- [dashboard/index.html](file:///Users/kimhyosang/Desktop/web_project/auction-report/templates/dashboard/index.html): 상단 헤더/필터 폼, Master-Detail 컨테이너, 모바일 하단 바.
- `templates/dashboard/partials/`:
  - `case_list.html`: 좌측 목록 카드 및 동일 사건 아코디언.
  - `report_detail.html`: 우측 종합 분석 보고서 본문.
  - `registry_and_dividend_block.html`, `dividend_table.html`: 등기부 업로드 및 배당 시뮬레이터 HTMX 부분 갱신 타겟.

### 스타일 & 스크립트 (`static/`)
- [report.css](file:///Users/kimhyosang/Desktop/web_project/auction-report/static/css/report.css): 디자인 토큰, Master-Detail 레이아웃, 보고서 섹션, 반응형, `@media print`.
- [components.css](file:///Users/kimhyosang/Desktop/web_project/auction-report/static/css/components.css): 커스텀 드롭다운(`CustomSelect`), 도움말 툴팁(`.c-tip-btn`), 공통 컴포넌트 스타일.
- [dashboard.js](file:///Users/kimhyosang/Desktop/web_project/auction-report/static/js/dashboard.js): 사이드바 토글, 필터 상태 관리, 실시간 배당·수익률 시뮬레이터, Chart.js 레이더 차트 및 네이버 지도 연동.
- [components.js](file:///Users/kimhyosang/Desktop/web_project/auction-report/static/js/components.js): `CustomSelect`, 툴팁 초기화 및 이벤트 바인딩.
- [pdf_viewer.js](file:///Users/kimhyosang/Desktop/web_project/auction-report/static/js/pdf_viewer.js): 법원 문건/감정평가서 PDF 모달 뷰어.

---

## 7. 작업 시 체크리스트

1. **HTMX 부분 갱신 후 재초기화:** `#master-case-list-container`, `#report-detail-container` 등이 HTMX로 교체될 때 `CustomSelect`, 툴팁(`.c-tip-btn`), 차트, 지도, 시뮬레이터 이벤트가 정상 재바인딩되는지 확인하세요.
2. **가로 넘침 방지:** 새 테이블이나 긴 주소/사건번호 배지를 추가할 때는 `min-width: 0`과 가로 스크롤 래퍼 또는 `overflow-wrap: anywhere`를 적용해 모바일(`375px`)에서 화면이 밀리지 않게 하세요.
3. **캐시 버스팅:** `static/css/` 또는 `static/js/` 수정 시 [base.html](file:///Users/kimhyosang/Desktop/web_project/auction-report/templates/base.html)의 `?v=...` 쿼리 문자열을 갱신하세요.
4. **표기 일관성:** 금액(억/만원), 면적($m^2$ 및 평 병기)은 기존 `korean_currency` 템플릿 태그 및 UI 표기 규칙을 그대로 따르세요.
