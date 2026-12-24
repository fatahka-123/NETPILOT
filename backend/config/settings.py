"""
NetPilot — central Django settings.

All secrets and environment-specific values come from environment variables
(see ../.env.example). Nothing sensitive is hardcoded.
"""
import os
from datetime import timedelta
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR.parent / ".env")


def env(key, default=None):
    return os.environ.get(key, default)


def env_bool(key, default=False):
    return str(os.environ.get(key, default)).lower() in ("1", "true", "yes", "on")


def env_list(key, default=""):
    return [v.strip() for v in os.environ.get(key, default).split(",") if v.strip()]


ENVIRONMENT = env("NETPILOT_ENV", "development")  # development | staging | production
DEBUG = env_bool("DJANGO_DEBUG", ENVIRONMENT == "development")
SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if ENVIRONMENT == "production":
        raise RuntimeError("DJANGO_SECRET_KEY must be set in production")
    SECRET_KEY = "dev-only-insecure-key-change-me-0123456789"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
# Render (and similar PaaS) tell the app its public hostname at runtime.
RENDER_EXTERNAL_HOSTNAME = env("RENDER_EXTERNAL_HOSTNAME", "")
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)

NETPILOT_APPS = [
    "apps.core",
    "apps.accounts",
    "apps.customers",
    "apps.catalog",
    "apps.subscriptions",
    "apps.network",
    "apps.payments",
    "apps.notifications",
    "apps.support",
    "apps.ai",
    "apps.quality",
    "apps.coverage",
    "apps.hotspot",
    "apps.rewards",
    "apps.home",
    "apps.secure",
    "apps.academy",
    "apps.market",
    "apps.business",
    "apps.community",
    "apps.careers",
    "apps.entertainment",
    "apps.cloud",
    "apps.smartliving",
    "apps.partners",
    "apps.analytics",
    "apps.ops",
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "drf_spectacular",
    "channels",
    *NETPILOT_APPS,
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.firewall.FirewallMiddleware",  # NetPilot's own firewall: scanners, auto-bans (see apps/core/firewall.py)
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves /static/ (Django admin, API docs) in production
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.RequestContextMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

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
            ]
        },
    }
]

# PostgreSQL in all real environments; SQLite only as a local fallback for quick tests.
DATABASES = {
    "default": dj_database_url.config(
        env="DATABASE_URL",
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=0,
    )
}
if DATABASES["default"]["ENGINE"].endswith("postgresql"):
    # One small shared set of connections per process (website, scheduler), reused by every request and job.
    # Under the ASGI web server each request runs in its own short-lived thread, so long-lived per-thread
    # connections piled up (70+ on a 256 MB database, which ran out of memory and restarted). The pool caps it.
    _pool_max = int(os.environ.get("NETPILOT_DB_POOL_MAX", "8"))
    if _pool_max > 0:
        DATABASES["default"].setdefault("OPTIONS", {})["pool"] = {"min_size": min(4, _pool_max), "max_size": _pool_max, "timeout": 20,
                                                                  "max_idle": 1800}
    # Each connection is tested before it's handed out, so after a database restart nobody gets a dead one.
    DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
if DATABASES["default"]["ENGINE"].endswith("sqlite3"):
    # The web server and the in-process scheduler share the file: wait for a lock instead of failing at once.
    DATABASES["default"].setdefault("OPTIONS", {})["timeout"] = 20
    # Writers take the lock up front (no "database is locked" when two jobs upgrade at once) and readers never block
    # writers (WAL), so the scheduler, the self-test and the website don't trip over each other.
    DATABASES["default"]["OPTIONS"]["transaction_mode"] = "IMMEDIATE"
    DATABASES["default"]["OPTIONS"]["init_command"] = "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;"
    DATABASES["default"]["CONN_MAX_AGE"] = 0

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("sw", "Kiswahili")]
TIME_ZONE = env("NETPILOT_TIME_ZONE", "Africa/Nairobi")
USE_I18N = True
USE_TZ = True
DEFAULT_CURRENCY = env("NETPILOT_CURRENCY", "KES")
DEFAULT_PHONE_REGION = "KE"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
NETPILOT_DJANGO_ADMIN = env_bool("NETPILOT_DJANGO_ADMIN", False)
# Real customers: no simulated payments, no demo sign-ins, no demo data (see apps/core/live.py).
NETPILOT_LIVE = env_bool("NETPILOT_LIVE", False)
# Security (on by default on the real server, off for local development and tests unless switched on):
# - demo accounts (…@demo.netpilot.co.ke share one password) can't sign in;
# - staff must use 2-step sign-in (authenticator app) before they can use NetPilot;
# - risky sign-ins (owner/admin from a new place, locked staff accounts) send a phone alert to NETPILOT_ALERT_TOPIC.
DEMO_ACCOUNTS_ENABLED = env_bool("NETPILOT_DEMO_ACCOUNTS", ENVIRONMENT != "production")
REQUIRE_STAFF_MFA = env_bool("NETPILOT_REQUIRE_STAFF_MFA", ENVIRONMENT == "production")
ALERT_TOPIC = env("NETPILOT_ALERT_TOPIC", "")
ALERT_URL = env("NETPILOT_ALERT_URL", "https://ntfy.sh")
FIREWALL_ENABLED = env_bool("NETPILOT_FIREWALL", True)
# SMS/email/WhatsApp go out in the background after the triggering change is saved (tests send inline).
NETPILOT_ASYNC_DELIVERY = env_bool("NETPILOT_ASYNC_DELIVERY", True)
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("NETPILOT_MEDIA_ROOT", BASE_DIR / "media"))
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
NETPILOT_MAX_UPLOAD_MB = int(env("NETPILOT_MAX_UPLOAD_MB", "50"))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------- REST / auth
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.accounts.authentication.StaffMFAJWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "apps.core.search_filters.PhoneAwareSearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_SCHEMA_CLASS": "apps.core.schema.NetPilotAutoSchema",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("NETPILOT_THROTTLE_ANON", "60/min"),
        "user": env("NETPILOT_THROTTLE_USER", "600/min"),
        "auth": "10/min",
        "otp": "5/min",
        "payments": "20/min",
    },
    "EXCEPTION_HANDLER": "apps.core.exceptions.netpilot_exception_handler",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(env("JWT_ACCESS_MINUTES", "15"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=int(env("JWT_REFRESH_DAYS", "7"))),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "NetPilot API",
    "DESCRIPTION": "Intelligent ISP Management Platform & Integrated Digital Lifestyle Super App.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    # The full API map is a gift to attackers: only signed-in staff see it outside development.
    "SERVE_PERMISSIONS": ["apps.core.api.ApiDocsPermission"],
}

CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "http://localhost:3000")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "http://localhost:3000")
if RENDER_EXTERNAL_HOSTNAME:
    for _o in (f"https://{RENDER_EXTERNAL_HOSTNAME}",):
        if _o not in CSRF_TRUSTED_ORIGINS:
            CSRF_TRUSTED_ORIGINS.append(_o)
        if _o not in CORS_ALLOWED_ORIGINS:
            CORS_ALLOWED_ORIGINS.append(_o)

# --------------------------------------------------------------- security
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = False
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
if ENVIRONMENT != "development":
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    # Internal container healthchecks and the Prometheus scrape hit the backend directly over the Docker network.
    SECURE_REDIRECT_EXEMPT = [r"^health/$", r"^metrics/$"]

# Fernet-style key used to encrypt integration secrets at rest (router passwords, API keys).
NETPILOT_FIELD_ENCRYPTION_KEY = env("NETPILOT_FIELD_ENCRYPTION_KEY", "")

# ---------------------------------------------------------- cache / celery
REDIS_URL = env("REDIS_URL", "")
if REDIS_URL:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    try:  # prefer redis channel layer when installed
        import channels_redis  # noqa: F401

        CHANNEL_LAYERS = {"default": {"BACKEND": "channels_redis.core.RedisChannelLayer", "CONFIG": {"hosts": [REDIS_URL]}}}
    except ImportError:
        pass
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

CELERY_BROKER_URL = env("CELERY_BROKER_URL", REDIS_URL or "memory://")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", REDIS_URL or "cache+memory://")
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", not bool(REDIS_URL))
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    "expire-subscriptions": {"task": "apps.subscriptions.tasks.process_expirations", "schedule": 60.0},
    "load-balance-safe-mode": {"task": "apps.network.tasks.undo_unconfirmed_load_balance", "schedule": 60.0},
    "enforce-cutoffs": {"task": "apps.subscriptions.tasks.enforce_cutoffs", "schedule": 120.0},
    "fair-usage": {"task": "apps.subscriptions.tasks.check_fair_usage", "schedule": 900.0},
    "router-session-audit": {"task": "apps.core.tasks.audit_router_sessions", "schedule": 300.0},
    "paid-access-audit": {"task": "apps.core.tasks.audit_paid_access", "schedule": 300.0},
    "customer-routers": {"task": "apps.core.tasks.watch_customer_routers", "schedule": 120.0},
    "access-points": {"task": "apps.core.tasks.watch_access_points", "schedule": 120.0},
    "self-heal": {"task": "apps.core.tasks.self_heal", "schedule": 120.0},
    "ops-minutely": {"task": "apps.core.tasks.ops_minutely", "schedule": 60.0},
    "ops-hourly": {"task": "apps.core.tasks.ops_hourly", "schedule": 3600.0},
    "ops-auto-reboot": {"task": "apps.core.tasks.ops_auto_reboot", "schedule": 300.0},
    "ops-watch": {"task": "apps.core.tasks.ops_watch", "schedule": 300.0},
    "activation-watch": {"task": "apps.core.tasks.activation_watch", "schedule": 900.0},
    "voucher-stock": {"task": "apps.core.tasks.voucher_stock", "schedule": 300.0},
    "olt-poll": {"task": "apps.core.tasks.poll_olts", "schedule": 300.0},
    "router-backups": {"task": "apps.core.tasks.router_backups", "schedule": 300.0},
    "device-care": {"task": "apps.core.tasks.device_care", "schedule": 300.0},
    "snmp-devices": {"task": "apps.core.tasks.poll_snmp_devices", "schedule": 300.0},
    "daily-report": {"task": "apps.core.tasks.daily_report", "schedule": 3600.0},
    "sync-hotspot-usage": {"task": "apps.hotspot.tasks.sync_hotspot_usage", "schedule": 180.0},
    "renewal-reminders": {"task": "apps.subscriptions.tasks.send_renewal_reminders", "schedule": 3600.0},
    "poll-routers": {"task": "apps.network.tasks.poll_all_routers", "schedule": 60.0},
    "poll-starlink": {"task": "apps.network.tasks.poll_starlink_terminals", "schedule": 60.0},
    "reconcile-payments": {"task": "apps.payments.tasks.reconcile_pending_payments", "schedule": 120.0},
    "retry-payment-activation": {"task": "apps.payments.tasks.retry_payment_provisioning", "schedule": 60.0},
    "cancel-unpaid-orders": {"task": "apps.subscriptions.tasks.cancel_unpaid_orders", "schedule": 3600.0},
    "expire-hotspot-sessions": {"task": "apps.hotspot.tasks.expire_sessions", "schedule": 60.0},
    "expire-credits": {"task": "apps.payments.tasks.expire_wallet_credits", "schedule": 86400.0},
    "dispatch-notifications": {"task": "apps.notifications.tasks.dispatch_pending", "schedule": 30.0},
    "sla-escalation": {"task": "apps.support.tasks.escalate_sla_breaches", "schedule": 300.0},
    "maintenance-work-orders": {"task": "apps.support.tasks.generate_maintenance_work_orders", "schedule": 86400.0},
    "smart-automations": {"task": "apps.smartliving.tasks.run_scheduled_automations", "schedule": 60.0},
    "recurring-invoices": {"task": "apps.payments.tasks.issue_recurring_invoices", "schedule": 86400.0},
    "data-retention": {"task": "apps.core.tasks.data_retention", "schedule": 86400.0},
}

# ------------------------------------------------------------- integrations
# Every integration has a mode: "disabled", "demo" (simulated, clearly labelled),
# "sandbox" (provider test environment) or "live".
MPESA = {
    "MODE": env("MPESA_MODE", "demo"),
    "CONSUMER_KEY": env("MPESA_CONSUMER_KEY", ""),
    "CONSUMER_SECRET": env("MPESA_CONSUMER_SECRET", ""),
    "SHORTCODE": env("MPESA_SHORTCODE", ""),
    "PASSKEY": env("MPESA_PASSKEY", ""),
    "CALLBACK_BASE_URL": env("MPESA_CALLBACK_BASE_URL", ""),
    "CALLBACK_TOKEN": env("MPESA_CALLBACK_TOKEN", ""),
    "ALLOWED_CALLBACK_IPS": env_list("MPESA_ALLOWED_CALLBACK_IPS", ""),
    "TRANSACTION_TYPE": env("MPESA_TRANSACTION_TYPE", "CustomerPayBillOnline"),
    "STORE_NUMBER": env("MPESA_STORE_NUMBER", ""),
    "ACCOUNT_NAME": env("MPESA_ACCOUNT_NAME", ""),
    "SECURITY_CREDENTIAL": env("MPESA_SECURITY_CREDENTIAL", ""),
    "INITIATOR_NAME": env("MPESA_INITIATOR_NAME", ""),
}
# Separate credential sets per Daraja environment, so sandbox and live can never be mixed up.
MPESA_ENVIRONMENTS = {
    env_name: {
        "CONSUMER_KEY": env(f"MPESA_{env_name.upper()}_CONSUMER_KEY", ""),
        "CONSUMER_SECRET": env(f"MPESA_{env_name.upper()}_CONSUMER_SECRET", ""),
        "PASSKEY": env(f"MPESA_{env_name.upper()}_PASSKEY", ""),
        "SECURITY_CREDENTIAL": env(f"MPESA_{env_name.upper()}_SECURITY_CREDENTIAL", ""),
        "INITIATOR_NAME": env(f"MPESA_{env_name.upper()}_INITIATOR_NAME", ""),
        "SHORTCODE": env(f"MPESA_{env_name.upper()}_SHORTCODE", ""),
        "STORE_NUMBER": env(f"MPESA_{env_name.upper()}_STORE_NUMBER", ""),
        "TRANSACTION_TYPE": env(f"MPESA_{env_name.upper()}_TRANSACTION_TYPE", ""),
    } for env_name in ("sandbox", "live")
}
MPESA["MODE"] = env("MPESA_ENVIRONMENT", MPESA["MODE"])  # MPESA_ENVIRONMENT is the documented name; MPESA_MODE still works
MPESA["ACCOUNT_REFERENCE"] = env("MPESA_ACCOUNT_REFERENCE", "account_number")
MPESA["TRANSACTION_DESCRIPTION"] = env("MPESA_TRANSACTION_DESCRIPTION", "NetPilot")
MPESA["TIMEOUT_MINUTES"] = int(env("MPESA_TIMEOUT_MINUTES", "3"))
MIKROTIK = {
    "MODE": env("MIKROTIK_MODE", "demo"),
    "DEFAULT_PORT": int(env("MIKROTIK_API_PORT", "8729")),
    "USE_SSL": env_bool("MIKROTIK_USE_SSL", True),
    "TIMEOUT": int(env("MIKROTIK_TIMEOUT", "10")),
}
RADIUS = {
    "MODE": env("RADIUS_MODE", "demo"),
    "DATABASE_URL": env("RADIUS_DATABASE_URL", ""),
    "NAS_SECRET": env("RADIUS_NAS_SECRET", ""),
    "PUBLIC_HOST": env("RADIUS_PUBLIC_HOST", ""),  # address Omada / Ruijie / MikroTik use to reach NetPilot's RADIUS
}
STARLINK = {"MODE": env("STARLINK_MODE", "demo"), "DISH_GRPC_ADDRESS": env("STARLINK_DISH_ADDRESS", "192.168.100.1:9200")}
SMS = {
    "MODE": env("SMS_MODE", "demo"),
    "PROVIDER": env("SMS_PROVIDER", "africastalking"),
    "USERNAME": env("SMS_USERNAME", ""),
    "API_KEY": env("SMS_API_KEY", ""),
    "SENDER_ID": env("SMS_SENDER_ID", "NETPILOT"),
}
WHATSAPP = {
    "MODE": env("WHATSAPP_MODE", "demo"),
    "PHONE_NUMBER_ID": env("WHATSAPP_PHONE_NUMBER_ID", ""),
    "ACCESS_TOKEN": env("WHATSAPP_ACCESS_TOKEN", ""),
    "APP_SECRET": env("WHATSAPP_APP_SECRET", ""),
    "VERIFY_TOKEN": env("WHATSAPP_VERIFY_TOKEN", ""),
    "BUSINESS_NUMBER": env("WHATSAPP_BUSINESS_NUMBER", ""),
}
AI = {
    "MODE": env("AI_MODE", "demo"),
    "PROVIDER": env("AI_PROVIDER", "anthropic"),
    "API_KEY": env("AI_API_KEY", ""),
    "MODEL": env("AI_MODEL", "claude-sonnet-5-5"),
}
EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "NetPilot <no-reply@netpilot.co.ke>")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"format": '{"t":"%(asctime)s","lvl":"%(levelname)s","log":"%(name)s","msg":"%(message)s"}'}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
}

SENTRY_DSN = env("SENTRY_DSN", "")

# Prometheus scrape token for /metrics/ (empty = endpoint disabled)
METRICS_TOKEN = env("METRICS_TOKEN", "")

# Public website origin used in links we generate (referrals, certificates, share links, QR codes).
PUBLIC_SITE_URL = env("PUBLIC_SITE_URL", env("RENDER_EXTERNAL_URL", "http://localhost:3000")).rstrip("/")
# Limits on what staff (other than the owner/super admin) can give away in one go. Bigger amounts need the owner.
NETPILOT_STAFF_CREDIT_LIMIT = int(env("NETPILOT_STAFF_CREDIT_LIMIT", "5000"))
NETPILOT_STAFF_FREE_DAYS_LIMIT = int(env("NETPILOT_STAFF_FREE_DAYS_LIMIT", "31"))
