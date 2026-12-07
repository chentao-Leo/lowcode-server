"""根据部署模式描述 Basic Auth 或外部会话，写入均需 CSRF。"""
import copy
import functools
import json
from pathlib import Path


@functools.lru_cache(maxsize=1)
def _openapi_template():
    path = Path(__file__).resolve().parent.parent / "docs" / "openapi.json"
    return json.loads(path.read_text(encoding="utf-8"))


def build_openapi(app):
    document = copy.deepcopy(_openapi_template())
    document["info"]["version"] = "0.2.0"
    document["info"]["description"] = "现有系统同源 Cookie 会话认证；GET /api/v1/auth/me 初始化用户与 CSRF。写请求携带 X-Lowcode-CSRF，无登录页和访问令牌交换。"
    components = document.setdefault("components", {})
    # 自动接入不要求预先指定 Cookie 名，文档展示整个请求头，避免生成空名称的方案。
    auth = app.state.settings.auth
    identity_scheme = "localBasic" if auth is None else "hostCookie"
    identity = {"type": "http", "scheme": "basic"} if auth is None else {
        "type": "apiKey", "in": "header", "name": "Cookie",
        "description": "现有系统的会话 Cookie，由服务端通过配置的查询接口验证。"}
    if auth is None:
        document["info"]["description"] = "单机入口使用 Nginx Basic Auth；GET /api/v1/auth/me 返回当前身份和写入 CSRF。"
    components["securitySchemes"] = {
        identity_scheme: identity,
        "csrfHeader": {"type": "apiKey", "in": "header", "name": "X-Lowcode-CSRF",
                       "description": "GET /api/v1/auth/me 返回的 csrfToken，写请求必须携带。"}}
    document["security"] = [{identity_scheme: []}]
    for path, operations in document["paths"].items():
        for method, operation in operations.items():
            if method not in ("get", "post", "put", "patch", "delete", "head", "options"):
                continue
            if path == "/health" or (path == "/api/v1/openapi.json" and auth is not None):
                operation["security"] = []
            elif ("/runtime/releases/" in path and app.state.settings.allow_public_releases
                  and app.state.settings.allow_public):
                operation["security"] = [{identity_scheme: []}, {}]
            elif method in ("post", "put", "patch", "delete"):
                operation["security"] = [{identity_scheme: [], "csrfHeader": []}]
            else:
                operation["security"] = [{identity_scheme: []}]
    document["paths"]["/api/v1/auth/me"] = {"get": {
        "summary": "读取当前身份与低代码权限",
        "description": "同时返回 csrfToken；不创建独立登录态，不接受客户端提交用户或角色。",
        "security": [{identity_scheme: []}],
        "responses": {"200": {"description": "当前会话",
            "content": {"application/json": {"schema": {"type": "object", "required": ["status", "data", "requestId"],
                "properties": {"status": {"type": "boolean", "enum": [True]}, "requestId": {"type": "string"},
                    "data": {"type": "object", "required": ["user", "integration", "scopes", "csrfToken"], "properties": {
                        "user": {"type": "object", "properties": {"id": {"type": "string"}, "username": {"type": "string"},
                            "roles": {"type": "array", "items": {"type": "string"}}}},
                        "integration": {"type": "object", "properties": {k: {"type": "string"} for k in ("id", "slug", "name")}},
                        "scopes": {"type": "array", "items": {"type": "string"}}, "csrfToken": {"type": "string"}}}}}}}},
            **{str(code): {"description": message} for code, message in ((401, "现有系统未登录"), (403, "权限或来源不允许"), (503, "现有系统不可用或接入配置错误"))}}}}
    # 可选上下文只防止旧编辑页面跨环境操作，不替代 Cookie 身份或对象权限。
    for path, operations in document["paths"].items():
        if not path.startswith("/api/v1/") or path == "/api/v1/openapi.json" or "/runtime/releases/" in path:
            continue
        for method, operation in operations.items():
            if method not in ("get", "post", "put", "patch", "delete", "head", "options"):
                continue
            operation.setdefault("parameters", []).append({
                "name": "X-Lowcode-Integration", "in": "header", "required": False,
                "schema": {"type": "string"},
                "description": "编辑器首次 auth/me 返回的 integration.slug + ':' + integration.id；页面存续期间固定，环境变化返回 409 INTEGRATION_CHANGED。"})
            conflict = operation.setdefault("responses", {}).setdefault("409", {})
            conflict["description"] = (conflict.get("description", "数据冲突")
                                       + "；编辑页面所属环境已变化（INTEGRATION_CHANGED）")
    return document
