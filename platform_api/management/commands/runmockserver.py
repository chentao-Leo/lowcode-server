"""一条命令启动独立 Mock 数据库；不会迁移或写入正式数据库。"""
import os
import secrets
from pathlib import Path

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = '启动仅监听 127.0.0.1:8000 的 Mock 联调服务'

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError('Mock 服务只允许 DEBUG 模式')
        expected = Path(settings.BASE_DIR) / '.data' / 'mock.sqlite3'
        # 在载入 settings 前选择数据库，避免运行过程中替换现有连接。
        if settings.DATABASES['default']['ENGINE'] != 'django.db.backends.sqlite3' or Path(settings.DATABASES['default']['NAME']) != expected:
            raise CommandError('请先设置 LOWCODE_DB_NAME 为本项目 .data/mock.sqlite3（见联调文档）')
        os.environ['LOWCODE_DEV_MOCK'] = '1'
        call_command('migrate', interactive=False, verbosity=0)
        from platform_api.models import Integration
        Integration.objects.get_or_create(slug='local-mock', defaults={'name': '本机 Mock 联调', 'secret_hash': make_password(secrets.token_urlsafe(48))})
        self.stdout.write('Mock 会话已启用，仅用于本机开发；业务系统未连接。')
        call_command('runserver', '127.0.0.1:8000', use_reloader=False)
