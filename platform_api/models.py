"""接入项目和外部用户组合构成数据边界，不依赖宿主用户表。"""
import uuid

from django.db import models


class Integration(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=120)
    secret_hash = models.CharField(max_length=256)
    enabled = models.BooleanField(default=True)
    allow_admin = models.BooleanField(default=False)
    allow_public = models.BooleanField(default=False)
    token_version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)


class Screen(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    integration = models.ForeignKey(Integration, on_delete=models.PROTECT)
    owner_id = models.CharField(max_length=128)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=1000, blank=True, default="")
    schema_version = models.CharField(max_length=20, default="1.0.0")
    tree = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=1)
    version_counter = models.PositiveIntegerField(default=0)
    deleted_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["integration", "owner_id", "updated_at"])]


class IntegrationHome(models.Model):
    """每个接入项目共用一个首页；具体访问仍按大屏权限判断。"""
    integration = models.OneToOneField(Integration, primary_key=True, on_delete=models.CASCADE)
    screen = models.ForeignKey(Screen, on_delete=models.CASCADE)
    updated_at = models.DateTimeField(auto_now=True)


class ScreenMember(models.Model):
    ROLES = [("viewer", "查看"), ("editor", "编辑"), ("publisher", "编辑与发布")]
    screen = models.ForeignKey(Screen, related_name="members", on_delete=models.CASCADE)
    external_user_id = models.CharField(max_length=128)
    role = models.CharField(max_length=12, choices=ROLES)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["screen", "external_user_id"], name="unique_screen_member")]


class LibraryComponent(models.Model):
    """项目内共享的组件；已停用的记录保留，避免旧版本来源失效。"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    integration = models.ForeignKey(Integration, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    title = models.CharField(max_length=120)
    owner_id = models.CharField(max_length=128)
    revision = models.PositiveIntegerField(default=1)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["integration", "name"], name="unique_library_component_name")]
        indexes = [models.Index(fields=["integration", "active", "updated_at"])]


class LibraryComponentVersion(models.Model):
    """版本只追加，画布使用时复制定义以固定渲染内容。"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    component = models.ForeignKey(LibraryComponent, related_name="versions", on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    definition = models.JSONField()
    created_by = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["component", "number"], name="unique_library_component_version")]


class ScreenVersion(models.Model):
    """应用接口只追加历史；恢复操作创建新草稿，永不修改旧快照。"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    screen = models.ForeignKey(Screen, related_name="versions", on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    source_revision = models.PositiveIntegerField()
    name = models.CharField(max_length=120)
    schema_version = models.CharField(max_length=20)
    tree = models.JSONField()
    note = models.CharField(max_length=500, blank=True, default="")
    created_by = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["screen", "number"], name="unique_screen_version")]


class Release(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    screen = models.ForeignKey(Screen, related_name="releases", on_delete=models.PROTECT)
    version = models.ForeignKey(ScreenVersion, on_delete=models.PROTECT)
    access = models.CharField(max_length=12, choices=[("private", "授权访问"), ("public", "公开访问")], default="private")
    renderer_version = models.CharField(max_length=120)
    active = models.BooleanField(default=True)
    created_by = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    disabled_at = models.DateTimeField(null=True, blank=True)


class AuditEvent(models.Model):
    integration = models.ForeignKey(Integration, on_delete=models.PROTECT)
    screen_id = models.UUIDField(null=True)
    component_id = models.UUIDField(null=True, blank=True)
    actor = models.CharField(max_length=128)
    action = models.CharField(max_length=40)
    request_id = models.CharField(max_length=32)
    created_at = models.DateTimeField(auto_now_add=True)
