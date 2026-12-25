"""Optional Copilot SDK and local Ollama adapters for the editor's draft tools."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from .client import AgentError, AgentSession, OpenAIProvider, RULES, _NoRedirect, _json_text, execute_tool, editor_tools
from .draft import image_input

PROVIDERS = ('OpenAI', 'GitHub Copilot', 'Ollama')
MODEL_FIELDS = {'OpenAI': 'ai_model', 'GitHub Copilot': 'ai_github_model', 'Ollama': 'ai_ollama_model'}
COPILOT_INSTALL = 'python -m pip install microsoft-copilot-sdk==2.0.16'


def create_provider(name, model, api_key='', max_tokens=6144, ollama_url='http://127.0.0.1:11434'):
    if not model.strip():
        raise AgentError('Выберите модель в настройках AI Agent.')
    if name == 'OpenAI':
        return OpenAIProvider(api_key, model, max_tokens)
    if name == 'GitHub Copilot':
        return CopilotProvider(model)
    if name == 'Ollama':
        return OllamaProvider(ollama_url, model, max_tokens)
    raise AgentError('Неизвестный провайдер AI Agent.')


def create_session(provider, max_calls):
    if isinstance(provider, CopilotProvider):
        return CopilotAgentSession(provider, max_calls=max_calls)
    return AgentSession(provider, max_calls=max_calls)


def _parts(content):
    """Translate Responses API message content into text and PNG base64."""
    if isinstance(content, str):
        return content, []
    texts, images = [], []
    for part in content:
        if part.get('type') in ('input_text', 'output_text'):
            texts.append(part['text'])
        elif part.get('type') == 'input_image':
            url = part['image_url']
            if not url.startswith('data:image/png;base64,'):
                raise AgentError('Unsupported image attachment.')
            images.append(url.split(',', 1)[1])
    return '\n'.join(texts), images


class OllamaProvider:
    """Native Ollama chat API, restricted to loopback and installed local models."""
    label = 'Ollama'
    request_timeout = 180

    def __init__(self, base_url, model, max_tokens=6144):
        try:
            url = urlsplit(base_url.strip())
            if (url.scheme != 'http' or url.hostname not in ('127.0.0.1', 'localhost', '::1')
                    or url.username or url.password or url.path not in ('', '/')
                    or url.query or url.fragment):
                raise ValueError
            # Accessing port validates its range and syntax.
            port = url.port or 11434
            self.base_url = f'http://{"[::1]" if url.hostname == "::1" else "127.0.0.1"}:{port}'
        except ValueError:
            raise AgentError('Ollama: используйте локальный HTTP-адрес, например http://127.0.0.1:11434.') from None
        self.model = model.strip()
        self.max_tokens = max_tokens
        self._checked = False

    def _request_json(self, path, timeout, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        request = Request(self.base_url + path, data=data, headers={'Content-Type': 'application/json'})
        try:
            # Never forward a local project's data through proxies or redirects.
            with build_opener(ProxyHandler({}), _NoRedirect()).open(request, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            code = exc.code
            exc.close()
            if code == 404:
                raise AgentError('Ollama: модель не найдена. Установите модель и обновите список в настройках.') from None
            raise AgentError(f'Ollama HTTP {code}: проверьте модель и версию Ollama.') from None
        except (URLError, OSError, ValueError):
            raise AgentError('Ollama недоступен. Запустите локальный сервер Ollama.') from None

    @staticmethod
    def _local(item):
        name = item.get('name') or item.get('model') or ''
        return (isinstance(name, str) and name and not name.lower().endswith('-cloud')
                and ':cloud' not in name.lower() and not item.get('remote_host') and not item.get('remote_model'))

    def list_models(self, timeout=15):
        result = self._request_json('/api/tags', timeout)
        return sorted({item.get('name') or item.get('model') for item in result.get('models', [])
                       if isinstance(item, dict) and self._local(item)})

    def _check_model(self, timeout):
        if self._checked:
            return
        if self.model not in self.list_models(timeout):
            raise AgentError('Ollama: выберите установленную локальную модель из списка, не облачную.')
        result = self._request_json('/api/show', timeout, {'model': self.model})
        if result.get('remote_host') or result.get('remote_model'):
            raise AgentError('Ollama: облачные модели не поддерживаются в локальном режиме.')
        if not {'vision', 'tools'}.issubset(result.get('capabilities', [])):
            raise AgentError('Ollama: нужна модель с поддержкой изображений (vision) и инструментов (tools).')
        self._checked = True

    @staticmethod
    def _messages(items, instructions):
        messages = [{'role': 'system', 'content': instructions}]
        names = {}
        screenshots = []
        for item in items:
            kind = item.get('type')
            # Keep all tool results adjacent before adding their image attachments.
            if screenshots and kind != 'function_call_output':
                messages.append({'role': 'user', 'content': 'Actual draft screenshots from the preceding tools. Inspect them.',
                                 'images': screenshots})
                screenshots = []
            if kind == 'function_call':
                name = item['name']
                names[item['call_id']] = name
                if messages[-1]['role'] != 'assistant':
                    messages.append({'role': 'assistant', 'content': ''})
                messages[-1].setdefault('tool_calls', []).append({
                    'function': {'name': name, 'arguments': json.loads(item['arguments'])}})
            elif kind == 'function_call_output':
                output = item['output']
                txt, images = _parts(output)
                messages.append({'role': 'tool', 'tool_name': names[item['call_id']], 'content': txt})
                # Ollama's native vision interface uses user image messages.
                screenshots.extend(images)
            elif item.get('role') in ('user', 'assistant') or kind == 'message':
                txt, images = _parts(item.get('content', ''))
                message = {'role': item.get('role', 'assistant'), 'content': txt}
                if images:
                    message['images'] = images
                messages.append(message)
        if screenshots:
            messages.append({'role': 'user', 'content': 'Actual draft screenshots from the preceding tools. Inspect them.',
                             'images': screenshots})
        return messages

    def request(self, items, instructions, tools, timeout):
        started = time.monotonic()
        self._check_model(min(15, timeout))
        remaining = timeout - (time.monotonic() - started)
        if remaining <= 0:
            raise AgentError('Ollama: время запроса истекло.')
        result = self._request_json('/api/chat', remaining, {
            'model': self.model, 'stream': False,
            'messages': self._messages(items, instructions),
            'tools': [{'type': 'function', 'function': {key: tool[key] for key in ('name', 'description', 'parameters')}}
                      for tool in tools],
            'options': {'num_predict': self.max_tokens},
        })
        if not result.get('done') or result.get('done_reason') == 'length':
            return {'status': 'incomplete', 'output': []}
        message = result.get('message', {})
        output = []
        if message.get('content'):
            output.append({'type': 'message', 'role': 'assistant',
                           'content': [{'type': 'output_text', 'text': message['content']}]})
        for call in message.get('tool_calls', []):
            function = call['function']
            arguments = function.get('arguments', {})
            output.append({'type': 'function_call', 'name': function['name'], 'call_id': uuid4().hex,
                           'arguments': arguments if isinstance(arguments, str) else json.dumps(arguments)})
        return {'status': 'completed', 'output': output}


def launch_copilot_login():
    """Official CLI web authentication; no tokens are handled by the editor."""
    executable = shutil.which('copilot')
    if not executable:
        raise AgentError('Установите GitHub Copilot CLI и добавьте copilot в PATH, затем повторите вход.')
    return subprocess.Popen([executable, 'login', '--web-flow'], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _copilot_client():
    # Version 2 uses an explicitly isolated mode and source-qualified tool allowlists.
    try:
        from copilot import CopilotClient, RuntimeConnection
        from importlib.metadata import version
        if version('microsoft-copilot-sdk') != '2.0.16':
            raise ImportError
    except (ImportError, ModuleNotFoundError):
        raise AgentError(f'GitHub Copilot: установите SDK: {COPILOT_INSTALL}') from None
    home = Path(os.environ.get('COPILOT_HOME') or Path.home() / '.copilot').expanduser().resolve()
    return CopilotClient(mode='empty', runtime=RuntimeConnection.for_inprocess(base_directory=str(home)),
                         github={'use_logged_in_user': True})


async def _vision_models(client):
    auth = await client.get_auth_status()
    if not auth.is_authenticated:
        raise AgentError('GitHub Copilot: сначала войдите в аккаунт через настройки AI Agent.')
    models = await client.list_models()
    return sorted({model.id for model in models if model.id != 'auto'
                   and getattr(getattr(getattr(model, 'capabilities', None), 'supports', None), 'vision', False)})


class CopilotProvider:
    label = 'GitHub Copilot'

    def __init__(self, model):
        self.model = model.strip()

    def list_models(self, timeout=30):
        async def load():
            client = _copilot_client()
            try:
                await client.start()
                return await _vision_models(client)
            finally:
                await client.stop()
        try:
            return asyncio.run(asyncio.wait_for(load(), timeout))
        except AgentError:
            raise
        except Exception:
            raise AgentError('GitHub Copilot: не удалось получить модели. Проверьте SDK, вход и доступ Copilot.') from None


class CopilotAgentSession:
    """Run only registered in-memory editor tools using the official Copilot SDK."""

    def __init__(self, provider, *, max_calls=12, timeout=240):
        self.provider, self.max_calls, self.timeout = provider, max_calls, timeout

    def run(self, draft, history, prompt, attachments, prefix, suffix, cancel, progress, on_image):
        async def work():
            task = asyncio.create_task(self._run(draft, history, prompt, attachments, prefix, suffix,
                                                 cancel, progress, on_image))
            deadline = time.monotonic() + self.timeout
            try:
                while not task.done():
                    if cancel.is_set() or time.monotonic() >= deadline:
                        raise AgentError('Запрос отменён или превышен лимит времени.')
                    await asyncio.wait({task}, timeout=0.1)
                return task.result()
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        try:
            return asyncio.run(work())
        except AgentError:
            raise
        except Exception:
            # SDK exception strings can contain sensitive credentials or request data.
            raise AgentError('GitHub Copilot: ошибка запроса. Проверьте вход, доступ, модель и лимиты Copilot.') from None

    async def _run(self, draft, history, prompt, attachments, prefix, suffix, cancel, progress, on_image):
        client = _copilot_client()
        from copilot.tools import Tool, ToolResult, ToolBinaryResult
        session = None
        calls = 0
        limit_hit = False
        lock = asyncio.Lock()

        async def handle(invocation):
            nonlocal calls, limit_hit
            async with lock:
                name = invocation.tool_name
                if calls >= self.max_calls or cancel.is_set() or name not in allowed:
                    limit_hit = True
                    return ToolResult(text_result_for_llm='Tool limit or access denied.', result_type='failure')
                calls += 1
                progress(name)
                try:
                    output = execute_tool(draft, name, invocation.arguments or {}, on_image)
                    txt, images = _parts(output)
                    return ToolResult(text_result_for_llm=txt,
                                      binary_results_for_llm=[ToolBinaryResult(data=image, mime_type='image/png')
                                                               for image in images] or None)
                except (ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
                    return ToolResult(text_result_for_llm=str(exc)[:500], result_type='failure')

        definitions = editor_tools(draft)
        allowed = {tool['name'] for tool in definitions}
        try:
            progress('GitHub Copilot…')
            await client.start()
            models = await _vision_models(client)
            model = self.provider.model
            if model == 'auto':
                # Choose a confirmed vision model; generic Auto routing cannot guarantee images.
                model = next((name for name in models if name.startswith('gpt-')), models[0] if models else '')
            if model not in models:
                raise AgentError('GitHub Copilot: выберите доступную модель с поддержкой изображений.')
            session = await client.create_session(
                model=model, system_message={'mode': 'replace', 'content': '\n\n'.join((RULES, prefix, suffix))},
                tools={'definitions': [Tool(name=tool['name'], description=tool['description'],
                                            parameters=tool['parameters'], handler=handle, skip_permission=True)
                                       for tool in definitions],
                       'available_tools': ['custom:' + tool['name'] for tool in definitions],
                       'excluded_tools': ['builtin:*', 'mcp:*']},
                inference={'allow_multiple_tool_calls': False},
                enable_config_discovery=False, state={'enable_cross_session_store': False},
                mcp={'servers': {}}, skills={'enabled': False})
            context = _json_text(draft.summary())
            transcript = json.dumps(history, ensure_ascii=False)
            message = 'Previous chat (context only): ' + transcript + '\n\nCurrent editor: ' + context + '\n\n' + prompt
            blobs = [{'type': 'blob', 'data': image_input(image)['image_url'].split(',', 1)[1],
                      'mimeType': 'image/png', 'displayName': 'editor-image.png'} for image in attachments]
            for _ in range(self.max_calls + 2):
                response = await session.send_and_wait(message, attachments=blobs, timeout=self.timeout,
                                                       max_tool_turns=self.max_calls + 2, agent_mode='interactive')
                if cancel.is_set() or limit_hit:
                    raise AgentError('Лимит инструментов или отмена. Черновик не применён.')
                if response is None:
                    raise AgentError('GitHub Copilot: ответ не получен.')
                if not draft.changed or draft.reviewed_revision == draft.revision:
                    return getattr(response.data, 'content', '') or 'Готово.'
                if calls >= self.max_calls:
                    raise AgentError('Нет визуальной проверки в пределах лимита инструментов.')
                calls += 1
                progress('create_screenshot')
                image = draft.screenshot()
                on_image(image)
                draft.reviewed_revision = draft.revision
                blobs = [{'type': 'blob', 'data': image_input(image)['image_url'].split(',', 1)[1],
                          'mimeType': 'image/png', 'displayName': 'draft.png'}]
                message = 'Inspect the attached actual draft render. Correct errors before finalizing.'
            raise AgentError('Лимит запросов. Черновик не применён.')
        except asyncio.CancelledError:
            if session is not None:
                try:
                    await asyncio.wait_for(session.abort(), 5)
                except Exception:
                    pass
            raise
        finally:
            try:
                if session is not None:
                    await asyncio.wait_for(session.disconnect(), 5)
            finally:
                await asyncio.wait_for(client.stop(), 10)
