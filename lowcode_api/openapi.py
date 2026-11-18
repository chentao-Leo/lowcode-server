"""沿用业务 API 文档，认证方案统一替换为现有系统 Cookie 与写入 CSRF。"""
import copy
import json
from pathlib import Path


def build_openapi(app):
    document = json.loads((Path(__file__).resolve().parent.parent / "docs" / "openapi.json").read_text(encoding="utf-8"))
    document = copy.deepcopy(document)
    document["info"]["version"] = "0.2.0"
    document["info"]["description"] = "现有系统同源 Cookie 会话认证；GET /api/v1/auth/me 初始化用户与 CSRF。写请求携带 X-Lowcode-CSRF，无登录页和访问令牌交换。"
    document["paths"].pop("/api/v1/auth/token", None)
    components = document.setdefault("components", {})
    # 自动接入不要求预先指定 Cookie 名，文档展示整个请求头，避免生成空名称的方案。
    automatic = app.state.settings.auth.forward_all_cookies
    components["securitySchemes"] = {
        "hostCookie": {"type": "apiKey", "in": "header" if automatic else "cookie",
                       "name": "Cookie" if automatic else app.state.settings.auth.session_cookie,
                       "description": "现有系统的会话 Cookie，由浏览器自动携带；服务端通过配置的查询接口验证。"},
        "csrfHeader": {"type": "apiKey", "in": "header", "name": "X-Lowcode-CSRF",
                       "description": "GET /api/v1/auth/me 返回的 csrfToken，写请求必须携带。"}}
    for name in list(components.get("schemas", {})):
        if "Token" in name:
            components["schemas"].pop(name)
    document["security"] = [{"hostCookie": []}]
    for path, operations in document["paths"].items():
        for method, operation in operations.items():
            if method not in ("get", "post", "put", "patch", "delete", "head", "options"):
                continue
            if path == "/health" or path == "/api/v1/openapi.json":
                operation["security"] = []
            elif "/runtime/releases/" in path:
                operation["security"] = [{"hostCookie": []}, {}]
            elif method in ("post", "put", "patch", "delete"):
                operation["security"] = [{"hostCookie": [], "csrfHeader": []}]
            else:
                operation["security"] = [{"hostCookie": []}]
    document["paths"]["/api/v1/auth/me"] = {"get": {
        "summary": "读取现有系统当前身份与低代码权限",
        "description": "同时返回 csrfToken；不创建独立登录态，不接受客户端提交用户或角色。",
        "security": [{"hostCookie": []}],
        "responses": {"200": {"description": "当前会话",
            "content": {"application/json": {"schema": {"type": "object", "required": ["status", "data", "requestId"],
                "properties": {"status": {"type": "boolean", "enum": [True]}, "requestId": {"type": "string"},
                    "data": {"type": "object", "required": ["user", "integration", "scopes", "csrfToken"], "properties": {
                        "user": {"type": "object", "properties": {"id": {"type": "string"}, "username": {"type": "string"},
                            "roles": {"type": "array", "items": {"type": "string"}}}},
                        "integration": {"type": "object", "properties": {k: {"type": "string"} for k in ("id", "slug", "name")}},
                        "scopes": {"type": "array", "items": {"type": "string"}}, "csrfToken": {"type": "string"}}}}}}}},
            **{str(code): {"description": message} for code, message in ((401, "现有系统未登录"), (403, "权限或来源不允许"), (503, "现有系统不可用或接入配置错误"))}}}}
    return document
