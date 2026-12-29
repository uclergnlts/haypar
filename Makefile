# Haypar komutları. Docker yolu: setup up migrate demo test e2e check backup restore-test down
# Docker'sız yol: local-* hedefleri (README'de anlatılır).
.DEFAULT_GOAL := help
DC := docker compose
RUN := $(DC) run --rm web
TEST := $(DC) --profile test run --rm --entrypoint "" tests
PY ?= .venv/bin/python
E2E_BROWSERS ?= chromium webkit
# Pillow 13.0.0 ImageMath açığı: düzeltilmiş sürüm yok, uygulama ImageMath kullanmıyor ve TIFF kabul etmiyor (bkz. RELEASE.md).
AUDIT_IGNORE ?= --ignore-vuln CVE-2026-137940

help: ## Hedefleri listele
	@grep -E '^[a-z0-9-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-18s %s\n", $$1, $$2}'

setup: ## .env üret ve imajları derle
	python3 ops/setup_env.py
	$(DC) build
	$(DC) --profile test build tests

up: ## web, db, worker, caddy, mailpit başlat (http://localhost:8000), sağlık denetimini bekler
	$(DC) up -d --wait
	@echo "Site: http://localhost:$${HTTP_PORT:-8000}  E-posta kutusu: http://localhost:8025"

migrate: ## Veritabanı şemasını uygula
	$(RUN) migrate --noinput

demo: ## Demo verisini yükle (parolalar yalnız ilk çalıştırmada gösterilir)
	$(RUN) demo

demo-passwords: ## Demo parolalarını yeniden üret ve göster
	$(RUN) demo --passwords

otp: ## Yönetim girişi için geçerli demo doğrulama kodlarını göster
	$(RUN) demo_otp $(or $(user),denetci)

test: ## Birim, entegrasyon ve kabul testleri
	$(TEST) python manage.py test apps tests.acceptance

e2e: ## Gerçek tarayıcı testleri (Chromium ve WebKit)
	@for b in $(E2E_BROWSERS); do echo "== $$b =="; $(TEST) env E2E_BROWSER=$$b python manage.py test tests.e2e || exit 1; done

check: ## Migration farkı, lint, şablon, güvenlik ve bağımlılık denetimi
	$(TEST) sh -c "python manage.py makemigrations --check --dry-run && python manage.py check && python manage.py lint_templates && ruff check . && python manage.py collectstatic --noinput --dry-run -v 0 && pip-audit -r requirements/base.txt --require-hashes --disable-pip $(AUDIT_IGNORE)"
	$(TEST) env APP_ENV=production DEBUG=0 DEMO_ENABLED=0 SECRET_KEY=$$(python3 -c "import secrets;print(secrets.token_urlsafe(48))") PUBLIC_ORIGIN=https://denetim.haypar-denetim.com.tr ALLOWED_HOSTS=denetim.haypar-denetim.com.tr SMTP_HOST=smtp FROM_EMAIL=bilgi@haypar-denetim.com.tr SUPPORT_EMAIL=destek@haypar-denetim.com.tr OPERATOR_NAME=Deneme HOSTING_PROVIDER=Deneme MAIL_PROVIDER=Deneme TRANSFER_NOTE=Deneme python manage.py check --deploy --fail-level WARNING

backup: ## Şifreli yedek al (veritabanı + medya)
	$(RUN) backup

restore-test: ## Son yedeği yalıtılmış geçici ortama geri yükleyip doğrula
	$(RUN) restore_test

down: ## Servisleri durdur (veriler korunur)
	$(DC) down

# --- Docker'sız yol -----------------------------------------------------------
local-setup: ## Sanal ortam, bağımlılıklar, .env
	python3.12 -m venv .venv
	.venv/bin/pip install --require-hashes -r requirements/dev.txt
	python3 ops/setup_env.py local

local-migrate:
	$(PY) manage.py migrate --noinput

local-demo:
	$(PY) manage.py demo

local-up: ## Geliştirme sunucusu (http://localhost:8000). Worker'ı ayrı terminalde local-worker ile başlat
	$(PY) manage.py runserver 127.0.0.1:8000

local-worker:
	$(PY) manage.py worker

local-test:
	$(PY) manage.py test apps tests.acceptance

local-e2e:
	@for b in $(E2E_BROWSERS); do echo "== $$b =="; E2E_BROWSER=$$b $(PY) manage.py test tests.e2e || exit 1; done

local-check:
	$(PY) manage.py makemigrations --check --dry-run
	$(PY) manage.py check
	$(PY) manage.py lint_templates
	.venv/bin/ruff check .
	$(PY) manage.py collectstatic --noinput --dry-run -v 0
	.venv/bin/pip-audit -r requirements/base.txt --require-hashes --disable-pip $(AUDIT_IGNORE)
	APP_ENV=production DEBUG=0 DEMO_ENABLED=0 SECRET_KEY=$$(python3 -c "import secrets;print(secrets.token_urlsafe(48))") PUBLIC_ORIGIN=https://denetim.haypar-denetim.com.tr ALLOWED_HOSTS=denetim.haypar-denetim.com.tr SMTP_HOST=smtp FROM_EMAIL=bilgi@haypar-denetim.com.tr SUPPORT_EMAIL=destek@haypar-denetim.com.tr OPERATOR_NAME=Deneme HOSTING_PROVIDER=Deneme MAIL_PROVIDER=Deneme TRANSFER_NOTE=Deneme MEDIA_ROOT=var/media $(PY) manage.py check --deploy --fail-level WARNING

local-backup:
	$(PY) manage.py backup

local-restore-test:
	$(PY) manage.py restore_test

.PHONY: help setup up migrate demo demo-passwords otp test e2e check backup restore-test down local-setup local-migrate local-demo local-up local-worker local-test local-e2e local-check local-backup local-restore-test
