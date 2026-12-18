# Oracle Cloud Always Free 무료 배포 가이드 (Docker Compose)

Oracle Cloud의 **Always Free (평생 무료)** ARM 인스턴스(`VM.Standard.A1.Flex`, 최대 4 OCPU / 24GB RAM)를 이용해 비용 없이 본 서비스를 배포하는 절차입니다.

---

## 1. Oracle Cloud 가입 및 무료 VM 생성

1. **회원가입**: [Oracle Cloud Free Tier](https://www.oracle.com/cloud/free/) 가입 (본인 확인용 카드 등록 필요, 유료 전환 전까지 자동 과금되지 않음).
   * 홈 리전 선택 시 `South Korea Central (Seoul)` 또는 `South Korea North (Chuncheon)` 선택 (단, 서울 리전 ARM 재고가 부족할 경우 다른 리전이나 유료 전환 후 Always Free 한도 내 사용을 고려할 수 있음).
2. **인스턴스(VM) 생성**:
   * 콘솔 → **`Compute` → `Instances` → `Create Instance`**
   * **Image**: `Ubuntu 24.04` (또는 `22.04`)
   * **Shape**: `Ampere` → `VM.Standard.A1.Flex` 선택 후 **OCPU `2`~`4`, RAM `12GB`~`24GB`** (Always Free 한도: 총 4 OCPU / 24GB RAM 이내 무료)
   * **Networking**: Public IPv4 주소 자동 할당 선택
   * **SSH Keys**: 개인 키(`*.key`) 다운로드 보관 (`chmod 400` 권한 설정)
3. **방화벽(포트) 개방**:
   * Oracle Cloud 콘솔 → 인스턴스 상세 → **Subnet → Security List → Ingress Rules 추가**:
     * `80` (HTTP), `443` (HTTPS), 또는 테스트용 `8000` 포트 `0.0.0.0/0` 허용
   * VM 내부 Ubuntu 방화벽(`iptables` / `ufw`)에서도 포트 허용 필요:
     ```bash
     sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
     sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
     sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 8000 -j ACCEPT
     sudo netfilter-persistent save
     ```

---

## 2. 서버 접속 및 Docker 설치

로컬 터미널에서 다운로드한 SSH 키로 접속합니다.
```bash
chmod 400 ~/Downloads/ssh-key-*.key
ssh -i ~/Downloads/ssh-key-*.key ubuntu@<서버_공인_IP>
```

Ubuntu 서버에 Docker 및 Docker Compose를 설치합니다.
```bash
sudo apt-get update
sudo apt-get install -y git docker.io docker-compose-v2
sudo usermod -aG docker $USER
newgrp docker
```

---

## 3. 프로젝트 클론 및 `.env` 설정

```bash
git clone https://github.com/mate12321-cyber/auction-report.git
cd auction-report
cp .env.example .env
nano .env
```

운영 환경에 맞게 `.env`를 수정합니다 (`API_KEYS_GUIDE.md` 참고):
```env
SECRET_KEY=무작위_긴_문자열_입력
DEBUG=False
ALLOWED_HOSTS=localhost,127.0.0.1,<서버_공인_IP>,<도메인>
```

---

## 4. Docker Compose 실행

```bash
docker compose up -d --build
```

* 최초 실행 시 `db`(PostgreSQL 16), `web`(Gunicorn 8000포트), `scheduler`(6시간 주기 크롤러)가 자동 기동됩니다.
* 로그 확인:
  ```bash
  docker compose logs -f web
  ```
* 브라우저에서 `http://<서버_공인_IP>:8000`으로 접속해 대시보드를 확인합니다.

---

## 5. (선택) 도메인 + 무료 HTTPS 연결 (Caddy 권장)

도메인이 있다면 서버에 Caddy를 설치해 80/443 포트로 자동 HTTPS를 붙일 수 있습니다.
```bash
sudo apt-get install -y caddy
echo "your-domain.com {
    reverse_proxy localhost:8000
}" | sudo tee /etc/caddy/Caddyfile
sudo systemctl reload caddy
```
*(네이버 클라우드 Maps / 네이버 개발자센터 콘솔의 Web 서비스 URL에도 `https://your-domain.com`을 추가해 주세요.)*
