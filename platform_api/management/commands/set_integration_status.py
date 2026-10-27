"""停用项目时同时撤销现有令牌，重新启用也不会恢复旧令牌。"""
from django.core.management.base import BaseCommand, CommandError
from django.db.models import F

from platform_api.models import Integration


class Command(BaseCommand):
    help = "启用或停用接入项目，并撤销该项目全部已签发令牌"

    def add_arguments(self, parser):
        parser.add_argument("slug")
        parser.add_argument("status", choices=["enable", "disable"])

    def handle(self, *args, **options):
        changed = Integration.objects.filter(slug=options["slug"]).update(
            enabled=options["status"] == "enable", token_version=F("token_version") + 1)
        if not changed:
            raise CommandError("接入项目不存在")
        self.stdout.write("接入项目状态已更新，已有令牌已撤销")
