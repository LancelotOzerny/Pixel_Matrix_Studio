import io
import json
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen
from unittest.mock import Mock, patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from pixel_studio.chatgpt import ChatGPTClient, ChatGPTError, ISSUER, PLAN_SCOPE, RESOURCE
from pixel_studio.credentials import CredentialStore
from pixel_studio.generation import image_instructions


class ChatGPTTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.jwk = dict(json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.key.public_key())), kid="test")

    def setUp(self):
        self.store = Mock()
        self.store.load.return_value = {}
        self.client = ChatGPTClient(self.store)
        self.client._metadata = dict(
            issuer=ISSUER, authorization_endpoint=ISSUER + "/api/accounts/authorize",
            token_endpoint=ISSUER + "/api/accounts/oauth/token",
            jwks_uri=ISSUER + "/.well-known/jwks.json",
            revocation_endpoint=ISSUER + "/oauth/revoke")

    def token(self, **changes):
        claims = dict(iss=ISSUER, sub="subject", aud="oaiapp_test", iat=int(time.time()),
                      exp=int(time.time()) + 3600, nonce="nonce", email="test@example.com")
        claims.update(changes)
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "test"})

    def connect(self):
        profile = dict(client_id="oaiapp_test", subject="subject", email="test@example.com",
                       access_token="access", refresh_token="refresh", expires_at=time.time() + 3600,
                       scopes=[PLAN_SCOPE, "resource.invoke"])
        self.client.data["profiles"]["oaiapp_test"] = profile
        self.client.data["active"] = "oaiapp_test"

    def test_signature_identity_and_nonce_validation(self):
        with patch("pixel_studio.chatgpt._json_request", return_value={"keys": [self.jwk]}):
            self.assertEqual(self.client._identity(self.token(), "oaiapp_test", "nonce")["sub"], "subject")
            for token, audience, nonce in [(self.token(), "wrong", "nonce"),
                                           (self.token(), "oaiapp_test", "wrong"),
                                           (self.token(exp=1), "oaiapp_test", "nonce"),
                                           (self.token(iss="https://example.com"), "oaiapp_test", "nonce")]:
                with self.assertRaises(ChatGPTError):
                    self.client._identity(token, audience, nonce)
            forged = jwt.encode(dict(sub="subject"), "attacker-key" * 4, algorithm="HS256", headers={"kid": "test"})
            with self.assertRaises(ChatGPTError):
                self.client._identity(forged, "oaiapp_test", "nonce")

    def test_oauth_browser_callback_and_pkce(self):
        pending, threads, callback_errors = {}, [], []

        def browser(url):
            parameters = parse_qs(urlsplit(url).query)
            pending.update({key: values[0] for key, values in parameters.items()})
            self.assertEqual(pending["client_id"], "dynamic_agent_client")
            self.assertEqual(pending["code_challenge_method"], "S256")
            self.assertEqual(pending["agent_name_hint"], "Pixel Matrix Studio")

            def callback():
                try:
                    try:
                        urlopen(pending["redirect_uri"] + "?state=wrong&code=unused", timeout=5)
                    except HTTPError as exc:
                        self.assertEqual(exc.code, 400)
                        exc.close()
                    else:
                        self.fail("Callback accepted a mismatched state")
                    query = urlencode(dict(state=pending["state"], code="authorization-code", client_id="oaiapp_test"))
                    with urlopen(pending["redirect_uri"] + "?" + query, timeout=5) as response:
                        self.assertEqual(response.status, 200)
                except Exception as exc:
                    callback_errors.append(exc)
            thread = Thread(target=callback)
            thread.start()
            threads.append(thread)
            return True

        def request(url, **kwargs):
            if url == self.client._metadata["jwks_uri"]:
                return {"keys": [self.jwk]}
            form = kwargs["form"]
            self.assertEqual(form["client_id"], "oaiapp_test")
            self.assertEqual(form["redirect_uri"], pending["redirect_uri"])
            self.assertEqual(form["resource"], RESOURCE)
            import base64
            import hashlib
            self.assertEqual(base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode(),
                             pending["code_challenge"])
            return dict(access_token="access", refresh_token="refresh", id_token=self.token(nonce=pending["nonce"]),
                        token_type="Bearer", scope=PLAN_SCOPE + " resource.invoke", expires_in=3600)

        with patch("pixel_studio.chatgpt.webbrowser.open", side_effect=browser):
            with patch("pixel_studio.chatgpt._json_request", side_effect=request):
                self.client.sign_in(Event())
        for thread in threads:
            thread.join(timeout=6)
        self.assertFalse(callback_errors, callback_errors)
        self.assertTrue(self.client.connected)
        self.assertEqual(self.client.profile["email"], "test@example.com")
        self.store.save.assert_called()

    def test_tokens_require_plan_permissions(self):
        with self.assertRaises(ChatGPTError):
            self.client._update_tokens({}, dict(access_token="access", token_type="Bearer", scope="openid email"))

    def test_refresh_rotates_tokens_and_keeps_registration(self):
        self.connect()
        self.client.profile["expires_at"] = 1
        with patch("pixel_studio.chatgpt._json_request", return_value=dict(
                access_token="new-access", refresh_token="new-refresh", token_type="Bearer", expires_in=3600)) as request:
            self.assertEqual(self.client._access_token(), "new-access")
        form = request.call_args.kwargs["form"]
        self.assertEqual(form["client_id"], "oaiapp_test")
        self.assertNotIn("scope", form)
        self.assertEqual(self.client.profile["refresh_token"], "new-refresh")

    def test_stream_and_interrupted_stream(self):
        self.connect()
        messages = [{"role": "user", "content": "Hello"}]
        lines = b'data: {"type":"response.output_text.delta","delta":"Hi"}\n\ndata: {"type":"response.completed"}\n\n'
        callback = Mock()
        with patch("pixel_studio.chatgpt._request", return_value=io.BytesIO(lines)) as request:
            self.assertEqual(self.client.send(messages, "account-model", callback, Event()), "Hi")
        body = request.call_args.kwargs["body"]
        self.assertEqual(body, dict(model="account-model", input=messages, instructions=image_instructions(),
                                    store=False, stream=True))
        callback.assert_called_once_with("Hi")
        with patch("pixel_studio.chatgpt._request", return_value=io.BytesIO(lines.split(b'data: {"type":"response.completed"}')[0])):
            with self.assertRaises(ChatGPTError):
                self.client.send(messages, "account-model", callback, Event())

    def test_sign_out_keeps_registration_but_clears_secrets(self):
        self.connect()
        with patch("pixel_studio.chatgpt._json_request", side_effect=ChatGPTError("offline")):
            self.assertTrue(self.client.sign_out())
        self.assertFalse(self.client.connected)
        self.assertEqual(self.client.profile["client_id"], "oaiapp_test")
        self.assertNotIn("refresh_token", self.client.profile)

    def test_credentials_round_trip(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as directory:
            store = CredentialStore(Path(directory) / "chatgpt.dat")
            data = {"profiles": {"example": {"access_token": "test-secret"}}}
            store.save(data)
            self.assertEqual(store.load(), data)
            if sys.platform == "win32":
                self.assertNotIn(b"test-secret", store.path.read_bytes())


if __name__ == "__main__":
    unittest.main()
