"""API 维持原业务信封与真实 HTTP 状态，日志不记录 Cookie 或页面内容。"""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import IntegrityError, OperationalError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

logger = logging.getLogger("lowcode_api")


class ApiError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400, details=None, *, status=None):
        super().__init__(message)
        self.code, self.message = code, message
        self.status_code = status_code if status is None else status
        self.details = details


def success(request: Request, data=None, status: int = 200) -> JSONResponse:
    return JSONResponse(jsonable_encoder({"status": True, "data": data,
                                         "requestId": getattr(request.state, "request_id", "")}), status_code=status)


def with_security_headers(response: JSONResponse, request: Request) -> JSONResponse:
    """为绕过响应中间件的错误响应补齐安全头与请求跟踪标识。"""
    response.headers["X-Request-ID"] = getattr(request.state, "request_id", "")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Vary"] = "Cookie"
    return response


def failure(request: Request, code: str, message: str, status: int, details=None) -> JSONResponse:
    return JSONResponse(jsonable_encoder({"status": False,
        "error": {"code": code, "message": message, "details": details},
        "requestId": getattr(request.state, "request_id", "")}), status_code=status,
        headers={"Cache-Control": "no-store"})


def install_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(request, exc):
        return failure(request, exc.code, exc.message, exc.status_code, exc.details)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Pydantic 的 input 可能是整份大屏或凭据，只返回位置、字段与错误类别。
        details = [{
            "field": ".".join(str(part) for part in e["loc"]),
            "message": e.get("msg", ""),
            "loc": list(e["loc"]),
            "type": e["type"],
        } for e in exc.errors()]
        return failure(request, "VALIDATION_ERROR", "请求参数不符合要求", 400, details)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        code = {401: "UNAUTHENTICATED", 403: "FORBIDDEN", 404: "NOT_FOUND",
                405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "REQUEST_FAILED")
        message = {404: "接口不存在", 405: "请求方法不支持"}.get(exc.status_code, "请求失败")
        return failure(request, code, message, exc.status_code)

    @app.exception_handler(OperationalError)
    async def database_error(request, exc):
        busy = "locked" in str(exc.orig).lower() or "busy" in str(exc.orig).lower()
        response = failure(request, "DATABASE_BUSY" if busy else "DATABASE_UNAVAILABLE",
                           "本地数据库繁忙，请稍后重试" if busy else "数据库暂不可用", 503)
        if busy:
            response.headers["Retry-After"] = "1"
        return response

    @app.exception_handler(IntegrityError)
    async def integrity_error(request, exc):
        return failure(request, "CONFLICT", "数据已变化或记录存在，请刷新后重试", 409)

    @app.exception_handler(Exception)
    async def internal_error(request, exc):
        logger.error("request_failed request_id=%s type=%s", getattr(request.state, "request_id", ""),
                     type(exc).__name__)
        response = with_security_headers(failure(request, "INTERNAL_ERROR", "服务内部错误", 500), request)
        # 通用异常由最外层处理，会绕过响应中间件；仍须回传本请求已取得的会话续期。
        for value in getattr(request.state, "renewal_headers", []):
            response.headers.append("Set-Cookie", value)
        refreshed_csrf = getattr(request.state, "csrf_response_token", None)
        if refreshed_csrf:
            # 使用鉴权时保存的字符串，避免提交失败回滚后再次读取 ORM 身份对象。
            response.headers["X-Lowcode-CSRF"] = refreshed_csrf
        return response
