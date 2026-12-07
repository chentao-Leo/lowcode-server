"""输入白名单和有限 JSON 校验，不允许客户端覆写身份及归属字段。"""
import json
from typing import Any, Literal
from uuid import UUID

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError, field_validator

from .errors import ApiError
from .schema import check_json_depth


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="before")
    @classmethod
    def reject_boolean_number(cls, value, info):
        if info.field_name == "expectedRevision" and isinstance(value, bool):
            raise ValueError("expectedRevision 必须是正整数")
        if info.field_name in {"name", "description"} and value is None:
            raise ValueError("字段不能为 null")
        return value


class ScreenInput(StrictInput):
    name: StrictStr = Field(min_length=1, max_length=120)
    description: StrictStr = Field(default="", max_length=1000)
    schemaVersion: Literal["1.0.0"] = "1.0.0"
    tree: Any


class HomeInput(StrictInput):
    screenId: UUID


class ScreenMetadataInput(StrictInput):
    name: StrictStr | None = Field(default=None, min_length=1, max_length=120)
    description: StrictStr | None = Field(default=None, max_length=1000)
    expectedRevision: StrictInt = Field(ge=1)


class DraftInput(StrictInput):
    tree: Any
    schemaVersion: Literal["1.0.0"] = "1.0.0"
    expectedRevision: StrictInt = Field(ge=1)


class VersionInput(StrictInput):
    expectedRevision: StrictInt = Field(ge=1)
    note: StrictStr = Field(default="", max_length=500)


class RevisionInput(StrictInput):
    expectedRevision: StrictInt = Field(ge=1)


class QueryRevisionInput(StrictInput):
    expectedRevision: int = Field(ge=1)


class ReleaseInput(StrictInput):
    versionId: UUID
    rendererVersion: StrictStr = Field(max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
    access: Literal["private", "public"] = "private"

    @field_validator("rendererVersion")
    @classmethod
    def validate_renderer_version(cls, value: str) -> str:
        if ".." in value or "//" in value:
            raise ValueError("rendererVersion 不能包含 .. 或连续斜杠")
        return value


class MemberInput(StrictInput):
    externalUserId: StrictStr = Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f]+$")
    role: Literal["viewer", "editor", "publisher"]


class MembersInput(StrictInput):
    expectedRevision: StrictInt = Field(ge=1)
    members: list[MemberInput] = Field(max_length=200)


class ArchiveInput(StrictInput):
    archive: Any


class DefinitionInput(StrictInput):
    definition: Any


class ComponentVersionInput(DefinitionInput):
    expectedRevision: StrictInt = Field(ge=1)


def reject_constant(_):
    raise ValueError("JSON 不能包含非有限数")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON 不能包含重复字段")
        result[key] = value
    return result


async def read_input(model, request: Request, data=None):
    if data is None:
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise ApiError("UNSUPPORTED_MEDIA_TYPE", "请求必须使用 application/json", 415)
        raw = await request.body()
        settings = request.app.state.settings
        if len(raw) > settings.max_schema_bytes:
            raise ApiError("PAYLOAD_TOO_LARGE", "请求内容超过大小限制", 413)
        # 解析前限制括号层级，避免深层 JSON 先耗尽解析器调用栈。
        depth, quoted, escaped = 0, False, False
        for char in raw:
            if quoted:
                if escaped:
                    escaped = False
                elif char == 92:
                    escaped = True
                elif char == 34:
                    quoted = False
            elif char == 34:
                quoted = True
            elif char in (91, 123):
                depth += 1
                if depth > settings.max_json_depth + 1:
                    raise ApiError("SCHEMA_TOO_DEEP", "JSON 嵌套层级超过限制")
            elif char in (93, 125):
                depth -= 1
        try:
            data = json.loads(raw.decode("utf-8-sig"), parse_constant=reject_constant, object_pairs_hook=unique_object)
        except (ValueError, UnicodeError, RecursionError):
            raise ApiError("PARSE_ERROR", "请求必须是有效的 UTF-8 JSON，不能有重复字段或非有限数")
        check_json_depth(data, settings.max_json_depth)
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        details = [{
            "field": ".".join(str(part) for part in error["loc"]),
            "message": error["msg"],
            "loc": list(error["loc"]),
            "type": error["type"],
        } for error in exc.errors(include_url=False, include_context=False, include_input=False)]
        raise ApiError("VALIDATION_ERROR", "请求参数无效", 400, details)
