"""显式开启的本机联调会话，不接触宿主身份和业务系统。"""
import ipaddress
import os

from django.conf import settings
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from .authentication import READ, WRITE, PUBLISH, issue_access_token
from .models import Integration
from .responses import ApiError, success


class DevSessionView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        try:
            local = ipaddress.ip_address(request.META.get('REMOTE_ADDR', '')).is_loopback
        except ValueError:
            local = False
        if not (settings.DEBUG and os.environ.get('LOWCODE_DEV_MOCK') == '1' and local):
            raise ApiError('NOT_FOUND', '接口不存在', 404)
        integration = Integration.objects.filter(slug='local-mock', enabled=True).first()
        if not integration:
            raise ApiError('MOCK_NOT_READY', '请使用 runmockserver 启动本地联调服务', 503)
        scopes = [READ, WRITE, PUBLISH]
        response = success(request, {'accessToken': issue_access_token(integration, 'mock-developer', scopes),
                                     'expiresIn': settings.ACCESS_TOKEN_TTL, 'tokenType': 'Bearer'})
        response['Cache-Control'] = 'no-store'
        return response
