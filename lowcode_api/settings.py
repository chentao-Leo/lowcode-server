"""留空独立运行；填写对接方基地址时使用固定的会话协议。"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

COOKIE_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
PROJECT_AUTH_PATH = "/system/lowcode/auth-check/"


def origin(value: str) -> str:
    """规范化可信来源，拒绝路径、凭据和通配符。"""
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment or parsed.path not in ("", "/")
                or "*" in parsed.netloc):
            raise ValueError
        hostname = parsed.hostname.lower()
        hostname = "[" + hostname + "]" if ":" in hostname else hostname
        port = parsed.port
        if port is not None and not 1 <= port <= 65535:
            raise ValueError
        if re.search(r"[\s\x00-\x1f\x7f]", parsed.netloc):
            raise ValueError
        if port and port != (443 if parsed.scheme == "https" else 80):
            hostname += ":" + str(port)
        return parsed.scheme + "://" + hostname
    except (ValueError, TypeError, AttributeError):
        raise ValueError("trusted_origins 必须是完整的 HTTP(S) 来源") from None


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    if value.lower() not in ("0", "1", "false", "true"):
        raise ValueError(name + " 必须为 true/false 或 1/0")
    return value.lower() in ("1", "true")


@dataclass(frozen=True)
class SessionAuth:
    check_url: str


@dataclass(frozen=True)
class Settings:
    db_path: str
    secret_key: str
    integration_slug: str
    integration_name: str
    allow_admin: bool
    allow_public: bool
    allow_public_releases: bool
    trusted_origins: tuple[str, ...]
    # None 只表示未配置对接地址，不作为对接失败的降级路径。
    auth: SessionAuth | None
    max_schema_bytes: int = 2097152
    max_nodes: int = 20000
    max_json_depth: int = 128
    max_node_depth: int = 64
    csrf_ttl_seconds: int = 3600


def project_session(base: str) -> SessionAuth:
    """只接受对接方的后端基地址，校验路径由 LowCode 统一约定。"""
    try:
        parsed = urlsplit(base)
        if (parsed.path not in ("", "/") or "?" in base or "#" in base
                or parsed.username is not None or parsed.netloc.endswith(":") or re.search(r"[\s\x00-\x1f\x7f]", base)):
            raise ValueError
        return SessionAuth(origin(base) + PROJECT_AUTH_PATH)
    except ValueError:
        raise ValueError("LOWCODE_PROJECT_BASE_URL 仅填写对接方 HTTP(S) 后端基地址，不含接口路径") from None


def load_settings() -> Settings:
    """只按对接方基地址选择模式；配置错误必须停止启动。"""
    # 旧键只用于阻止误部署，不再读取旧地址或配置文件，避免误当作单机启动。
    obsolete = ("CSM_BACKEND_BASE_URL", "LOWCODE_AUTH_CHECK_URL", "LOWCODE_CONFIG_FILE")
    # 163 当前 Compose 仍可传 auto；它只是已有标记，不再参与模式选择。
    if any(key in os.environ for key in obsolete) or os.environ.get("LOWCODE_AUTH_MODE", "auto") != "auto":
        raise ValueError("不再支持旧鉴权配置；移除旧配置项，只使用 LOWCODE_PROJECT_BASE_URL")

    project_base = os.environ.get("LOWCODE_PROJECT_BASE_URL", "")
    auth = project_session(project_base) if project_base else None
    gateway = os.environ.get("LOWCODE_NGINX_CONF")
    if gateway is not None and gateway != ("lowcode.conf" if auth is None else "lowcode.noauth.conf"):
        raise ValueError("Nginx 配置与鉴权模式不匹配：单机用 lowcode.conf，对接用 lowcode.noauth.conf")

    slug = os.environ.get("LOWCODE_INTEGRATION_SLUG", "project")
    name = os.environ.get("LOWCODE_INTEGRATION_NAME", "低代码接入项目" if auth else "LowCode")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", slug):
        raise ValueError("LOWCODE_INTEGRATION_SLUG 必须为 1 到 64 位字母、数字、下划线或连字符")
    if not name.strip() or len(name) > 120:
        raise ValueError("LOWCODE_INTEGRATION_NAME 必须为 1 到 120 个字符")
    origins = [value.strip() for value in os.environ.get("LOWCODE_TRUSTED_ORIGINS", "").split(",")
               if value.strip()]
    # 未配置固定来源时，API 只接受与当前网关 Host 同源的浏览器请求，
    # 或由 CSM 逐请求签发证明的本地联调请求；因此不再绑定某个开发端口。
    secret = os.environ.get("LOWCODE_SECRET_KEY", "")
    if len(secret) < 32:
        raise ValueError("LOWCODE_SECRET_KEY 至少需要 32 个字符；启动脚本可自动生成并持久保存")
    engine = os.environ.get("LOWCODE_DB_ENGINE", "sqlite")
    if engine != "sqlite":
        raise ValueError("独立低代码服务使用 SQLite，请设置 LOWCODE_DB_ENGINE=sqlite")

    def limit(env: str, default: int, maximum: int) -> int:
        try:
            value = int(os.environ.get(env, str(default)))
            if not 1 <= value <= maximum:
                raise ValueError
            return value
        except ValueError:
            raise ValueError(env + " 超出允许范围") from None

    allow_public_releases = auth is not None and env_bool("LOWCODE_ALLOW_PUBLIC_RELEASES")
    return Settings(
        db_path=os.environ.get("LOWCODE_DB_NAME", ".data/lowcode.sqlite3"), secret_key=secret,
        integration_slug=slug, integration_name=name, allow_admin=False,
        allow_public=allow_public_releases,
        allow_public_releases=allow_public_releases,
        trusted_origins=tuple(dict.fromkeys(origin(o) for o in origins)),
        auth=auth,
        max_schema_bytes=limit("LOWCODE_MAX_SCHEMA_BYTES", 2097152, 16777216),
        max_nodes=limit("LOWCODE_MAX_NODES", 20000, 100000),
        max_json_depth=limit("LOWCODE_MAX_JSON_DEPTH", 128, 256),
        max_node_depth=limit("LOWCODE_MAX_NODE_DEPTH", 64, 128),
        csrf_ttl_seconds=limit("LOWCODE_CSRF_TTL", 3600, 86400),
    )
