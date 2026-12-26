"""Official Sign in with ChatGPT (OSS/native-app OAuth flow)."""
import base64
from contextlib import contextmanager
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
from tempfile import NamedTemporaryFile
from threading import RLock
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, build_opener
from uuid import uuid4
import webbrowser

from .client import AgentError, _NoRedirect
from .credentials import CredentialStore

ISSUER = 'https://auth.openai.com'
AUTHORIZE = ISSUER + '/api/accounts/authorize'
TOKEN_ENDPOINT = ISSUER + '/api/accounts/oauth/token'
DISCOVERY = ISSUER + '/.well-known/openid-configuration'
RESOURCE = 'https://api.openai.com/v1'
NEW_CLIENT = 'dynamic_agent_client'
PLAN_SCOPE = 'chatgpt.tokens.use.direct'
SCOPES = 'openid profile email offline_access resource.invoke ' + PLAN_SCOPE
CALLBACK = '/auth/callback'
LOGIN_TIMEOUT = 600
USAGE_URL = 'https://chatgpt.com/settings/usage'
INVALID_REFRESH = {'invalid_grant', 'invalid_refresh_token', 'token_expired',
                   'refresh_token_expired', 'refresh_token_invalidated', 'refresh_token_reused'}


def _id(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[A-Za-z0-9._:-]{1,256}', value))


def _secret(value):
    return isinstance(value, str) and 0 < len(value) <= 128_000 and not any(c.isspace() for c in value)


def _scopes(value):
    return set(value.split()) if isinstance(value, str) else set()


class OAuthError(AgentError):
    def __init__(self, message, code='', status=None):
        super().__init__(message)
        self.code, self.status = code, status


def _auth_url(url):
    if not isinstance(url, str):
        return False
    parsed = urlsplit(url)
    return (parsed.scheme == 'https' and parsed.netloc == 'auth.openai.com'
            and not parsed.fragment and not parsed.query and parsed.path.startswith('/'))


def _oauth_json(url, data=None, timeout=20):
    """Only contact the official issuer, and never expose token bodies in errors."""
    if not _auth_url(url):
        raise AgentError('ChatGPT: недопустимый адрес авторизации.')
    request = Request(url, data=urlencode(data).encode('ascii') if data is not None else None,
                      headers={'Accept': 'application/json',
                               'Content-Type': 'application/x-www-form-urlencoded'} if data is not None else
                              {'Accept': 'application/json'})
    try:
        with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            raw = response.read(1_048_577)
            if len(raw) > 1_048_576:
                raise ValueError('Response too large')
            if not raw:
                return {}
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError('Invalid response')
            return result
    except HTTPError as exc:
        code = ''
        try:
            body = json.loads(exc.read(65536))
            if isinstance(body, dict) and _id(body.get('error')):
                code = body['error']
        except (ValueError, OSError):
            pass
        finally:
            exc.close()
        suffix = f' [{code}]' if code else ''
        raise OAuthError(f'ChatGPT: ошибка авторизации HTTP {exc.code}{suffix}.',
                         code, exc.code) from None
    except (OSError, URLError, ValueError):
        raise OAuthError('ChatGPT: не удалось связаться с сервером авторизации.') from None


def _discovery():
    result = _oauth_json(DISCOVERY)
    if result.get('issuer') != ISSUER or not _auth_url(result.get('jwks_uri', '')):
        raise AgentError('ChatGPT: недействительная конфигурация OpenID Connect.')
    return result


def _unbase64(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise ValueError('Invalid base64url')
    return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))


def _verify_rs256(signed, signature, key):
    # RFC 7518 RS256 / RFC 8017 EMSA-PKCS1-v1_5, public-key verification
    # only. Match the entire encoded SHA-256 DigestInfo block, not a suffix.
    # No private-key operations or additional platform dependencies.
    n_raw, e_raw = _unbase64(key['n']), _unbase64(key['e'])
    if len(n_raw) > 1024 or len(e_raw) > 4:
        raise ValueError('Invalid RSA key')
    modulus, exponent = int.from_bytes(n_raw, 'big'), int.from_bytes(e_raw, 'big')
    if not 2048 <= modulus.bit_length() <= 8192 or not (modulus % 2 and exponent >= 3 and exponent % 2):
        raise ValueError('Invalid RSA key')
    width = (modulus.bit_length() + 7) // 8
    encoded_signature = int.from_bytes(signature, 'big')
    if len(signature) != width or not 0 < encoded_signature < modulus:
        raise ValueError('Invalid signature')
    digest_info = bytes.fromhex('3031300d060960864801650304020105000420') + hashlib.sha256(signed).digest()
    padding = width - len(digest_info) - 3
    if padding < 8:
        raise ValueError('Invalid RSA key')
    expected = b'\x00\x01' + b'\xff' * padding + b'\x00' + digest_info
    actual = pow(encoded_signature, exponent, modulus).to_bytes(width, 'big')
    if not hmac.compare_digest(actual, expected):
        raise ValueError('Invalid signature')


def _verify_identity(token, client_id, nonce):
    """Verify issuer, audience, expiry, signature and this attempt's nonce."""
    try:
        if not _secret(token):
            raise ValueError('Invalid ID token')
        head, body, signature = token.split('.')
        header = json.loads(_unbase64(head))
        if (not isinstance(header, dict) or header.get('alg') != 'RS256'
                or not _id(header.get('kid')) or header.get('crit') or header.get('b64', True) is not True):
            raise ValueError('Unexpected algorithm or key')
        jwks = _oauth_json(_discovery()['jwks_uri'])
        keys = [key for key in jwks.get('keys', []) if isinstance(key, dict)
                and key.get('kid') == header['kid'] and key.get('kty') == 'RSA'
                and key.get('use', 'sig') == 'sig' and key.get('alg', 'RS256') == 'RS256']
        if len(keys) != 1:
            raise ValueError('Unknown signing key')
        _verify_rs256((head + '.' + body).encode('ascii'), _unbase64(signature), keys[0])
        claims = json.loads(_unbase64(body))
        if not isinstance(claims, dict) or claims.get('iss') != ISSUER or not _secret(claims.get('sub')):
            raise ValueError('Invalid identity')
        audience = claims.get('aud')
        audience = [audience] if isinstance(audience, str) else audience
        if (not isinstance(audience, list) or not all(isinstance(item, str) for item in audience)
                or client_id not in audience or (len(audience) > 1 and claims.get('azp') != client_id)
                or ('azp' in claims and claims['azp'] != client_id)):
            raise ValueError('Invalid audience')
        now = time.time()
        expiry = claims.get('exp')
        if type(expiry) not in (int, float) or not now < expiry < float('inf'):
            raise ValueError('Expired token')
        for field in ('nbf', 'iat'):
            if field in claims and (type(claims[field]) not in (int, float)
                                    or not 0 < claims[field] <= now + 60):
                raise ValueError('Invalid token time')
        if not isinstance(claims.get('nonce'), str) or not hmac.compare_digest(claims['nonce'], nonce):
            raise ValueError('Nonce mismatch')
        return claims
    except AgentError:
        raise
    except (ValueError, KeyError, TypeError, OverflowError):
        raise AgentError('ChatGPT: не удалось проверить подпись или идентификацию аккаунта.') from None


def _atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as temp:
        temporary = Path(temp.name)
        try:
            json.dump(data, temp, ensure_ascii=False)
            temp.flush()
            os.fsync(temp.fileno())
        except Exception:
            temp.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class LoopbackCallback:
    """Short-lived localhost-only listener. Codes never appear in logs."""
    def __init__(self, state):
        self.result = None

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def setup(self):
                self.request.settimeout(3)
                super().setup()

            def do_GET(handler):
                try:
                    parsed = urlsplit(handler.path)
                    query = parse_qs(parsed.query, max_num_fields=16, keep_blank_values=True)
                    correct = (parsed.path == CALLBACK and handler.headers.get('Host') ==
                               f'127.0.0.1:{handler.server.server_port}'
                               and len(query.get('state', [])) == 1
                               and hmac.compare_digest(query['state'][0], state))
                    if not correct or any(len(values) != 1 for values in query.values()):
                        raise ValueError('Invalid callback')
                    self.result = {key: values[0] for key, values in query.items()}
                    code = 200
                    message = 'Return to Pixel Matrix Studio to finish signing in.'
                except (ValueError, TypeError):
                    code, message = 400, 'Invalid sign-in callback.'
                raw = message.encode('utf-8')
                handler.send_response(code)
                handler.send_header('Content-Type', 'text/plain; charset=utf-8')
                handler.send_header('Cache-Control', 'no-store')
                handler.send_header('Referrer-Policy', 'no-referrer')
                handler.send_header('Content-Length', str(len(raw)))
                handler.end_headers()
                handler.wfile.write(raw)

        self.server = HTTPServer(('127.0.0.1', 0), Handler)
        self.server.timeout = 0.5
        self.uri = f'http://127.0.0.1:{self.server.server_port}{CALLBACK}'

    def wait(self, cancel):
        deadline = time.monotonic() + LOGIN_TIMEOUT
        while self.result is None and not cancel.is_set() and time.monotonic() < deadline:
            self.server.handle_request()
        if cancel.is_set():
            raise AgentError('ChatGPT: вход отменён.')
        if self.result is None:
            raise AgentError('ChatGPT: время входа истекло. Повторите авторизацию.')
        return self.result

    def close(self):
        self.server.server_close()


class ChatGPTAuth:
    """One local host, multiple registrations, isolated protected credentials."""
    def __init__(self, settings_path):
        self.host_path = Path(settings_path).with_name('chatgpt-host.json')
        self.lock_path = Path(settings_path).with_name('chatgpt-session.lock')
        self.vault = CredentialStore(Path(settings_path), service='ChatGPTPlan',
                                     filename='chatgpt-accounts.dpapi')
        self._lock = RLock()
        self._state = {'profiles': {}, 'active': '', 'pending': '', 'welcomed': False}
        self._loaded = False
        self.persistent = self.vault.available

    @contextmanager
    def _transaction(self):
        # Serialize rotating refresh tokens in this process and across app
        # instances, and reload the latest persisted token set under the lock.
        with self._lock:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            with self.lock_path.open('a+b') as handle:
                if os.name == 'nt':
                    import msvcrt
                    if handle.seek(0, os.SEEK_END) == 0:
                        handle.write(b'0')
                        handle.flush()
                    handle.seek(0)
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                    except OSError:
                        raise AgentError('ChatGPT: другая копия редактора использует авторизацию.') from None
                    unlock = lambda: (handle.seek(0), msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1))
                else:
                    import fcntl
                    deadline = time.monotonic() + 10
                    while True:
                        try:
                            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                raise AgentError('ChatGPT: другая копия редактора использует авторизацию.') from None
                            time.sleep(0.1)
                    unlock = lambda: fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                try:
                    self._load()
                    yield
                finally:
                    unlock()

    def _load(self):
        if not self.persistent:
            return
        try:
            raw = self.vault.load(strict=True)
        except OSError:
            # Keep the already loaded session in memory if the vault becomes
            # unavailable. Never overwrite another session with stale tokens.
            self.persistent = False
            return
        if raw:
            try:
                state = json.loads(raw)
                if isinstance(state, dict) and isinstance(state.get('profiles'), dict):
                    self._state = state
            except (ValueError, TypeError):
                raise AgentError('ChatGPT: сохранённая авторизация повреждена.') from None
        elif self._loaded and self._state['profiles']:
            # A different instance may have cleared storage; don't reuse stale tokens.
            self._state = {'profiles': {}, 'active': '', 'pending': '', 'welcomed': False}
        self._loaded = True

    def _save(self):
        if not self.persistent:
            return
        try:
            self.vault.save(json.dumps(self._state, ensure_ascii=False))
        except OSError:
            # Never fall back to plaintext credentials.
            self.persistent = False

    def _host(self):
        if self.host_path.exists():
            try:
                host = json.loads(self.host_path.read_text(encoding='utf-8'))['host_id']
                if re.fullmatch(r'urn:uuid:[0-9a-f-]{36}', host):
                    return host
            except (ValueError, TypeError, KeyError, OSError):
                pass
            raise AgentError('ChatGPT: файл идентификатора установки повреждён.')
        host = 'urn:uuid:' + str(uuid4())
        _atomic_json(self.host_path, {'host_id': host})
        return host

    def info(self):
        with self._transaction():
            profiles = self._state['profiles']
            active = self._state.get('active', '')
            return {'active': active, 'persistent': self.persistent,
                    'pending': bool(self._state.get('pending')),
                    'profiles': [{'id': key, 'email': profile.get('email', ''),
                                  'connected': bool(profile.get('access_token') or profile.get('refresh_token')),
                                  'plan': PLAN_SCOPE in _scopes(profile.get('scope'))}
                                 for key, profile in profiles.items()]}

    def active_id(self):
        with self._transaction():
            return self._state.get('active', '')

    def select(self, client_id):
        with self._transaction():
            if client_id not in self._state['profiles']:
                raise AgentError('ChatGPT: аккаунт не найден.')
            self._state['active'] = client_id
            self._save()

    def sign_in(self, cancel, client_id='', *, retry_pending=False, consent=False):
        # Do not hold the token lock while the human uses the browser.
        # The registration becomes active only after verified identity.
        with self._transaction():
            host = self._host()
            old = self._state['profiles'].get(client_id, {})
            if client_id and not old:
                raise AgentError('ChatGPT: выберите сохранённый аккаунт.')
            requested = client_id or (self._state.get('pending') if retry_pending else '') or NEW_CLIENT
        state, nonce, verifier = (secrets.token_urlsafe(32), secrets.token_urlsafe(32),
                                  secrets.token_urlsafe(64))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode()
        callback = LoopbackCallback(state)
        try:
            params = {'client_id': requested, 'ext_agent_host_id': host, 'response_type': 'code',
                      'redirect_uri': callback.uri, 'scope': SCOPES, 'resource': RESOURCE,
                      'state': state, 'nonce': nonce, 'code_challenge_method': 'S256',
                      'code_challenge': challenge}
            if requested == NEW_CLIENT:
                params['agent_name_hint'] = 'Pixel Matrix Studio'
            else:
                if old.get('email'):
                    params['login_hint'] = old['email']
                if consent:
                    params['prompt'] = 'consent'
            if not webbrowser.open(AUTHORIZE + '?' + urlencode(params)):
                raise AgentError('ChatGPT: не удалось открыть браузер.')
            result = callback.wait(cancel)
            if result.get('error'):
                raise AgentError('ChatGPT: вход или разрешение на использование подписки не подтверждены.')
            issued = result.get('client_id') or (requested if requested != NEW_CLIENT else '')
            if not _id(issued) or issued == NEW_CLIENT or (requested != NEW_CLIENT and requested != issued):
                raise AgentError('ChatGPT: получен недействительный идентификатор регистрации.')
            if not _secret(result.get('code')) or cancel.is_set():
                raise AgentError('ChatGPT: вход не завершён.')
            if not old:
                with self._transaction():
                    self._state['pending'] = issued
                    self._save()
            tokens = _oauth_json(TOKEN_ENDPOINT, {'grant_type': 'authorization_code', 'client_id': issued,
                                'code': result['code'], 'code_verifier': verifier,
                                'redirect_uri': callback.uri, 'resource': RESOURCE})
            if not _secret(tokens.get('id_token')):
                raise AgentError('ChatGPT: сервер не вернул токен идентификации.')
            identity = _verify_identity(tokens['id_token'], issued, nonce)
            if old and identity['sub'] != old['subject']:
                raise AgentError('ChatGPT: выбран другой аккаунт. Добавьте его отдельно.')
            if cancel.is_set():
                raise AgentError('ChatGPT: вход отменён.')
            email = identity.get('email')
            email = email[:320] if isinstance(email, str) and email.isprintable() else ''
            profile = {'client_id': issued, 'subject': identity['sub'], 'email': email,
                       'id_token': tokens['id_token'], **self._token_fields(tokens)}
            with self._transaction():
                existing = self._state['profiles'].get(issued)
                if existing and existing['subject'] != profile['subject']:
                    raise AgentError('ChatGPT: несовпадение аккаунта и регистрации.')
                self._state['profiles'][issued] = profile
                self._state['active'] = issued
                self._state['pending'] = ''
                welcome = PLAN_SCOPE in _scopes(profile['scope']) and not self._state.get('welcomed')
                if welcome:
                    self._state['welcomed'] = True
                self._save()
            return {'welcome': welcome, 'plan': PLAN_SCOPE in _scopes(profile['scope'])}
        finally:
            callback.close()

    @staticmethod
    def _token_fields(tokens, prior=None):
        prior = prior or {}
        expires = tokens.get('expires_in')
        if (not _secret(tokens.get('access_token')) or str(tokens.get('token_type', '')).lower() != 'bearer'
                or type(expires) not in (int, float) or not 1 <= expires <= 86400):
            raise AgentError('ChatGPT: недействительный набор OAuth-токенов.')
        scope = tokens.get('scope', prior.get('scope', ''))
        if not isinstance(scope, str):
            raise AgentError('ChatGPT: не удалось проверить разрешения аккаунта.')
        refresh = tokens.get('refresh_token', '')
        if refresh and not _secret(refresh):
            raise AgentError('ChatGPT: недействительный токен обновления.')
        return {'access_token': tokens['access_token'], 'refresh_token': refresh,
                'scope': scope, 'expires_at': time.time() + expires}

    @staticmethod
    def _clear_tokens(profile):
        for key in ('access_token', 'refresh_token', 'id_token', 'scope', 'expires_at'):
            profile.pop(key, None)

    def access_token(self, client_id):
        with self._transaction():
            profile = self._state['profiles'].get(client_id)
            if not profile:
                raise AgentError('ChatGPT: войдите в аккаунт через настройки AI Agent.')
            if PLAN_SCOPE not in _scopes(profile.get('scope')):
                raise AgentError('ChatGPT: включите разрешение на использование подписки в настройках.')
            if profile.get('access_token') and profile.get('expires_at', 0) > time.time() + 60:
                return profile['access_token']
            if not profile.get('refresh_token'):
                raise AgentError('ChatGPT: сеанс истёк. Войдите снова.')
            try:
                tokens = _oauth_json(TOKEN_ENDPOINT, {'grant_type': 'refresh_token', 'client_id': client_id,
                                    'refresh_token': profile['refresh_token'], 'resource': RESOURCE})
            except OAuthError as exc:
                if exc.code in INVALID_REFRESH:
                    self._clear_tokens(profile)
                    self._save()
                    raise AgentError('ChatGPT: сеанс истёк или отозван. Войдите снова.') from None
                raise
            fields = self._token_fields(tokens, profile)
            profile.update(fields)
            self._save()
            if PLAN_SCOPE not in _scopes(fields['scope']):
                raise AgentError('ChatGPT: разрешение на использование подписки отозвано.')
            return fields['access_token']

    def sign_out(self, client_id):
        with self._transaction():
            profile = self._state['profiles'].get(client_id)
            if not profile:
                return True
            refresh = profile.get('refresh_token')
            confirmed = not refresh
            if refresh:
                try:
                    endpoint = _discovery().get('revocation_endpoint', '')
                    for attempt in range(2):
                        try:
                            _oauth_json(endpoint, {'token': refresh, 'token_type_hint': 'refresh_token',
                                                  'client_id': client_id})
                            confirmed = True
                            break
                        except OAuthError as exc:
                            if attempt or (exc.status is not None and exc.status < 500):
                                break
                            time.sleep(0.5)
                except AgentError:
                    pass
            self._clear_tokens(profile)
            self._save()
            return confirmed
