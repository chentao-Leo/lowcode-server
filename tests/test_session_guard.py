"""隔离验证宿主证明的信任边界，不连接真实 CSM 或数据库。"""
import ast
import asyncio
import __future__
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit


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
        'HOST_AUTH_RETRY_SECONDS': 2, 'HOST_AUTH_TRANSIENT_ERRORS': (),
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), 'auth.py', 'exec',
                 flags=__future__.annotations.compiler_flag), namespace)
    return namespace


class SessionGuardTests(unittest.TestCase):
    def setUp(self):
        self.guards = load_guards()
        self.settings = SimpleNamespace(trusted_origins=('https://trusted.example',),
                                        auth=SimpleNamespace(forward_all_cookies=True,
                                                             timeout_seconds=1, check_url='http://host/auth'))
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


if __name__ == '__main__':
    unittest.main()
