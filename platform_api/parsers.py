"""限制 JSON 的字节数与嵌套深度，拒绝非有限数和重复键。"""
import json

from django.conf import settings
from rest_framework.exceptions import ParseError
from rest_framework.parsers import BaseParser

from .responses import ApiError


def reject_constant(value):
    raise ValueError("JSON 不能包含 NaN 或 Infinity")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON 对象包含重复字段")
        result[key] = value
    return result


def check_json_depth(value):
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > settings.MAX_JSON_DEPTH:
            raise ApiError("SCHEMA_TOO_DEEP", "JSON 嵌套层级超过限制")
        if isinstance(item, dict):
            stack.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)


class BoundedJSONParser(BaseParser):
    media_type = "application/json"

    def parse(self, stream, media_type=None, parser_context=None):
        raw = stream.read(settings.MAX_SCHEMA_BYTES + 1)
        if len(raw) > settings.MAX_SCHEMA_BYTES:
            raise ApiError("PAYLOAD_TOO_LARGE", "请求内容超过大小限制", 413)
        try:
            value = json.loads(raw.decode("utf-8-sig"), parse_constant=reject_constant, object_pairs_hook=unique_object)
        except (ValueError, UnicodeError, RecursionError):
            raise ParseError("请求必须是有效的 UTF-8 JSON，不能有重复字段或非有限数")
        check_json_depth(value)
        return value
