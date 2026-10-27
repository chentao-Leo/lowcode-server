"""仅在服务端生成项目凭证；原始密钥不落库，轮换会撤销已发访问令牌。"""
import re
import secrets

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import F

from platform_api.models import Integration


class Command(BaseCommand):
    help = "创建接入项目或轮换项目凭证；原始密钥只在本次输出中显示"

    def add_arguments(self, parser):
        parser.add_argument("slug")
        parser.add_argument("--name", default="")
        parser.add_argument("--allow-admin", action="store_true")
        parser.add_argument("--allow-public", action="store_true")
        parser.add_argument("--rotate", action="store_true")

    def handle(self, *args, **options):
        slug = options["slug"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", slug):
            raise CommandError("项目标识只能包含 1 到 64 个字母、数字、下划线或连字符")
        name = options["name"] or slug
        if len(name) > 120:
            raise CommandError("项目名称不能超过 120 个字符")
        secret = secrets.token_urlsafe(48)
        with transaction.atomic():
            integration = Integration.objects.select_for_update().filter(slug=slug).first()
            if integration:
                if not options["rotate"]:
                    raise CommandError("项目已存在；显式使用 --rotate 轮换凭证并撤销旧访问令牌")
                integration.secret_hash = make_password(secret)
                integration.token_version = F("token_version") + 1
                integration.save(update_fields=["secret_hash", "token_version"])
            else:
                if options["rotate"]:
                    raise CommandError("项目不存在，不能轮换")
                integration = Integration.objects.create(slug=slug, name=name, secret_hash=make_password(secret),
                                                         allow_admin=options["allow_admin"], allow_public=options["allow_public"])
        self.stdout.write(f"项目：{integration.slug}\nClient ID：{integration.slug}\nClient Secret：{secret}")
        self.stdout.write("请保存到宿主后端的密钥配置中；不要放进浏览器、页面 JSON 或代码仓库。")
