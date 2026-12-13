import os
import secrets
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
PRODUCTION = os.getenv("TRAINER_ENV") == "production"
DEBUG = False
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if PRODUCTION and len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY (at least 50 characters)")
DATA_DIR = Path(os.getenv("TRAINER_DATA", BASE_DIR / "data")).resolve()
DATA_DIR.mkdir(mode=0o700, exist_ok=True, parents=True)
if not SECRET_KEY:
    key_path = DATA_DIR / ".development"
    if not key_path.exists():
        key_path.touch(mode=0o600)
        key_path.write_text(secrets.token_urlsafe(50))
    SECRET_KEY = key_path.read_text().strip()
ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://127.0.0.1:5196").rstrip("/")
ORIGINS = os.getenv(
    "ALLOWED_ORIGINS",
    "http://127.0.0.1:5196,http://localhost:5196,http://127.0.0.1:4196,http://localhost:4196",
).split(",")
if PRODUCTION and (
    not FRONTEND_URL.startswith("https://")
    or not all(x.startswith("https://") for x in ORIGINS)
    or "*" in ALLOWED_HOSTS
):
    raise ImproperlyConfigured("Set explicit production hosts, FRONTEND_URL and HTTPS origins")
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "family.sqlite3",
        "OPTIONS": {
            "timeout": 12,
            "transaction_mode": "IMMEDIATE",
            "init_command": "PRAGMA foreign_keys=ON; PRAGMA synchronous=FULL;",
        },
        "TEST": {"NAME": BASE_DIR / "tmp" / "test-family.sqlite3"},
    }
}
INSTALLED_APPS = ["trainer"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "trainer.middleware.Boundary",
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
ROOT_URLCONF = "trainer.urls"
WSGI_APPLICATION = "trainer.wsgi.application"
USE_TZ = True
TIME_ZONE = os.getenv("FAMILY_TIME_ZONE", "Europe/Moscow")
LANGUAGE_CODE = "ru"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "no-referrer"
SECURE_HSTS_SECONDS = 31536000 if PRODUCTION else 0
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 2_000_000
VAPID_FILE = DATA_DIR / "vapid.pem"
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", FRONTEND_URL if PRODUCTION else "https://localhost")
TRUST_PROXY = os.getenv("TRUST_PROXY") == "1"
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"stderr": {"class": "logging.StreamHandler"}},
    "loggers": {"django.request": {"handlers": ["stderr"], "level": "ERROR", "propagate": False}},
}
