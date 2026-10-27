"""统一响应保留真实 HTTP 状态码，便于不同宿主可靠识别冲突与认证失败。"""
import logging

from django.core.exceptions import RequestDataTooBig
from django.db import OperationalError
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger("platform_api")


class ApiError(APIException):
    def __init__(self, code, message, status_code=400, details=None):
        self.status_code = status_code
        self.error_code = code
        self.message = message
        self.details = details
        super().__init__(message, code=code)


def success(request, data=None, status=200):
    return Response({"status": True, "data": data, "requestId": getattr(request, "request_id", "")}, status=status)


def exception_handler(exc, context):
    request = context.get("request")
    request_id = getattr(request, "request_id", "")
    response = drf_exception_handler(exc, context)
    if isinstance(exc, ApiError):
        code, message, details = exc.error_code, exc.message, exc.details
    elif isinstance(exc, ValidationError):
        code, message, details = "VALIDATION_ERROR", "请求参数不符合要求", exc.detail
    elif isinstance(exc, RequestDataTooBig):
        response = Response(status=413)
        code, message, details = "PAYLOAD_TOO_LARGE", "请求内容超过大小限制", None
    elif isinstance(exc, OperationalError) and "locked" in str(exc).lower():
        response = Response(status=503, headers={"Retry-After": "1"})
        code, message, details = "DATABASE_BUSY", "本地数据库繁忙，请稍后重试", None
    elif response is not None:
        code = {400: "BAD_REQUEST", 401: "UNAUTHENTICATED", 403: "FORBIDDEN", 404: "NOT_FOUND",
                405: "METHOD_NOT_ALLOWED", 413: "PAYLOAD_TOO_LARGE", 415: "UNSUPPORTED_MEDIA_TYPE",
                429: "RATE_LIMITED"}.get(response.status_code, "REQUEST_FAILED")
        message = str(getattr(exc, "detail", "请求失败"))
        details = None
    else:
        # 日志仅记录异常类型与追踪号，避免凭据或整份页面配置进入日志。
        logger.error("request_failed request_id=%s type=%s", request_id, type(exc).__name__)
        response = Response(status=500)
        code, message, details = "INTERNAL_ERROR", "服务内部错误", None
    response.data = {"status": False, "error": {"code": code, "message": message, "details": details},
                     "requestId": request_id}
    return response
