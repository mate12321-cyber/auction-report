# 배포 방식 비교 및 운영 가이드 (`auction-report`)

본 프로젝트는 **등기부 PDF 파싱, 실시간 배당·수익률 시뮬레이터, HTMX 비동기 필터링, Playwright 기반 법원 문서 PDF 생성, 주기적 경매 크롤링(`scheduler`)** 등 서버 사이드 기능이 핵심입니다.  
따라서 **컨테이너(Docker) 기반 서버 배포**를 권장하며, 예산과 운영 목적에 따른 선택지와 체크포인트를 정리했습니다.

---

## 1. 배포 방식 비교표

| 순위 | 배포 방식 | 예상 비용 | 장점 | 단점 / 유의사항 |
| :--- | :--- | :--- | :--- | :--- |
| **1순위 (무료)** | **Oracle Cloud Always Free + Docker Compose** | **$0 / 월** | ARM 4 OCPU / 24GB RAM 평생 무료로 PostgreSQL + Gunicorn + Playwright + 크롤러 여유롭게 구동 | 가입 시 카드 인증 필요, 한국 리전 ARM 인스턴스 재고 부족 시 재시도 필요 |
| **1순위 (유료)** | **클라우드 VM (Lightsail / Vultr / NCP) + Docker Compose** | **월 $10 ~ $15**<br>(2GB RAM 기준) | 인스턴스 생성·안정성·리전 선택이 가장 빠르고 안정적 | 매월 고정 서버 비용 발생 |
| **2순위** | **PaaS (Railway / Render / Fly.io)** | **월 $10 ~ $25+**<br>(무료 티어 부적합) | GitHub 연동 시 자동 빌드/배포, SSH 관리 불필요 | `web` + `scheduler` + `PostgreSQL` 분리 시 비용 증가, 무료 티어는 RAM/슬립 제한 |
| **3순위 (개인용)** | **개인 PC / Mac + Cloudflare Tunnel** | **$0 / 월** | 기존 PC 활용으로 서버비 무료, 자동 HTTPS 도메인 연결 | PC가 켜져 있어야 외부 접속 가능 |

---

## 2. 방식별 상세 안내

### 2.1 [무료 추천] Oracle Cloud Always Free + Docker Compose
* 상세 단계별 가이드는 별도 문서로 정리되어 있습니다 → [ORACLE_DEPLOY_GUIDE.md](ORACLE_DEPLOY_GUIDE.md)
* 이미 프로젝트에 준비된 [Dockerfile](../Dockerfile)과 [docker-compose.yml](../docker-compose.yml)을 그대로 사용합니다.
  * `db`: PostgreSQL 16 (`postgres_data` 볼륨 영속화)
  * `web`: 마이그레이션 + 초기 수집 후 Gunicorn(`0.0.0.0:8000`) 실행
  * `scheduler`: 6시간(`21600초`) 주기로 `python manage.py run_pipeline` 자동 실행

### 2.2 [유료 추천] 일반 클라우드 VM (AWS Lightsail / Vultr / 네이버 클라우드)
1. **서버 사양**: Ubuntu 22.04/24.04, **RAM 2GB 이상** 권장 (Playwright Chromium 메모리 고려).
2. **Docker 설치 후 실행**:
   ```bash
   sudo apt-get update && sudo apt-get install -y git docker.io docker-compose-v2
   git clone https://github.com/mate12321-cyber/auction-report.git
   cd auction-report
   cp .env.example .env
   # .env 편집 (DEBUG=False, SECRET_KEY, ALLOWED_HOSTS, API 키 등)
   docker compose up -d --build
   ```
3. **HTTPS 연결**: 앞단에 **Caddy** 또는 **Nginx**를 리버스 프록시(`localhost:8000`)로 연결.

### 2.3 [개인용] 로컬 PC / Mac + Cloudflare Tunnel
개인·소수 인원만 외부에서 접속할 때 서버비 없이 운영하는 방법입니다.
1. 로컬에서 서버 실행 (`.venv/bin/python manage.py runserver 0.0.0.0:8000` 또는 Docker Compose).
2. `cloudflared` 설치 후 터널 연결:
   ```bash
   brew install cloudflared
   cloudflared tunnel --url http://localhost:8000
   ```
   *(고정 도메인을 연결하려면 Cloudflare 계정에 도메인 등록 후 Named Tunnel 구성)*

---

## 3. 운영 배포 전 필수 체크리스트

실제 외부 공개 서버에 배포할 때는 아래 항목을 반드시 점검하세요.

1. **`.env` 운영 보안 설정** ([API_KEYS_GUIDE.md](API_KEYS_GUIDE.md) 참고)
   ```env
   DEBUG=False
   SECRET_KEY=충분히_긴_무작위_비밀키_생성
   ALLOWED_HOSTS=localhost,127.0.0.1,<서버_공인_IP>,<실제_도메인>
   ```
2. **정적 파일(`static/`) 서빙 확인**
   * `DEBUG=False`일 때는 Gunicorn 단독으로 `/static/` 파일을 서빙하지 않습니다.
   * **Caddy/Nginx**에서 `/static/` 경로를 `staticfiles/` 디렉터리로 직접 매핑하거나, Django에 `whitenoise` 미들웨어를 추가해 서빙해야 CSS/JS가 정상 로드됩니다.
3. **한글 폰트 확인 (`Dockerfile`)**
   * Linux 컨테이너에서 Playwright 법원 문서 PDF 생성 시 한글 깨짐을 방지하기 위해 [Dockerfile](../Dockerfile)에 `fonts-nanum`이 포함되어 있습니다.
4. **외부 API 도메인 화이트리스트 등록**
   * 네이버 클라우드 플랫폼(Maps) 및 네이버 개발자센터(검색) 콘솔의 **Web 서비스 URL**에 실제 배포 도메인(`https://your-domain.com`)을 반드시 추가해야 지도와 검색이 동작합니다.
5. **대법원 실시간 크롤링 활성화 여부**
   * 운영 서버에서 대법원 실시간 수집을 켜려면 `.env`에서 `CRAWLER_USE_LIVE_COURTAUCTION=True`로 전환합니다.
