"""只接受可信 Nginx 单机身份或由现有系统确认的会话。"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

import httpx
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .errors import ApiError
from .models import Integration
from .settings import COOKIE_NAME, Settings, origin

READ, WRITE, PUBLISH, ADMIN = "screens:read", "screens:write", "screens:publish", "screens:admin"
ROLE_SCOPES = {
    "viewer": frozenset((READ,)),
    "editor": frozenset((READ, WRITE)),
    "publisher": frozenset((READ, WRITE, PUBLISH)),
}
SAFE_METHODS = frozenset(("GET", "HEAD", "OPTIONS"))
MAX_IDENTITY_BYTES = 1048576
# 身份回查是只读 GET；短暂断连或超时只再尝试一次。
HOST_AUTH_TIMEOUT_SECONDS = 5.0
HOST_AUTH_RETRY_SECONDS = 2.0
HOST_AUTH_TRANSIENT_ERRORS = (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.ConnectError,
                              httpx.ReadError, httpx.RemoteProtocolError)
logger = logging.getLogger("lowcode_api")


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


def has_csm_session_proof(request: Request) -> bool:
    """仅判断是否提供证明；可信性必须由宿主身份接口确认。"""
    return bool(request.headers.get("x-lowcode-csm-proof")
                and request.headers.get("x-lowcode-request-method")
                and request.headers.get("x-lowcode-request-path"))


def same_request_host(request: Request, source: str) -> bool:
    """同源网关不把端口、协议写进低代码配置，直接跟随当前 Host。"""
    try:
        checked = urlsplit(origin(source))
        request_host = (request.headers.get("host") or request.url.netloc).lower().rstrip(".")
        return checked.netloc.lower().rstrip(".") == request_host
    except (ValueError, TypeError, AttributeError):
        return False


def check_origin(request: Request, settings: Settings) -> None:
    """直连入口校验配置来源；本机 CSM 入口校验逐请求签名证明。"""
    # 单机只承认 Nginx 校验，不处理客户端伪造的宿主证明。
    proof = settings.auth is not None and has_csm_session_proof(request)
    source = request.headers.get("origin")
    if not source and request.headers.get("referer"):
        try:
            parsed = urlsplit(request.headers["referer"])
            source = parsed.scheme + "://" + parsed.netloc
        except ValueError:
            source = "null"
    trusted = False
    try:
        if source:
            checked = origin(source)
            trusted = checked in settings.trusted_origins or same_request_host(request, source)
            if not proof and not trusted:
                raise ValueError
        elif not proof and request.method not in SAFE_METHODS:
            raise ValueError
    except ValueError:
        raise ApiError("CSRF_ORIGIN", "请求来源不允许，请从现有系统项目进入低代码", 403) from None
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is None or fetch_site == "same-origin" or proof or trusted:
        return
    if request.method in SAFE_METHODS and (
        fetch_site == "none"
        or (
            fetch_site in ("same-site", "cross-site")
            and (request.headers.get("sec-fetch-mode") or "").strip().lower() == "navigate"
            and (request.headers.get("sec-fetch-dest") or "").strip().lower() in ("", "document")
        )
    ):
        return
    raise ApiError("CSRF_ORIGIN", "请求来源不允许，请从现有系统项目进入低代码", 403)


def binding_cookie_name(settings: Settings) -> str:
    """用稳定的项目标识隔离低代码写校验 Cookie；开发、测试端口不会互相覆盖。"""
    suffix = hashlib.sha256(settings.integration_slug.encode("utf-8")).hexdigest()[:16]
    return "lowcode_csrf_" + suffix


def request_cookies(request: Request, settings: Settings) -> list[tuple[str, str]]:
    """转发现有系统会话 Cookie，排除低代码自己的写校验 Cookie。"""
    values = request.headers.getlist("cookie")
    raw = "; ".join(values)
    if len(raw) > 16384 or re.search(r"[\x00-\x1f\x7f]", raw):
        raise ApiError("UNAUTHENTICATED", "现有系统会话信息无效", 401)
    binding_name = binding_cookie_name(settings)
    browser_binding = ""
    result: list[tuple[str, str]] = []
    try:
        for part in raw.split(";"):
            item = part.strip()
            if not item:
                continue
            if "=" not in item:
                raise ValueError
            name, value = item.split("=", 1)
            if not COOKIE_NAME.fullmatch(name):
                raise ValueError
            if name.startswith("lowcode_csrf_"):
                if name == binding_name:
                    if browser_binding:
                        raise ValueError
                    cookie = SimpleCookie()
                    cookie.load(item)
                    if name not in cookie:
                        raise ValueError
                    browser_binding = cookie[name].value
                    if not re.fullmatch(r"[0-9a-f]{64}", browser_binding):
                        raise ValueError
                continue
            # 非 lowcode_csrf_ Cookie 允许同名及特殊字符原样透传，避免因无关/统计 Cookie 误判 401。
            result.append((name, value))
    except (CookieError, ValueError):
        raise ApiError("UNAUTHENTICATED", "现有系统会话信息无效，请重新登录", 401) from None
    if not result:
        raise ApiError("UNAUTHENTICATED", "请先登录现有系统项目", 401)
    request.state.browser_csrf_cookie = browser_binding
    return result


def cookie_header(values: Mapping[str, str] | Sequence[tuple[str, str]]) -> str:
    items = values.items() if isinstance(values, Mapping) else values
    pairs = []
    for key, value in items:
        if not COOKIE_NAME.fullmatch(key) or re.search(r"[\x00-\x1f\x7f;]", value):
            raise ValueError("Invalid cookie pair")
        pairs.append(f"{key}={value}")
    return "; ".join(pairs)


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
            if (checked not in settings.trusted_origins and not has_csm_session_proof(request)
                    and not same_request_host(request, source)):
                return ""
            return urlsplit(checked).hostname.encode("idna").decode("ascii").lower()
        # 少数同源 GET 不带 Origin/Referer；Host 也必须属于配置中的实际入口。
        hostname = request.url.hostname or ""
        known = {urlsplit(value).hostname for value in settings.trusted_origins}
        if not known:
            return hostname.encode("idna").decode("ascii").lower()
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


def keep_renewals(request: Request, headers: httpx.Headers, settings: Settings,
                  values: Mapping[str, str] | Sequence[tuple[str, str]]):
    """自动续期只接受本次已携带的 Cookie 名；禁止上游新增或改写低代码内部 Cookie。"""
    renewals = []
    hostname = browser_hostname(request, settings)
    allowed_names = set(values.keys()) if isinstance(values, Mapping) else {name for name, _ in values}
    for raw in headers.get_list("set-cookie")[:16]:
        if len(raw) > 8192:
            continue
        parsed = SimpleCookie()
        try:
            parsed.load(raw)
        except CookieError:
            continue
        for name, morsel in parsed.items():
            if name not in allowed_names or name.startswith("lowcode_csrf_"):
                continue
            domain = morsel["domain"]
            if domain and not renewal_domain_matches(domain, hostname):
                # 不剥掉异常 Domain 再种入当前站点，避免制造同名 host-only 影子 Cookie。
                continue
            clean = SimpleCookie()
            clean[name] = morsel.value
            for key in ("expires", "max-age", "secure", "httponly", "samesite"):
                if morsel[key]:
                    clean[name][key] = morsel[key]
            path = morsel["path"] or "/"
            if not path.startswith("/") or len(path) > 2048 or re.search(r"[^\x20-\x7e]|;", path):
                continue
            clean[name]["path"] = path
            if domain:
                clean[name]["domain"] = domain.lower()
            renewals.append(clean[name].OutputString())
    request.state.renewal_headers = renewals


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
        cookie[name]["path"] = "/"
        cookie[name]["httponly"] = True
        cookie[name]["samesite"] = "Strict"
        source = request.headers.get("origin") or request.headers.get("referer", "")
        proto = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
        scheme = getattr(getattr(request, "url", None), "scheme", "")
        is_https = source.startswith("https://") or proto == "https" or scheme == "https"
        if is_https or (
            not source
            and not proto
            and bool(settings.trusted_origins)
            and all(value.startswith("https://") for value in settings.trusted_origins)
        ):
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


async def host_identity(request: Request, settings: Settings,
                        cookies: Mapping[str, str] | Sequence[tuple[str, str]]):
    """每次请求独立 Cookie 容器；不跨请求缓存认证或共享 HTTP Cookie jar。"""
    # transport 只由进程内测试注入，HTTP 请求参数不能改变回源地址或传输对象。
    transport = getattr(request.app.state, "auth_transport", None)
    # 每次请求都请对接项目校验现有会话，不缓存身份。
    request.state.renewal_headers = []
    headers = {"Cookie": cookie_header(cookies), "Accept": "application/json"}
    # 本机 CSM 代理把签名证明和本次目标一起转给宿主会话接口；
    # 证明通过后，宿主返回的身份仍按原有 Cookie/权限逻辑校验。
    for name in ("x-lowcode-csm-proof", "x-lowcode-request-method", "x-lowcode-request-path"):
        value = request.headers.get(name)
        if value:
            headers[name] = value
    if any(name in headers for name in ("x-lowcode-csm-proof", "x-lowcode-request-method", "x-lowcode-request-path")):
        # 不能只相信客户端声明的目标；证明必须绑定实际到达 API 的方法和路径。
        raw_path = request.scope.get("raw_path", request.url.path.encode("utf-8"))
        query = request.scope.get("query_string", b"")
        try:
            target = raw_path.decode("ascii") + (("?" + query.decode("ascii")) if query else "")
        except UnicodeDecodeError:
            raise ApiError("UNAUTHENTICATED", "低代码请求目标无效", 401) from None
        if (not has_csm_session_proof(request)
                or headers["x-lowcode-request-method"] != request.method
                or headers["x-lowcode-request-path"] != target):
            raise ApiError("UNAUTHENTICATED", "低代码会话证明与请求不匹配", 401)
    timeout = HOST_AUTH_TIMEOUT_SECONDS
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False,
                                 trust_env=False, transport=transport) as client:
        for attempt_timeout in (timeout, min(timeout, HOST_AUTH_RETRY_SECONDS)):
            # 收到会话续期响应时不重发原 Cookie，直接保留当前响应的处理结果。
            response_started = False
            try:
                async with client.stream("GET", settings.auth.check_url, headers=headers,
                                         timeout=attempt_timeout) as response:
                    response_started = True
                    # 常规会话仍保留宿主错误响应中的注销 Cookie；未验签证明不能写回 Cookie。
                    if response.status_code != 200 and not has_csm_session_proof(request):
                        keep_renewals(request, response.headers, settings, cookies)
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
                    payload = strict_identity_json(bytes(raw))
                    # 只有宿主明确确认签名已通过，才允许证明放宽来源检查。
                    # 其他接入项目即使忽略未知请求头，也不能让伪造证明生效。
                    if has_csm_session_proof(request) and (
                            not isinstance(payload, dict) or payload.get("lowcode_proof_verified") is not True):
                        raise ApiError("UNAUTHENTICATED", "宿主未验证低代码会话证明", 401)
                    keep_renewals(request, response.headers, settings, cookies)
                    return payload
            except httpx.HTTPError as error:
                logger.warning("host_auth_transport_error request_id=%s type=%s",
                               getattr(request.state, "request_id", ""), type(error).__name__)
                if response_started or not isinstance(error, HOST_AUTH_TRANSIENT_ERRORS):
                    break
    raise ApiError("HOST_AUTH_UNAVAILABLE", "现有系统身份接口暂不可用，请稍后重试", 503)


def normalized_identity(payload) -> tuple[str, str, tuple[str, ...], frozenset[str]]:
    # 固定协议只认布尔值，拒绝 1、字符串等可被误认为真值的字段。
    logged_in = payload.get("login_status")
    if type(logged_in) is not bool:
        raise ApiError("HOST_AUTH_INVALID", "现有系统登录状态字段不符合接入协议", 503)
    if not logged_in:
        raise ApiError("UNAUTHENTICATED", "现有系统登录已失效，请重新登录", 401)
    permitted = payload.get("status")
    if type(permitted) is not bool:
        raise ApiError("HOST_AUTH_INVALID", "现有系统访问状态字段不符合接入协议", 503)
    if not permitted:
        raise ApiError("FORBIDDEN", "现有系统未允许当前会话访问", 403)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ApiError("HOST_AUTH_INVALID", "现有系统缺少合法的用户身份字段", 503)
    user_id, username, raw_roles = (data.get(key) for key in ("id", "username", "role"))
    if (type(user_id) not in (str, int) or not str(user_id).strip() or len(str(user_id)) > 128
            or str(user_id) != str(user_id).strip() or str(user_id).startswith("lowcode-local:")
            or re.search(r"[\x00-\x1f\x7f]", str(user_id))
            or not isinstance(username, str) or not username.strip() or len(username) > 256):
        raise ApiError("HOST_AUTH_INVALID", "现有系统用户标识不符合接入配置", 503)
    values = raw_roles if isinstance(raw_roles, list) else [raw_roles]
    if not values or len(values) > 32 or any(type(v) not in (str, int) or not str(v)
            or str(v) != str(v).strip() or len(str(v)) > 128
            or re.search(r"[\x00-\x1f\x7f]", str(v)) for v in values):
        raise ApiError("HOST_AUTH_INVALID", "现有系统角色字段不符合接入配置", 503)
    roles = tuple(dict.fromkeys(str(v) for v in values))
    if any(role not in ROLE_SCOPES for role in roles):
        raise ApiError("FORBIDDEN", "当前现有系统角色没有低代码权限", 403)
    scopes = frozenset().union(*(ROLE_SCOPES[role] for role in roles))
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


def is_loopback_request(request: Request) -> bool:
    """只接受本机 Nginx 环回转发的请求。"""
    client = request.scope.get("client")
    return client is not None and len(client) >= 1 and client[0] in ("127.0.0.1", "::1")


async def authenticate(request: Request, session: Session) -> Principal:
    """同一次请求复用身份；浏览器提交的用户、角色和旧 Bearer 均不参与认证。"""
    existing = getattr(request.state, "principal", None)
    if existing is not None:
        return existing
    settings = request.app.state.settings
    check_origin(request, settings)
    if settings.auth is None:
        # 仅接受本机 Nginx 环回转发的登录身份，拒绝非环回直连伪造该头。
        username = request.headers.get("x-lowcode-local-user", "")
        if not is_loopback_request(request) or not re.fullmatch(r"[A-Za-z0-9_.@-]{1,64}", username):
            raise ApiError("UNAUTHENTICATED", "请通过 LowCode Nginx 入口登录", 401)
        subject = "lowcode-local:" + username
        roles, scopes = ("publisher",), frozenset((READ, WRITE, PUBLISH))
        binding = "basic:" + username
        request.state.csrf_cookie = binding
    else:
        cookies = request_cookies(request, settings)
        payload = await host_identity(request, settings, cookies)
        subject, username, roles, scopes = normalized_identity(payload)
        binding = browser_csrf_binding(request, settings)
    integration = session.scalar(select(Integration).where(
        Integration.slug == settings.integration_slug, Integration.enabled.is_(True)))
    if integration is None:
        raise ApiError("INTEGRATION_UNAVAILABLE", "低代码接入项目未初始化或已停用", 503)
    # 编辑页面绑定首次加载的项目；环境切换后先拒绝旧页面，避免重试写入另一套 SQLite。
    expected_integration = request.headers.get("x-lowcode-integration")
    if expected_integration is not None and expected_integration != f"{integration.slug}:{integration.id}":
        raise ApiError("INTEGRATION_CHANGED", "低代码环境已切换，请切回原环境保存当前修改，或重新打开页面进入新环境", 409)
    principal = Principal(integration, subject, scopes, username, roles)
    if request.method not in SAFE_METHODS:
        verify_csrf(request, principal, binding, settings)
    request.state.principal = principal
    # 先生成纯字符串；事务回滚后 ORM 对象会过期，响应中间件不能再访问数据库对象。
    request.state.csrf_response_token = csrf_token(request, principal)
    return principal
