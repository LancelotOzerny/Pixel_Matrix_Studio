"""Offline contract tests for the official ChatGPT plan OAuth and Responses route."""
import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen
from urllib.error import HTTPError
import unittest
from unittest.mock import MagicMock, patch

from pixel_studio.ai.chatgpt_auth import (ChatGPTAuth, LoopbackCallback, OAuthError, PLAN_SCOPE, RESOURCE,
                                         ISSUER, SCOPES, _verify_identity)
from pixel_studio.ai.chatgpt_provider import ChatGPTPlanProvider, ChatGPTPlanSession, _events
from pixel_studio.ai.client import AgentError, editor_tools
from pixel_studio.ai.providers import create_provider, create_session
from test_ai_agent import pixel_draft

# Public, disposable signed fixture; not a valid account token.
JWK = {'kty': 'RSA', 'kid': 'fixture', 'alg': 'RS256', 'use': 'sig', 'n': 'vgElKa64b355E0b9kCXGmTuNwbFKCom4CM0AtTr-pzcCJUme_B80kcU4TUkD8Wwe08r2YfAI18U2MAJIyzE0DlxSCuaBjD_naOdakQCt3Eo3A_H-CUjyLpe2Q6gSIxUBrRgUFgrj-UlmPS0C8Npu2D_lP9m96-jvSPBnMrtUCqvkcqidXUnrUm53GgHnhTOOsCZjxXWBuybab7hDgFedGq1gG7_wgxJwAkpVH5tY5bpxVUP0bTcCsqOAo5sjtblEkjlKcqVOKJUuoWfl9NuJFCL0RztOhp-Fz6DsPDKohvm19L_okcROMIajVkQnJtYcf5uZeLO0VeYfKMHVduhnsw', 'e': 'AQAB'}
SIGNED_FIXTURE = 'eyJhbGciOiJSUzI1NiIsImtpZCI6ImZpeHR1cmUifQ.eyJpc3MiOiJodHRwczovL2F1dGgub3BlbmFpLmNvbSIsInN1YiI6ImZpeHR1cmUtdXNlciIsImF1ZCI6Im9haWFwcF9maXh0dXJlIiwiZXhwIjo0MTAyNDQ0ODAwLCJub25jZSI6ImZpeHR1cmUtbm9uY2UiLCJlbWFpbCI6ImZpeHR1cmVAZXhhbXBsZS50ZXN0In0.LcjFcB-We29lh5n2aJE0YPGY263qcefi-_9bp2Qd6Vxai5lvCGd7WZWd75AUjs6NbhvuGBdDpsI95LTe2oGsF7arw-NgNCX-s2NsNjtlO2mgcSO1DLIclxUyGcnaXoRma-_dQMorZVZxW4MXcvIYr0Pl8ahgs97kqT36g8Vy2D96g2kZLfLf5T1IZs2VVzj5u56uK5yZu_yB7TcEP2LvwBiEU2NESmhG8z0M93PylGaTl6YC4POZ8cNd4NQdRGPD9khbwFNtOUyuSy5b2qRLa8UGH5YowNn_piFvC1T4C9QZ5mPZ0DQzbgKyHuQQvrXaRkrF7QcWdb4NYHviqTS4HQ'


def token_response(scope=SCOPES, access='access-fixture', refresh='refresh-fixture'):
    return {'access_token': access, 'refresh_token': refresh, 'id_token': 'fixture-id-token',
            'token_type': 'Bearer', 'expires_in': 3600, 'scope': scope}


class AuthTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.auth = ChatGPTAuth(Path(temporary.name) / 'settings.json')
        self.auth.persistent = False  # Never read or modify the test runner's keychain.

    def test_signature_and_identity_validation(self):
        def discovery(url):
            return {'keys': [JWK]} if url.endswith('jwks.json') else {
                'issuer': ISSUER, 'jwks_uri': ISSUER + '/.well-known/jwks.json'}
        with patch('pixel_studio.ai.chatgpt_auth._oauth_json', side_effect=discovery):
            identity = _verify_identity(SIGNED_FIXTURE, 'oaiapp_fixture', 'fixture-nonce')
            self.assertEqual(identity['sub'], 'fixture-user')
            for token, audience, nonce in [
                (SIGNED_FIXTURE, 'oaiapp_other', 'fixture-nonce'),
                (SIGNED_FIXTURE, 'oaiapp_fixture', 'wrong-nonce'),
                (SIGNED_FIXTURE.rsplit('.', 1)[0] + '.' + 'A' * 342, 'oaiapp_fixture', 'fixture-nonce'),
                ('eyJhbGciOiJub25lIiwia2lkIjoiZml4dHVyZSJ9.' + SIGNED_FIXTURE.split('.')[1] + '.AA',
                 'oaiapp_fixture', 'fixture-nonce'),
            ]:
                with self.subTest(token=token[:20], audience=audience, nonce=nonce), self.assertRaises(AgentError):
                    _verify_identity(token, audience, nonce)
            with patch('pixel_studio.ai.chatgpt_auth.time.time', return_value=4102444801), self.assertRaises(AgentError):
                _verify_identity(SIGNED_FIXTURE, 'oaiapp_fixture', 'fixture-nonce')

    def test_browser_registration_pkce_permission_and_host_reuse(self):
        callback = MagicMock(uri='http://127.0.0.1:12345/auth/callback')
        callback.wait.return_value = {'code': 'code-fixture', 'client_id': 'oaiapp_fixture'}
        with patch('pixel_studio.ai.chatgpt_auth.LoopbackCallback', return_value=callback), \
             patch('pixel_studio.ai.chatgpt_auth.webbrowser.open', return_value=True) as browser, \
             patch('pixel_studio.ai.chatgpt_auth._oauth_json', return_value=token_response()) as exchange, \
             patch('pixel_studio.ai.chatgpt_auth._verify_identity',
                   return_value={'sub': 'subject-fixture', 'email': 'fixture@example.test'}) as verify:
            result = self.auth.sign_in(Event())
            params = parse_qs(urlsplit(browser.call_args.args[0]).query)
            body = exchange.call_args.args[1]
            self.assertEqual(params['client_id'], ['dynamic_agent_client'])
            self.assertEqual(params['agent_name_hint'], ['Pixel Matrix Studio'])
            self.assertEqual(params['redirect_uri'], [callback.uri])
            self.assertEqual(body['redirect_uri'], callback.uri)
            self.assertEqual(body['client_id'], 'oaiapp_fixture')
            self.assertEqual(body['resource'], RESOURCE)
            import hashlib
            self.assertEqual(params['code_challenge'], [
                base64.urlsafe_b64encode(hashlib.sha256(body['code_verifier'].encode()).digest()).decode().rstrip('=')])
            verify.assert_called_once_with('fixture-id-token', 'oaiapp_fixture', params['nonce'][0])
            self.assertTrue(result['plan'])
            self.assertTrue(result['welcome'])
            self.assertEqual(self.auth.access_token('oaiapp_fixture'), 'access-fixture')
            info = self.auth.info()
            self.assertTrue(info['profiles'][0]['plan'])
            self.assertNotIn('access_token', info['profiles'][0])
            result = self.auth.sign_in(Event(), 'oaiapp_fixture')
            second = parse_qs(urlsplit(browser.call_args.args[0]).query)
            self.assertEqual(second['client_id'], ['oaiapp_fixture'])
            self.assertEqual(second['ext_agent_host_id'], params['ext_agent_host_id'])
            self.assertNotEqual(second['state'], params['state'])
            self.assertNotIn('agent_name_hint', second)
            self.assertFalse(result['welcome'])

    def test_declined_plan_never_uses_access_token(self):
        self.auth._state['profiles']['oaiapp_fixture'] = {
            'scope': 'openid email', 'access_token': 'identity-only', 'expires_at': time.time() + 1000}
        with self.assertRaisesRegex(AgentError, 'разрешение'):
            self.auth.access_token('oaiapp_fixture')

    def test_refresh_rotates_credentials_and_revocation_clears_tokens(self):
        self.auth._state['profiles']['oaiapp_fixture'] = {
            'subject': 'fixture', 'email': 'fixture@example.test', 'scope': SCOPES,
            'access_token': 'expired', 'refresh_token': 'previous-refresh', 'expires_at': 0}
        with patch('pixel_studio.ai.chatgpt_auth._oauth_json',
                   return_value=token_response(access='new-access', refresh='new-refresh')) as exchange:
            self.assertEqual(self.auth.access_token('oaiapp_fixture'), 'new-access')
            body = exchange.call_args.args[1]
            self.assertEqual(body['client_id'], 'oaiapp_fixture')
            self.assertEqual(body['refresh_token'], 'previous-refresh')
            self.assertNotIn('scope', body)
            self.assertEqual(self.auth.access_token('oaiapp_fixture'), 'new-access')
            exchange.assert_called_once()
        with patch('pixel_studio.ai.chatgpt_auth._discovery',
                   return_value={'revocation_endpoint': ISSUER + '/revoke'}), \
             patch('pixel_studio.ai.chatgpt_auth._oauth_json', return_value={}) as revoke:
            self.assertTrue(self.auth.sign_out('oaiapp_fixture'))
            self.assertEqual(revoke.call_args.args[1]['token'], 'new-refresh')
        profile = self.auth._state['profiles']['oaiapp_fixture']
        self.assertNotIn('access_token', profile)
        self.assertEqual(profile['subject'], 'fixture')

    def test_protected_storage_keeps_registrations_separate_and_reloads_rotated_tokens(self):
        class Vault:
            available = True
            raw = ''

            def load(self, **_kwargs):
                return self.raw

            def save(self, raw):
                self.raw = raw

        vault = Vault()
        self.auth.vault = vault
        self.auth.persistent = True
        with self.auth._transaction():
            self.auth._state['profiles'] = {
                'oaiapp_first': {'subject': 'first', 'scope': SCOPES,
                                 'access_token': 'first-token', 'expires_at': time.time() + 1800},
                'oaiapp_second': {'subject': 'second', 'scope': SCOPES,
                                  'access_token': 'second-token', 'expires_at': time.time() + 1800},
            }
            self.auth._state['active'] = 'oaiapp_first'
            self.auth._save()
        second = ChatGPTAuth(self.auth.host_path.with_name('settings.json'))
        second.vault = vault
        second.persistent = True
        second.select('oaiapp_second')
        self.assertEqual(self.auth.active_id(), 'oaiapp_second')
        self.assertEqual(second.access_token('oaiapp_first'), 'first-token')
        self.assertEqual(second.access_token('oaiapp_second'), 'second-token')
        self.assertFalse(any('first-token' in path.read_text(errors='ignore')
                             for path in self.auth.host_path.parent.iterdir() if path.is_file()))

    def test_nonterminal_refresh_failure_preserves_credentials(self):
        self.auth._state['profiles']['oaiapp_fixture'] = {
            'subject': 'fixture', 'scope': SCOPES, 'access_token': 'expired',
            'refresh_token': 'old', 'expires_at': 0}
        with patch('pixel_studio.ai.chatgpt_auth._oauth_json', side_effect=OAuthError('offline', status=503)):
            with self.assertRaises(OAuthError):
                self.auth.access_token('oaiapp_fixture')
        self.assertEqual(self.auth._state['profiles']['oaiapp_fixture']['refresh_token'], 'old')

    def test_terminal_refresh_clears_token_but_keeps_registration(self):
        self.auth._state['profiles']['oaiapp_fixture'] = {
            'subject': 'fixture', 'scope': SCOPES, 'access_token': 'expired',
            'refresh_token': 'old', 'expires_at': 0}
        with patch('pixel_studio.ai.chatgpt_auth._oauth_json', side_effect=OAuthError('expired', 'invalid_grant', 400)):
            with self.assertRaisesRegex(AgentError, 'истёк'):
                self.auth.access_token('oaiapp_fixture')
        self.assertNotIn('refresh_token', self.auth._state['profiles']['oaiapp_fixture'])

    def test_wrong_callback_state_is_rejected(self):
        listener = LoopbackCallback('test-state')
        cancel = Event()
        worker = Thread(target=listener.wait, args=(cancel,), daemon=True)
        worker.start()
        try:
            with self.assertRaises(HTTPError) as error:
                urlopen(listener.uri + '?code=fixture&state=wrong', timeout=2)
            self.assertEqual(error.exception.code, 400)
            with urlopen(listener.uri + '?code=fixture&state=test-state&client_id=oaiapp_fixture', timeout=2) as response:
                self.assertEqual(response.status, 200)
            worker.join(2)
            self.assertEqual(listener.result['code'], 'fixture')
        finally:
            cancel.set()
            worker.join(2)
            listener.close()


def stream_response(output, status='completed'):
    event = {'type': 'response.' + status, 'response': {'status': status, 'output': output}}
    return sse(event)


def sse(*events):
    stream = BytesIO(b''.join(('data: ' + json.dumps(event) + '\n\n').encode() for event in events))
    stream.headers = {'x-request-id': 'req_fixture'}
    return stream


class PlanProviderTests(unittest.TestCase):
    def setUp(self):
        self.auth = MagicMock()
        self.auth.active_id.return_value = 'oaiapp_fixture'
        self.auth.access_token.return_value = 'access-fixture'

    def test_catalog_uses_account_specific_slugs_and_visibility(self):
        provider = ChatGPTPlanProvider(self.auth, 'auto')
        data = BytesIO(json.dumps({'models': [
            {'slug': 'gpt-test', 'display_name': 'Test', 'visibility': 'list'},
            {'slug': 'hidden', 'display_name': 'Hidden', 'visibility': 'hide'},
        ]}).encode())
        with patch.object(provider, '_open', return_value=data) as opened:
            self.assertEqual(provider.model_catalog(), {'gpt-test': 'Test'})
        opened.assert_called_once_with('/models', 'access-fixture', 15)

    def test_streamed_json_tools_and_actual_preview(self):
        original, draft = pixel_draft()
        provider = create_provider('ChatGPT', 'auto', chatgpt_auth=self.auth)
        session = create_session(provider, 12)
        self.assertIsInstance(session, ChatGPTPlanSession)
        calls = [
            {'type': 'function_call', 'namespace': 'pixel_studio', 'name': 'set_pixels',
             'call_id': 'c1', 'arguments': json.dumps({'origin': [0, 0], 'palette': {'r': '#ff0000'}, 'rows': ['r']})},
            {'type': 'function_call', 'namespace': 'pixel_studio', 'name': 'create_screenshot',
             'call_id': 'c2', 'arguments': '{}'},
            {'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': 'Готово'}]},
        ]
        payloads = []
        seen = []

        def opened(path, token, timeout, payload):
            self.assertEqual(path, '/responses')
            self.assertEqual(token, 'access-fixture')
            # Keep each request snapshot; AgentSession appends to its input list.
            payloads.append(json.loads(json.dumps(payload)))
            return stream_response([calls[len(payloads) - 1]])

        with patch.object(provider, 'model_catalog', return_value={'gpt-test': 'Test'}), \
             patch.object(provider, '_open', side_effect=opened):
            result = session.run(draft, [], 'Рисуй', [], '', '', Event(), lambda _: None, seen.append)
        self.assertEqual(result, 'Готово')
        self.assertEqual(original.pixels, ('....',) * 3)
        self.assertEqual(draft.document.to_image().getpixel((0, 0)), (255, 0, 0, 255))
        self.assertEqual(len(seen), 1)
        self.assertEqual(payloads[0]['model'], 'gpt-test')
        self.assertEqual(payloads[0]['tools'][0]['type'], 'namespace')
        self.assertFalse(payloads[0]['store'])
        self.assertTrue(payloads[0]['stream'])
        self.assertNotIn('max_output_tokens', payloads[0])
        self.assertNotIn('previous_response_id', payloads[0])
        last_tool = payloads[-1]['input'][-1]
        self.assertEqual(last_tool['call_id'], 'c2')
        self.assertEqual(last_tool['output'][1]['type'], 'input_image')
        self.assertTrue(last_tool['output'][1]['image_url'].startswith('data:image/png;base64,'))
        self.assertEqual(draft.reviewed_revision, draft.revision)

    def test_stream_requires_completion_and_reports_plan_limit(self):
        provider = ChatGPTPlanProvider(self.auth, 'gpt-test')
        _, draft = pixel_draft()
        provider.resolved_model = 'gpt-test'
        for stream, expected in [
            (sse({'type': 'response.output_text.delta', 'delta': 'partial'}), 'без подтверждения'),
            (sse({'type': 'response.failed', 'response': {'error': {
                'code': 'subscription_sharing_usage_limit_exceeded'}}}), 'лимит подписки'),
            (stream_response([{'type': 'function_call', 'namespace': 'other'}]), 'пространство инструментов'),
        ]:
            with patch.object(provider, '_open', return_value=stream), self.assertRaisesRegex(AgentError, expected):
                provider.request([], 'rules', editor_tools(draft), 10)

    def test_stream_events_multiple_data_lines_and_comments(self):
        stream = BytesIO(b': heartbeat\r\ndata: {"type":\r\ndata: "response.completed"}\r\n\r\n')
        self.assertEqual(list(_events(stream)), [{'type': 'response.completed'}])


if __name__ == '__main__':
    unittest.main()
