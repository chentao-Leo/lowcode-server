"""隔离验证宿主证明的信任边界，不连接真实 CSM 或数据库。"""
import ast
import asyncio
import __future__
from collections.abc import Mapping, Sequence
import hashlib
from http.cookies import CookieError, SimpleCookie
import json
import os
import re
import secrets
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from unittest.mock import patch

from lowcode_api.openapi import _openapi_template, build_openapi
from lowcode_api.settings import COOKIE_NAME, origin, load_settings


class ApiError(Exception):
    def __init__(self, code="", message="", status_code=400, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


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

    def test_allow_public_releases_matches_allow_public(self):
        enabled = self.settings(LOWCODE_PROJECT_BASE_URL='https://project.test',
                                LOWCODE_ALLOW_PUBLIC_RELEASES='true')
        self.assertTrue(enabled.allow_public_releases)
        self.assertTrue(enabled.allow_public)
        disabled = self.settings(LOWCODE_PROJECT_BASE_URL='https://project.test',
                                 LOWCODE_ALLOW_PUBLIC_RELEASES='false')
        self.assertFalse(disabled.allow_public_releases)
        self.assertFalse(disabled.allow_public)
        standalone = self.settings(LOWCODE_ALLOW_PUBLIC_RELEASES='true')
        self.assertFalse(standalone.allow_public_releases)
        self.assertFalse(standalone.allow_public)

    def test_openapi_public_runtime_security_and_cache(self):
        _openapi_template.cache_clear()
        s = self.settings(LOWCODE_PROJECT_BASE_URL='https://project.test', LOWCODE_ALLOW_PUBLIC_RELEASES='true')
        doc1 = build_openapi(SimpleNamespace(state=SimpleNamespace(settings=s)))
        doc2 = build_openapi(SimpleNamespace(state=SimpleNamespace(settings=s)))
        self.assertEqual(doc1['paths']['/api/v1/runtime/releases/{releaseId}']['get']['security'],
                         [{'hostCookie': []}, {}])
        self.assertGreaterEqual(_openapi_template.cache_info().hits, 1)
        doc1['info']['title'] = 'mutated'
        self.assertNotEqual(doc2['info']['title'], 'mutated')


class FakeHeaders:
    def __init__(self, items):
        self._items = [(k.lower(), v) for k, v in items]

    def get(self, key, default=None):
        key = key.lower()
        for k, v in self._items:
            if k == key:
                return v
        return default

    def getlist(self, key):
        key = key.lower()
        return [v for k, v in self._items if k == key]

    def get_list(self, key):
        return self.getlist(key)


def load_auth_functions(*names):
    source = (Path(__file__).resolve().parents[1] / 'lowcode_api' / 'auth.py').read_text(encoding='utf-8')
    tree = ast.parse(source)
    selected = set(names)
    nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in selected]
    namespace = {
        'Request': Request, 'Settings': Settings, 'ApiError': ApiError, 'urlsplit': urlsplit,
        'origin': origin, 'SAFE_METHODS': frozenset(('GET', 'HEAD', 'OPTIONS')),
        'COOKIE_NAME': COOKIE_NAME, 'SimpleCookie': SimpleCookie, 'CookieError': CookieError,
        'Mapping': Mapping, 'Sequence': Sequence, 'hashlib': hashlib, 're': re, 'secrets': secrets,
        'httpx': SimpleNamespace(Headers=FakeHeaders),
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), 'auth.py', 'exec',
                 flags=__future__.annotations.compiler_flag), namespace)
    return namespace


class CookieAndCsrfTests(unittest.TestCase):
    def setUp(self):
        self.auth = load_auth_functions(
            'has_csm_session_proof', 'same_request_host', 'check_origin',
            'binding_cookie_name', 'request_cookies', 'cookie_header',
            'browser_hostname', 'renewal_domain_matches', 'keep_renewals',
            'browser_csrf_binding',
        )
        self.settings = SimpleNamespace(
            integration_slug='proj', trusted_origins=(), auth=SimpleNamespace(check_url='http://host/auth'),
        )

    def make_request(self, headers, method='GET', scheme='http', netloc='app.example'):
        hdrs = FakeHeaders(headers) if isinstance(headers, list) else FakeHeaders(list(headers.items()))
        return SimpleNamespace(
            headers=hdrs, method=method,
            url=SimpleNamespace(scheme=scheme, netloc=netloc, hostname=netloc.split(':')[0]),
            state=SimpleNamespace(browser_csrf_cookie='', renewal_headers=[]),
        )

    def test_duplicate_and_special_char_cookies_are_forwarded(self):
        binding_name = self.auth['binding_cookie_name'](self.settings)
        binding_val = 'a' * 64
        cookie_str = (
            f'session=sub_val; session=root_val; _ga=GA1.2.1.2; '
            f'prefs={{"a":1}}; msg="hello world"; weird=foo\\bar; '
            f'{binding_name}={binding_val}; lowcode_csrf_other=ignored'
        )
        req = self.make_request([('cookie', cookie_str)])
        parsed = self.auth['request_cookies'](req, self.settings)
        self.assertEqual(req.state.browser_csrf_cookie, binding_val)
        self.assertEqual(parsed, [
            ('session', 'sub_val'),
            ('session', 'root_val'),
            ('_ga', 'GA1.2.1.2'),
            ('prefs', '{"a":1}'),
            ('msg', '"hello world"'),
            ('weird', 'foo\\bar'),
        ])
        forwarded = self.auth['cookie_header'](parsed)
        self.assertIn('session=sub_val; session=root_val', forwarded)
        self.assertIn('prefs={"a":1}', forwarded)
        self.auth['keep_renewals'](req, FakeHeaders([('set-cookie', 'session=renewed; Path=/')]), self.settings, parsed)
        self.assertEqual(len(req.state.renewal_headers), 1)
        self.assertIn('session=renewed', req.state.renewal_headers[0])

    def test_invalid_cookie_name_or_control_chars_rejected(self):
        for bad in ('session=abc\r\nEvil: 1', 'bad name=1', '=noname', 'noequals'):
            with self.subTest(bad=bad):
                with self.assertRaises(ApiError) as ctx:
                    self.auth['request_cookies'](self.make_request([('cookie', bad)]), self.settings)
                self.assertEqual(ctx.exception.status_code, 401)
                self.assertEqual(ctx.exception.code, 'UNAUTHENTICATED')

    def test_duplicate_binding_cookie_is_rejected(self):
        binding_name = self.auth['binding_cookie_name'](self.settings)
        val = 'b' * 64
        raw = f'session=ok; {binding_name}={val}; {binding_name}={val}'
        with self.assertRaises(ApiError) as ctx:
            self.auth['request_cookies'](self.make_request([('cookie', raw)]), self.settings)
        self.assertEqual(ctx.exception.status_code, 401)

    def test_csrf_cookie_secure_flag_with_empty_trusted_origins_over_http(self):
        req = self.make_request({}, method='GET', scheme='http')
        self.auth['browser_csrf_binding'](req, self.settings)
        set_cookie = req.state.renewal_headers[0]
        self.assertNotIn('Secure', set_cookie)

        req_xfp_http = self.make_request({'x-forwarded-proto': 'http'}, method='GET', scheme='http')
        https_settings = SimpleNamespace(integration_slug='proj', trusted_origins=('https://trusted.example',))
        self.auth['browser_csrf_binding'](req_xfp_http, https_settings)
        self.assertNotIn('Secure', req_xfp_http.state.renewal_headers[0])

        req_https = self.make_request({'origin': 'https://app.example'}, method='GET', scheme='https')
        self.auth['browser_csrf_binding'](req_https, self.settings)
        self.assertIn('Secure', req_https.state.renewal_headers[0])

        req_trusted_https = self.make_request({}, method='GET', scheme='http')
        self.auth['browser_csrf_binding'](req_trusted_https, https_settings)
        self.assertIn('Secure', req_trusted_https.state.renewal_headers[0])

    def test_check_origin_sec_fetch_site_policies(self):
        trusted_settings = SimpleNamespace(
            trusted_origins=('https://portal.example',),
            auth=SimpleNamespace(check_url='http://host/auth'),
        )
        # Direct GET navigation (Sec-Fetch-Site: none) allowed.
        self.auth['check_origin'](
            self.make_request({'host': 'lowcode.example', 'sec-fetch-site': 'none'}, method='GET'),
            trusted_settings,
        )
        # Cross-site safe GET navigation allowed.
        self.auth['check_origin'](
            self.make_request({'host': 'lowcode.example', 'sec-fetch-site': 'cross-site',
                               'sec-fetch-mode': 'navigate', 'sec-fetch-dest': 'document'}, method='GET'),
            trusted_settings,
        )
        # Trusted origin POST with Sec-Fetch-Site: cross-site allowed.
        self.auth['check_origin'](
            self.make_request({'host': 'lowcode.example', 'origin': 'https://portal.example',
                               'sec-fetch-site': 'cross-site'}, method='POST'),
            trusted_settings,
        )
        # Proof-carrying cross-site POST allowed by check_origin (verified later by host_identity).
        self.auth['check_origin'](
            self.make_request({'host': 'lowcode.example', 'origin': 'https://other.example',
                               'sec-fetch-site': 'cross-site',
                               'x-lowcode-csm-proof': 'p', 'x-lowcode-request-method': 'POST',
                               'x-lowcode-request-path': '/api/v1/screens'}, method='POST'),
            trusted_settings,
        )
        # Untrusted cross-site POST rejected.
        with self.assertRaises(ApiError):
            self.auth['check_origin'](
                self.make_request({'host': 'lowcode.example', 'origin': 'https://evil.example',
                                   'sec-fetch-site': 'cross-site'}, method='POST'),
                trusted_settings,
            )
        # Cross-site non-navigation GET without trusted origin rejected.
        with self.assertRaises(ApiError):
            self.auth['check_origin'](
                self.make_request({'host': 'lowcode.example', 'sec-fetch-site': 'cross-site',
                                   'sec-fetch-mode': 'no-cors'}, method='GET'),
                trusted_settings,
            )


class ValidationAndBoundaryTests(unittest.TestCase):
    def test_renderer_version_rejects_traversal_and_double_slash(self):
        source = (Path(__file__).resolve().parents[1] / 'lowcode_api' / 'validation.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        release_cls = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == 'ReleaseInput'
        )
        validator = next(
            node for node in release_cls.body
            if isinstance(node, ast.FunctionDef) and node.name == 'validate_renderer_version'
        )
        ns = {}
        func_node = ast.FunctionDef(
            name=validator.name, args=validator.args, body=validator.body,
            decorator_list=[], returns=validator.returns,
        )
        ast.fix_missing_locations(func_node)
        exec(compile(ast.Module(body=[func_node], type_ignores=[]), 'validation.py', 'exec'), ns)
        fn = ns['validate_renderer_version']
        self.assertEqual(fn(None, '1.0.0'), '1.0.0')
        self.assertEqual(fn(None, 'v1/runtime-2.0_beta'), 'v1/runtime-2.0_beta')
        for bad in ('1.0/../2.0', '../1.0', 'v1//v2', 'a..b'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                fn(None, bad)

    def test_strict_int_and_query_revision_models(self):
        source = (Path(__file__).resolve().parents[1] / 'lowcode_api' / 'validation.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        annotations = {}
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                for stmt in node.body:
                    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id == 'expectedRevision':
                        annotations[node.name] = ast.unparse(stmt.annotation)
        for cls_name in ('ScreenMetadataInput', 'DraftInput', 'VersionInput', 'RevisionInput', 'MembersInput', 'ComponentVersionInput'):
            self.assertEqual(annotations[cls_name], 'StrictInt')
        self.assertEqual(annotations['QueryRevisionInput'], 'int')

    def test_backup_sqlite_atomic_and_cleans_up_on_failure(self):
        source = (Path(__file__).resolve().parents[1] / 'lowcode_api' / 'database.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        fn_node = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'backup_sqlite')
        ns = {'Path': Path, 'sqlite3': sqlite3, 'tempfile': tempfile, 'os': os}
        exec(compile(ast.Module(body=[fn_node], type_ignores=[]), 'database.py', 'exec'), ns)
        backup_sqlite = ns['backup_sqlite']

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            src = tmp_dir / 'source.sqlite3'
            conn = sqlite3.connect(src)
            conn.execute('CREATE TABLE t (id INTEGER PRIMARY KEY)')
            conn.execute('INSERT INTO t VALUES (1)')
            conn.commit()
            conn.close()

            dst = tmp_dir / 'out' / 'backup.sqlite3'
            result = backup_sqlite(src, dst)
            self.assertEqual(result, dst.resolve())
            self.assertTrue(dst.is_file())
            self.assertEqual([p.name for p in dst.parent.iterdir()], ['backup.sqlite3'])

            # Simulate integrity_check failure -> target must not exist and no .tmp left behind.
            bad_dst = tmp_dir / 'out' / 'failed.sqlite3'

            class BadCursor:
                def fetchone(self):
                    return ('corrupt',)

            class FailingIntegrityConnection(sqlite3.Connection):
                def execute(self, sql, *args, **kwargs):
                    if 'integrity_check' in sql:
                        return BadCursor()
                    return super().execute(sql, *args, **kwargs)

            real_connect = sqlite3.connect

            class FakeSqlite3:
                @staticmethod
                def connect(target, *args, **kwargs):
                    if isinstance(target, Path):
                        return real_connect(target, *args, factory=FailingIntegrityConnection, **kwargs)
                    return real_connect(target, *args, **kwargs)

            ns['sqlite3'] = FakeSqlite3
            with self.assertRaisesRegex(RuntimeError, '备份完整性检查失败'):
                backup_sqlite(src, bad_dst)
            self.assertFalse(bad_dst.exists())
            self.assertEqual([p.name for p in bad_dst.parent.iterdir()], ['backup.sqlite3'])

    def test_business_home_permissions_and_soft_deleted_cleanup(self):
        source = (Path(__file__).resolve().parents[1] / 'lowcode_api' / 'business.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        # Verify home_set requires PUBLISH and home_clear queries without deleted_at filter.
        home_set_src = ast.get_source_segment(source, next(
            n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'home_set'))
        home_clear_src = ast.get_source_segment(source, next(
            n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'home_clear'))
        self.assertIn('PUBLISH', home_set_src)
        self.assertNotIn('WRITE', home_set_src)
        self.assertIn('require_scope(user, PUBLISH)', home_clear_src)
        self.assertNotIn('deleted_at.is_(None)', home_clear_src)

        get_principal_src = ast.get_source_segment(source, next(
            n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'get_principal'))
        self.assertIn('INTEGRATION_UNAVAILABLE', get_principal_src)
        self.assertIn('503', get_principal_src)

        comp_disable_src = ast.get_source_segment(source, next(
            n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'component_disable'))
        self.assertIn('LibraryComponent.revision + 1', comp_disable_src)

        versions_get_src = ast.get_source_segment(source, next(
            n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'versions_get'))
        self.assertIn('defer(ScreenVersion.tree)', versions_get_src)

        comp_ver_get_src = ast.get_source_segment(source, next(
            n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'component_version_get'))
        self.assertIn('number < 1', comp_ver_get_src)

    def test_app_request_context_headers_and_vary_dedup(self):
        app_src = (Path(__file__).resolve().parents[1] / 'lowcode_api' / 'app.py').read_text(encoding='utf-8')
        err_src = (Path(__file__).resolve().parents[1] / 'lowcode_api' / 'errors.py').read_text(encoding='utf-8')
        app_tree = ast.parse(app_src)
        err_tree = ast.parse(err_src)
        rc_node = next(n for n in app_tree.body if isinstance(n, ast.ClassDef) and n.name == 'RequestContext')
        wsh_node = next(n for n in err_tree.body if isinstance(n, ast.FunctionDef) and n.name == 'with_security_headers')

        class FakeResponse:
            def __init__(self, code, message, status):
                self.status = status
                self.code = code
                self.headers = {'Cache-Control': 'no-store'}

            async def __call__(self, scope, receive, send):
                await send({'type': 'http.response.start', 'status': self.status,
                            'headers': [(k.lower().encode(), v.encode()) for k, v in self.headers.items()]})
                await send({'type': 'http.response.body', 'body': b'{}'})

        def make_request(scope):
            hdrs = FakeHeaders([(k.decode('latin-1'), v.decode('latin-1')) for k, v in scope.get('headers', [])])
            return SimpleNamespace(
                method=scope.get('method', 'POST'),
                headers=hdrs,
                state=SimpleNamespace(**scope.get('state', {})),
                app=SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(max_schema_bytes=10))),
            )

        ns = {
            'secrets': secrets,
            'Request': make_request,
            'failure': lambda req, code, msg, status: FakeResponse(code, msg, status),
        }
        exec(compile(ast.Module(body=[wsh_node, rc_node], type_ignores=[]), 'app.py', 'exec'), ns)
        RequestContext = ns['RequestContext']

        async def downstream(scope, receive, send):
            await send({'type': 'http.response.start', 'status': 200,
                        'headers': [(b'vary', b'Accept-Encoding, Cookie'), (b'vary', b'cookie')]})
            await send({'type': 'http.response.body', 'body': b'ok'})

        mw = RequestContext(downstream)

        async def run_req(scope, chunks):
            sent = []
            idx = 0

            async def receive():
                nonlocal idx
                msg = chunks[idx]
                idx += 1
                return msg

            async def send(msg):
                sent.append(msg)

            await mw(scope, receive, send)
            return sent

        # 413 early exit has security headers + X-Request-ID.
        sent_413 = asyncio.run(run_req({'type': 'http', 'method': 'POST', 'headers': []},
                                       [{'type': 'http.request', 'body': b'x' * 70000, 'more_body': False}]))
        hdrs_413 = {k.lower(): v for k, v in sent_413[0]['headers']}
        self.assertEqual(sent_413[0]['status'], 413)
        self.assertIn(b'x-request-id', hdrs_413)
        self.assertEqual(hdrs_413[b'x-content-type-options'], b'nosniff')
        self.assertEqual(hdrs_413[b'referrer-policy'], b'same-origin')
        self.assertEqual(hdrs_413[b'vary'], b'Cookie')

        # 415 early exit has security headers + X-Request-ID.
        sent_415 = asyncio.run(run_req({'type': 'http', 'method': 'POST',
                                        'headers': [(b'content-type', b'text/plain')]},
                                       [{'type': 'http.request', 'body': b'hi', 'more_body': False}]))
        hdrs_415 = {k.lower(): v for k, v in sent_415[0]['headers']}
        self.assertEqual(sent_415[0]['status'], 415)
        self.assertIn(b'x-request-id', hdrs_415)
        self.assertEqual(hdrs_415[b'x-content-type-options'], b'nosniff')
        self.assertEqual(hdrs_415[b'referrer-policy'], b'same-origin')
        self.assertEqual(hdrs_415[b'vary'], b'Cookie')

        # Vary: Cookie deduplication on normal response.
        sent_ok = asyncio.run(run_req({'type': 'http', 'method': 'GET', 'headers': []},
                                      [{'type': 'http.request', 'body': b'', 'more_body': False}]))
        vary_vals = [v.decode() for k, v in sent_ok[0]['headers'] if k.lower() == b'vary']
        self.assertEqual(vary_vals, ['Accept-Encoding, Cookie'])

    def test_standalone_local_user_transport_boundary(self):
        from lowcode_api.auth import authenticate, is_loopback_request
        from lowcode_api.errors import ApiError as RealApiError

        integration = SimpleNamespace(id='int-1', slug='project', name='LowCode', enabled=True, allow_admin=False)

        class FakeSession:
            def scalar(self, *_args, **_kwargs):
                return integration

        def make_req(scope, user='admin'):
            settings = SimpleNamespace(
                auth=None,
                integration_slug='project',
                trusted_origins=(),
                secret_key='k' * 64,
                csrf_ttl_seconds=3600,
            )
            headers = FakeHeaders([('host', '127.0.0.1:18080'), ('x-lowcode-local-user', user)])
            return SimpleNamespace(
                method='GET',
                headers=headers,
                scope=scope,
                url=SimpleNamespace(scheme='http', netloc='127.0.0.1:18080', hostname='127.0.0.1'),
                app=SimpleNamespace(state=SimpleNamespace(settings=settings)),
                state=SimpleNamespace(),
            )

        # Loopback IPv4 (127.0.0.1) and IPv6 (::1) are allowed.
        for loopback_scope in (
            {'client': ('127.0.0.1', 54321), 'server': ('127.0.0.1', 8000)},
            {'client': ('::1', 54321), 'server': ('::1', 8000)},
        ):
            with self.subTest(loopback_scope=loopback_scope):
                req = make_req(loopback_scope)
                self.assertTrue(is_loopback_request(req))
                principal = asyncio.run(authenticate(req, FakeSession()))
                self.assertEqual(principal.username, 'admin')

        # Non-loopback clients are rejected with 401.
        for non_loopback_scope in (
            {'client': ('10.0.0.2', 54321), 'server': ('127.0.0.1', 8000)},
            {'client': ('192.168.1.10', 54321), 'server': ('0.0.0.0', 8000)},
        ):
            with self.subTest(non_loopback_scope=non_loopback_scope), self.assertRaises(RealApiError) as ctx:
                req = make_req(non_loopback_scope)
                self.assertFalse(is_loopback_request(req))
                asyncio.run(authenticate(req, FakeSession()))
            self.assertEqual(ctx.exception.status_code, 401)
            self.assertEqual(ctx.exception.message, '请通过 LowCode Nginx 入口登录')

        # Legacy Unix socket scopes (client=None) are rejected with 401.
        for unix_scope in (
            {'client': None, 'server': ('/run/lowcode/api.sock', None)},
            {'client': None, 'server': None},
        ):
            with self.subTest(unix_scope=unix_scope), self.assertRaises(RealApiError) as ctx:
                req = make_req(unix_scope)
                self.assertFalse(is_loopback_request(req))
                asyncio.run(authenticate(req, FakeSession()))
            self.assertEqual(ctx.exception.status_code, 401)
            self.assertEqual(ctx.exception.message, '请通过 LowCode Nginx 入口登录')


if __name__ == '__main__':
    unittest.main()
