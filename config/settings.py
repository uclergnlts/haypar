"""Tek ayar dosyası. Ortam APP_ENV ile seçilir: local, test, production."""

import os
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env_file(path):
    """.env dosyasını okur, var olan ortam değişkenini ezmez."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file(BASE_DIR / ".env")


def env(name, default=""):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on", "evet"}


def env_list(name, default=""):
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"
APP_ENV = "test" if TESTING else env("APP_ENV", "local")
if APP_ENV not in {"local", "test", "production"}:
    raise ImproperlyConfigured("APP_ENV local, test veya production olmalı.")
IS_PRODUCTION = APP_ENV == "production"

DEBUG = env_bool("DEBUG", default=APP_ENV == "local") and not TESTING
SECRET_KEY = env("SECRET_KEY") or ("test-only-secret-key-" + "x" * 40 if TESTING else "")
BRAND_NAME = env("BRAND_NAME", "Haypar")
PUBLIC_ORIGIN = env("PUBLIC_ORIGIN", "http://localhost:8000").rstrip("/")
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")
if TESTING:
    ALLOWED_HOSTS = ["*"]
DEMO_ENABLED = env_bool("DEMO_ENABLED", default=False) and not IS_PRODUCTION
SUPPORT_EMAIL = env("SUPPORT_EMAIL")
SUPPORT_PHONE = env("SUPPORT_PHONE") or "0542 786 06 71"
# Yasal metinlerdeki işletme bilgileri. Canlıda ilk dördü boş olamaz.
OPERATOR_NAME = env("OPERATOR_NAME")
HOSTING_PROVIDER = env("HOSTING_PROVIDER")
MAIL_PROVIDER = env("MAIL_PROVIDER")
TRANSFER_NOTE = env("TRANSFER_NOTE")
OPERATOR_PLACE = env("OPERATOR_PLACE", "Ankara")
FROM_EMAIL = env("FROM_EMAIL", "no-reply@localhost")
DEFAULT_FROM_EMAIL = FROM_EMAIL
RETENTION_DAYS = int(env("RETENTION_DAYS", "365"))
LOG_LEVEL = env("LOG_LEVEL", "INFO")
TRUSTED_PROXIES = env_list("TRUSTED_PROXIES")
BACKUP_DIR = env("BACKUP_DIR", str(BASE_DIR / "backups"))
RULES_VERSION = "2026-12"

MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "var" / "media")))
FFMPEG_BIN = env("FFMPEG_BIN", "ffmpeg")
FFPROBE_BIN = env("FFPROBE_BIN", "ffprobe")

_EXAMPLE_MARKERS = ("example", "localhost", "127.0.0.1", ".test", ".invalid")


def _production_guard():
    problems = []
    if len(SECRET_KEY) < 40 or "change" in SECRET_KEY.lower():
        problems.append("SECRET_KEY eksik veya zayıf")
    if env_bool("DEBUG"):
        problems.append("DEBUG açık")
    if env_bool("DEMO_ENABLED"):
        problems.append("DEMO_ENABLED açık")
    if not ALLOWED_HOSTS or any(m in h for h in ALLOWED_HOSTS for m in _EXAMPLE_MARKERS) or "*" in ALLOWED_HOSTS:
        problems.append("ALLOWED_HOSTS örnek ya da boş")
    if not PUBLIC_ORIGIN.startswith("https://") or any(m in PUBLIC_ORIGIN for m in _EXAMPLE_MARKERS):
        problems.append("PUBLIC_ORIGIN https ve gerçek alan adı olmalı")
    for name in ("DATABASE_URL", "SMTP_HOST", "FROM_EMAIL", "SUPPORT_EMAIL", "MEDIA_ROOT", "OPERATOR_NAME", "HOSTING_PROVIDER", "MAIL_PROVIDER", "TRANSFER_NOTE"):
        if not env(name):
            problems.append(f"{name} eksik")
    for name in ("FROM_EMAIL", "SUPPORT_EMAIL"):
        if any(m in env(name) for m in _EXAMPLE_MARKERS):
            problems.append(f"{name} örnek adres")
    if problems:
        raise ImproperlyConfigured("Canlı ortam başlatılamaz: " + "; ".join(problems))


if IS_PRODUCTION:
    _production_guard()
elif not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY boş. Önce `make setup` veya `make local-setup` çalıştır.")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "apps.core",
    "apps.accounts",
    "apps.catalog",
    "apps.listings",
    "apps.messaging",
    "apps.moderation",
    "apps.insights",
]

MIDDLEWARE = [
    "apps.core.middleware.RequestContextMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.AppErrorMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
AUTH_USER_MODEL = "accounts.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context.site",
            ],
            "builtins": ["apps.core.templatetags.haypar"],
        },
    }
]


def _database(url):
    if not url:
        raise ImproperlyConfigured("DATABASE_URL boş.")
    parts = urlparse(url)
    if parts.scheme not in {"postgres", "postgresql"}:
        raise ImproperlyConfigured("DATABASE_URL postgresql:// ile başlamalı.")
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parts.path.lstrip("/")),
        "USER": unquote(parts.username or ""),
        "PASSWORD": unquote(parts.password or ""),
        "HOST": parts.hostname or "",
        "PORT": str(parts.port or ""),
        "CONN_MAX_AGE": 0 if TESTING else 60,
        "CONN_HEALTH_CHECKS": True,
    }


DATABASES = {"default": _database(env("DATABASE_URL"))}

AUTHENTICATION_BACKENDS = ["apps.accounts.backends.EmailBackend"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
if TESTING:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

LOGIN_URL = "/giris/"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "apps.core.views.csrf_failure"
OTP_TOTP_ISSUER = BRAND_NAME

LANGUAGE_CODE = "tr"
TIME_ZONE = "Europe/Istanbul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = Path(env("STATIC_ROOT", str(BASE_DIR / "var" / "static")))
STATIC_ROOT.mkdir(parents=True, exist_ok=True)
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if (DEBUG or TESTING)
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}

# Yüklemeler bellekte tutulmaz, doğrudan geçici dosyaya yazılır.
FILE_UPLOAD_HANDLERS = ["django.core.files.uploadhandler.TemporaryFileUploadHandler"]
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 24_000_000
MAX_VIDEO_BYTES = 50 * 1024 * 1024
MAX_VIDEO_SECONDS = 30

if env("SMTP_HOST") and not TESTING:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = env("SMTP_HOST")
    EMAIL_PORT = int(env("SMTP_PORT", "25"))
    EMAIL_HOST_USER = env("SMTP_USER")
    EMAIL_HOST_PASSWORD = env("SMTP_PASSWORD")
    EMAIL_USE_TLS = env_bool("SMTP_TLS")
    EMAIL_TIMEOUT = 10
elif TESTING:
    EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# HSTS alt alan adlarına ve preload listesine yayılmaz: aynı alan adındaki başka siteleri bozabilir, karar alan adı sahibinindir.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data:; media-src 'self'; style-src 'self'; script-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
if IS_PRODUCTION:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SECURE_REDIRECT_EXEMPT = [r"^health/"]
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    CSRF_TRUSTED_ORIGINS = [PUBLIC_ORIGIN]
elif PUBLIC_ORIGIN.startswith("http"):
    CSRF_TRUSTED_ORIGINS = [PUBLIC_ORIGIN]

# Pilot limitleri: (adet, saniye)
RATE_LIMITS = {
    "login": (10, 15 * 60),
    "verify_mail": (3, 60 * 60),
    "register": (10, 60 * 60),  # adres başına
    "forgot": (10, 60 * 60),  # adres başına
    "message": (30, 60),
    "new_thread": (20, 24 * 60 * 60),
    "report": (10, 24 * 60 * 60),
}
LISTING_TTL_DAYS = 30
MAX_OPEN_LISTINGS = 30
PAGE_SIZE = 24

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"request_id": {"()": "apps.core.middleware.RequestIdFilter"}},
    "formatters": {"line": {"format": "%(asctime)s %(levelname)s %(name)s rid=%(request_id)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "line", "filters": ["request_id"]}},
    "root": {"handlers": ["console"], "level": "CRITICAL" if TESTING else LOG_LEVEL},
    "loggers": {"django.request": {"level": "CRITICAL" if TESTING else "ERROR"}},
}
