"""
Django settings for the Press Management project
(web rebuild of the Cherupushpam Offset Printers "Press Management" desktop app).

Configuration is read from environment variables; a local `.env` file is loaded
automatically if present (see `.env.example`).
"""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    value = os.environ.get(name)
    if value is None or not value.strip():  # missing or empty = use the default
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = [h.strip() for h in env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in env("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "rest_framework",
    # project apps
    "core",
    "accounts",
    "customers",
    "suppliers",
    "orders",
    "billing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.ModuleGateMiddleware",
    "core.middleware.SubscriptionGateMiddleware",
    "core.middleware.ScheduledBackupMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
if not DEBUG:
    # the live site serves its own /static/ files (made by collectstatic / deploy.sh), so a Cloudflare
    # tunnel can point straight at gunicorn / waitress with no web server in between
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "config.urls"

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
                "core.context_processors.app_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------- database ---
# PostgreSQL is the target database. Set DB_ENGINE=sqlite only for quick demos.
if env("DB_ENGINE", "postgres") == "sqlite":
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("DB_NAME", "press_db"),
            "USER": env("DB_USER", "postgres"),
            "PASSWORD": env("DB_PASSWORD", ""),
            "HOST": env("DB_HOST", "localhost"),
            "PORT": env("DB_PORT", "5432"),
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 4}},
]

LANGUAGE_CODE = "en-in"
TIME_ZONE = env("TIME_ZONE", "Asia/Kolkata")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
SESSION_COOKIE_AGE = 60 * 60 * 12  # 12 hours

# Login / form cookies. Own names so they don't clash with other Django sites on the same domain.
SESSION_COOKIE_NAME = env("SESSION_COOKIE_NAME") or "press_sessionid"
CSRF_COOKIE_NAME = env("CSRF_COOKIE_NAME") or "press_csrftoken"
# Send these cookies over HTTPS only. On by default when DJANGO_DEBUG is false (the live site through
# Cloudflare); off for http://localhost while developing. Can be forced either way in .env.
SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", not DEBUG)
CSRF_COOKIE_SECURE = env_bool("CSRF_COOKIE_SECURE", not DEBUG)

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
    "EXCEPTION_HANDLER": "core.api_utils.exception_handler",
    "COERCE_DECIMAL_TO_STRING": False,
}

# ------------------------------------------------------------ subscription ---
# SUBSCRIPTION_EXPIRES (YYYY-MM-DD) is read once, when `migrate` first creates the subscription.
# After the date passes there are this many days of daily warnings before the system locks.
SUBSCRIPTION_GRACE_DAYS = int(env("SUBSCRIPTION_GRACE_DAYS", "15"))
# Secret for renewal codes. Must be the same on the system that makes the codes and on every client.
RENEWAL_SECRET = env("RENEWAL_SECRET", "")

# ------------------------------------------------------- database backups ---
# Monthly and yearly backups go to this folder (the master login can choose another one in the app).
BACKUP_DIR = env("BACKUP_DIR", "") or str(BASE_DIR / "backups")
# Folder holding pg_dump / pg_restore when they are not on the PATH (e.g. Postgres.app on a Mac).
PG_BIN_DIR = env("PG_BIN_DIR", "")
# Make the monthly / yearly backup automatically while the app is running.
BACKUP_AUTO = env_bool("BACKUP_AUTO", True) and "test" not in sys.argv[1:2]
