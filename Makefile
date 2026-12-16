PY=.venv/bin/python
.PHONY: prepare setup test e2e demo api web verify configure init deploy health clock backup build pages check-pages live

prepare:
	uv sync --locked --group deploy
	npm --prefix web ci

setup: prepare
	cd web && npx playwright install chromium webkit

test:
	$(PY) -m pytest -q --cov=trainer --cov-report=term-missing

e2e:
	$(PY) -m ops.e2e

demo:
	$(PY) -m ops.demo

api:
	$(PY) manage.py migrate --no-input
	$(PY) manage.py init_push
	$(PY) manage.py runserver 127.0.0.1:8196

web:
	npm --prefix web run dev

verify:
	.venv/bin/ruff check trainer tests ops manage.py modal_app.py english-trainer
	$(PY) manage.py check
	$(PY) manage.py makemigrations --dry-run --check
	npm --prefix web run check
	cd web && npx prettier --check src tests/*.mjs package-pwa.mjs sw-template.js vite.config.ts tsconfig.json

configure:
	$(PY) -m ops.configure

init:
	$(PY) -m ops.cloud init

deploy:
	./ops/deploy.sh

health:
	$(PY) -m ops.cloud health

clock:
	$(PY) -m ops.cloud clock

backup:
	$(PY) -m ops.cloud backup

build:
	$(PY) -m ops.cloud build

pages: build
	$(PY) -m ops.cloud verify
	$(PY) -m ops.pages

check-pages:
	$(PY) -m ops.check_pages --wait 240

live:
	$(PY) -m ops.cloud live
