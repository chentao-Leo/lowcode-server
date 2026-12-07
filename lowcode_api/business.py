"""FastAPI 业务接口；身份、项目、对象角色三个边界同时校验。"""
import copy
import hashlib
import re
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import delete, exists, func, or_, select, update
from sqlalchemy.orm import Session, defer

from .auth import PUBLISH, READ, WRITE, authenticate
from .database import Database
from .errors import ApiError, success
from .models import (AuditEvent, Integration, IntegrationHome, LibraryComponent, LibraryComponentVersion,
                     Release, Screen, ScreenMember, ScreenVersion, utcnow)
from .presentation import (archive_data, component_data, component_version_data, milliseconds,
                           release_data, screen_data, version_data)
from .schema import validate_archive, validate_tree
from .validation import (ArchiveInput, ComponentVersionInput, DefinitionInput, DraftInput, HomeInput,
                         MembersInput, QueryRevisionInput, ReleaseInput, RevisionInput, ScreenInput,
                         ScreenMetadataInput, VersionInput, read_input)

router = APIRouter(prefix="/api/v1")


def get_session(request: Request):
    with request.app.state.database.session() as session:
        yield session


async def get_principal(request: Request, session: Session = Depends(get_session, scope="function")):
    user = await authenticate(request, session)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        # 回源鉴权已完成才取得写锁，锁内重新读取项目状态并检查对象权限。
        Database.begin_write(session)
        integration = session.get(Integration, user.integration.id)
        if integration is None or not integration.enabled:
            raise ApiError("INTEGRATION_UNAVAILABLE", "低代码接入项目未初始化或已停用", 503)
    return user


def require_scope(user, scope):
    if scope not in user.scopes and not user.is_admin:
        raise ApiError("FORBIDDEN", "当前会话不允许此操作", 403)


def visible_screens(user):
    require_scope(user, READ)
    query = select(Screen).where(Screen.integration_id == user.integration.id, Screen.deleted_at.is_(None))
    if not user.is_admin:
        member = exists(select(ScreenMember.id).where(ScreenMember.screen_id == Screen.id,
                                                     ScreenMember.external_user_id == user.subject))
        query = query.where(or_(Screen.owner_id == user.subject, member))
    return query


def get_screen(session, user, screen_id, scope=READ, owner_only=False):
    require_scope(user, scope)
    screen = session.scalar(select(Screen).where(Screen.id == screen_id,
        Screen.integration_id == user.integration.id, Screen.deleted_at.is_(None)))
    if screen is None:
        raise ApiError("NOT_FOUND", "大屏不存在或无权访问", 404)
    if user.is_admin or screen.owner_id == user.subject:
        return screen
    role = session.scalar(select(ScreenMember.role).where(ScreenMember.screen_id == screen.id,
                                                        ScreenMember.external_user_id == user.subject))
    if role is None:
        raise ApiError("NOT_FOUND", "大屏不存在或无权访问", 404)
    if owner_only or (scope == WRITE and role not in {"editor", "publisher"}) or (scope == PUBLISH and role != "publisher"):
        raise ApiError("FORBIDDEN", "当前大屏角色不允许此操作", 403)
    return screen


def record(session, request, user, action, screen=None, component=None):
    session.add(AuditEvent(integration_id=user.integration.id, actor=user.subject, action=action,
                          screen_id=screen.id if screen else None, component_id=component.id if component else None,
                          request_id=getattr(request.state, "request_id", "")[:32]))


def page(request, session, query, present):
    try:
        number = int(request.query_params.get("page", "1"))
        size = int(request.query_params.get("pageSize", "20"))
        if not 1 <= number <= 1000000 or not 1 <= size <= 100:
            raise ValueError
    except ValueError:
        raise ApiError("INVALID_PAGINATION", "page 必须为正整数，pageSize 必须为 1 到 100")
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    items = session.scalars(query.offset((number - 1) * size).limit(size)).all()
    return success(request, {"items": [present(item) for item in items], "total": total,
                             "page": number, "pageSize": size})


def change_screen(session, user, screen, expected, **changes):
    if screen.revision != expected:
        raise ApiError("REVISION_CONFLICT", "大屏已被修改，请重新加载后再保存", 409,
                       {"currentRevision": screen.revision})
    result = session.execute(update(Screen).where(Screen.id == screen.id, Screen.revision == expected,
        Screen.deleted_at.is_(None)).values(**changes, revision=Screen.revision + 1,
        updated_by=user.subject, updated_at=utcnow()).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        session.refresh(screen)
        raise ApiError("REVISION_CONFLICT", "大屏已被修改或删除", 409, {"currentRevision": screen.revision})
    session.refresh(screen)


def get_version(session, screen, version_id):
    version = session.scalar(select(ScreenVersion).where(ScreenVersion.id == version_id, ScreenVersion.screen_id == screen.id))
    if version is None:
        raise ApiError("NOT_FOUND", "历史版本不存在", 404)
    return version


@router.get("/home")
async def home_get(request: Request, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    require_scope(user, READ)
    home = session.get(IntegrationHome, user.integration.id)
    screen = session.scalar(visible_screens(user).where(Screen.id == home.screen_id)) if home else None
    return success(request, {"screen": screen_data(screen, True) if screen else None,
                             "unavailable": bool(home and screen is None)})


@router.put("/home")
async def home_set(request: Request, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    data = await read_input(HomeInput, request)
    screen = get_screen(session, user, data.screenId, PUBLISH, owner_only=True)
    home = session.get(IntegrationHome, user.integration.id)
    if home:
        home.screen_id, home.updated_at = screen.id, utcnow()
    else:
        session.add(IntegrationHome(integration_id=user.integration.id, screen_id=screen.id))
    record(session, request, user, "home.set", screen)
    return success(request, {"screen": screen_data(screen, True), "unavailable": False})


@router.delete("/home")
async def home_clear(request: Request, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    require_scope(user, PUBLISH)
    home = session.get(IntegrationHome, user.integration.id)
    if home:
        screen = session.scalar(select(Screen).where(
            Screen.id == home.screen_id, Screen.integration_id == user.integration.id))
        session.delete(home)
        record(session, request, user, "home.clear", screen)
    return success(request, {"screen": None, "unavailable": False})


@router.get("/screens")
async def screens_get(request: Request, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    query = visible_screens(user)
    search = request.query_params.get("search", "").strip()
    if len(search) > 120:
        raise ApiError("INVALID_SEARCH", "搜索内容不能超过 120 个字符")
    if search:
        query = query.where(Screen.name.contains(search, autoescape=True))
    ordering = {"updatedAt": Screen.updated_at, "createdAt": Screen.created_at, "name": Screen.name}
    field = request.query_params.get("ordering", "-updatedAt")
    if field.lstrip("-") not in ordering or field.startswith("--"):
        raise ApiError("INVALID_ORDERING", "不支持的排序字段")
    column = ordering[field.lstrip("-")]
    query = query.order_by(column.desc() if field.startswith("-") else column.asc(), Screen.id)
    return page(request, session, query, screen_data)


@router.post("/screens")
async def screens_create(request: Request, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    require_scope(user, WRITE)
    data = await read_input(ScreenInput, request)
    screen = Screen(integration_id=user.integration.id, owner_id=user.subject, updated_by=user.subject,
                    name=data.name, description=data.description, schema_version=data.schemaVersion,
                    tree=validate_tree(data.tree, request.app.state.settings))
    session.add(screen)
    session.flush()
    record(session, request, user, "screen.create", screen)
    return success(request, screen_data(screen, True), 201)


@router.post("/screens/import")
async def screen_import(request: Request, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    require_scope(user, WRITE)
    data = await read_input(ArchiveInput, request)
    name, tree = validate_archive(data.archive, request.app.state.settings)
    screen = Screen(integration_id=user.integration.id, owner_id=user.subject, updated_by=user.subject, name=name, tree=tree)
    session.add(screen)
    session.flush()
    record(session, request, user, "screen.import", screen)
    return success(request, screen_data(screen, True), 201)


@router.get("/screens/{screen_id}")
async def screen_get(request: Request, screen_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    return success(request, screen_data(get_screen(session, user, screen_id), True))


@router.patch("/screens/{screen_id}")
async def screen_metadata(request: Request, screen_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    data = await read_input(ScreenMetadataInput, request)
    changes = {key: getattr(data, key) for key in ("name", "description") if key in data.model_fields_set}
    if not changes:
        raise ApiError("VALIDATION_ERROR", "至少提供 name 或 description")
    screen = get_screen(session, user, screen_id, WRITE)
    change_screen(session, user, screen, data.expectedRevision, **changes)
    record(session, request, user, "screen.metadata", screen)
    return success(request, screen_data(screen, True))


@router.delete("/screens/{screen_id}")
async def screen_delete(request: Request, screen_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    data = await read_input(QueryRevisionInput, request, dict(request.query_params))
    screen = get_screen(session, user, screen_id, WRITE, owner_only=True)
    now = utcnow()
    change_screen(session, user, screen, data.expectedRevision, deleted_at=now)
    session.execute(update(Release).where(Release.screen_id == screen.id, Release.active.is_(True)).values(active=False, disabled_at=now))
    session.execute(delete(IntegrationHome).where(IntegrationHome.integration_id == user.integration.id, IntegrationHome.screen_id == screen.id))
    record(session, request, user, "screen.delete", screen)
    return success(request, {"id": str(screen.id), "deleted": True})


@router.put("/screens/{screen_id}/draft")
async def screen_save(request: Request, screen_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    data = await read_input(DraftInput, request)
    tree = validate_tree(data.tree, request.app.state.settings)
    screen = get_screen(session, user, screen_id, WRITE)
    change_screen(session, user, screen, data.expectedRevision, tree=tree, schema_version=data.schemaVersion)
    record(session, request, user, "screen.save", screen)
    return success(request, screen_data(screen, True))


@router.get("/screens/{screen_id}/members")
async def members_get(request: Request, screen_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    screen = get_screen(session, user, screen_id, owner_only=True)
    members = session.scalars(select(ScreenMember).where(ScreenMember.screen_id == screen.id).order_by(ScreenMember.external_user_id)).all()
    return success(request, {"revision": screen.revision,
                             "members": [{"externalUserId": member.external_user_id, "role": member.role} for member in members]})


@router.put("/screens/{screen_id}/members")
async def members_set(request: Request, screen_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    data = await read_input(MembersInput, request)
    subjects = [member.externalUserId for member in data.members]
    if len(subjects) != len(set(subjects)):
        raise ApiError("VALIDATION_ERROR", "成员标识不能重复")
    screen = get_screen(session, user, screen_id, WRITE, owner_only=True)
    if screen.owner_id in subjects:
        raise ApiError("VALIDATION_ERROR", "大屏所有者不需要重复加入成员列表")
    change_screen(session, user, screen, data.expectedRevision)
    session.execute(delete(ScreenMember).where(ScreenMember.screen_id == screen.id))
    session.add_all([ScreenMember(screen_id=screen.id, external_user_id=member.externalUserId, role=member.role) for member in data.members])
    record(session, request, user, "screen.members", screen)
    return success(request, {"revision": screen.revision, "members": [member.model_dump() for member in data.members]})


@router.get("/screens/{screen_id}/versions")
async def versions_get(request: Request, screen_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    screen = get_screen(session, user, screen_id)
    query = (select(ScreenVersion).options(defer(ScreenVersion.tree))
             .where(ScreenVersion.screen_id == screen.id).order_by(ScreenVersion.number.desc()))
    return page(request, session, query, version_data)


@router.post("/screens/{screen_id}/versions")
async def versions_create(request: Request, screen_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    data = await read_input(VersionInput, request)
    screen = get_screen(session, user, screen_id, WRITE)
    if screen.revision != data.expectedRevision:
        raise ApiError("REVISION_CONFLICT", "大屏已被修改，请重新加载后再保存", 409, {"currentRevision": screen.revision})
    next_number = screen.version_counter + 1
    result = session.execute(update(Screen).where(Screen.id == screen.id, Screen.revision == data.expectedRevision,
        Screen.version_counter == screen.version_counter, Screen.deleted_at.is_(None)).values(version_counter=next_number)
        .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        raise ApiError("REVISION_CONFLICT", "大屏或版本列表已变化，请重新加载", 409)
    version = ScreenVersion(screen_id=screen.id, number=next_number, source_revision=screen.revision,
                            name=screen.name, schema_version=screen.schema_version, tree=copy.deepcopy(screen.tree),
                            note=data.note, created_by=user.subject)
    session.add(version)
    session.flush()
    record(session, request, user, "version.create", screen)
    return success(request, version_data(version, True), 201)


@router.get("/screens/{screen_id}/versions/{version_id}")
async def version_get(request: Request, screen_id: UUID, version_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    return success(request, version_data(get_version(session, get_screen(session, user, screen_id), version_id), True))


@router.post("/screens/{screen_id}/versions/{version_id}/restore")
async def version_restore(request: Request, screen_id: UUID, version_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    data = await read_input(RevisionInput, request)
    screen = get_screen(session, user, screen_id, WRITE)
    version = get_version(session, screen, version_id)
    change_screen(session, user, screen, data.expectedRevision, tree=copy.deepcopy(version.tree),
                  schema_version=version.schema_version, name=version.name)
    record(session, request, user, "screen.restore", screen)
    return success(request, screen_data(screen, True))


@router.get("/screens/{screen_id}/releases")
async def releases_get(request: Request, screen_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    screen = get_screen(session, user, screen_id)
    return page(request, session, select(Release).where(Release.screen_id == screen.id).order_by(Release.created_at.desc(), Release.id), release_data)


@router.post("/screens/{screen_id}/releases")
async def release_create(request: Request, screen_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    data = await read_input(ReleaseInput, request)
    screen = get_screen(session, user, screen_id, PUBLISH)
    version = get_version(session, screen, data.versionId)
    if data.access == "public" and not (request.app.state.settings.allow_public_releases and user.integration.allow_public):
        raise ApiError("PUBLIC_RELEASE_DISABLED", "公开发布需要同时开启服务与接入项目开关", 403)
    release = Release(screen_id=screen.id, version_id=version.id, renderer_version=data.rendererVersion,
                      access=data.access, created_by=user.subject)
    session.add(release)
    session.flush()
    record(session, request, user, "release.create", screen)
    return success(request, release_data(release), 201)


@router.post("/screens/{screen_id}/releases/{release_id}/disable")
async def release_disable(request: Request, screen_id: UUID, release_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    screen = get_screen(session, user, screen_id, PUBLISH)
    release = session.scalar(select(Release).where(Release.id == release_id, Release.screen_id == screen.id))
    if release is None:
        raise ApiError("NOT_FOUND", "发布记录不存在", 404)
    if release.active:
        release.active, release.disabled_at = False, utcnow()
        record(session, request, user, "release.disable", screen)
    return success(request, release_data(release))


@router.get("/runtime/releases/{release_id}")
async def runtime_release(request: Request, release_id: UUID, session: Session = Depends(get_session, scope="function")):
    query = select(Release).join(Screen, Release.screen_id == Screen.id)
    query = query.join(Integration, Screen.integration_id == Integration.id).where(Release.id == release_id,
        Release.active.is_(True), Screen.deleted_at.is_(None), Integration.enabled.is_(True),
        Integration.slug == request.app.state.settings.integration_slug)
    release = session.scalar(query)
    if release is None:
        raise ApiError("NOT_FOUND", "发布页面不存在或已下线", 404)
    screen = session.get(Screen, release.screen_id)
    integration = session.get(Integration, screen.integration_id)
    # 先验证发布状态及私有页面权限，再处理 ETag，避免 304 绕过退出或撤权。
    if release.access == "public":
        if not (request.app.state.settings.allow_public_releases and integration.allow_public):
            raise ApiError("NOT_FOUND", "公开发布已停用", 404)
    else:
        user = await authenticate(request, session)
        # 回源过程中可能发生下线；重新验证有效状态后再返回内容或 304。
        release = session.scalar(query.execution_options(populate_existing=True))
        if release is None:
            raise ApiError("NOT_FOUND", "发布页面不存在或已下线", 404)
        get_screen(session, user, screen.id)
    digest = hashlib.sha256(f"{release.id}:{release.version_id}:{release.renderer_version}".encode()).hexdigest()
    etag = f'"{digest}"'
    if request.headers.get("if-none-match") == etag:
        response = Response(status_code=304)
    else:
        version = session.get(ScreenVersion, release.version_id)
        response = success(request, {"release": release_data(release), "archive": {
            "kind": "lcd-project", "version": version.schema_version, "name": version.name,
            "savedAt": milliseconds(version.created_at), "tree": version.tree}})
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "no-cache" if release.access == "public" else "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


@router.get("/screens/{screen_id}/export")
async def screen_export(request: Request, screen_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    screen = get_screen(session, user, screen_id)
    return JSONResponse(archive_data(screen), headers={"Content-Disposition": f'attachment; filename="screen-{screen.id}.json"',
                                                      "Cache-Control": "no-store"})


def clean_definition(raw, settings):
    definition = validate_tree({"componentName": "Page", "businessComponents": [raw]}, settings)["businessComponents"][0]
    if len(definition["name"]) > 120 or not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", definition["name"]):
        raise ApiError("INVALID_SCHEMA", "组件协议名格式无效或超过 120 字符")
    if len(definition["title"]) > 120:
        raise ApiError("INVALID_SCHEMA", "组件名称不能超过 120 字符")
    definition.pop("library", None)
    return definition


def get_component(session, user, component_id, write=False):
    require_scope(user, WRITE if write else READ)
    component = session.scalar(select(LibraryComponent).where(LibraryComponent.id == component_id,
        LibraryComponent.integration_id == user.integration.id))
    if component is None:
        raise ApiError("NOT_FOUND", "组件不存在或无权访问", 404)
    if write and component.owner_id != user.subject and not user.is_admin:
        raise ApiError("FORBIDDEN", "只有组件创建者或项目管理员可以管理组件", 403)
    return component


@router.get("/library/components")
async def components_get(request: Request, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    require_scope(user, READ)
    search = request.query_params.get("search", "").strip()
    if len(search) > 120:
        raise ApiError("INVALID_SEARCH", "搜索内容不能超过 120 个字符")
    query = select(LibraryComponent).where(LibraryComponent.integration_id == user.integration.id, LibraryComponent.active.is_(True))
    if search:
        query = query.where(LibraryComponent.title.contains(search, autoescape=True))
    return page(request, session, query.order_by(LibraryComponent.updated_at.desc(), LibraryComponent.id), component_data)


@router.post("/library/components")
async def component_create(request: Request, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    require_scope(user, WRITE)
    data = await read_input(DefinitionInput, request)
    definition = clean_definition(data.definition, request.app.state.settings)
    if session.scalar(select(LibraryComponent.id).where(LibraryComponent.integration_id == user.integration.id,
                                                       LibraryComponent.name == definition["name"])):
        raise ApiError("COMPONENT_NAME_CONFLICT", "项目内已有此协议名的组件", 409)
    component = LibraryComponent(integration_id=user.integration.id, name=definition["name"], title=definition["title"], owner_id=user.subject)
    session.add(component)
    session.flush()
    version = LibraryComponentVersion(component_id=component.id, number=1, definition=definition, created_by=user.subject)
    session.add(version)
    session.flush()
    record(session, request, user, "library.create", component=component)
    return success(request, {"component": component_data(component), "version": component_version_data(version, True)}, 201)


@router.get("/library/components/{component_id}")
async def component_get(request: Request, component_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    return success(request, component_data(get_component(session, user, component_id)))


@router.get("/library/components/{component_id}/versions")
async def component_versions_get(request: Request, component_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    component = get_component(session, user, component_id)
    return page(request, session, select(LibraryComponentVersion).where(LibraryComponentVersion.component_id == component.id)
                .order_by(LibraryComponentVersion.number.desc()), component_version_data)


@router.post("/library/components/{component_id}/versions")
async def component_version_create(request: Request, component_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    data = await read_input(ComponentVersionInput, request)
    definition = clean_definition(data.definition, request.app.state.settings)
    component = get_component(session, user, component_id, write=True)
    if not component.active:
        raise ApiError("COMPONENT_DISABLED", "组件已停用", 409)
    if definition["name"] != component.name:
        raise ApiError("VALIDATION_ERROR", "组件协议名不能修改")
    result = session.execute(update(LibraryComponent).where(LibraryComponent.id == component.id,
        LibraryComponent.active.is_(True), LibraryComponent.revision == data.expectedRevision).values(
        revision=LibraryComponent.revision + 1, title=definition["title"], updated_at=utcnow())
        .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        raise ApiError("REVISION_CONFLICT", "组件已更新或停用，请刷新后重试", 409)
    session.refresh(component)
    version = LibraryComponentVersion(component_id=component.id, number=component.revision, definition=definition, created_by=user.subject)
    session.add(version)
    session.flush()
    record(session, request, user, "library.version", component=component)
    return success(request, {"component": component_data(component), "version": component_version_data(version, True)}, 201)


@router.get("/library/components/{component_id}/versions/{number}")
async def component_version_get(request: Request, component_id: UUID, number: int, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    if number < 1:
        raise ApiError("VALIDATION_ERROR", "组件版本号必须为正整数", 400, [{
            "field": "path.number",
            "message": "组件版本号必须为正整数",
            "loc": ["path", "number"],
            "type": "greater_than_equal",
        }])
    component = get_component(session, user, component_id)
    version = session.scalar(select(LibraryComponentVersion).where(LibraryComponentVersion.component_id == component.id,
                                                                  LibraryComponentVersion.number == number))
    if version is None:
        raise ApiError("NOT_FOUND", "组件版本不存在", 404)
    return success(request, {"component": component_data(component), "version": component_version_data(version, True)})


@router.post("/library/components/{component_id}/disable")
async def component_disable(request: Request, component_id: UUID, session: Session = Depends(get_session, scope="function"), user=Depends(get_principal)):
    data = await read_input(RevisionInput, request)
    component = get_component(session, user, component_id, write=True)
    if not component.active:
        return success(request, component_data(component))
    result = session.execute(update(LibraryComponent).where(LibraryComponent.id == component.id,
        LibraryComponent.active.is_(True), LibraryComponent.revision == data.expectedRevision).values(
        active=False, revision=LibraryComponent.revision + 1, updated_at=utcnow())
        .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        raise ApiError("REVISION_CONFLICT", "组件已更新，请刷新后重试", 409)
    session.refresh(component)
    record(session, request, user, "library.disable", component=component)
    return success(request, component_data(component))
