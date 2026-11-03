"""项目内组件库：定义按版本保存，所有读取和写入都受项目身份约束。"""
import re

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import serializers
from rest_framework.views import APIView

from .authentication import READ, WRITE
from .models import AuditEvent, LibraryComponent, LibraryComponentVersion
from .permissions import require_scope
from .responses import ApiError, success
from .schema import validate_tree
from .serializers import StrictSerializer


class DefinitionInput(StrictSerializer):
    definition = serializers.JSONField()


class VersionInput(DefinitionInput):
    expectedRevision = serializers.IntegerField(min_value=1)


class DisableInput(StrictSerializer):
    expectedRevision = serializers.IntegerField(min_value=1)


def clean_definition(raw):
    # 复用现有 Page 校验，使组件库和画布保持一致的大小、节点及参数规则。
    page = validate_tree({"componentName": "Page", "businessComponents": [raw]})
    definition = page["businessComponents"][0]
    name = definition["name"]
    if len(name) > 120 or not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", name):
        raise ApiError("INVALID_SCHEMA", "组件协议名格式无效或超过 120 字符")
    if len(definition["title"]) > 120:
        raise ApiError("INVALID_SCHEMA", "组件名称不能超过 120 字符")
    # 画布来源是客户端元数据，库版本由服务端重新确定身份。
    definition.pop("library", None)
    return definition


def component_data(component):
    return {"id": str(component.pk), "name": component.name, "title": component.title,
            "ownerId": component.owner_id, "revision": component.revision, "active": component.active,
            "createdAt": component.created_at.isoformat(), "updatedAt": component.updated_at.isoformat()}


def version_data(version, full=False):
    data = {"id": str(version.pk), "componentId": str(version.component_id), "number": version.number,
            "createdBy": version.created_by, "createdAt": version.created_at.isoformat()}
    if full:
        data["definition"] = version.definition
    return data


def get_component(request, component_id, *, write=False):
    require_scope(request, WRITE if write else READ)
    component = LibraryComponent.objects.filter(pk=component_id, integration=request.user.integration).first()
    if not component:
        raise ApiError("NOT_FOUND", "组件不存在或无权访问", 404)
    if write and component.owner_id != request.user.subject and not request.user.is_admin:
        raise ApiError("FORBIDDEN", "只有组件创建者或项目管理员可以管理组件", 403)
    return component


def record(request, component, action):
    AuditEvent.objects.create(integration=request.user.integration, actor=request.user.subject,
                              component_id=component.pk, action=action, request_id=request.request_id)


def read(serializer, request):
    result = serializer(data=request.data)
    result.is_valid(raise_exception=True)
    return result.validated_data


class ComponentListView(APIView):
    def get(self, request):
        require_scope(request, READ)
        search = request.query_params.get("search", "").strip()
        if len(search) > 120:
            raise ApiError("VALIDATION_ERROR", "搜索内容不能超过 120 字符")
        # 复用画布列表分页，避免组件数量增长时一次返回完整定义。
        from .views import page
        qs = LibraryComponent.objects.filter(integration=request.user.integration, active=True)
        if search:
            qs = qs.filter(title__icontains=search)
        return page(request, qs.order_by("-updated_at", "id"), component_data)

    def post(self, request):
        require_scope(request, WRITE)
        definition = clean_definition(read(DefinitionInput, request)["definition"])
        try:
            with transaction.atomic():
                component = LibraryComponent.objects.create(integration=request.user.integration,
                    name=definition["name"], title=definition["title"], owner_id=request.user.subject)
                version = LibraryComponentVersion.objects.create(component=component, number=1,
                    definition=definition, created_by=request.user.subject)
                record(request, component, "library.create")
        except IntegrityError:
            raise ApiError("COMPONENT_NAME_CONFLICT", "项目内已有此协议名的组件", 409)
        return success(request, {"component": component_data(component), "version": version_data(version, True)}, 201)


class ComponentDetailView(APIView):
    def get(self, request, component_id):
        return success(request, component_data(get_component(request, component_id)))


class ComponentVersionsView(APIView):
    def get(self, request, component_id):
        component = get_component(request, component_id)
        from .views import page
        return page(request, component.versions.order_by("-number"), version_data)

    def post(self, request, component_id):
        data = read(VersionInput, request)
        definition = clean_definition(data["definition"])
        with transaction.atomic():
            component = get_component(request, component_id, write=True)
            if not component.active:
                raise ApiError("COMPONENT_DISABLED", "组件已停用", 409)
            if definition["name"] != component.name:
                raise ApiError("VALIDATION_ERROR", "组件协议名不能修改")
            # 条件更新同时避免两个请求用同一修订号覆盖或产生重复版本。
            changed = LibraryComponent.objects.filter(pk=component.pk, active=True, revision=data["expectedRevision"]).update(
                revision=F("revision") + 1, title=definition["title"], updated_at=timezone.now())
            if changed != 1:
                raise ApiError("REVISION_CONFLICT", "组件已更新或停用，请刷新后重试", 409)
            component.refresh_from_db()
            version = LibraryComponentVersion.objects.create(component=component, number=component.revision,
                definition=definition, created_by=request.user.subject)
            record(request, component, "library.version")
        return success(request, {"component": component_data(component), "version": version_data(version, True)}, 201)


class ComponentVersionDetailView(APIView):
    def get(self, request, component_id, number):
        component = get_component(request, component_id)
        version = component.versions.filter(number=number).first()
        if not version:
            raise ApiError("NOT_FOUND", "组件版本不存在", 404)
        return success(request, {"component": component_data(component), "version": version_data(version, True)})


class ComponentDisableView(APIView):
    def post(self, request, component_id):
        data = read(DisableInput, request)
        with transaction.atomic():
            component = get_component(request, component_id, write=True)
            if not component.active:
                return success(request, component_data(component))
            changed = LibraryComponent.objects.filter(pk=component.pk, active=True, revision=data["expectedRevision"]).update(
                active=False, updated_at=timezone.now())
            if changed != 1:
                raise ApiError("REVISION_CONFLICT", "组件已更新，请刷新后重试", 409)
            component.refresh_from_db()
            record(request, component, "library.disable")
        return success(request, component_data(component))
