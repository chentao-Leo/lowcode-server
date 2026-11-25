"""保持既有业务 DTO，数据库的 UTC 时间统一序列化为带时区的 ISO 字符串。"""
from datetime import timezone


def iso(value):
    return value.replace(tzinfo=timezone.utc).isoformat() if value.tzinfo is None else value.isoformat()


def milliseconds(value):
    return int((value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value).timestamp() * 1000)


def screen_data(screen, full=False):
    data = {"id": str(screen.id), "name": screen.name, "description": screen.description,
            "ownerId": screen.owner_id, "schemaVersion": screen.schema_version, "revision": screen.revision,
            "createdAt": iso(screen.created_at), "updatedAt": iso(screen.updated_at)}
    # 封面作为静态数据随列表返回，避免每张卡片启动一次大屏。
    thumbnail = screen.tree.get("thumbnail") if isinstance(screen.tree, dict) else None
    if isinstance(thumbnail, str) and thumbnail.startswith(("data:image/jpeg;base64,", "data:image/svg+xml;base64,")) and len(thumbnail) <= 350000:
        data["thumbnail"] = thumbnail
    if full:
        data["tree"] = screen.tree
    return data


def version_data(version, full=False):
    data = {"id": str(version.id), "screenId": str(version.screen_id), "number": version.number,
            "sourceRevision": version.source_revision, "name": version.name, "schemaVersion": version.schema_version,
            "note": version.note, "createdBy": version.created_by, "createdAt": iso(version.created_at)}
    if full:
        data["tree"] = version.tree
    return data


def release_data(release):
    return {"id": str(release.id), "screenId": str(release.screen_id), "versionId": str(release.version_id),
            "rendererVersion": release.renderer_version, "access": release.access, "active": release.active,
            "createdBy": release.created_by, "createdAt": iso(release.created_at),
            "disabledAt": iso(release.disabled_at) if release.disabled_at else None,
            "runtimePath": f"/api/v1/runtime/releases/{release.id}"}


def archive_data(screen):
    return {"kind": "lcd-project", "version": screen.schema_version, "name": screen.name,
            "savedAt": milliseconds(screen.updated_at), "tree": screen.tree}


def component_data(component):
    return {"id": str(component.id), "name": component.name, "title": component.title,
            "ownerId": component.owner_id, "revision": component.revision, "active": component.active,
            "createdAt": iso(component.created_at), "updatedAt": iso(component.updated_at)}


def component_version_data(version, full=False):
    data = {"id": str(version.id), "componentId": str(version.component_id), "number": version.number,
            "createdBy": version.created_by, "createdAt": iso(version.created_at)}
    if full:
        data["definition"] = version.definition
    return data
