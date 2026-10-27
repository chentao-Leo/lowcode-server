"""先限定接入项目，再判断令牌范围和对象角色。"""
from django.db.models import Q
from rest_framework.exceptions import NotAuthenticated

from .authentication import ADMIN, PUBLISH, READ, WRITE
from .models import Screen
from .responses import ApiError


def require_scope(request, scope):
    if not request.user:
        raise NotAuthenticated("需要宿主项目提供的访问令牌")
    if scope not in request.user.scopes and not request.user.is_admin:
        raise ApiError("FORBIDDEN", "访问令牌未授予此操作", 403)


def visible_screens(request):
    require_scope(request, READ)
    queryset = Screen.objects.filter(integration=request.user.integration, deleted_at__isnull=True)
    if not request.user.is_admin:
        queryset = queryset.filter(Q(owner_id=request.user.subject) | Q(members__external_user_id=request.user.subject))
    return queryset.distinct()


def get_screen(request, screen_id, scope=READ, owner_only=False, lock=False):
    require_scope(request, scope)
    queryset = Screen.objects.filter(pk=screen_id, integration=request.user.integration, deleted_at__isnull=True)
    if lock:
        queryset = queryset.select_for_update()
    screen = queryset.first()
    if not screen:
        raise ApiError("NOT_FOUND", "大屏不存在或无权访问", 404)
    if request.user.is_admin or screen.owner_id == request.user.subject:
        return screen
    role = screen.members.filter(external_user_id=request.user.subject).values_list("role", flat=True).first()
    if not role:
        raise ApiError("NOT_FOUND", "大屏不存在或无权访问", 404)
    if owner_only or (scope == WRITE and role not in {"editor", "publisher"}) or (scope == PUBLISH and role != "publisher"):
        raise ApiError("FORBIDDEN", "当前大屏角色不允许此操作", 403)
    return screen
