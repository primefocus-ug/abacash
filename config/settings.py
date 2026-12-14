import os
from pathlib import Path
from urllib.parse import urlparse

from decouple import Csv, config

BASE_DIR = Path(__file__).resolve().parent.parent

# Logging directory for background job outputs
LOGS_DIR = os.path.join(BASE_DIR, 'logs')
os.makedirs(LOGS_DIR, exist_ok=True)

# Get DEBUG from environment (defaults to False for production safety)
DEBUG = config("DEBUG", default=False, cast=bool)
SECRET_KEY = config("SECRET_KEY", default="devv-insecure-change-me-in-production")

# ALLOWED_HOSTS configuration based on DEBUG
if DEBUG:
    # In debug mode, allow localhost and common development hosts
    ALLOWED_HOSTS = config("ALLOWED_HOSTS", default="127.0.0.1,localhost,.localhost,0.0.0.0", cast=Csv())
else:
    # In production, restrict to specific domains
    ALLOWED_HOSTS = config("ALLOWED_HOSTS", default="abacash.loan,www.abacash.loan", cast=Csv())


def _database_from_url(url: str) -> dict:
    u = urlparse(url)
    if u.scheme not in ("postgres", "postgresql"):
        raise ValueError(
            f"DATABASE_URL must be postgres:// or postgresql:// (Postgres is "
            f"required for django-tenants), got {u.scheme!r}"
        )
    return {
        "ENGINE": "django_tenants.postgresql_backend",
        "NAME": (u.path or "").lstrip("/"),
        "USER": u.username or "postgres",
        "PASSWORD": u.password or "@Developer25",
        "HOST": u.hostname or "localhost",
        "PORT": str(u.port or 5432),
    }


# Get DATABASE_URL from environment with a fallback
if DEBUG:
    DATABASE_URL = config(
        "DATABASE_URL",
        default="postgres://postgres:@Developer25@localhost:5432/db"
    )
else:
    DATABASE_URL = config(
        "DATABASE_URL",
        default="postgres://postgres:@Developer25@localhost:5432/lendip_db"
    )

if DEBUG and not config("DATABASE_URL", default=None):
    # Keep the DB_* convenience settings confined to local development.
    # Production continues to use the existing DATABASE_URL fallback above.
    DATABASES = {
        "default": {
            "ENGINE": "django_tenants.postgresql_backend",
            "NAME": config("DB_NAME", default="lendip_db"),
            "USER": config("DB_USER", default="postgres"),
            "PASSWORD": config(
                "DB_PASSWORD",
                default=urlparse(DATABASE_URL).password or "",
            ),
            "HOST": config("DB_HOST", default="localhost"),
            "PORT": str(config("DB_PORT", default=5432, cast=int)),
        }
    }
else:
    DATABASES = {"default": _database_from_url(DATABASE_URL)}

DATABASE_ROUTERS = ("django_tenants.routers.TenantSyncRouter",)

# ------------------------------------------------------------------ #
# Tenancy
# ------------------------------------------------------------------ #
TENANT_MODEL = "tenants.Company"
TENANT_DOMAIN_MODEL = "tenants.Domain"

PUBLIC_SCHEMA_URLCONF = "config.urls_public"

# Public domain configuration based on DEBUG
if DEBUG:
    PUBLIC_DOMAIN = config("PUBLIC_DOMAIN", default="localhost:8000")
    TENANT_PUBLIC_DOMAIN = config("TENANT_PUBLIC_DOMAIN", default="localhost:8000")
else:
    PUBLIC_DOMAIN = config("PUBLIC_DOMAIN", default="abacash.loan")
    TENANT_PUBLIC_DOMAIN = config("TENANT_PUBLIC_DOMAIN", default="abacash.loan")

# Platform-operator (system admin) accounts for the /public-admin/ panel are
# real, individually-hashed PlatformAdmin rows (tenants app) authenticated via
# a normal server-side session (see tenants/auth.py) instead of a single
# shared credential pair — see `python manage.py create_platform_admin` to
# create the first account. PUBLIC_ADMIN_USERNAME / PUBLIC_ADMIN_PASSWORD and
# the old signed-cookie login have both been retired.

SHOW_PUBLIC_IF_NO_TENANT_FOUND = True

SHARED_APPS = [
    "django_tenants",
    "tenants",
    "platform_admin",
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    # Needed so the public schema gets its own django_session table —
    # PlatformAdmin logins (tenants/auth.py) use real server-side sessions
    # rather than a hand-signed cookie, since sessions weren't previously
    # available on the public schema at all.
    "django.contrib.sessions",
    # Celery Beat's scheduler is a single global process — it never runs
    # inside a tenant's schema, so its own tables must live in `public`,
    # not per-tenant. The reminders task itself loops over tenants.
    "django_celery_beat",
]

TENANT_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.admin",
    "django.contrib.humanize",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.sites",
    # Third party
    "allauth",
    "allauth.account",
    "auditlog",
    "crispy_forms",
    "crispy_bootstrap5",
    "django_htmx",
    "django_extensions",
    # Local
    "accounts.apps.AccountsConfig",
    "clients.apps.ClientsConfig",
    "loans.apps.LoansConfig",
    "payments.apps.PaymentsConfig",
    "reminders.apps.RemindersConfig",
    "reports.apps.ReportsConfig",
]

INSTALLED_APPS = list(SHARED_APPS) + [app for app in TENANT_APPS if app not in SHARED_APPS]

MIDDLEWARE = [
    "django_tenants.middleware.main.TenantMainMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "auditlog.middleware.AuditlogMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "config.context_processors.company",
                "config.context_processors.active_branch_filter",
                "config.context_processors.navigation",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Kampala"
USE_I18N = True
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "accounts.User"

SITE_ID = 1

# Defaults used when seeding a fresh tenant after migrations
TENANT_INITIAL_ADMIN_USERNAME = config('TENANT_INITIAL_ADMIN_USERNAME', default='admin')
TENANT_INITIAL_ADMIN_EMAIL = config('TENANT_INITIAL_ADMIN_EMAIL', default='primefocusug@gmail.com')
TENANT_INITIAL_ADMIN_PASSWORD = config('TENANT_INITIAL_ADMIN_PASSWORD', default='@Developer25')

# ------------------------------------------------------------------ #
# Logging
# ------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            "datefmt": "%Y-%m-%d %H:%M:%S",
        },
        "terminal": {
            "format": "%(asctime)s [%(levelname)-8s] %(name)s:%(lineno)d | %(message)s",
            "datefmt": "%H:%M:%S",
        },
    },
    "handlers": {
        "console": {
            "level": "DEBUG" if DEBUG else "INFO",
            "class": "logging.StreamHandler",
            "formatter": "terminal",
        },
        "file": {
            "level": "INFO",
            "class": "logging.FileHandler",
            "filename": str(BASE_DIR / "logs" / "lendip.log"),
            "formatter": "verbose",
            "encoding": "utf-8",
        },
        "payments_file": {
            "level": "ERROR",
            "class": "logging.FileHandler",
            "filename": str(BASE_DIR / "logs" / "payments.log"),
            "formatter": "verbose",
            "encoding": "utf-8",
        },
        "onboarding_file": {
            "level": "DEBUG",
            "class": "logging.FileHandler",
            "filename": str(BASE_DIR / "logs" / "onboarding.log"),
            "formatter": "verbose",
            "encoding": "utf-8",
        },
    },
    "loggers": {
        "django": {
            "handlers": ["console", "file"],
            "level": "DEBUG" if DEBUG else "INFO",
            "propagate": False,
        },
        "payments": {
            "handlers": ["console", "payments_file"],
            "level": "DEBUG" if DEBUG else "ERROR",
            "propagate": False,
        },
        "tenants": {
            "handlers": ["console", "onboarding_file"],
            "level": "DEBUG" if DEBUG else "INFO",
            "propagate": False,
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "DEBUG" if DEBUG else "WARNING",
    },
}

AUTHENTICATION_BACKENDS = [
    # Replaces ModelBackend: same behaviour, but also matches on email.
    # This is intentionally the ONLY backend — allauth's own
    # AuthenticationBackend was previously listed here too, but it isn't
    # used anywhere else in the app (no allauth URLs/views/signals wired
    # up) and its lookup crashes with MultipleObjectsReturned whenever two
    # users share an email in different casing, instead of falling back
    # gracefully the way EmailOrUsernameModelBackend does.
    "accounts.backends.EmailOrUsernameModelBackend",
]

ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]

CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = "bootstrap5"

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Django 5 replaced DEFAULT_FILE_STORAGE and STATICFILES_STORAGE with a
# single STORAGES dict. The old settings are silently ignored in Django 5+,
# which caused TenantFileSystemStorage to never be used — producing media
# URLs without the tenant schema prefix (e.g. /media/company/logo.png
# instead of /media/test/company/logo.png) and 404s for all uploaded files.
STORAGES = {
    "default": {
        # Per-tenant media isolation: files are stored under
        # MEDIA_ROOT/<schema_name>/<upload_to>/<filename>
        "BACKEND": "django_tenants.files.storage.TenantFileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedStaticFilesStorage"
        ),
    },
}

# Controls the per-tenant subdirectory name inside MEDIA_ROOT.
# "%s" is replaced with the tenant's schema_name at runtime.
MULTITENANT_RELATIVE_MEDIA_ROOT = "%s"

INTERNAL_IPS = ["127.0.0.1"]

# Redis/Celery configuration
CELERY_BROKER_URL = config("REDIS_URL", default="redis://127.0.0.1:6379/0")
CELERY_RESULT_BACKEND = CELERY_BROKER_URL
CELERY_TIMEZONE = "Africa/Kampala"
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]

# Periodic tasks (times are in CELERY_TIMEZONE, Africa/Kampala).
# Penalties run at 06:00 so amounts are current before reminders at 08:00.
from celery.schedules import crontab  # noqa: E402

CELERY_BEAT_SCHEDULE = {
    "accrue-overdue-penalties-daily": {
        "task": "loans.accrue_overdue_penalties",
        "schedule": crontab(hour=6, minute=0),
    },
}

# ------------------------------------------------------------------ #
# Africa's Talking (SMS)                                              #
# ------------------------------------------------------------------ #
AT_API_KEY = config("AT_API_KEY", default="")
AT_USERNAME = config("AT_USERNAME", default="sandbox")
AT_SENDER_ID = config("AT_SENDER_ID", default="ABAUGANDA")

# ------------------------------------------------------------------ #
# Twilio (WhatsApp)                                                    #
# ------------------------------------------------------------------ #
TWILIO_ACCOUNT_SID = config("TWILIO_ACCOUNT_SID", default="")
TWILIO_AUTH_TOKEN = config("TWILIO_AUTH_TOKEN", default="")
TWILIO_WHATSAPP_FROM = config("TWILIO_WHATSAPP_FROM", default="whatsapp:+256785230670")

# ------------------------------------------------------------------ #
# Email (error alerts / contact form / tenant onboarding)              #
# ------------------------------------------------------------------ #
# "console": prints emails to the terminal running the server; nothing is delivered.
# "smtp":    sends through EMAIL_HOST / EMAIL_PORT with the credentials below.
#            For Gmail, EMAIL_HOST_PASSWORD must be an App Password.

EMAIL_HOST = config("EMAIL_HOST", default="smtp.gmail.com")
EMAIL_PORT = config("EMAIL_PORT", default=587, cast=int)
EMAIL_USE_TLS = True
EMAIL_HOST_USER = config("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = config("EMAIL_HOST_PASSWORD", default="")

_default_email_provider = "console" if DEBUG else "smtp"
EMAIL_PROVIDER = config("EMAIL_PROVIDER", default=_default_email_provider).strip().lower()
EMAIL_BACKENDS = {
    "console": "django.core.mail.backends.console.EmailBackend",
    "smtp": "django.core.mail.backends.smtp.EmailBackend",
}
if EMAIL_PROVIDER not in EMAIL_BACKENDS:
    raise ValueError(
        f"Unsupported EMAIL_PROVIDER: {EMAIL_PROVIDER!r} (use 'console' or 'smtp')"
    )
EMAIL_BACKEND = EMAIL_BACKENDS[EMAIL_PROVIDER]
DEFAULT_FROM_EMAIL = config(
    "DEFAULT_FROM_EMAIL",
    default=EMAIL_HOST_USER or "noreply@abauganda.com",
)
PLATFORM_APPROVAL_EMAIL ='primefocusug@gmail.com'

# ------------------------------------------------------------------ #
# Business rules                                                       #
# ------------------------------------------------------------------ #
MANAGER_APPROVAL_LIMIT = 5_000_000  # UGX fallback; per-tenant value lives on CompanySettings

# ------------------------------------------------------------------ #
# HTTPS/SSL Configuration - based on DEBUG                            #
# ------------------------------------------------------------------ #
if DEBUG:
    # In development: disable HTTPS redirects and SSL
    SECURE_SSL_REDIRECT = False
    SESSION_COOKIE_SECURE = False
    CSRF_COOKIE_SECURE = False
    SECURE_HSTS_SECONDS = 0
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    SECURE_HSTS_PRELOAD = False
    SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
    SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
else:
    # In production: enable HTTPS and security settings
    SECURE_SSL_REDIRECT = config("SECURE_SSL_REDIRECT", default=True, cast=bool)
    SESSION_COOKIE_SECURE = config("SESSION_COOKIE_SECURE", default=True, cast=bool)
    CSRF_COOKIE_SECURE = config("CSRF_COOKIE_SECURE", default=True, cast=bool)
    SECURE_HSTS_SECONDS = config("SECURE_HSTS_SECONDS", default=31536000, cast=int)  # 1 year
    SECURE_HSTS_INCLUDE_SUBDOMAINS = config("SECURE_HSTS_INCLUDE_SUBDOMAINS", default=True, cast=bool)
    SECURE_HSTS_PRELOAD = config("SECURE_HSTS_PRELOAD", default=True, cast=bool)
    SECURE_REFERRER_POLICY = config("SECURE_REFERRER_POLICY", default="strict-origin-when-cross-origin")
    SECURE_CROSS_ORIGIN_OPENER_POLICY = config("SECURE_CROSS_ORIGIN_OPENER_POLICY", default="same-origin")

    # Tell Django that nginx terminates SSL and forwards requests over HTTP.
    # Without this, Django sees plain HTTP and SECURE_SSL_REDIRECT loops forever.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

    # Security middleware settings for production
    SECURE_BROWSER_XSS_FILTER = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"