"""提供无需额外依赖的 OpenAPI 3.0 文档，可导入 Apifox、Postman。"""
from django.http import JsonResponse
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView


def ref(name):
    return {"$ref": f"#/components/schemas/{name}"}


def obj(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


STRING = {"type": "string"}
UUID = {"type": "string", "format": "uuid"}
REVISION = {"type": "integer", "minimum": 1}
TREE = {"type": "object", "description": "PageSchema；保留表达式、业务组件、变量和数据源，不执行 JavaScript。",
        "required": ["componentName"], "properties": {"componentName": {"type": "string", "enum": ["Page"]}},
        "additionalProperties": True}

SCHEMAS = {
    "Error": obj({"status": {"type": "boolean", "enum": [False]}, "error": obj({
        "code": STRING, "message": STRING, "details": {"nullable": True}}, ["code", "message", "details"]),
        "requestId": STRING}, ["status", "error", "requestId"]),
    "Envelope": obj({"status": {"type": "boolean", "enum": [True]}, "data": {}, "requestId": STRING},
                    ["status", "data", "requestId"]),
    "TokenInput": obj({"externalUserId": {"type": "string", "maxLength": 128}, "scopes": {
        "type": "array", "minItems": 1, "maxItems": 4, "items": {"type": "string", "enum": [
            "screens:read", "screens:write", "screens:publish", "screens:admin"]}, "default": ["screens:read"]}},
        ["externalUserId"]),
    "ScreenInput": obj({"name": {"type": "string", "maxLength": 120},
        "description": {"type": "string", "maxLength": 1000}, "schemaVersion": {"type": "string", "enum": ["1.0.0"], "default": "1.0.0"},
        "tree": TREE}, ["name", "tree"]),
    "MetadataInput": obj({"name": {"type": "string", "maxLength": 120},
        "description": {"type": "string", "maxLength": 1000}, "expectedRevision": REVISION}, ["expectedRevision"]),
    "DraftInput": obj({"tree": TREE, "schemaVersion": {"type": "string", "enum": ["1.0.0"], "default": "1.0.0"},
        "expectedRevision": REVISION}, ["tree", "expectedRevision"]),
    "VersionInput": obj({"expectedRevision": REVISION, "note": {"type": "string", "maxLength": 500}}, ["expectedRevision"]),
    "RestoreInput": obj({"expectedRevision": REVISION}, ["expectedRevision"]),
    "ReleaseInput": obj({"versionId": UUID, "rendererVersion": {"type": "string", "maxLength": 120,
        "pattern": "^[A-Za-z0-9][A-Za-z0-9._/-]*$"}, "access": {"type": "string", "enum": ["private", "public"], "default": "private"}},
        ["versionId", "rendererVersion"]),
    "Member": obj({"externalUserId": {"type": "string", "maxLength": 128},
        "role": {"type": "string", "enum": ["viewer", "editor", "publisher"]}}, ["externalUserId", "role"]),
    "MembersInput": obj({"expectedRevision": REVISION, "members": {"type": "array", "maxItems": 200, "items": ref("Member")}},
                        ["expectedRevision", "members"]),
    "Archive": obj({"kind": {"type": "string", "enum": ["lcd-project"]},
        "version": {"type": "string", "enum": ["1.0.0"]}, "name": {"type": "string", "maxLength": 120},
        "savedAt": {"type": "number", "minimum": 0, "description": "Unix 毫秒时间戳"}, "tree": TREE},
        ["kind", "version", "name", "tree"]),
    "ImportInput": obj({"archive": ref("Archive")}, ["archive"]),
}

DATE = {"type": "string", "format": "date-time"}
SCHEMAS["ScreenSummary"] = obj({"id": UUID, "name": STRING, "description": STRING, "ownerId": STRING,
    "schemaVersion": STRING, "revision": REVISION, "createdAt": DATE, "updatedAt": DATE},
    ["id", "name", "description", "ownerId", "schemaVersion", "revision", "createdAt", "updatedAt"])
SCHEMAS["ScreenDetail"] = obj({**SCHEMAS["ScreenSummary"]["properties"], "tree": TREE},
                                     SCHEMAS["ScreenSummary"]["required"] + ["tree"])
SCHEMAS["HomeInput"] = obj({"screenId": UUID}, ["screenId"])
# 首页可能未设置或对当前用户不可见。
SCHEMAS["Home"] = obj({"screen": {"allOf": [ref("ScreenDetail")], "nullable": True},
    "unavailable": {"type": "boolean"}}, ["screen", "unavailable"])
SCHEMAS["VersionSummary"] = obj({"id": UUID, "screenId": UUID, "number": REVISION,
    "sourceRevision": REVISION, "name": STRING, "schemaVersion": STRING, "note": STRING,
    "createdBy": STRING, "createdAt": DATE},
    ["id", "screenId", "number", "sourceRevision", "name", "schemaVersion", "note", "createdBy", "createdAt"])
SCHEMAS["VersionDetail"] = obj({**SCHEMAS["VersionSummary"]["properties"], "tree": TREE},
                                      SCHEMAS["VersionSummary"]["required"] + ["tree"])
SCHEMAS["Release"] = obj({"id": UUID, "screenId": UUID, "versionId": UUID, "rendererVersion": STRING,
    "access": {"type": "string", "enum": ["private", "public"]}, "active": {"type": "boolean"},
    "createdBy": STRING, "createdAt": DATE, "disabledAt": {**DATE, "nullable": True}, "runtimePath": STRING},
    ["id", "screenId", "versionId", "rendererVersion", "access", "active", "createdBy", "createdAt", "disabledAt", "runtimePath"])
SCHEMAS["Token"] = obj({"accessToken": STRING, "tokenType": {"type": "string", "enum": ["Bearer"]},
    "expiresIn": {"type": "integer", "minimum": 60, "maximum": 3600}, "scopes": {"type": "array", "items": STRING}},
    ["accessToken", "tokenType", "expiresIn", "scopes"])
SCHEMAS["Members"] = obj({"revision": REVISION, "members": {"type": "array", "items": ref("Member")}}, ["revision", "members"])
SCHEMAS["DeletedScreen"] = obj({"id": UUID, "deleted": {"type": "boolean", "enum": [True]}}, ["id", "deleted"])
SCHEMAS["RuntimeRelease"] = obj({"release": ref("Release"), "archive": ref("Archive")}, ["release", "archive"])
SCHEMAS["Health"] = obj({"service": STRING, "version": STRING, "database": STRING}, ["service", "version", "database"])
for item in ("ScreenSummary", "VersionSummary", "Release"):
    SCHEMAS[item + "Page"] = obj({"items": {"type": "array", "items": ref(item)},
        "total": {"type": "integer", "minimum": 0}, "page": REVISION,
        "pageSize": {"type": "integer", "minimum": 1, "maximum": 100}}, ["items", "total", "page", "pageSize"])

# 组件定义与画布中的 businessComponents 协议一致，服务端执行同一结构校验。
COMPONENT_DEFINITION = {"type": "object", "description": "业务组件定义，包含 name、title、schema、props、size 和 frozen。", "additionalProperties": True}
SCHEMAS["LibraryDefinitionInput"] = obj({"definition": COMPONENT_DEFINITION}, ["definition"])
SCHEMAS["LibraryVersionInput"] = obj({"definition": COMPONENT_DEFINITION, "expectedRevision": REVISION}, ["definition", "expectedRevision"])
SCHEMAS["LibraryDisableInput"] = obj({"expectedRevision": REVISION}, ["expectedRevision"])
SCHEMAS["LibraryComponent"] = obj({"id": UUID, "name": STRING, "title": STRING, "ownerId": STRING,
    "revision": REVISION, "active": {"type": "boolean"}, "createdAt": DATE, "updatedAt": DATE},
    ["id", "name", "title", "ownerId", "revision", "active", "createdAt", "updatedAt"])
SCHEMAS["LibraryVersion"] = obj({"id": UUID, "componentId": UUID, "number": REVISION,
    "createdBy": STRING, "createdAt": DATE}, ["id", "componentId", "number", "createdBy", "createdAt"])
SCHEMAS["LibraryVersionDetail"] = obj({**SCHEMAS["LibraryVersion"]["properties"], "definition": COMPONENT_DEFINITION},
    SCHEMAS["LibraryVersion"]["required"] + ["definition"])
SCHEMAS["LibraryVersionResult"] = obj({"component": ref("LibraryComponent"), "version": ref("LibraryVersionDetail")}, ["component", "version"])
for item in ("LibraryComponent", "LibraryVersion"):
    SCHEMAS[item + "Page"] = obj({"items": {"type": "array", "items": ref(item)}, "total": {"type": "integer", "minimum": 0},
        "page": REVISION, "pageSize": {"type": "integer", "minimum": 1, "maximum": 100}}, ["items", "total", "page", "pageSize"])


def operation(summary, body=None, *, created=False, public=False, basic=False, params=(), export=False, runtime=False):
    responses = {"201" if created else "200": {"description": "成功", "content": {
        "application/json": {"schema": ref("Archive" if export else "Envelope")}}}}
    for code, text in {"400": "输入校验失败", "401": "认证失败", "403": "权限不足", "404": "不存在或不可见",
                       "409": "修订号冲突", "413": "请求过大", "429": "请求限流", "503": "数据库暂不可用"}.items():
        responses[code] = {"description": text, "content": {"application/json": {"schema": ref("Error")}}}
    result = {"summary": summary, "security": [] if public else [{"integrationBasic" if basic else "accessToken": []}],
              "responses": responses}
    if runtime:
        result["security"] = [{}, {"accessToken": []}]
        result["description"] = "private 默认需要访问令牌及对象读取权限；public 需要两个公开开关。每次请求先检查下线状态。"
        result["responses"]["304"] = {"description": "内容未变，仍需重新验证发布状态与权限"}
    if body:
        result["requestBody"] = {"required": True, "content": {"application/json": {"schema": ref(body)}}}
    if params:
        result["parameters"] = list(params)
    return result


PAGINATION = [
    {"in": "query", "name": "page", "schema": {"type": "integer", "minimum": 1, "default": 1}},
    {"in": "query", "name": "pageSize", "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}},
]
PATHS = {
    "/health": {"get": operation("数据库就绪检查", public=True)},
    "/api/v1/openapi.json": {"get": {"summary": "OpenAPI 文档", "security": [], "responses": {"200": {"description": "OpenAPI 3.0 JSON"}}}},
    "/api/v1/auth/token": {"post": operation("宿主后端换取短期访问令牌", "TokenInput", basic=True)},
    "/api/v1/home": {"get": operation("读取项目首页"), "put": operation("设置项目首页", "HomeInput"),
        "delete": operation("清除项目首页")},
    "/api/v1/library/components": {"get": operation("查询项目组件库", params=PAGINATION + [
        {"in": "query", "name": "search", "schema": {"type": "string", "maxLength": 120}}]),
        "post": operation("创建组件及首个版本", "LibraryDefinitionInput", created=True)},
    "/api/v1/library/components/{componentId}": {"get": operation("读取组件信息")},
    "/api/v1/library/components/{componentId}/versions": {"get": operation("查询组件版本", params=PAGINATION),
        "post": operation("发布组件新版本", "LibraryVersionInput", created=True)},
    "/api/v1/library/components/{componentId}/versions/{number}": {"get": operation("读取固定版本的组件定义")},
    "/api/v1/library/components/{componentId}/disable": {"post": operation("停用组件", "LibraryDisableInput")},
    "/api/v1/screens": {
        "get": operation("分页查询可见大屏", params=PAGINATION + [
            {"in": "query", "name": "search", "schema": {"type": "string", "maxLength": 120}},
            {"in": "query", "name": "ordering", "schema": {"type": "string", "enum": ["updatedAt", "-updatedAt", "createdAt", "-createdAt", "name", "-name"]}}]),
        "post": operation("创建大屏", "ScreenInput", created=True)},
    "/api/v1/screens/import": {"post": operation("将 lcd-project 存档导入为新大屏", "ImportInput", created=True)},
    "/api/v1/screens/{screenId}": {
        "get": operation("读取大屏及草稿树"), "patch": operation("更新名称或说明", "MetadataInput"),
        "delete": operation("软删除大屏并下线所有发布", params=[{
            "in": "query", "name": "expectedRevision", "required": True, "schema": REVISION}])},
    "/api/v1/screens/{screenId}/draft": {"put": operation("按修订号保存草稿", "DraftInput")},
    "/api/v1/screens/{screenId}/members": {
        "get": operation("所有者或项目管理员查询成员"), "put": operation("替换大屏成员列表", "MembersInput")},
    "/api/v1/screens/{screenId}/export": {"get": operation("下载兼容前端的原生存档 JSON", export=True)},
    "/api/v1/screens/{screenId}/versions": {
        "get": operation("分页查询历史版本", params=PAGINATION),
        "post": operation("从指定修订号创建不可变快照", "VersionInput", created=True)},
    "/api/v1/screens/{screenId}/versions/{versionId}": {"get": operation("读取历史版本")},
    "/api/v1/screens/{screenId}/versions/{versionId}/restore": {"post": operation("恢复历史版本为新草稿", "RestoreInput")},
    "/api/v1/screens/{screenId}/releases": {
        "get": operation("分页查询发布记录", params=PAGINATION),
        "post": operation("发布历史快照并绑定渲染器版本", "ReleaseInput", created=True)},
    "/api/v1/screens/{screenId}/releases/{releaseId}/disable": {"post": operation("幂等下线发布")},
    "/api/v1/runtime/releases/{releaseId}": {"get": operation("读取发布快照供渲染器使用", runtime=True, params=[{
        "in": "header", "name": "If-None-Match", "schema": STRING}])},
}
for path, methods in PATHS.items():
    parameters = [{"in": "path", "name": name, "required": True, "schema": UUID}
                  for name in ("screenId", "versionId", "releaseId", "componentId") if "{" + name + "}" in path]
    if "{number}" in path:
        parameters.append({"in": "path", "name": "number", "required": True, "schema": REVISION})
    if parameters:
        methods["parameters"] = parameters

# 为接入方生成具体响应 DTO，避免代码生成器只能得到无类型的 data。
RESPONSE_TYPES = {
    "/health": {"get": "Health"},
    "/api/v1/auth/token": {"post": "Token"},
    "/api/v1/home": {"get": "Home", "put": "Home", "delete": "Home"},
    "/api/v1/library/components": {"get": "LibraryComponentPage", "post": "LibraryVersionResult"},
    "/api/v1/library/components/{componentId}": {"get": "LibraryComponent"},
    "/api/v1/library/components/{componentId}/versions": {"get": "LibraryVersionPage", "post": "LibraryVersionResult"},
    "/api/v1/library/components/{componentId}/versions/{number}": {"get": "LibraryVersionResult"},
    "/api/v1/library/components/{componentId}/disable": {"post": "LibraryComponent"},
    "/api/v1/screens": {"get": "ScreenSummaryPage", "post": "ScreenDetail"},
    "/api/v1/screens/import": {"post": "ScreenDetail"},
    "/api/v1/screens/{screenId}": {"get": "ScreenDetail", "patch": "ScreenDetail", "delete": "DeletedScreen"},
    "/api/v1/screens/{screenId}/draft": {"put": "ScreenDetail"},
    "/api/v1/screens/{screenId}/members": {"get": "Members", "put": "Members"},
    "/api/v1/screens/{screenId}/versions": {"get": "VersionSummaryPage", "post": "VersionDetail"},
    "/api/v1/screens/{screenId}/versions/{versionId}": {"get": "VersionDetail"},
    "/api/v1/screens/{screenId}/versions/{versionId}/restore": {"post": "ScreenDetail"},
    "/api/v1/screens/{screenId}/releases": {"get": "ReleasePage", "post": "Release"},
    "/api/v1/screens/{screenId}/releases/{releaseId}/disable": {"post": "Release"},
    "/api/v1/runtime/releases/{releaseId}": {"get": "RuntimeRelease"},
}
for path, methods in RESPONSE_TYPES.items():
    for method, name in methods.items():
        envelope = "Response" + name
        SCHEMAS[envelope] = obj({"status": {"type": "boolean", "enum": [True]}, "data": ref(name), "requestId": STRING},
                                ["status", "data", "requestId"])
        for code, response in PATHS[path][method]["responses"].items():
            if code in ("200", "201"):
                response["content"]["application/json"]["schema"] = ref(envelope)

SPECIFICATION = {"openapi": "3.0.3", "info": {"title": "独立低代码服务 API", "version": "0.1.0",
    "description": "无登录页，宿主后端以 Basic 项目凭证换取 Bearer 短期令牌。所有路径均不带末尾斜杠。"},
    "paths": PATHS, "components": {"securitySchemes": {
        "integrationBasic": {"type": "http", "scheme": "basic", "description": "仅在宿主后端保存项目密钥"},
        "accessToken": {"type": "http", "scheme": "bearer", "description": "Django 签名的不透明短期令牌，不是 JWT"}},
        "schemas": SCHEMAS}}


class OpenAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        return JsonResponse(SPECIFICATION, json_dumps_params={"ensure_ascii": False})
