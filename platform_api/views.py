"""平台接口独立于任何宿主工程；所有对象访问首先验证接入项目归属。"""
import hashlib

from django.conf import settings
from django.db import connection, transaction
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from rest_framework.exceptions import NotAuthenticated
from rest_framework.permissions import AllowAny
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from .authentication import ADMIN, PUBLISH, READ, WRITE, IntegrationAuthentication, issue_access_token
from .models import Integration, IntegrationHome, Release, Screen, ScreenMember, ScreenVersion
from .permissions import get_screen, require_scope, visible_screens
from .presentation import archive_data, release_data, screen_data, version_data
from .responses import ApiError, success
from .schema import validate_archive, validate_tree
from .serializers import (ArchiveInput, DraftInput, HomeInput, MembersInput, ReleaseInput, RestoreInput,
                          ScreenInput, ScreenMetadataInput, TokenInput, VersionInput)
from .services import audit, change_screen, create_version


def read_input(serializer_class, request, data=None):
    serializer = serializer_class(data=request.data if data is None else data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def page(request, queryset, present):
    try:
        number = int(request.query_params.get("page", "1"))
        size = int(request.query_params.get("pageSize", "20"))
        if not 1 <= number <= 1000000 or not 1 <= size <= 100:
            raise ValueError
    except ValueError:
        raise ApiError("INVALID_PAGINATION", "page 必须为正整数，pageSize 必须为 1 到 100")
    start = (number - 1) * size
    return success(request, {"items": [present(item) for item in queryset[start:start + size]],
                             "total": queryset.count(), "page": number, "pageSize": size})


class TokenThrottle(UserRateThrottle):
    scope = "token_exchange"


class TokenView(APIView):
    authentication_classes = [IntegrationAuthentication]
    throttle_classes = [TokenThrottle]

    def post(self, request):
        data = read_input(TokenInput, request)
        integration = request.user.integration
        scopes = list(dict.fromkeys(data["scopes"]))
        if ADMIN in scopes and not integration.allow_admin:
            raise ApiError("FORBIDDEN", "该接入项目未启用项目管理员权限", 403)
        token = issue_access_token(integration, data["externalUserId"], scopes)
        response = success(request, {"accessToken": token, "tokenType": "Bearer",
                                     "expiresIn": settings.ACCESS_TOKEN_TTL, "scopes": scopes})
        response["Cache-Control"] = "no-store"
        return response


class HomeView(APIView):
    """首页按项目保存；读取时不绕过大屏自身的访问权限。"""
    def get(self, request):
        require_scope(request, READ)
        home = IntegrationHome.objects.filter(integration=request.user.integration).first()
        screen = visible_screens(request).filter(pk=home.screen_id).first() if home else None
        return success(request, {"screen": screen_data(screen, True) if screen else None,
                                 "unavailable": bool(home and not screen)})

    def put(self, request):
        data = read_input(HomeInput, request)
        with transaction.atomic():
            # 锁定项目，避免多个用户并发设置时产生多个首页。
            integration = Integration.objects.select_for_update().get(pk=request.user.integration.pk)
            screen = get_screen(request, data["screenId"], WRITE, owner_only=True, lock=True)
            IntegrationHome.objects.update_or_create(integration=integration, defaults={"screen": screen})
            audit(request, screen, "home.set")
        return success(request, {"screen": screen_data(screen, True), "unavailable": False})

    def delete(self, request):
        require_scope(request, WRITE)
        with transaction.atomic():
            integration = Integration.objects.select_for_update().get(pk=request.user.integration.pk)
            home = IntegrationHome.objects.filter(integration=integration).first()
            if home:
                screen = get_screen(request, home.screen_id, WRITE, owner_only=True, lock=True)
                home.delete()
                audit(request, screen, "home.clear")
        return success(request, {"screen": None, "unavailable": False})


class ScreenListView(APIView):
    def get(self, request):
        queryset = visible_screens(request)
        search = request.query_params.get("search", "").strip()
        if len(search) > 120:
            raise ApiError("INVALID_SEARCH", "搜索内容不能超过 120 个字符")
        if search:
            queryset = queryset.filter(name__icontains=search)
        ordering = {"updatedAt": "updated_at", "-updatedAt": "-updated_at", "createdAt": "created_at",
                    "-createdAt": "-created_at", "name": "name", "-name": "-name"}
        field = request.query_params.get("ordering", "-updatedAt")
        if field not in ordering:
            raise ApiError("INVALID_ORDERING", "不支持的排序字段")
        return page(request, queryset.defer("tree").order_by(ordering[field], "id"), screen_data)

    def post(self, request):
        require_scope(request, WRITE)
        data = read_input(ScreenInput, request)
        tree = validate_tree(data["tree"])
        with transaction.atomic():
            screen = Screen.objects.create(integration=request.user.integration, owner_id=request.user.subject,
                                           updated_by=request.user.subject, name=data["name"],
                                           description=data["description"], schema_version=data["schemaVersion"], tree=tree)
            audit(request, screen, "screen.create")
        return success(request, screen_data(screen, True), 201)


class ScreenDetailView(APIView):
    def get(self, request, screen_id):
        return success(request, screen_data(get_screen(request, screen_id), True))

    def patch(self, request, screen_id):
        data = read_input(ScreenMetadataInput, request)
        changes = {key: data[key] for key in ("name", "description") if key in data}
        if not changes:
            raise ApiError("VALIDATION_ERROR", "至少提供 name 或 description")
        with transaction.atomic():
            screen = get_screen(request, screen_id, WRITE, lock=True)
            change_screen(request, screen, data["expectedRevision"], **changes)
            audit(request, screen, "screen.metadata")
        return success(request, screen_data(screen, True))

    def delete(self, request, screen_id):
        data = read_input(RestoreInput, request, request.query_params)
        with transaction.atomic():
            screen = get_screen(request, screen_id, WRITE, owner_only=True, lock=True)
            change_screen(request, screen, data["expectedRevision"], deleted_at=timezone.now())
            screen.releases.filter(active=True).update(active=False, disabled_at=timezone.now())
            IntegrationHome.objects.filter(integration=screen.integration, screen=screen).delete()
            audit(request, screen, "screen.delete")
        return success(request, {"id": str(screen.pk), "deleted": True})


class DraftView(APIView):
    def put(self, request, screen_id):
        data = read_input(DraftInput, request)
        tree = validate_tree(data["tree"])
        with transaction.atomic():
            screen = get_screen(request, screen_id, WRITE, lock=True)
            change_screen(request, screen, data["expectedRevision"], tree=tree, schema_version=data["schemaVersion"])
            audit(request, screen, "screen.save")
        return success(request, screen_data(screen, True))


class MembersView(APIView):
    def get(self, request, screen_id):
        screen = get_screen(request, screen_id, owner_only=True)
        members = [{"externalUserId": m.external_user_id, "role": m.role} for m in screen.members.order_by("external_user_id")]
        return success(request, {"revision": screen.revision, "members": members})

    def put(self, request, screen_id):
        data = read_input(MembersInput, request)
        subjects = [member["externalUserId"] for member in data["members"]]
        if len(subjects) != len(set(subjects)):
            raise ApiError("VALIDATION_ERROR", "成员标识不能重复")
        with transaction.atomic():
            screen = get_screen(request, screen_id, WRITE, owner_only=True, lock=True)
            if screen.owner_id in subjects:
                raise ApiError("VALIDATION_ERROR", "大屏所有者不需要重复加入成员列表")
            change_screen(request, screen, data["expectedRevision"])
            screen.members.all().delete()
            ScreenMember.objects.bulk_create([ScreenMember(screen=screen, external_user_id=m["externalUserId"], role=m["role"])
                                              for m in data["members"]])
            audit(request, screen, "screen.members")
        return success(request, {"revision": screen.revision, "members": data["members"]})


class VersionsView(APIView):
    def get(self, request, screen_id):
        screen = get_screen(request, screen_id)
        return page(request, screen.versions.defer("tree").order_by("-number"), version_data)

    def post(self, request, screen_id):
        data = read_input(VersionInput, request)
        with transaction.atomic():
            screen = get_screen(request, screen_id, WRITE, lock=True)
            version = create_version(request, screen, data["expectedRevision"], data["note"])
        return success(request, version_data(version, True), 201)


def get_version(screen, version_id):
    version = ScreenVersion.objects.filter(pk=version_id, screen=screen).first()
    if not version:
        raise ApiError("NOT_FOUND", "历史版本不存在", 404)
    return version


class VersionDetailView(APIView):
    def get(self, request, screen_id, version_id):
        return success(request, version_data(get_version(get_screen(request, screen_id), version_id), True))


class RestoreView(APIView):
    def post(self, request, screen_id, version_id):
        data = read_input(RestoreInput, request)
        with transaction.atomic():
            screen = get_screen(request, screen_id, WRITE, lock=True)
            version = get_version(screen, version_id)
            change_screen(request, screen, data["expectedRevision"], tree=version.tree,
                          schema_version=version.schema_version, name=version.name)
            audit(request, screen, "screen.restore")
        return success(request, screen_data(screen, True))


class ReleasesView(APIView):
    def get(self, request, screen_id):
        screen = get_screen(request, screen_id)
        return page(request, screen.releases.order_by("-created_at", "id"), release_data)

    def post(self, request, screen_id):
        data = read_input(ReleaseInput, request)
        with transaction.atomic():
            screen = get_screen(request, screen_id, PUBLISH, lock=True)
            version = get_version(screen, data["versionId"])
            if data["access"] == "public" and not (settings.ALLOW_PUBLIC_RELEASES and request.user.integration.allow_public):
                raise ApiError("PUBLIC_RELEASE_DISABLED", "公开发布需要同时开启服务与接入项目开关", 403)
            release = Release.objects.create(screen=screen, version=version, renderer_version=data["rendererVersion"],
                                             access=data["access"], created_by=request.user.subject)
            audit(request, screen, "release.create")
        return success(request, release_data(release), 201)


class DisableReleaseView(APIView):
    def post(self, request, screen_id, release_id):
        with transaction.atomic():
            screen = get_screen(request, screen_id, PUBLISH, lock=True)
            release = screen.releases.filter(pk=release_id).first()
            if not release:
                raise ApiError("NOT_FOUND", "发布记录不存在", 404)
            if release.active:
                release.active, release.disabled_at = False, timezone.now()
                release.save(update_fields=["active", "disabled_at"])
                audit(request, screen, "release.disable")
        return success(request, release_data(release))


class RuntimeReleaseView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, release_id):
        release = Release.objects.select_related("screen__integration", "version").filter(
            pk=release_id, active=True, screen__deleted_at__isnull=True, screen__integration__enabled=True).first()
        if not release:
            raise ApiError("NOT_FOUND", "发布页面不存在或已下线", 404)
        if release.access == "public":
            if not (settings.ALLOW_PUBLIC_RELEASES and release.screen.integration.allow_public):
                raise ApiError("NOT_FOUND", "公开发布已停用", 404)
        else:
            if not request.user:
                raise NotAuthenticated("该发布页面需要授权访问")
            get_screen(request, release.screen_id)
        digest = hashlib.sha256(f"{release.pk}:{release.version_id}:{release.renderer_version}".encode()).hexdigest()
        etag = f'"{digest}"'
        if request.headers.get("If-None-Match") == etag:
            response = HttpResponse(status=304)
        else:
            version = release.version
            response = success(request, {"release": release_data(release), "archive": {
                "kind": "lcd-project", "version": version.schema_version, "name": version.name,
                "savedAt": int(version.created_at.timestamp() * 1000), "tree": version.tree}})
        response["ETag"] = etag
        response["Cache-Control"] = "no-cache" if release.access == "public" else "private, no-cache"
        patch_vary_headers(response, ["Authorization"])
        return response


class ImportView(APIView):
    def post(self, request):
        require_scope(request, WRITE)
        data = read_input(ArchiveInput, request)
        name, tree = validate_archive(data["archive"])
        with transaction.atomic():
            screen = Screen.objects.create(integration=request.user.integration, owner_id=request.user.subject,
                                           updated_by=request.user.subject, name=name, tree=tree)
            audit(request, screen, "screen.import")
        return success(request, screen_data(screen, True), 201)


class ExportView(APIView):
    def get(self, request, screen_id):
        screen = get_screen(request, screen_id)
        # 原生文件内容保持与浏览器本地存档完全一致，不套 API 响应信封。
        response = JsonResponse(archive_data(screen), json_dumps_params={"ensure_ascii": False, "indent": 2})
        response["Content-Disposition"] = f'attachment; filename="screen-{screen.pk}.json"'
        response["Cache-Control"] = "no-store"
        return response


class HealthView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
        except Exception:
            raise ApiError("DATABASE_UNAVAILABLE", "数据库暂不可用", 503)
        return success(request, {"service": "lowcode-server", "version": "0.1.0", "database": "ok"})
