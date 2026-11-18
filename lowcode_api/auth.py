"""复用现有系统已有会话，不换取访问令牌，也不读取现有系统数据库。"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

import httpx
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .errors import ApiError
from .models import Integration
from .settings import COOKIE_NAME, Condition, Settings, origin

READ, WRITE, PUBLISH, ADMIN = "screens:read", "screens:write", "screens:publish", "screens:admin"
SCOPES = (READ, WRITE, PUBLISH, ADMIN)
SAFE_METHODS = frozenset(("GET", "HEAD", "OPTIONS"))
MAX_IDENTITY_BYTES = 1048576
_MISSING = object()


@dataclass(frozen=True)
class Principal:
    integration: Integration
    subject: str
    scopes: frozenset[str]
    username: str = ""
    roles: tuple[str, ...] = ()

    @property
    def is_authenticated(self):
        return True

    @property
    def pk(self):
        return f"{self.integration.id}:{self.subject}"

    @property
    def is_admin(self):
        return ADMIN in self.scopes and self.integration.allow_admin


def field(payload, path: str):
    """按点分隔的对象路径读取字段，不执行表达式或客户端提供的路径。"""
    value = payload
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return _MISSING
        value = value[key]
    return value


def matches(payload, condition: Condition) -> bool:
    value = field(payload, condition.path)
    # Python 中 True == 1；身份协议必须同时验证类型，避免字符串/数值误判登录。
    return type(value) is type(condition.equals) and value == condition.equals


def check_origin(request: Request, settings: Settings) -> None:
    """Cookie API 仅接受现有系统同源调用，信任列表来自服务端固定配置。"""
    source = request.headers.get("origin")
    if not source and request.headers.get("referer"):
        try:
            parsed = urlsplit(request.headers["referer"])
            source = parsed.scheme + "://" + parsed.netloc
        except ValueError:
            source = "null"
    try:
        if source and origin(source) not in settings.trusted_origins:
            raise ValueError
        if settings.auth.forward_all_cookies and request.method not in SAFE_METHODS and not source:
            raise ValueError
    except ValueError:
        raise ApiError("CSRF_ORIGIN", "请求来源不允许，请从现有系统项目进入低代码", 403) from None
    fetch_site = request.headers.get("sec-fetch-site")
    if (fetch_site == "cross-site" or settings.auth.forward_all_cookies
            and fetch_site is not None and fetch_site != "same-origin"):
        raise ApiError("CSRF_ORIGIN", "请求来源不允许，请从现有系统项目进入低代码", 403)


def binding_cookie_name(settings: Settings) -> str:
    """用稳定的项目标识隔离低代码写校验 Cookie；开发、测试端口不会互相覆盖。"""
    suffix = hashlib.sha256(settings.integration_slug.encode("utf-8")).hexdigest()[:16]
    return "lowcode_csrf_" + suffix


def request_cookies(request: Request, settings: Settings) -> dict[str, str]:
    """简写模式自动转发原系统 Cookie；低代码自己的写校验 Cookie 不发往原系统。"""
    values = request.headers.getlist("cookie")
    raw = "; ".join(values)
    if len(raw) > 16384 or re.search(r"[\x00-\x1f\x7f]", raw):
        raise ApiError("UNAUTHENTICATED", "现有系统会话信息无效", 401)
    allowed = set(settings.auth.cookie_names)
    automatic = settings.auth.forward_all_cookies
    binding_name = binding_cookie_name(settings)
    browser_binding = ""
    seen = set()
    result = {}
    try:
        for part in raw.split(";"):
            if not part.strip():
                continue
            if "=" not in part:
                if automatic:
                    raise ValueError
                continue
            name, unused = part.strip().split("=", 1)
            if not automatic and name not in allowed:
                continue
            if not COOKIE_NAME.fullmatch(name) or name in seen:
                raise ValueError
            seen.add(name)
            cookie = SimpleCookie()
            cookie.load(part.strip())
            if name not in cookie or (not automatic and not cookie[name].value):
                raise ValueError
            if automatic and name.startswith("lowcode_csrf_"):
                if name == binding_name:
                    browser_binding = cookie[name].value
                    if not re.fullmatch(r"[0-9a-f]{64}", browser_binding):
                        raise ValueError
                continue
            result[name] = cookie[name].value
    except (CookieError, ValueError):
        raise ApiError("UNAUTHENTICATED", "现有系统会话信息无效，请重新登录", 401) from None
    if not result or (not automatic and not result.get(settings.auth.session_cookie)):
        raise ApiError("UNAUTHENTICATED", "请先登录现有系统项目", 401)
    if automatic:
        request.state.browser_csrf_cookie = browser_binding
    return result


def cookie_header(values: dict[str, str]) -> str:
    cookie = SimpleCookie()
    for key, value in values.items():
        cookie[key] = value
    return "; ".join(m.OutputString() for m in cookie.values())


def browser_hostname(request: Request, settings: Settings) -> str:
    """只使用本次可信浏览器入口，不用其他可信站点替本次请求接受 Domain。"""
    source = request.headers.get("origin")
    if not source and request.headers.get("referer"):
        try:
            parsed = urlsplit(request.headers["referer"])
            source = parsed.scheme + "://" + parsed.netloc
        except ValueError:
            return ""
    try:
        if source:
            checked = origin(source)
            if checked not in settings.trusted_origins:
                return ""
            return urlsplit(checked).hostname.encode("idna").decode("ascii").lower()
        # 少数同源 GET 不带 Origin/Referer；Host 也必须属于配置中的实际入口。
        hostname = request.url.hostname or ""
        known = {urlsplit(value).hostname for value in settings.trusted_origins}
        return hostname.encode("idna").decode("ascii").lower() if hostname in known else ""
    except (ValueError, UnicodeError, AttributeError):
        return ""


def renewal_domain_matches(domain: str, hostname: str) -> bool:
    """仅保留覆盖当前入口的合法域名；容器名及其他站点的 Domain 不改写为当前站点。"""
    normalized = domain[1:] if domain.startswith(".") else domain
    normalized = normalized.lower()
    if (not hostname or len(normalized) > 253 or not re.fullmatch(
            r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*",
            normalized)):
        return False
    # 单标签容器名不能用后缀匹配变成浏览器域；完整 IP 地址只接受精确匹配。
    if normalized == hostname:
        return True
    return "." in normalized and not re.fullmatch(r"[0-9.]+", hostname) and hostname.endswith("." + normalized)


def keep_renewals(request: Request, headers: httpx.Headers, settings: Settings, values: dict[str, str]):
    """自动续期只接受本次已携带的 Cookie 名；禁止上游新增或改写低代码内部 Cookie。"""
    renewals = []
    updated = dict(values)
    hostname = browser_hostname(request, settings) if settings.auth.forward_all_cookies else ""
    for raw in headers.get_list("set-cookie")[:16]:
        if len(raw) > 8192:
            continue
        parsed = SimpleCookie()
        try:
            parsed.load(raw)
        except CookieError:
            continue
        for name, morsel in parsed.items():
            allowed = values if settings.auth.forward_all_cookies else settings.auth.set_cookie_allowlist
            if name not in allowed or name.startswith("lowcode_csrf_"):
                continue
            domain = morsel["domain"]
            if settings.auth.forward_all_cookies and domain and not renewal_domain_matches(domain, hostname):
                # 不剥掉异常 Domain 再种入当前站点，避免制造同名 host-only 影子 Cookie。
                continue
            clean = SimpleCookie()
            clean[name] = morsel.value
            for key in ("expires", "max-age", "secure", "httponly", "samesite"):
                if morsel[key]:
                    clean[name][key] = morsel[key]
            path = settings.auth.set_cookie_path
            if settings.auth.preserve_cookie_path and morsel["path"]:
                path = morsel["path"]
                if not path.startswith("/") or len(path) > 2048 or re.search(r"[^\x20-\x7e]|;", path):
                    continue
            clean[name]["path"] = path
            if settings.auth.forward_all_cookies and domain:
                clean[name]["domain"] = domain.lower()
            # 旧完整配置仍剥离 Domain 并固定 Path；默认接入保留可验证的原 Cookie 范围。
            renewals.append(clean[name].OutputString())
            if name in values:
                updated[name] = morsel.value
    request.state.renewal_headers = renewals
    if not settings.auth.forward_all_cookies:
        request.state.csrf_cookie = updated.get(settings.auth.session_cookie, "")


def browser_csrf_binding(request: Request, settings: Settings) -> str:
    """写校验绑定浏览器随机值和已验证用户，不依赖客户 Cookie 的名称或统计 Cookie。"""
    binding = request.state.browser_csrf_cookie
    if not binding:
        if request.method not in SAFE_METHODS:
            raise ApiError("CSRF_INVALID", "写入校验失效，请刷新会话后重试", 403)
        binding = secrets.token_hex(32)
        cookie = SimpleCookie()
        name = binding_cookie_name(settings)
        cookie[name] = binding
        cookie[name]["path"] = settings.auth.set_cookie_path
        cookie[name]["httponly"] = True
        cookie[name]["samesite"] = "Strict"
        source = request.headers.get("origin") or request.headers.get("referer", "")
        if source.startswith("https://") or (not source and all(
                value.startswith("https://") for value in settings.trusted_origins)):
            cookie[name]["secure"] = True
        request.state.renewal_headers.append(cookie[name].OutputString())
    request.state.csrf_cookie = binding
    return binding


def strict_identity_json(raw: bytes):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def invalid_constant(unused):
        raise ValueError("non-finite JSON value")

    try:
        payload = json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid_constant)
        if not isinstance(payload, dict):
            raise ValueError
        return payload
    except (ValueError, UnicodeError, RecursionError):
        raise ApiError("HOST_AUTH_INVALID", "现有系统身份接口返回格式不符合接入配置", 503) from None


async def host_identity(request: Request, settings: Settings, cookies: dict[str, str]):
    """每次请求独立 Cookie 容器；不跨请求缓存认证或共享 HTTP Cookie jar。"""
    # transport 只由进程内测试注入，HTTP 请求参数不能改变回源地址或传输对象。
    transport = getattr(request.app.state, "auth_transport", None)
    # 证明模式不接收远程会话 Cookie，但首次登录仍需给浏览器设置本地 CSRF 绑定值。
    request.state.renewal_headers = []
    headers = {"Cookie": cookie_header(cookies), "Accept": "application/json"}
    proof = request.headers.get("x-lowcode-csm-proof")
    if proof is not None:
        # 证明只交给部署指定的 CSM 身份接口验签；客户端不能覆盖回源地址或请求目标。
        if not proof or len(proof) > 8192 or not re.fullmatch(r"[A-Za-z0-9_.:\-]+", proof):
            raise ApiError("UNAUTHENTICATED", "现有系统会话证明无效，请重新登录", 401)
        try:
            raw_path = request.scope.get("raw_path", request.url.path.encode("utf-8"))
            target = raw_path.decode("ascii")
            query = request.scope.get("query_string", b"")
            if query:
                target += "?" + query.decode("ascii")
        except UnicodeError:
            raise ApiError("UNAUTHENTICATED", "现有系统会话证明的请求目标无效", 401) from None
        headers.update({"X-Lowcode-CSM-Proof": proof,
                        "X-Lowcode-Request-Method": request.method,
                        "X-Lowcode-Request-Path": target})
    try:
        async with httpx.AsyncClient(timeout=settings.auth.timeout_seconds, follow_redirects=False,
                                     trust_env=False, transport=transport) as client:
            async with client.stream("GET", settings.auth.check_url, headers=headers) as response:
                if proof is None:
                    keep_renewals(request, response.headers, settings, cookies)
                # 本机证明使用本机 Redis，服务器对该 Cookie 的删除/续期不能覆盖本机登录。
                if response.status_code == 401:
                    raise ApiError("UNAUTHENTICATED", "现有系统登录已失效，请重新登录", 401)
                if response.status_code == 403:
                    raise ApiError("FORBIDDEN", "现有系统未允许当前会话访问", 403)
                if response.status_code != 200:
                    raise ApiError("HOST_AUTH_UNAVAILABLE", "现有系统身份接口暂不可用", 503)
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > MAX_IDENTITY_BYTES:
                        raise ApiError("HOST_AUTH_INVALID", "现有系统身份接口响应超过限制", 503)
                return strict_identity_json(bytes(raw))
    except httpx.HTTPError:
        raise ApiError("HOST_AUTH_UNAVAILABLE", "现有系统身份接口暂不可用，请稍后重试", 503) from None


def normalized_identity(payload, settings: Settings) -> tuple[str, str, tuple[str, ...], frozenset[str]]:
    config = settings.auth
    logged_in = field(payload, config.logged_in.path)
    if logged_in is _MISSING or type(logged_in) is not type(config.logged_in.equals):
        raise ApiError("HOST_AUTH_INVALID", "现有系统登录状态字段不符合接入配置", 503)
    if not matches(payload, config.logged_in):
        raise ApiError("UNAUTHENTICATED", "现有系统登录已失效，请重新登录", 401)
    permitted = field(payload, config.success.path)
    if permitted is _MISSING or type(permitted) is not type(config.success.equals):
        raise ApiError("HOST_AUTH_INVALID", "现有系统访问状态字段不符合接入配置", 503)
    if not matches(payload, config.success):
        raise ApiError("FORBIDDEN", "现有系统未允许当前会话访问", 403)
    user_id, username, raw_roles = (field(payload, path) for path in (
        config.user_id_field, config.username_field, config.roles_field))
    if (type(user_id) not in (str, int) or not str(user_id).strip() or len(str(user_id)) > 128
            or str(user_id) != str(user_id).strip()
            or re.search(r"[\x00-\x1f\x7f]", str(user_id))
            or not isinstance(username, str) or not username.strip() or len(username) > 256):
        raise ApiError("HOST_AUTH_INVALID", "现有系统用户标识不符合接入配置", 503)
    values = raw_roles if isinstance(raw_roles, list) else [raw_roles]
    if not values or len(values) > 32 or any(type(v) not in (str, int) or not str(v)
            or str(v) != str(v).strip() or len(str(v)) > 128
            or re.search(r"[\x00-\x1f\x7f]", str(v)) for v in values):
        raise ApiError("HOST_AUTH_INVALID", "现有系统角色字段不符合接入配置", 503)
    roles = tuple(dict.fromkeys(str(v) for v in values))
    if any(role not in config.role_scopes for role in roles):
        raise ApiError("FORBIDDEN", "当前现有系统角色未配置低代码权限", 403)
    scopes = frozenset().union(*(config.role_scopes[role] for role in roles))
    if set(roles) & config.readonly_roles:
        scopes = frozenset((READ,))
    return str(user_id), username, roles, scopes


def csrf_signature(settings: Settings, principal: Principal, cookie: str, expiry: str, nonce: str) -> str:
    binding = hashlib.sha256(cookie.encode("utf-8")).hexdigest()
    message = f"{expiry}.{nonce}\n{principal.pk}\n{binding}".encode("utf-8")
    return hmac.new(settings.secret_key.encode("utf-8"), message, hashlib.sha256).hexdigest()


def csrf_token(request: Request, principal: Principal) -> str:
    """这是写请求的 CSRF 校验值，身份仍逐次使用现有系统 Cookie 验证。"""
    settings = request.app.state.settings
    expiry, nonce = str(int(time.time()) + settings.csrf_ttl_seconds), secrets.token_hex(16)
    signature = csrf_signature(settings, principal, request.state.csrf_cookie, expiry, nonce)
    return f"{expiry}.{nonce}.{signature}"


def verify_csrf(request: Request, principal: Principal, cookie: str, settings: Settings) -> None:
    token = request.headers.get("x-lowcode-csrf", "")
    if not token:
        raise ApiError("CSRF_MISSING", "缺少写入校验信息，请刷新会话后重试", 403)
    try:
        expiry, nonce, signature = token.split(".")
        if len(nonce) != 32 or len(signature) != 64 or len(expiry) > 12:
            raise ValueError
        int(nonce, 16)
        deadline = int(expiry)
        if deadline < int(time.time()):
            raise ApiError("CSRF_EXPIRED", "写入校验已过期，请刷新会话后重试", 403)
        if deadline > int(time.time()) + settings.csrf_ttl_seconds + 30:
            raise ValueError
        expected = csrf_signature(settings, principal, cookie, expiry, nonce)
        if not hmac.compare_digest(signature, expected):
            raise ValueError
    except (ValueError, TypeError):
        raise ApiError("CSRF_INVALID", "写入校验失效，请刷新会话后重试", 403) from None


async def authenticate(request: Request, session: Session) -> Principal:
    """同一次请求复用身份；浏览器提交的用户、角色和旧 Bearer 均不参与认证。"""
    existing = getattr(request.state, "principal", None)
    if existing is not None:
        return existing
    settings = request.app.state.settings
    check_origin(request, settings)
    cookies = request_cookies(request, settings)
    payload = await host_identity(request, settings, cookies)
    subject, username, roles, scopes = normalized_identity(payload, settings)
    integration = session.scalar(select(Integration).where(
        Integration.slug == settings.integration_slug, Integration.enabled.is_(True)))
    if integration is None:
        raise ApiError("INTEGRATION_UNAVAILABLE", "低代码接入项目未初始化或已停用", 503)
    # 编辑页面绑定首次加载的项目；环境切换后先拒绝旧页面，避免重试写入另一套 SQLite。
    expected_integration = request.headers.get("x-lowcode-integration")
    if expected_integration is not None and expected_integration != f"{integration.slug}:{integration.id}":
        raise ApiError("INTEGRATION_CHANGED", "低代码环境已切换，请切回原环境保存当前修改，或重新打开页面进入新环境", 409)
    principal = Principal(integration, subject, scopes, username, roles)
    binding = (browser_csrf_binding(request, settings) if settings.auth.forward_all_cookies
               else cookies[settings.auth.session_cookie])
    if request.method not in SAFE_METHODS:
        # 旧配置仍绑定本次原会话 Cookie；简写配置的浏览器绑定值不随原系统续期改变。
        verify_csrf(request, principal, binding, settings)
    request.state.principal = principal
    # 先生成纯字符串；事务回滚后 ORM 对象会过期，响应中间件不能再访问数据库对象。
    request.state.csrf_response_token = csrf_token(request, principal)
    return principal
