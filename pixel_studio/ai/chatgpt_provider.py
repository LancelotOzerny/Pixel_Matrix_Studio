"""ChatGPT-plan Responses API adapter, separate from API-key billing."""
import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from pixel_studio.core.localization import tr
from .client import AgentError, AgentSession, _NoRedirect
from .chatgpt_auth import RESOURCE, USAGE_URL

NAMESPACE = 'pixel_studio'
MAX_EVENT = 16 * 1024 * 1024


def _safe_code(value):
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', value) else ''


def _response_error(payload, status=None, request_id=''):
    error = payload.get('error', {}) if isinstance(payload, dict) else {}
    if not isinstance(error, dict):
        error = {}
    code = _safe_code(error.get('code')) or _safe_code(payload.get('code') if isinstance(payload, dict) else '')
    reason = {
        'subscription_sharing_user_not_eligible': 'Подписка аккаунта или политика рабочей области не разрешает доступ.',
        'subscription_sharing_usage_limit_exceeded': 'Достигнут лимит подписки или приложения. Управление использованием: ' + USAGE_URL,
        'subscription_sharing_usage_unavailable': 'Не удалось проверить доступный лимит. Повторите позже.',
        'subscription_sharing_unsupported_capability': 'Модель или параметр не поддерживает выбранный инструмент.',
        'subscription_sharing_route_not_supported': 'Сервис не разрешает данный маршрут.',
        'subscription_sharing_invalid_user': 'Не удалось подтвердить подписку. Повторите вход.',
        'chatpass_v2_scope_not_authorized': 'Нет разрешения на использование подписки. Проверьте авторизацию.',
        'chatpass_v2_invalid_authorization_context': 'Не удалось подтвердить разрешение подписки.',
        'subscription_sharing_user_unavailable': 'Информация об аккаунте временно недоступна.',
        'model_not_found': 'Модель недоступна. Обновите список моделей.',
    }.get(code, {
        401: 'Не удалось подтвердить авторизацию. Войдите снова.',
        403: 'Запрос не разрешён политикой аккаунта или региона.',
        429: 'Достигнут лимит. Управление использованием: ' + USAGE_URL,
        503: 'Сервис временно недоступен. Повторите позже.',
    }.get(status, 'Запрос не завершён.'))
    param = _safe_code(error.get('param'))
    request_id = _safe_code(request_id)
    details = (f' HTTP {status}' if status else '') + (f' [{code}]' if code else '')
    details += f' ({param})' if param else ''
    details += f' · Request ID: {request_id}' if request_id else ''
    return AgentError('ChatGPT' + details + ': ' + reason)


def _events(stream, check=lambda: None):
    """Read SSE records without accepting a partial stream as a completed response."""
    parts, size = [], 0
    while True:
        check()
        line = stream.readline(MAX_EVENT + 1)
        if not line:
            return
        if len(line) > MAX_EVENT:
            raise AgentError('ChatGPT: слишком большой ответ.')
        line = line.rstrip(b'\r\n')
        if not line:
            if parts:
                try:
                    event = json.loads(b'\n'.join(parts))
                except (ValueError, UnicodeError):
                    raise AgentError('ChatGPT: повреждённый поток ответа.') from None
                if not isinstance(event, dict):
                    raise AgentError('ChatGPT: неверный формат события.')
                yield event
            parts, size = [], 0
        elif line.startswith(b'data:'):
            part = line[5:].lstrip(b' ')
            size += len(part)
            if size > MAX_EVENT:
                raise AgentError('ChatGPT: слишком большой ответ.')
            parts.append(part)


class ChatGPTPlanProvider:
    label = 'ChatGPT'
    request_timeout = 120

    def __init__(self, auth, model):
        self.auth = auth
        # Pin the selected registration for this request, not the global UI
        # selection, so a change of account cannot redirect project context.
        self.client_id = auth.active_id()
        if not self.client_id:
            raise AgentError(tr('ai.chatgpt_no_login'))
        self.model = model.rsplit(' · ', 1)[-1].strip()
        self.resolved_model = None
        self.cancel = None
        self.progress = lambda _: None

    def _open(self, path, token, timeout, payload=None):
        headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json'}
        if payload is not None:
            headers.update({'Content-Type': 'application/json', 'Accept': 'text/event-stream'})
        request = Request(RESOURCE + path, headers=headers,
                          data=json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else None)
        try:
            return build_opener(_NoRedirect()).open(request, timeout=timeout)
        except HTTPError as exc:
            body = {}
            try:
                body = json.loads(exc.read(65536))
            except (ValueError, OSError):
                pass
            finally:
                exc.close()
            raise _response_error(body, exc.code, exc.headers.get('x-request-id', '') if exc.headers else '') from None
        except (URLError, OSError, ValueError):
            raise AgentError('ChatGPT: соединение не установлено или истекло время ожидания.') from None

    def model_catalog(self, timeout=15):
        token = self.auth.access_token(self.client_id)
        try:
            with self._open('/models', token, timeout) as response:
                data = json.loads(response.read(4 * 1024 * 1024))
        except (ValueError, OSError):
            raise AgentError('ChatGPT: не удалось получить список моделей.') from None
        if not isinstance(data, dict) or not isinstance(data.get('models'), list):
            raise AgentError('ChatGPT: неизвестный формат каталога моделей.')
        models = {}
        for entry in data['models']:
            if not isinstance(entry, dict) or entry.get('visibility') != 'list':
                continue
            slug = _safe_code(entry.get('slug'))
            title = entry.get('display_name')
            if slug:
                models[slug] = title.strip()[:100] if isinstance(title, str) and title.strip() else slug
        return models

    def list_models(self, timeout=15):
        return list(self.model_catalog(timeout))

    def request(self, items, instructions, tools, timeout):
        started = time.monotonic()
        if self.resolved_model is None:
            catalog = self.model_catalog(min(timeout, 15))
            self.resolved_model = next(iter(catalog), '') if self.model == 'auto' else self.model
            if self.resolved_model not in catalog:
                raise AgentError('ChatGPT: модель недоступна. Загрузите список моделей в настройках.')
        token = self.auth.access_token(self.client_id)
        remaining = timeout - (time.monotonic() - started)
        if remaining <= 0 or (self.cancel is not None and self.cancel.is_set()):
            raise AgentError('ChatGPT: запрос отменён или время ожидания истекло.')
        # This plan route requires streamed, stateless HTTP, and tools grouped in
        # namespaces. Do not send API-key-only fields or hosted tools.
        payload = {'model': self.resolved_model, 'instructions': instructions, 'input': items,
                   'tools': [{'type': 'namespace', 'name': NAMESPACE,
                              'description': 'Read and edit only the isolated Pixel Matrix Studio draft.',
                              'tools': tools}],
                   'parallel_tool_calls': False, 'store': False, 'stream': True,
                   'include': ['reasoning.encrypted_content']}
        try:
            with self._open('/responses', token, remaining, payload) as stream:
                request_id = stream.headers.get('x-request-id', '')
                announced = False
                def check():
                    if (self.cancel is not None and self.cancel.is_set()) or time.monotonic() - started >= timeout:
                        raise AgentError('ChatGPT: запрос отменён или время ожидания истекло.')

                for event in _events(stream, check):
                    kind = event.get('type')
                    if kind in ('response.output_text.delta', 'response.function_call_arguments.delta') and not announced:
                        announced = True
                        self.progress(tr('ai.chatgpt_answer', model=self.resolved_model))
                    if kind in ('response.failed', 'error'):
                        raise _response_error(event.get('response', event), request_id=request_id)
                    if kind == 'response.incomplete':
                        raise AgentError('ChatGPT: ответ не завершён. Попробуйте меньшую задачу.')
                    if kind == 'response.completed':
                        response = event.get('response')
                        if not isinstance(response, dict) or response.get('status') != 'completed':
                            raise AgentError('ChatGPT: ответ не подтверждён как завершённый.')
                        for item in response.get('output', []):
                            if item.get('type') == 'function_call' and item.get('namespace') not in (NAMESPACE, None, ''):
                                raise AgentError('ChatGPT: неизвестное пространство инструментов.')
                        return response
        except (OSError, URLError, ValueError):
            raise AgentError('ChatGPT: соединение прервано или истекло время ожидания.') from None
        raise AgentError('ChatGPT: поток завершился без подтверждения результата.')


class ChatGPTPlanSession(AgentSession):
    """Use the existing editor-only tool loop, with streamed progress and cancellation."""
    def run(self, draft, history, prompt, attachments, prefix, suffix, cancel, progress, on_image):
        self.provider.cancel = cancel
        self.provider.progress = progress
        return super().run(draft, history, prompt, attachments, prefix, suffix, cancel, progress, on_image)
