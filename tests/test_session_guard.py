"""隔离验证宿主证明的信任边界，不连接真实 CSM 或数据库。"""
import ast
import asyncio
import __future__
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from unittest.mock import patch

from lowcode_api.openapi import build_openapi
from lowcode_api.settings import load_settings


class ApiError(Exception):
    pass


class Request:
    pass


class Settings:
    pass


class FakeHTTPError(Exception):
    pass


class FakeResponse:
    status_code = 200
    headers = {}

    def __init__(self, payload):
        self.payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def aiter_bytes(self):
        yield json.dumps(self.payload).encode()


class FakeClient:
    payload = {}

    def __init__(self, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    def stream(self, *args, **kwargs):
        return FakeResponse(self.payload)


def load_guards():
    source = (Path(__file__).resolve().parents[1] / 'lowcode_api' / 'auth.py').read_text(encoding='utf-8')
    tree = ast.parse(source)
    names = {'has_csm_session_proof', 'same_request_host', 'check_origin', 'host_identity'}
    nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names]
    namespace = {
        'Request': Request, 'Settings': Settings, 'ApiError': ApiError, 'urlsplit': urlsplit,
        'origin': lambda value: value, 'SAFE_METHODS': frozenset(('GET', 'HEAD', 'OPTIONS')),
        'httpx': SimpleNamespace(AsyncClient=FakeClient, HTTPError=FakeHTTPError),
        'cookie_header': lambda cookies: 'session=test', 'keep_renewals': lambda *args: None,
        'strict_identity_json': json.loads, 'MAX_IDENTITY_BYTES': 1048576,
        'HOST_AUTH_TIMEOUT_SECONDS': 5, 'HOST_AUTH_RETRY_SECONDS': 2, 'HOST_AUTH_TRANSIENT_ERRORS': (),
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), 'auth.py', 'exec',
                 flags=__future__.annotations.compiler_flag), namespace)
    return namespace


class SessionGuardTests(unittest.TestCase):
    def setUp(self):
        self.guards = load_guards()
        self.settings = SimpleNamespace(trusted_origins=('https://trusted.example',),
                                        auth=SimpleNamespace(check_url='http://host/auth'))
        self.headers = {'origin': 'https://other.example', 'host': 'trusted.example',
                        'x-lowcode-csm-proof': 'proof', 'x-lowcode-request-method': 'GET',
                        'x-lowcode-request-path': '/api/v1/auth/me?a=1'}

    def request(self, headers=None):
        return SimpleNamespace(headers=self.headers if headers is None else headers, method='GET',
                               url=SimpleNamespace(path='/api/v1/auth/me', netloc='trusted.example'),
                               scope={'raw_path': b'/api/v1/auth/me', 'query_string': b'a=1'},
                               app=SimpleNamespace(state=SimpleNamespace()), state=SimpleNamespace())

    def identity(self, request, payload):
        FakeClient.payload = payload
        return asyncio.run(self.guards['host_identity'](request, self.settings, {'session': 'test'}))

    def test_proof_must_be_confirmed_by_host(self):
        self.guards['check_origin'](self.request(), self.settings)
        with self.assertRaises(ApiError):
            self.identity(self.request(), {'login_status': True, 'status': True})
        self.assertTrue(self.identity(self.request(), {'lowcode_proof_verified': True})['lowcode_proof_verified'])

    def test_proof_must_match_actual_method_path_and_query(self):
        for name, value in [('x-lowcode-request-method', 'POST'),
                            ('x-lowcode-request-path', '/api/v1/auth/me?a=2')]:
            with self.subTest(name=name), self.assertRaises(ApiError):
                self.identity(self.request({**self.headers, name: value}), {'lowcode_proof_verified': True})

    def test_untrusted_origin_without_proof_is_rejected(self):
        with self.assertRaises(ApiError):
            self.guards['check_origin'](self.request({'origin': 'https://other.example',
                                                       'host': 'trusted.example'}), self.settings)

    def test_normal_identity_does_not_require_proof_marker(self):
        headers = {'origin': 'https://trusted.example', 'host': 'trusted.example'}
        self.guards['check_origin'](self.request(headers), self.settings)
        self.assertTrue(self.identity(self.request(headers), {'login_status': True})['login_status'])


class ProjectSettingsTests(unittest.TestCase):
    def settings(self, **env):
        with patch.dict(os.environ, {'LOWCODE_SECRET_KEY': 'test-only-' + '0' * 32, **env}, clear=True):
            return load_settings()

    def test_standalone_with_empty_or_missing_project_base(self):
        self.assertIsNone(self.settings().auth)
        self.assertIsNone(self.settings(LOWCODE_PROJECT_BASE_URL='').auth)
        self.assertEqual(self.settings().integration_name, 'LowCode')

    def test_fixed_project_auth_path_and_current_deployment_identifier(self):
        settings = self.settings(LOWCODE_AUTH_MODE='auto', LOWCODE_PROJECT_BASE_URL='http://project.test:9000/',
                                 LOWCODE_INTEGRATION_SLUG='existing-project')
        self.assertEqual(settings.auth.check_url, 'http://project.test:9000/system/lowcode/auth-check/')
        self.assertEqual(settings.integration_slug, 'existing-project')
        self.assertEqual(settings.integration_name, '低代码接入项目')

    def test_old_auth_configuration_cannot_fall_back_to_standalone(self):
        for config in (
            {'CSM_BACKEND_BASE_URL': 'https://old.test'},
            {'LOWCODE_AUTH_CHECK_URL': ''},
            {'LOWCODE_CONFIG_FILE': 'old.json'},
            {'LOWCODE_AUTH_MODE': 'external'},
            {'LOWCODE_AUTH_MODE': 'csm'},
            {'LOWCODE_AUTH_MODE': 'standalone'},
        ):
            with self.subTest(config=config), self.assertRaisesRegex(ValueError, 'LOWCODE_PROJECT_BASE_URL'):
                self.settings(**config)

    def test_invalid_project_base_is_rejected(self):
        for value in (' ', 'fred.test', 'ftp://fred.test', 'http://fred.test:', 'http://fred.test:0',
                      'http://fred.test/path', 'http://fred.test?', 'http://fred.test#',
                      'http://user:password@fred.test', 'http://@fred.test'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'LOWCODE_PROJECT_BASE_URL'):
                self.settings(LOWCODE_PROJECT_BASE_URL=value)

    def test_openapi_only_exposes_current_auth_contract(self):
        local = build_openapi(SimpleNamespace(state=SimpleNamespace(settings=self.settings())))
        connected_settings = self.settings(LOWCODE_PROJECT_BASE_URL='https://project.test')
        connected = build_openapi(SimpleNamespace(state=SimpleNamespace(settings=connected_settings)))
        self.assertEqual(set(local['components']['securitySchemes']), {'localBasic', 'csrfHeader'})
        self.assertEqual(set(connected['components']['securitySchemes']), {'hostCookie', 'csrfHeader'})
        self.assertEqual(connected['components']['securitySchemes']['hostCookie']['name'], 'Cookie')
        self.assertNotIn('/api/v1/auth/token', connected['paths'])

    def test_nginx_configuration_cannot_disagree_with_project_mode(self):
        with self.assertRaisesRegex(ValueError, 'Nginx'):
            self.settings(LOWCODE_PROJECT_BASE_URL='http://project.test', LOWCODE_NGINX_CONF='lowcode.conf')


if __name__ == '__main__':
    unittest.main()
