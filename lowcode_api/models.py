"""沿用原 Django 表名与 UUID 存储，升级时保留全部数据及对象归属。"""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, JSON, String, UniqueConstraint, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow():
    # SQLite 的旧数据以 UTC 无时区时间保存，继续使用同一格式。
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    @property
    def pk(self):
        return self.id


class Integration(Base):
    __tablename__ = "platform_api_integration"
    id: Mapped[object] = mapped_column(Uuid, primary_key=True, default=uuid4)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    # 旧凭据列仅为数据库兼容保留；新服务不使用它发放或验证 Token。
    secret_hash: Mapped[str] = mapped_column(String(256), default="!")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    allow_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    allow_public: Mapped[bool] = mapped_column(Boolean, default=False)
    token_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Screen(Base):
    __tablename__ = "platform_api_screen"
    id: Mapped[object] = mapped_column(Uuid, primary_key=True, default=uuid4)
    integration_id: Mapped[object] = mapped_column(Uuid, ForeignKey("platform_api_integration.id"))
    owner_id: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(1000), default="")
    schema_version: Mapped[str] = mapped_column(String(20), default="1.0.0")
    tree: Mapped[dict] = mapped_column(JSON, default=dict)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    version_counter: Mapped[int] = mapped_column(Integer, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (Index("platform_ap_integra_b413ea_idx", "integration_id", "owner_id", "updated_at"),)


class IntegrationHome(Base):
    __tablename__ = "platform_api_integrationhome"
    integration_id: Mapped[object] = mapped_column(Uuid, ForeignKey("platform_api_integration.id", ondelete="CASCADE"), primary_key=True)
    screen_id: Mapped[object] = mapped_column(Uuid, ForeignKey("platform_api_screen.id", ondelete="CASCADE"))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScreenMember(Base):
    __tablename__ = "platform_api_screenmember"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    screen_id: Mapped[object] = mapped_column(Uuid, ForeignKey("platform_api_screen.id", ondelete="CASCADE"))
    external_user_id: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(12))
    __table_args__ = (UniqueConstraint("screen_id", "external_user_id", name="unique_screen_member"),)


class ScreenVersion(Base):
    __tablename__ = "platform_api_screenversion"
    id: Mapped[object] = mapped_column(Uuid, primary_key=True, default=uuid4)
    screen_id: Mapped[object] = mapped_column(Uuid, ForeignKey("platform_api_screen.id"))
    number: Mapped[int] = mapped_column(Integer)
    source_revision: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(120))
    schema_version: Mapped[str] = mapped_column(String(20))
    tree: Mapped[dict] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("screen_id", "number", name="unique_screen_version"),)


class Release(Base):
    __tablename__ = "platform_api_release"
    id: Mapped[object] = mapped_column(Uuid, primary_key=True, default=uuid4)
    screen_id: Mapped[object] = mapped_column(Uuid, ForeignKey("platform_api_screen.id"))
    version_id: Mapped[object] = mapped_column(Uuid, ForeignKey("platform_api_screenversion.id"))
    access: Mapped[str] = mapped_column(String(12), default="private")
    renderer_version: Mapped[str] = mapped_column(String(120))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class LibraryComponent(Base):
    __tablename__ = "platform_api_librarycomponent"
    id: Mapped[object] = mapped_column(Uuid, primary_key=True, default=uuid4)
    integration_id: Mapped[object] = mapped_column(Uuid, ForeignKey("platform_api_integration.id"))
    name: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(120))
    owner_id: Mapped[str] = mapped_column(String(128))
    revision: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (
        UniqueConstraint("integration_id", "name", name="unique_library_component_name"),
        Index("platform_ap_integra_faaf80_idx", "integration_id", "active", "updated_at"),
    )


class LibraryComponentVersion(Base):
    __tablename__ = "platform_api_librarycomponentversion"
    id: Mapped[object] = mapped_column(Uuid, primary_key=True, default=uuid4)
    component_id: Mapped[object] = mapped_column(Uuid, ForeignKey("platform_api_librarycomponent.id"))
    number: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("component_id", "number", name="unique_library_component_version"),)


class AuditEvent(Base):
    __tablename__ = "platform_api_auditevent"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    integration_id: Mapped[object] = mapped_column(Uuid, ForeignKey("platform_api_integration.id"))
    screen_id: Mapped[object | None] = mapped_column(Uuid, nullable=True)
    component_id: Mapped[object | None] = mapped_column(Uuid, nullable=True)
    actor: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(40))
    request_id: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
