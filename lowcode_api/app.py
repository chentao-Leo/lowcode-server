"""FastAPI 产品入口：现有系统会话认证、旧库兼容业务及单一 HTTP API。"""
from __future__ import annotations

import secrets
import sqlite3
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .auth import authenticate, csrf_token
from .business import get_session, router
from .database import validate
from .errors import ApiError, failure, install_handlers, success, with_security_headers
from .settings import Settings, load_settings


class RequestContext:
    """限制原始请求体并统一响应头；只在当前响应回传现有系统续期 Cookie。"""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = scope.setdefault("state", {})
        state["request_id"] = secrets.token_hex(16)
        request = Request(scope)
        settings = request.app.state.settings
        maximum = settings.max_schema_bytes + 65536
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > maximum:
                response = with_security_headers(
                    failure(request, "PAYLOAD_TOO_LARGE", "请求内容超过大小限制", 413), request)
                await response(scope, receive, send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        if size and request.method not in ("GET", "HEAD", "OPTIONS"):
            media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if media_type != "application/json":
                response = with_security_headers(
                    failure(request, "UNSUPPORTED_MEDIA_TYPE", "请求内容必须为 application/json", 415), request)
                await response(scope, receive, send)
                return
        buffered, consumed = b"".join(chunks), False

        async def replay():
            nonlocal consumed
            if not consumed:
                consumed = True
                return {"type": "http.request", "body": buffered, "more_body": False}
            return await receive()

        async def decorate(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                names = {k.lower() for k, v in headers}
                headers.extend(((b"x-request-id", state["request_id"].encode("ascii")),
                                (b"x-content-type-options", b"nosniff"),
                                (b"referrer-policy", b"same-origin")))
                if b"cache-control" not in names:
                    headers.append((b"cache-control", b"no-store"))
                # 私有身份由 Cookie 决定，缓存不得跨用户复用；按逗号项去重避免出现 Cookie, Cookie。
                vary_items, seen_vary = [], set()
                for k, v in headers:
                    if k.lower() == b"vary":
                        for item in v.decode("latin-1").split(","):
                            cleaned = item.strip()
                            if cleaned and cleaned.lower() not in seen_vary:
                                seen_vary.add(cleaned.lower())
                                vary_items.append(cleaned)
                if "cookie" not in seen_vary:
                    vary_items.append("Cookie")
                headers = [(k, v) for k, v in headers if k.lower() != b"vary"]
                headers.append((b"vary", ", ".join(vary_items).encode("latin-1")))
                for value in state.get("renewal_headers", []):
                    headers.append((b"set-cookie", value.encode("latin-1")))
                refreshed_csrf = state.get("csrf_response_token")
                if refreshed_csrf:
                    # 现有系统可能在任意 API 回源时轮换会话值，同步写校验，避免下次保存误报。
                    headers.append((b"x-lowcode-csrf", refreshed_csrf.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, replay, decorate)


def create_app(settings: Settings | None = None, auth_transport=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application):
        configuration = settings or load_settings()
        database = validate(configuration)
        try:
            # 启动只验证，初始化/升级必须经独立 init 任务，防止错路径自动出现空库。
            application.state.settings = configuration
            application.state.database = database
            application.state.auth_transport = auth_transport
            yield
        finally:
            database.dispose()

    application = FastAPI(title="Lowcode API", version="0.2.0", lifespan=lifespan,
                          docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    install_handlers(application)
    application.add_middleware(RequestContext)

    @application.get("/health")
    async def health(request: Request):
        try:
            request.app.state.database.check()
        except (OSError, RuntimeError, sqlite3.Error, SQLAlchemyError):
            raise ApiError("DATABASE_UNAVAILABLE", "数据库暂不可用", 503) from None
        return success(request, {"service": "lowcode-server", "version": "0.2.0", "database": "ok"})

    @application.get("/api/v1/auth/me")
    async def current_user(request: Request, session: Session = Depends(get_session, scope="function")):
        principal = await authenticate(request, session)
        return success(request, {"user": {"id": principal.subject, "username": principal.username,
                                           "roles": list(principal.roles)},
            "integration": {"id": str(principal.integration.id), "slug": principal.integration.slug,
                            "name": principal.integration.name},
            "scopes": sorted(principal.scopes), "csrfToken": request.state.csrf_response_token})

    @application.get("/api/v1/openapi.json")
    async def openapi_document(request: Request):
        from .openapi import build_openapi
        return JSONResponse(build_openapi(request.app))

    application.include_router(router)
    return application


app = create_app()
