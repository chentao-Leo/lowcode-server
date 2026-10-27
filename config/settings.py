"""服务独立配置；不读取任何宿主项目配置或数据库。"""
import os
import secrets
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


BASE_DIR = Path(__file__).resolve().parent.parent
# 只加载本工程 .env，已有进程环境变量优先，不执行插值或脚本。
env_file = BASE_DIR / ".env"
if env_file.is_file():
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def env_bool(name, default=False):
    return os.environ.get(name, str(int(default))).lower() in {"1", "true", "yes"}


DEBUG = env_bool("LOWCODE_DEBUG", True)
DATA_DIR = BASE_DIR / ".data"
SECRET_KEY = os.environ.get("LOWCODE_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("生产环境必须配置 LOWCODE_SECRET_KEY")
    DATA_DIR.mkdir(exist_ok=True)
    key_path = DATA_DIR / "dev-secret.key"
    try:
        with key_path.open("x", encoding="utf-8") as key_file:
            key_file.write(secrets.token_urlsafe(64))
    except FileExistsError:
        pass
    SECRET_KEY = key_path.read_text(encoding="utf-8").strip()
if len(SECRET_KEY) < 32:
    raise ImproperlyConfigured("LOWCODE_SECRET_KEY 至少需要 32 个字符")

ALLOWED_HOSTS = [s.strip() for s in os.environ.get(
    "LOWCODE_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if s.strip()]
INSTALLED_APPS = ["django.contrib.contenttypes", "rest_framework", "platform_api"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "platform_api.middleware.RequestContextMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "zh-hans"
TIME_ZONE = "Asia/Shanghai"
USE_TZ = True
APPEND_SLASH = False

db_engine = os.environ.get("LOWCODE_DB_ENGINE", "sqlite")
if db_engine == "postgresql":
    db_name = os.environ.get("LOWCODE_DB_NAME")
    if not db_name:
        raise ImproperlyConfigured("PostgreSQL 必须指定独立的 LOWCODE_DB_NAME")
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql", "NAME": db_name,
        "USER": os.environ.get("LOWCODE_DB_USER", "lowcode"),
        "PASSWORD": os.environ.get("LOWCODE_DB_PASSWORD", ""),
        "HOST": os.environ.get("LOWCODE_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("LOWCODE_DB_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "OPTIONS": {"connect_timeout": 10, "sslmode": os.environ.get("LOWCODE_DB_SSLMODE", "prefer")},
    }}
elif db_engine == "sqlite":
    DATA_DIR.mkdir(exist_ok=True)
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("LOWCODE_DB_NAME") or str(DATA_DIR / "lowcode.sqlite3"),
        "OPTIONS": {"timeout": 20},
    }}
else:
    raise ImproperlyConfigured("LOWCODE_DB_ENGINE 仅支持 sqlite 或 postgresql")

ACCESS_TOKEN_TTL = int(os.environ.get("LOWCODE_TOKEN_TTL", "900"))
if not 60 <= ACCESS_TOKEN_TTL <= 3600:
    raise ImproperlyConfigured("LOWCODE_TOKEN_TTL 必须在 60 到 3600 秒之间")
MAX_SCHEMA_BYTES = int(os.environ.get("LOWCODE_MAX_SCHEMA_BYTES", "2097152"))
MAX_NODES = int(os.environ.get("LOWCODE_MAX_NODES", "20000"))
MAX_JSON_DEPTH = int(os.environ.get("LOWCODE_MAX_JSON_DEPTH", "128"))
MAX_NODE_DEPTH = int(os.environ.get("LOWCODE_MAX_NODE_DEPTH", "64"))
DATA_UPLOAD_MAX_MEMORY_SIZE = MAX_SCHEMA_BYTES
ALLOW_PUBLIC_RELEASES = env_bool("LOWCODE_ALLOW_PUBLIC_RELEASES")
CORS_ALLOWED_ORIGINS = [s.strip() for s in os.environ.get(
    "LOWCODE_CORS_ORIGINS", "").split(",") if s.strip()]
if "*" in CORS_ALLOWED_ORIGINS:
    raise ImproperlyConfigured("跨域来源必须逐个配置，不能使用 *")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["platform_api.authentication.AccessTokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["platform_api.parsers.BoundedJSONParser"],
    "DEFAULT_THROTTLE_CLASSES": [],
    "DEFAULT_THROTTLE_RATES": {"token_exchange": "30/min"},
    "EXCEPTION_HANDLER": "platform_api.responses.exception_handler",
    "UNAUTHENTICATED_USER": None,
}
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
LOGGING = {"version": 1, "disable_existing_loggers": False,
           "handlers": {"console": {"class": "logging.StreamHandler"}},
           "loggers": {"platform_api": {"handlers": ["console"], "level": "INFO"}}}
