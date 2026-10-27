"""DTO 与前端存档格式分离，列表不传整份组件树。"""
from .schema import FILE_KIND


def screen_data(screen, full=False):
    data = {"id": str(screen.pk), "name": screen.name, "description": screen.description,
            "ownerId": screen.owner_id, "schemaVersion": screen.schema_version, "revision": screen.revision,
            "createdAt": screen.created_at.isoformat(), "updatedAt": screen.updated_at.isoformat()}
    if full:
        data["tree"] = screen.tree
    return data


def version_data(version, full=False):
    data = {"id": str(version.pk), "screenId": str(version.screen_id), "number": version.number,
            "sourceRevision": version.source_revision, "name": version.name, "schemaVersion": version.schema_version,
            "note": version.note, "createdBy": version.created_by, "createdAt": version.created_at.isoformat()}
    if full:
        data["tree"] = version.tree
    return data


def release_data(release):
    return {"id": str(release.pk), "screenId": str(release.screen_id), "versionId": str(release.version_id),
            "rendererVersion": release.renderer_version, "access": release.access, "active": release.active,
            "createdBy": release.created_by, "createdAt": release.created_at.isoformat(),
            "disabledAt": release.disabled_at.isoformat() if release.disabled_at else None,
            "runtimePath": f"/api/v1/runtime/releases/{release.pk}"}


def archive_data(screen):
    return {"kind": FILE_KIND, "version": screen.schema_version, "name": screen.name,
            "savedAt": int(screen.updated_at.timestamp() * 1000), "tree": screen.tree}
