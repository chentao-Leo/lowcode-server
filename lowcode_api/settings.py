"""只读取低代码自己的配置；现有系统会话差异由部署配置描述。"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

SCOPES = frozenset(("screens:read", "screens:write", "screens:publish", "screens:admin"))
COOKIE_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
DEFAULT_SESSION_URL = "http://csm:9000/system/lowcode/auth-check/"
DEFAULT_ROLE_SCOPES = {
    "viewer": ["screens:read"],
    "editor": ["screens:read", "screens:write"],
    "publisher": ["screens:read", "screens:write", "screens:publish"],
}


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
class Condition:
    path: str
    equals: bool | int | str


@dataclass(frozen=True)
class SessionAuth:
    check_url: str
    profile: str
    cookie_names: tuple[str, ...]
    session_cookie: str
    logged_in: Condition
    success: Condition
    user_id_field: str
    username_field: str
    roles_field: str
    role_scopes: dict[str, frozenset[str]]
    readonly_roles: frozenset[str]
    timeout_seconds: float
    set_cookie_allowlist: frozenset[str]
    set_cookie_path: str
    # 简写配置自动转发 Cookie；旧完整配置继续使用原来的名称白名单和绑定方式。
    forward_all_cookies: bool = False
    # 自动模式默认保留原系统显式 Cookie Path，避免根路径副本覆盖原来的登录 Cookie。
    preserve_cookie_path: bool = False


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
    auth: SessionAuth
    max_schema_bytes: int = 2097152
    max_nodes: int = 20000
    max_json_depth: int = 128
    max_node_depth: int = 64
    csrf_ttl_seconds: int = 3600


def compact_config(raw: dict) -> dict:
    """把一份差异配置展开为统一内部格式；未填写的字段使用融合式默认约定。"""
    allowed = {"session_url", "site_origin", "mapping", "role_scopes", "readonly_roles",
               "timeout_seconds", "set_cookie_path", "integration", "deploy", "_comment"}
    unknown = set(raw) - allowed
    if unknown:
        raise ValueError("auth.json 中存在未知配置项：" + ", ".join(sorted(unknown)))
    mapping = raw.get("mapping", {})
    if not isinstance(mapping, dict):
        raise ValueError("mapping 必须为对象；只有接口字段不同才需要填写")
    unknown = set(mapping) - {"logged_in", "success", "user_id", "username", "roles", "_comment"}
    if unknown:
        raise ValueError("mapping 中存在未知配置项：" + ", ".join(sorted(unknown)))
    deploy = raw.get("deploy", {})
    if not isinstance(deploy, dict) or set(deploy) - {
            "network", "bind", "port", "data_dir", "project_name", "_comment"}:
        raise ValueError("deploy 只支持 network、bind、port、data_dir、project_name")
    integration = raw.get("integration", {"slug": "project", "name": "低代码接入项目"})
    if not isinstance(integration, dict) or set(integration) - {
            "slug", "name", "allow_admin", "allow_public", "_comment"}:
        raise ValueError("integration 只支持 slug、name、allow_admin、allow_public")
    integration = {"slug": "project", "name": "低代码接入项目", **integration}
    origins = raw.get("site_origin", [])
    if isinstance(origins, str):
        origins = [origins]
    return {
        "auth": {
            "provider": "http-session", "profile": "generic",
            "check_url": raw.get("session_url", DEFAULT_SESSION_URL),
            "logged_in": mapping.get("logged_in", {"path": "login_status", "equals": True}),
            "success": mapping.get("success", {"path": "status", "equals": True}),
            "fields": {"user_id": mapping.get("user_id", "data.id"),
                       "username": mapping.get("username", "data.username"),
                       "roles": mapping.get("roles", "data.role")},
            "role_scopes": raw.get("role_scopes", DEFAULT_ROLE_SCOPES),
            "readonly_roles": raw.get("readonly_roles", []),
            "timeout_seconds": raw.get("timeout_seconds", 5),
            "set_cookie_path": raw.get("set_cookie_path", "/"),
        },
        "integration": integration, "trusted_origins": origins,
    }


def load_settings() -> Settings:
    """启动时校验配置，失败时不回退到其他项目或开发身份。"""
    config_file = Path(os.environ.get("LOWCODE_CONFIG_FILE", "config/auth.json"))

    def unique_keys(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("auth.json 不能包含重复字段")
            result[key] = value
        return result

    def finite_value(unused):
        raise ValueError("auth.json 不能包含非有限数")

    try:
        raw = json.loads(config_file.read_text(encoding="utf-8-sig"),
                         object_pairs_hook=unique_keys, parse_constant=finite_value)
    except (OSError, ValueError, RecursionError):
        raise ValueError("请通过 LOWCODE_CONFIG_FILE 指定有效的低代码 auth.json") from None
    if not isinstance(raw, dict):
        raise ValueError("auth.json 必须为 JSON 对象")
    forward_all_cookies = "auth" not in raw
    preserve_cookie_path = forward_all_cookies and "set_cookie_path" not in raw
    if forward_all_cookies:
        raw = compact_config(raw)
    elif (not isinstance(raw["auth"], dict) or set(raw) & {
            "session_url", "site_origin", "mapping", "role_scopes", "readonly_roles",
            "timeout_seconds", "set_cookie_path", "deploy"}):
        raise ValueError("旧 auth 完整配置不能与新简写配置混用")
    auth = raw["auth"]
    if auth.get("provider") != "http-session":
        raise ValueError("auth.provider 必须为 http-session")
    check_url = os.environ.get("LOWCODE_AUTH_CHECK_URL", auth.get("check_url", ""))
    try:
        parsed = urlsplit(check_url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username
                or parsed.password or parsed.fragment or not parsed.path or not parsed.port and parsed.netloc.endswith(":")):
            raise ValueError
        if parsed.port is not None and not 1 <= parsed.port <= 65535:
            raise ValueError
        if re.search(r"[\s\x00-\x1f\x7f]", parsed.netloc):
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise ValueError("auth.check_url 必须是固定的 HTTP(S) 现有系统身份接口") from None
    profile = auth.get("profile", "generic")
    if profile not in ("generic", "csm"):
        raise ValueError("auth.profile 仅支持 generic/csm")
    if profile == "csm" and parsed.path.rstrip("/") != "/userinfo":
        raise ValueError("CSM 预设只使用已有 GET /userinfo 接口")

    def names(key: str, default: list[str]) -> tuple[str, ...]:
        values = auth.get(key, default)
        if not isinstance(values, list) or not values or any(
                not isinstance(v, str) or not COOKIE_NAME.fullmatch(v) for v in values):
            raise ValueError("auth." + key + " 必须为非空 Cookie 名称数组")
        return tuple(dict.fromkeys(values))

    if forward_all_cookies:
        cookie_names, session_cookie, set_cookies = (), "", ()
    else:
        cookie_names = names("cookie_names", ["sessionid"])
        session_cookie = auth.get("session_cookie", cookie_names[0])
        if session_cookie not in cookie_names:
            raise ValueError("auth.session_cookie 必须在 cookie_names 中")
        set_cookies = names("set_cookie_allowlist", [session_cookie])
    cookie_path = auth.get("set_cookie_path", "/")
    if not isinstance(cookie_path, str) or not re.fullmatch(r"/[A-Za-z0-9_./~-]*", cookie_path):
        raise ValueError("auth.set_cookie_path 必须为同源绝对路径")

    def condition(key: str) -> Condition:
        value = auth.get(key)
        if (not isinstance(value, dict) or not isinstance(value.get("path"), str) or not value["path"]
                or type(value.get("equals")) not in (bool, int, str)):
            raise ValueError("auth." + key + " 必须包含 path 和明确的 equals 值")
        return Condition(value["path"], value["equals"])

    fields = auth.get("fields", {})
    if not isinstance(fields, dict) or any(not isinstance(fields.get(k), str) or not fields[k]
                                          for k in ("user_id", "username", "roles")):
        raise ValueError("auth.fields 必须配置 user_id/username/roles 字段路径")
    mapping = auth.get("role_scopes", {})
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("auth.role_scopes 必须明确配置角色权限")
    role_scopes = {}
    for role, scopes in mapping.items():
        if (not isinstance(role, str) or not role or role != role.strip() or len(role) > 128
                or re.search(r"[\x00-\x1f\x7f]", role) or not isinstance(scopes, list) or not scopes
                or any(not isinstance(s, str) or s not in SCOPES for s in scopes)
                or "screens:read" not in scopes):
            raise ValueError("auth.role_scopes 中的每个角色必须包含合法权限和 screens:read")
        role_scopes[role] = frozenset(scopes)
    readonly = auth.get("readonly_roles", [])
    if not isinstance(readonly, list) or any(not isinstance(r, str) or not r or r != r.strip()
            or len(r) > 128 or re.search(r"[\x00-\x1f\x7f]", r) for r in readonly):
        raise ValueError("auth.readonly_roles 必须为字符串数组")
    # CSM 审计员始终只读，部署配置不能将其升级成写入或管理员。
    readonly = frozenset(readonly) | ({"4"} if profile == "csm" else set())
    timeout = auth.get("timeout_seconds", 5)
    if type(timeout) not in (int, float) or not 0.1 <= timeout <= 15:
        raise ValueError("auth.timeout_seconds 必须在 0.1 到 15 秒之间")
    integration = raw.get("integration", {})
    if not isinstance(integration, dict):
        raise ValueError("integration 必须为对象")
    slug = os.environ.get("LOWCODE_INTEGRATION_SLUG", integration.get("slug", ""))
    name = os.environ.get("LOWCODE_INTEGRATION_NAME", integration.get("name", slug))
    if not isinstance(slug, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", slug):
        raise ValueError("integration.slug 必须为 1 到 64 位字母、数字、下划线或连字符")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ValueError("integration.name 必须为 1 到 120 个字符")
    for flag in ("allow_admin", "allow_public"):
        if type(integration.get(flag, False)) is not bool:
            raise ValueError("integration." + flag + " 必须为布尔值")
    origins = raw.get("trusted_origins", [])
    if "LOWCODE_TRUSTED_ORIGINS" in os.environ:
        origins = [o.strip() for o in os.environ["LOWCODE_TRUSTED_ORIGINS"].split(",") if o.strip()]
    if not isinstance(origins, list) or not origins or any(not isinstance(o, str) for o in origins):
        raise ValueError("请在 auth.json 的 site_origin 填写浏览器访问现有系统的地址（旧配置使用 trusted_origins）")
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

    return Settings(
        db_path=os.environ.get("LOWCODE_DB_NAME", ".data/lowcode.sqlite3"), secret_key=secret,
        integration_slug=slug, integration_name=name, allow_admin=integration.get("allow_admin", False),
        allow_public=integration.get("allow_public", False),
        allow_public_releases=env_bool("LOWCODE_ALLOW_PUBLIC_RELEASES"),
        trusted_origins=tuple(dict.fromkeys(origin(o) for o in origins)),
        auth=SessionAuth(check_url, profile, cookie_names, session_cookie, condition("logged_in"), condition("success"),
                         fields["user_id"], fields["username"], fields["roles"], role_scopes,
                         frozenset(readonly), float(timeout), frozenset(set_cookies), cookie_path,
                         forward_all_cookies, preserve_cookie_path),
        max_schema_bytes=limit("LOWCODE_MAX_SCHEMA_BYTES", 2097152, 16777216),
        max_nodes=limit("LOWCODE_MAX_NODES", 20000, 100000),
        max_json_depth=limit("LOWCODE_MAX_JSON_DEPTH", 128, 256),
        max_node_depth=limit("LOWCODE_MAX_NODE_DEPTH", 64, 128),
        csrf_ttl_seconds=limit("LOWCODE_CSRF_TTL", 3600, 86400),
    )
