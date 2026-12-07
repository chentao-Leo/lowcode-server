"""独立 SQLite 生命周期；写事务在现有系统身份验证之后取得锁。"""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import os
import tempfile
import time
from datetime import datetime, timezone
from secrets import token_hex

from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from .models import Base, Integration


class Database:
    def __init__(self, db_path):
        self.path = Path(db_path).expanduser().resolve()
        self.engine = create_engine(
            URL.create("sqlite+pysqlite", database=str(self.path)),
            connect_args={"check_same_thread": False, "timeout": 20, "isolation_level": None},
            pool_pre_ping=True,
        )

        @event.listens_for(self.engine, "connect")
        def configure(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=20000")

    @contextmanager
    def session(self, write=False):
        with Session(self.engine, expire_on_commit=False) as session:
            try:
                if write:
                    self.begin_write(session)
                yield session
                session.commit()
            except BaseException:
                session.rollback()
                raise

    @staticmethod
    def begin_write(session):
        """写入前锁定整次权限检查和变更，避免成员撤权与写操作交错。"""
        if not session.info.get("lowcode_write"):
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            session.info["lowcode_write"] = True
            session.expire_all()

    def check(self):
        if not self.path.is_file():
            raise RuntimeError("SQLite 尚未初始化，请先执行 init")
        with self.engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    def dispose(self):
        self.engine.dispose()


def validate_schema(database):
    """只接受完整已知结构；缺表、缺列时拒绝启动，不能偷偷建一份空数据。"""
    inspector = inspect(database.engine)
    tables = set(inspector.get_table_names())
    missing = set(Base.metadata.tables) - tables
    if missing:
        raise RuntimeError("SQLite 结构不完整，缺少数据表：" + ", ".join(sorted(missing)))
    for name, table in Base.metadata.tables.items():
        actual = {column["name"] for column in inspector.get_columns(name)}
        required = {column.name for column in table.columns}
        if required - actual:
            raise RuntimeError(f"SQLite 表 {name} 缺少字段：" + ", ".join(sorted(required - actual)))
    with database.engine.connect() as connection:
        if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
            raise RuntimeError("SQLite 外键一致性检查失败，保留原库并停止启动")


def initialize(settings, create_namespace=False):
    """首次建库与旧库验收分开处理；既有 namespace 与对象 ID 原样保留。"""
    path = Path(settings.db_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists()
    database = Database(path)
    try:
        if is_new:
            # create_all 只用于一个全新文件，绝不补齐未知旧库。
            Base.metadata.create_all(database.engine)
        else:
            # 先在一致性副本上验收，原库和原有 ID、历史记录保持完整。
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            snapshot = backup_sqlite(path, path.parent / "backups" / f"before-session-{stamp}-{token_hex(4)}.sqlite3")
            candidate = Database(snapshot)
            try:
                validate_schema(candidate)
            finally:
                candidate.dispose()
        validate_schema(database)
        with database.session(write=True) as session:
            integration = session.scalar(select(Integration).where(Integration.slug == settings.integration_slug))
            if integration is None:
                if not is_new and not create_namespace:
                    raise RuntimeError("当前 SQLite 中没有配置的接入标识；请核对 LOWCODE_INTEGRATION_SLUG，禁止隐式切换数据归属")
                integration = Integration(
                    slug=settings.integration_slug, name=settings.integration_name,
                    allow_admin=settings.allow_admin, allow_public=settings.allow_public,
                )
                session.add(integration)
            elif not integration.enabled:
                raise RuntimeError("配置的接入标识已禁用，请先核对接入配置")
            # 管理和公开开关由低代码部署配置控制，不依赖旧 Token 的权限设置。
            integration.allow_admin = settings.allow_admin
            integration.allow_public = settings.allow_public
        # 只有验收通过后才启用 WAL；容器只运行一个 API 实例。
        with database.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")
        return database
    except BaseException:
        database.dispose()
        raise


def validate(settings):
    """服务启动只验收，不隐式建库、建项目或执行结构迁移。"""
    path = Path(settings.db_path).expanduser().resolve()
    if not path.is_file():
        raise RuntimeError("SQLite 尚未初始化，请先执行 python -m lowcode_api.cli init")
    database = Database(path)
    try:
        validate_schema(database)
        with database.session() as session:
            integration = session.scalar(select(Integration).where(Integration.slug == settings.integration_slug))
            if integration is None or not integration.enabled:
                raise RuntimeError("当前 SQLite 中没有可用的配置接入标识，请核对 LOWCODE_INTEGRATION_SLUG")
            if integration.allow_admin != settings.allow_admin or integration.allow_public != settings.allow_public:
                raise RuntimeError("接入权限开关与已初始化数据不一致，请先备份并重新执行 init 应用配置")
        return database
    except BaseException:
        database.dispose()
        raise


def preflight(settings):
    """停旧服务前验收目录及数据库副本；不改变原库结构、项目或权限开关。"""
    configured = Path(settings.db_path).expanduser().absolute()
    if configured.is_symlink():
        raise RuntimeError("SQLite 文件不能是符号链接")
    path = configured.resolve()
    if not path.parent.is_dir():
        raise RuntimeError("SQLite 专用目录尚未准备完成")
    # 使用真实运行用户检查 WAL/备份所在目录的可写性；探针关闭后立即移除。
    with tempfile.TemporaryFile(prefix=".lowcode-preflight-", dir=path.parent):
        pass
    if not path.exists():
        return
    if not path.is_file() or not os.access(path, os.R_OK | os.W_OK):
        raise RuntimeError("当前低代码运行用户不能读写原 SQLite 文件")

    with tempfile.TemporaryDirectory(prefix="lowcode-preflight-") as directory:
        snapshot = Path(directory) / "candidate.sqlite3"
        started = time.monotonic()

        def progress(unused_status, unused_remaining, unused_total):
            if time.monotonic() - started > 45:
                raise RuntimeError("SQLite 升级预检超时；原服务尚未停止，请稍后重试")

        reader = writer = None
        try:
            reader = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)
            writer = sqlite3.connect(snapshot)
            reader.backup(writer, pages=256, progress=progress, sleep=0.02)
            if writer.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("SQLite 升级预检失败：原数据库完整性异常")
        finally:
            if writer is not None:
                writer.close()
            if reader is not None:
                reader.close()
        candidate = Database(snapshot)
        try:
            validate_schema(candidate)
            with candidate.session() as session:
                integration = session.scalar(select(Integration).where(
                    Integration.slug == settings.integration_slug))
                if integration is None or not integration.enabled:
                    raise RuntimeError("原 SQLite 中没有可用的配置接入标识；原服务尚未停止")
            # 在副本上验证实际写入能力，不修改原业务数据。
            with candidate.session(write=True):
                pass
        finally:
            candidate.dispose()


def backup_sqlite(db_path, output):
    """在线一致性备份，不直接复制正在写入的 SQLite 主文件。"""
    source = Path(db_path).expanduser().resolve()
    target = Path(output).expanduser().resolve()
    if not source.is_file():
        raise RuntimeError("找不到待备份的 SQLite")
    if target.exists() or source == target:
        raise RuntimeError("备份目标必须是一个尚不存在的新文件")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    os.close(fd)
    temp_path = Path(temp_name)
    reader = writer = None
    try:
        try:
            reader = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=20)
            writer = sqlite3.connect(temp_path)
            reader.backup(writer, pages=256, sleep=0.02)
            if writer.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("备份完整性检查失败")
        finally:
            if writer is not None:
                writer.close()
            if reader is not None:
                reader.close()
        os.replace(temp_path, target)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
    return target
