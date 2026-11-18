"""低代码容器内的初始化、只读检查及一致性备份入口。"""
import argparse
import sqlite3
import sys
from sqlalchemy.exc import SQLAlchemyError

from .database import backup_sqlite, initialize, preflight, validate
from .settings import load_settings


def main(argv=None):
    parser = argparse.ArgumentParser(description="独立低代码 SQLite 管理")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="新库初始化或旧库兼容验收，保留原数据")
    init.add_argument("--create-namespace", action="store_true", help="显式允许在已有 SQLite 中新增数据命名空间")
    commands.add_parser("check", help="只读校验数据库结构与接入配置")
    commands.add_parser("preflight", help="停服前检查数据目录与原库一致性副本")
    backup = commands.add_parser("backup", help="通过 SQLite backup API 生成一致性备份")
    backup.add_argument("--output", required=True, help="尚不存在的备份文件路径")
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
        if args.command == "preflight":
            preflight(settings)
            print("SQLite 停服前预检通过；原数据未修改")
        elif args.command == "backup":
            target = backup_sqlite(settings.db_path, args.output)
            print(f"SQLite 一致性备份完成：{target}")
        else:
            database = initialize(settings, args.create_namespace) if args.command == "init" else validate(settings)
            database.dispose()
            print("SQLite 初始化/兼容验收完成" if args.command == "init" else "SQLite 与接入配置检查通过")
    except (OSError, ValueError, RuntimeError, sqlite3.Error, SQLAlchemyError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
