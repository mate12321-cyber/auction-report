#!/usr/bin/env zsh
set -e

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

if [ ! -f ".env" ]; then
  cp .env.example .env
fi

.venv/bin/python manage.py migrate
.venv/bin/python manage.py run_pipeline --seed-regions --fast
echo "✅ 초기 데이터 적재 완료! http://127.0.0.1:8000 에서 한 페이지 보고서 대시보드를 확인하세요."
.venv/bin/python manage.py runserver 0.0.0.0:8000
