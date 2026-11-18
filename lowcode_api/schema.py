"""校验搭建协议只处理 JSON 数据，绝不编译其中的 JavaScript。"""
import copy
import json
import math

from types import SimpleNamespace


from .errors import ApiError

PROTOCOL_VERSION = "1.0.0"
FILE_KIND = "lcd-project"


def validate_tree(raw, settings=None):
    settings = settings or SimpleNamespace(max_schema_bytes=2097152, max_nodes=20000, max_node_depth=64, max_json_depth=128)
    if not isinstance(raw, dict) or raw.get("componentName") != "Page":
        raise ApiError("INVALID_SCHEMA", "页面根节点必须是 Page 对象")
    check_json_depth(raw, settings.max_json_depth)
    try:
        encoded = json.dumps(raw, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError):
        raise ApiError("INVALID_SCHEMA", "页面必须是有限数值组成的合法 JSON")
    if len(encoded) > settings.max_schema_bytes:
        raise ApiError("PAYLOAD_TOO_LARGE", "页面配置超过大小限制", 413)
    tree = copy.deepcopy(raw)
    tree.pop("previewProps", None)
    for key in ("state", "methods"):
        if key in tree and not isinstance(tree[key], dict):
            raise ApiError("INVALID_SCHEMA", f"{key} 必须是对象")
    for key in ("designWidth", "designHeight", "gridSize"):
        if key in tree and (isinstance(tree[key], bool) or not isinstance(tree[key], (int, float))
                            or not 0 < tree[key] <= 1000000):
            raise ApiError("INVALID_SCHEMA", f"{key} 必须是小于等于 1000000 的正数")
    sources = tree.get("dataSources", [])
    if not isinstance(sources, list):
        raise ApiError("INVALID_SCHEMA", "dataSources 必须是数组")
    names = set()
    for source in sources:
        if not isinstance(source, dict) or not isinstance(source.get("name"), str) or not source["name"].strip():
            raise ApiError("INVALID_SCHEMA", "数据源必须具有非空名称")
        if source["name"] in names:
            raise ApiError("INVALID_SCHEMA", "数据源名称不能重复")
        names.add(source["name"])
        url = source.get("url")
        if not (isinstance(url, str) or (isinstance(url, dict) and url.get("type") == "JSExpression"
                                       and isinstance(url.get("value"), str))):
            raise ApiError("INVALID_SCHEMA", "数据源 url 必须是字符串或表达式")
        if source.get("method", "GET") not in {"GET", "POST", "PUT", "DELETE"}:
            raise ApiError("INVALID_SCHEMA", "数据源请求方法无效")
        if "headers" in source and not isinstance(source["headers"], dict):
            raise ApiError("INVALID_SCHEMA", "数据源 headers 必须是对象")
        if "manual" in source and not isinstance(source["manual"], bool):
            raise ApiError("INVALID_SCHEMA", "数据源 manual 必须是布尔值")
        if "dataPath" in source and not isinstance(source["dataPath"], str):
            raise ApiError("INVALID_SCHEMA", "数据源 dataPath 必须是字符串")
        for value in source.get("headers", {}).values():
            if not (isinstance(value, str) or (isinstance(value, dict) and value.get("type") == "JSExpression"
                                               and isinstance(value.get("value"), str))):
                raise ApiError("INVALID_SCHEMA", "数据源请求头必须是字符串或表达式")

    total = 0

    def walk(root):
        nonlocal total
        seen = set()
        stack = [(root, 0)]
        while stack:
            node, depth = stack.pop()
            total += 1
            if total > settings.max_nodes or depth > settings.max_node_depth:
                raise ApiError("SCHEMA_LIMIT_EXCEEDED", "页面节点数量或层级超过限制")
            if not isinstance(node, dict) or not isinstance(node.get("componentName"), str) or not node["componentName"].strip():
                raise ApiError("INVALID_SCHEMA", "节点必须具有非空 componentName")
            # id 在前端协议中可选；存在时必须在本树内唯一。
            if "id" in node:
                node_id = node["id"]
                if not isinstance(node_id, str) or not node_id or node_id in seen:
                    raise ApiError("INVALID_SCHEMA", "节点 id 为空、类型错误或重复")
                seen.add(node_id)
            if "props" in node and not isinstance(node["props"], dict):
                raise ApiError("INVALID_SCHEMA", "节点 props 必须是对象")
            node.pop("previewProps", None)
            children = node.get("children", [])
            if isinstance(children, list):
                stack.extend((child, depth + 1) for child in children)
            elif not isinstance(children, str):
                raise ApiError("INVALID_SCHEMA", "children 必须是节点数组或文本")

    walk(tree)
    composites = tree.get("businessComponents", [])
    if not isinstance(composites, list):
        raise ApiError("INVALID_SCHEMA", "businessComponents 必须是数组")
    component_names = set()
    for definition in composites:
        if not isinstance(definition, dict) or not isinstance(definition.get("name"), str) or not definition["name"].strip():
            raise ApiError("INVALID_SCHEMA", "业务组件必须具有名称")
        if definition["name"] in component_names:
            raise ApiError("INVALID_SCHEMA", "业务组件名称不能重复")
        component_names.add(definition["name"])
        if not isinstance(definition.get("schema"), dict):
            raise ApiError("INVALID_SCHEMA", "业务组件缺少 schema")
        if definition.get("frozen") is not True:
            raise ApiError("INVALID_SCHEMA", "业务组件 frozen 必须为 true")
        if not isinstance(definition.get("title"), str) or not definition["title"].strip():
            raise ApiError("INVALID_SCHEMA", "业务组件必须具有显示名称 title")
        parameters = definition.get("props", [])
        if not isinstance(parameters, list):
            raise ApiError("INVALID_SCHEMA", "业务组件 props 必须是参数定义数组")
        parameter_names = set()
        for parameter in parameters:
            if (not isinstance(parameter, dict) or not isinstance(parameter.get("name"), str)
                    or not parameter["name"].strip() or parameter["name"] in parameter_names
                    or not isinstance(parameter.get("title"), str)):
                raise ApiError("INVALID_SCHEMA", "业务组件参数必须具有唯一名称和 title")
            parameter_names.add(parameter["name"])
        size = definition.get("size", {})
        if not isinstance(size, dict) or any(isinstance(size.get(k), bool) or not isinstance(size.get(k), (int, float))
                                           or size[k] <= 0 for k in ("width", "height")):
            raise ApiError("INVALID_SCHEMA", "业务组件 size 必须包含正数 width 和 height")
        # 每个定义拥有独立节点作用域；不同业务组件允许使用相同内部节点 ID。
        for temporary in ("state", "methods", "dataSources", "previewProps", "designWidth", "designHeight"):
            definition["schema"].pop(temporary, None)
        walk(definition["schema"])
    return tree


def validate_archive(archive, settings=None):
    if not isinstance(archive, dict) or archive.get("kind") != FILE_KIND:
        raise ApiError("INVALID_ARCHIVE", "不是 lcd-project 存档")
    if archive.get("version") != PROTOCOL_VERSION:
        raise ApiError("UNSUPPORTED_SCHEMA_VERSION", "仅支持搭建协议 1.0.0")
    name = archive.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
        raise ApiError("INVALID_ARCHIVE", "存档名必须为 1 到 120 个字符")
    saved_at = archive.get("savedAt")
    if saved_at is not None and (isinstance(saved_at, bool) or not isinstance(saved_at, (int, float))
                                 or not math.isfinite(saved_at) or saved_at < 0):
        raise ApiError("INVALID_ARCHIVE", "savedAt 必须是非负毫秒时间戳")
    return name.strip(), validate_tree(archive.get("tree"), settings)


def check_json_depth(value, max_depth=128):
    stack = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if depth > max_depth:
            raise ApiError("SCHEMA_TOO_DEEP", "JSON 嵌套层级超过限制")
        if isinstance(item, dict):
            stack.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)