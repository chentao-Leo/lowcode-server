"""宿主后端用项目密钥换短期令牌；浏览器只持有短期令牌。"""
import base64
import binascii
import secrets
from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.core import signing
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from .models import Integration

READ = "screens:read"
WRITE = "screens:write"
PUBLISH = "screens:publish"
ADMIN = "screens:admin"
SCOPES = (READ, WRITE, PUBLISH, ADMIN)
TOKEN_SALT = "lowcode.access.v1"


@dataclass(frozen=True)
class Principal:
    integration: Integration
    subject: str
    scopes: frozenset

    @property
    def is_authenticated(self):
        return True

    @property
    def pk(self):
        return f"{self.integration.pk}:{self.subject}"

    @property
    def is_admin(self):
        return ADMIN in self.scopes and self.integration.allow_admin


class IntegrationAuthentication(BaseAuthentication):
    """Basic 认证仅用于宿主后端换令牌，不作为浏览器接口凭证。"""
    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts:
            return None
        if len(parts) != 2 or parts[0].lower() != b"basic":
            raise AuthenticationFailed("需要接入项目的 Basic 凭证")
        try:
            slug, secret = base64.b64decode(parts[1], validate=True).decode("utf-8").split(":", 1)
        except (ValueError, UnicodeError, binascii.Error):
            raise AuthenticationFailed("项目凭证无效")
        if len(slug) > 64 or len(secret) > 256:
            raise AuthenticationFailed("项目凭证无效")
        integration = Integration.objects.filter(slug=slug, enabled=True).first()
        if not integration or not check_password(secret, integration.secret_hash):
            raise AuthenticationFailed("项目凭证无效")
        return Principal(integration, "service", frozenset()), None

    def authenticate_header(self, request):
        return 'Basic realm="lowcode-integration"'


def issue_access_token(integration, subject, scopes):
    payload = {"v": 1, "app": str(integration.pk), "sub": subject,
               "scopes": scopes, "generation": integration.token_version, "nonce": secrets.token_hex(12)}
    return signing.dumps(payload, salt=TOKEN_SALT, compress=False)


class AccessTokenAuthentication(BaseAuthentication):
    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts:
            return None
        if len(parts) != 2 or parts[0].lower() != b"bearer" or len(parts[1]) > 4096:
            raise AuthenticationFailed("需要有效的 Bearer 访问令牌")
        try:
            payload = signing.loads(parts[1].decode("ascii"), salt=TOKEN_SALT, max_age=settings.ACCESS_TOKEN_TTL)
            if not isinstance(payload, dict) or payload.get("v") != 1:
                raise ValueError
            subject, scopes = payload["sub"], payload["scopes"]
            if not isinstance(subject, str) or not subject.strip() or len(subject) > 128:
                raise ValueError
            if not isinstance(scopes, list) or any(s not in SCOPES for s in scopes):
                raise ValueError
            integration = Integration.objects.get(pk=payload["app"], enabled=True)
            if integration.token_version != payload["generation"] or (ADMIN in scopes and not integration.allow_admin):
                raise ValueError
        except (signing.BadSignature, ValueError, TypeError, KeyError, UnicodeError, DjangoValidationError, Integration.DoesNotExist):
            raise AuthenticationFailed("访问令牌无效、已过期或已撤销")
        return Principal(integration, subject, frozenset(scopes)), payload

    def authenticate_header(self, request):
        return "Bearer"
