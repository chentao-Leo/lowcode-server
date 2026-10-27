"""写入使用事务与条件更新；PostgreSQL 行锁同时串行化权限变更和发布。"""
from django.db.models import F
from django.utils import timezone

from .models import AuditEvent, Screen, ScreenVersion
from .responses import ApiError


def audit(request, screen, action):
    AuditEvent.objects.create(integration=request.user.integration, screen_id=screen.pk,
                              actor=request.user.subject, action=action, request_id=request.request_id)


def check_revision(screen, expected):
    if screen.revision != expected:
        raise ApiError("REVISION_CONFLICT", "大屏已被修改，请重新加载后再保存", 409,
                       {"currentRevision": screen.revision})


def change_screen(request, screen, expected, **changes):
    """expected 是客户端读取到的修订号，条件更新防止后保存者覆盖新内容。"""
    check_revision(screen, expected)
    changed = Screen.objects.filter(pk=screen.pk, revision=expected, deleted_at__isnull=True).update(
        **changes, revision=F("revision") + 1, updated_by=request.user.subject, updated_at=timezone.now())
    if changed != 1:
        current = Screen.objects.filter(pk=screen.pk).values_list("revision", flat=True).first()
        raise ApiError("REVISION_CONFLICT", "大屏已被修改或删除", 409, {"currentRevision": current})
    screen.refresh_from_db()
    return screen


def create_version(request, screen, expected, note):
    check_revision(screen, expected)
    changed = Screen.objects.filter(pk=screen.pk, revision=expected, version_counter=screen.version_counter,
                                    deleted_at__isnull=True).update(version_counter=F("version_counter") + 1)
    if changed != 1:
        raise ApiError("REVISION_CONFLICT", "大屏或版本列表已变化，请重新加载", 409)
    version = ScreenVersion.objects.create(
        screen=screen, number=screen.version_counter + 1, source_revision=screen.revision,
        name=screen.name, schema_version=screen.schema_version, tree=screen.tree,
        note=note, created_by=request.user.subject)
    audit(request, screen, "version.create")
    return version
