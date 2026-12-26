"""Optional Copilot SDK and local Ollama adapters for the editor's draft tools."""
import asyncio
import json
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from pixel_studio.core.localization import tr

from .client import AgentError, AgentSession, OpenAIProvider, RULES, _NoRedirect, _json_text, execute_tool, editor_tools
from .draft import image_input
from .chatgpt_provider import ChatGPTPlanProvider, ChatGPTPlanSession

CHATGPT_PLAN = 'ChatGPT'
PROVIDERS = ('OpenAI', CHATGPT_PLAN, 'GitHub Copilot', 'Ollama')
MODEL_FIELDS = {'OpenAI': 'ai_model', CHATGPT_PLAN: 'ai_chatgpt_model',
                'GitHub Copilot': 'ai_github_model', 'Ollama': 'ai_ollama_model'}
COPILOT_INSTALL = 'python -m pip install microsoft-copilot-sdk==2.0.16'
COPILOT_RUNTIME_INSTALL = 'python -m copilot download-runtime'
COPILOT_RUNTIME_TIMEOUT = 120
COPILOT_STAGE_TIMEOUT = 30
COPILOT_IDLE_TIMEOUT = 90


def create_provider(name, model, api_key='', max_tokens=6144, ollama_url='http://127.0.0.1:11434',
                    chatgpt_auth=None):
    if not model.strip():
        raise AgentError('Выберите модель в настройках AI Agent.')
    if name == 'OpenAI':
        return OpenAIProvider(api_key, model, max_tokens)
    if name == CHATGPT_PLAN:
        if chatgpt_auth is None:
            raise AgentError(tr('ai.chatgpt_no_login'))
        return ChatGPTPlanProvider(chatgpt_auth, model)
    if name == 'GitHub Copilot':
        return CopilotProvider(model)
    if name == 'Ollama':
        return OllamaProvider(ollama_url, model, max_tokens)
    raise AgentError('Неизвестный провайдер AI Agent.')


def create_session(provider, max_calls):
    if isinstance(provider, ChatGPTPlanProvider):
        return ChatGPTPlanSession(provider, max_calls=max_calls)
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


def _copilot_home():
    return Path(os.environ.get('COPILOT_HOME') or Path.home() / '.copilot').expanduser().resolve()


def launch_copilot_login():
    """Official CLI web authentication; no tokens are handled by the editor."""
    executable = shutil.which('copilot')
    if not executable:
        raise AgentError('Установите GitHub Copilot CLI и добавьте copilot в PATH, затем повторите вход.')
    return subprocess.Popen([executable, 'login', '--web-flow'], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env={**os.environ, 'COPILOT_HOME': str(_copilot_home())})


def _check_copilot_sdk():
    try:
        if version('microsoft-copilot-sdk') != '2.0.16':
            raise PackageNotFoundError
    except PackageNotFoundError:
        raise AgentError(f'GitHub Copilot: установите SDK: {COPILOT_INSTALL}') from None


async def _prepare_copilot_runtime(progress):
    """The SDK constructor can download synchronously. Provision in a cancellable child first."""
    progress(tr('ai.copilot_prepare'))
    _check_copilot_sdk()
    if getattr(sys, 'frozen', False):
        raise AgentError('GitHub Copilot: запустите редактор из исходников с установленным SDK.')
    executable = Path(sys.executable)
    if os.name == 'nt' and executable.name.lower() == 'pythonw.exe':
        executable = executable.with_name('python.exe')
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    try:
        process = await asyncio.create_subprocess_exec(
            str(executable), '-m', 'copilot', 'download-runtime',
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env={**os.environ, 'PYTHONIOENCODING': 'utf-8'}, **options)
    except OSError:
        raise AgentError(f'GitHub Copilot: не удалось запустить подготовку. Выполните {COPILOT_RUNTIME_INSTALL}.') from None
    try:
        output, _error = await asyncio.wait_for(process.communicate(), COPILOT_RUNTIME_TIMEOUT)
    except (TimeoutError, asyncio.CancelledError) as exc:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), 5)
            except TimeoutError:
                pass
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise AgentError(f'GitHub Copilot: подготовка runtime заняла больше {COPILOT_RUNTIME_TIMEOUT} с. '
                         f'Выполните {COPILOT_RUNTIME_INSTALL} в терминале.') from None
    # The pinned SDK emits this line on successful provisioning, including cache hits.
    marker = 'Runtime cached at: '
    if process.returncode == 0:
        for line in output.decode('utf-8', errors='replace').splitlines():
            if line.startswith(marker):
                path = Path(line[len(marker):].strip())
                if path.is_file() and path.name.lower() in ('copilot-runtime', 'copilot-runtime.exe'):
                    return str(path.resolve())
    raise AgentError(f'GitHub Copilot: не удалось подготовить runtime. Выполните {COPILOT_RUNTIME_INSTALL} в терминале.')


def _copilot_client(runtime_path, working_directory):
    # Use the verified, SDK-matched executable explicitly: no hidden download or native
    # runtime loading in the editor process, and no dependency on the installed CLI version.
    try:
        from copilot import CopilotClient, RuntimeConnection
    except ImportError:
        raise AgentError(f'GitHub Copilot: установите SDK: {COPILOT_INSTALL}') from None
    # SDK 2.0.16's empty mode sets COPILOT_DISABLE_KEYTAR=1, preventing
    # reuse of CLI browser login credentials. Use the authenticated runtime
    # mode and explicitly restrict every editor session below instead.
    return CopilotClient(mode='coding-agent', runtime=RuntimeConnection.for_spawned_stdio(
        path=runtime_path, base_directory=str(_copilot_home()), working_directory=working_directory),
        github={'use_logged_in_user': True}, plugins={'builtin_directories': []})


def _copilot_error(stage, error=None, *, status=None, category=None):
    """Give actionable categories without leaking arbitrary SDK messages or credentials."""
    detail = str(error).lower() if error is not None else ''
    kind = str(category or '').lower()
    if status == 429 or kind in ('quota', 'rate_limit') or any(
            term in detail for term in ('429', 'rate limit', 'quota', 'credit balance')):
        reason = tr('ai.copilot_quota')
    elif status in (401, 403) or kind in ('authentication', 'authorization') or any(
            term in detail for term in ('401', '403', 'not authenticated', 'unauthorized', 'authentication failed')):
        reason = tr('ai.copilot_auth_error')
    elif status == 404 or kind == 'model_not_found' or 'model not found' in detail:
        reason = tr('ai.copilot_model_error')
    elif isinstance(error, TimeoutError) or 'timed out' in detail or 'timeout' in detail:
        reason = tr('ai.copilot_timeout')
    else:
        reason = tr('ai.copilot_connection_error')
    code = f' (HTTP {status})' if type(status) is int and 400 <= status <= 599 else ''
    return AgentError(f'GitHub Copilot — {stage}: {reason}{code}')


async def _copilot_stage(stage, operation, progress, timeout=COPILOT_STAGE_TIMEOUT):
    progress(stage)
    try:
        return await asyncio.wait_for(operation, timeout)
    except AgentError:
        raise
    except Exception as exc:
        raise _copilot_error(stage, exc) from None


async def _copilot_models(client, progress):
    auth = await _copilot_stage(tr('ai.copilot_auth'), client.get_auth_status(), progress)
    if not auth.is_authenticated:
        raise AgentError(tr('ai.github_auth_missing'))
    models = await _copilot_stage(tr('ai.copilot_models'), client.list_models(), progress)
    # Every conversation model can be selected. Vision is an optional input
    # capability, not a prerequisite for the editor's JSON tools.
    return {model.id: bool(getattr(getattr(getattr(model, 'capabilities', None),
                                          'supports', None), 'vision', False))
            for model in models if isinstance(getattr(model, 'id', None), str) and model.id}


def _select_copilot_model(models, requested):
    if requested != 'auto':
        return requested
    # The SDK may advertise only its own auto model. Retain it as a fallback
    # rather than treating an authenticated account as having no models.
    concrete = [name for name in sorted(models) if name != 'auto']
    vision = [name for name in concrete if models[name]]
    if vision:
        return _auto_copilot_model(vision)
    if models.get('auto'):
        return 'auto'
    return _auto_copilot_model(concrete) or ('auto' if 'auto' in models else '')


def _draft_review_text(draft):
    try:
        data = _json_text(draft.read_project())
        return f'Current draft JSON at revision {draft.revision}: ' + data
    except ValueError:
        return ('The full draft is too large to include. Inspect relevant parts using '
                'get_project with a 2D region or a 3D object index. Current draft summary: '
                + _json_text(draft.summary()))


def _auto_copilot_model(models):
    # Prefer lightweight general-purpose models when the account actually offers them.
    for model in models:
        if model.startswith('gpt-') and 'mini' in model:
            return model
    if 'gpt-4.1' in models:
        return 'gpt-4.1'
    for model in models:
        if 'haiku' in model.lower() or 'flash' in model.lower():
            return model
    return next((name for name in models if name.startswith('gpt-')), models[0] if models else '')


async def _stop_copilot(client, session=None):
    if session is not None:
        try:
            await asyncio.wait_for(session.disconnect(), 3)
        except Exception:
            pass
    try:
        await asyncio.wait_for(client.stop(), 8)
    except Exception:
        try:
            await asyncio.wait_for(client.force_stop(), 3)
        except Exception:
            pass


class CopilotProvider:
    label = 'GitHub Copilot'

    def __init__(self, model):
        self.model = model.strip()

    def list_models(self, timeout=210, progress=lambda _stage: None):
        async def load():
            runtime_path = await _prepare_copilot_runtime(progress)
            progress(tr('ai.copilot_start'))
            with TemporaryDirectory(prefix='pixel-studio-copilot-') as workspace:
                try:
                    client = _copilot_client(runtime_path, workspace)
                except AgentError:
                    raise
                except Exception as exc:
                    raise _copilot_error(tr('ai.copilot_start'), exc) from None
                try:
                    await _copilot_stage(tr('ai.copilot_start'), client.start(), progress)
                    return sorted(await _copilot_models(client, progress))
                finally:
                    await _stop_copilot(client)
        try:
            return asyncio.run(asyncio.wait_for(load(), timeout))
        except AgentError:
            raise
        except Exception as exc:
            raise _copilot_error(tr('ai.copilot_models'), exc) from None


class CopilotAgentSession:
    """Run only registered in-memory editor tools using the official Copilot SDK."""

    def __init__(self, provider, *, max_calls=12, timeout=240):
        self.provider, self.max_calls, self.timeout = provider, max_calls, timeout

    def run(self, draft, history, prompt, attachments, prefix, suffix, cancel, progress, on_image):
        stage = tr('ai.copilot_prepare')

        def report(value):
            nonlocal stage
            if value != stage:
                stage = value
                progress(value)

        async def work():
            task = asyncio.create_task(self._run(draft, history, prompt, attachments, prefix, suffix,
                                                 cancel, report, on_image))
            deadline = time.monotonic() + self.timeout
            try:
                while not task.done():
                    if cancel.is_set():
                        raise AgentError(tr('ai.cancelled'))
                    if time.monotonic() >= deadline:
                        raise _copilot_error(stage, TimeoutError())
                    await asyncio.wait({task}, timeout=0.1)
                return task.result()
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        progress(stage)
        try:
            return asyncio.run(work())
        except AgentError:
            raise
        except Exception as exc:
            raise _copilot_error(stage, exc) from None

    async def _run(self, draft, history, prompt, attachments, prefix, suffix, cancel, progress, on_image):
        runtime_path = await _prepare_copilot_runtime(progress)
        progress(tr('ai.copilot_start'))
        with TemporaryDirectory(prefix='pixel-studio-copilot-') as workspace:
            return await self._run_in_workspace(runtime_path, workspace, draft, history, prompt,
                                                attachments, prefix, suffix, cancel, progress, on_image)

    async def _run_in_workspace(self, runtime_path, workspace, draft, history, prompt, attachments,
                                prefix, suffix, cancel, progress, on_image):
        from copilot.tools import Tool, ToolResult, ToolBinaryResult
        client = _copilot_client(runtime_path, workspace)
        session = None
        calls = 0
        limit_hit = False
        lock = asyncio.Lock()
        last_activity = time.monotonic()
        last_error = None
        waiting = tr('ai.copilot_wait', model=self.provider.model)
        vision = False
        data_reviewed_revision = -1

        def render_for_data_review(arguments):
            nonlocal data_reviewed_revision
            # The user receives a real preview; a text-only model receives the
            # actual pixel/voxel JSON instead, never an unsupported PNG.
            image = draft.screenshot(**arguments)
            review = _draft_review_text(draft)
            on_image(image)
            data_reviewed_revision = draft.revision
            return ('A screenshot was rendered for the user, but this model cannot see images. '
                    'Inspect the JSON below and correct errors using the editor tools. ' + review)

        async def handle(invocation):
            nonlocal calls, limit_hit, last_activity
            async with lock:
                name = invocation.tool_name
                if calls >= self.max_calls or cancel.is_set() or name not in allowed:
                    limit_hit = True
                    return ToolResult(text_result_for_llm='Tool limit or access denied.', result_type='failure')
                calls += 1
                last_activity = time.monotonic()
                progress(tr('ai.copilot_data_review') if name == 'create_screenshot' and not vision else name)
                try:
                    if name == 'create_screenshot' and not vision:
                        return ToolResult(text_result_for_llm=render_for_data_review(invocation.arguments or {}))
                    output = execute_tool(draft, name, invocation.arguments or {}, on_image)
                    txt, images = _parts(output)
                    return ToolResult(text_result_for_llm=txt,
                                      binary_results_for_llm=[ToolBinaryResult(data=image, mime_type='image/png')
                                                               for image in images] or None)
                except (ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
                    return ToolResult(text_result_for_llm=str(exc)[:500], result_type='failure')
                finally:
                    last_activity = time.monotonic()
                    progress(waiting)

        def handle_event(event):
            # The SDK dispatches session events from its own transport; publish public
            # activity only, never raw thinking, tool arguments, or SDK error text.
            nonlocal last_activity, last_error
            kind = getattr(event.type, 'value', event.type)
            if kind == 'session.error':
                data = event.data
                last_error = (getattr(data, 'status_code', None), getattr(data, 'error_type', None))
            if kind in ('assistant.turn_start', 'assistant.reasoning_delta', 'assistant.streaming_delta',
                        'assistant.message_delta', 'assistant.message', 'tool.execution_start',
                        'tool.execution_progress', 'tool.execution_complete', 'session.error'):
                last_activity = time.monotonic()
            if kind == 'assistant.message_delta':
                progress(tr('ai.copilot_answer', model=model))
            elif kind in ('assistant.turn_start', 'assistant.reasoning_delta', 'tool.execution_complete'):
                progress(waiting)

        async def send_with_activity(message, blobs):
            nonlocal last_activity, last_error
            last_activity = time.monotonic()
            last_error = None
            progress(waiting)
            task = asyncio.create_task(session.send_and_wait(
                message, attachments=blobs, timeout=self.timeout,
                max_tool_turns=self.max_calls + 2, agent_mode='interactive'))
            try:
                while not task.done():
                    if time.monotonic() - last_activity >= COPILOT_IDLE_TIMEOUT:
                        raise _copilot_error(waiting, TimeoutError())
                    await asyncio.wait({task}, timeout=0.2)
                response = task.result()
                if response is None and last_error is not None:
                    raise _copilot_error(waiting, status=last_error[0], category=last_error[1])
                return response
            except AgentError:
                raise
            except Exception as exc:
                status, category = last_error or (None, None)
                raise _copilot_error(waiting, exc, status=status, category=category) from None
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

        definitions = editor_tools(draft)
        allowed = {tool['name'] for tool in definitions}
        try:
            await _copilot_stage(tr('ai.copilot_start'), client.start(), progress)
            models = await _copilot_models(client, progress)
            model = _select_copilot_model(models, self.provider.model)
            if not models:
                raise AgentError(tr('ai.github_login_no_models'))
            if model not in models:
                raise AgentError(tr('ai.copilot_model_error'))
            vision = models[model]
            if attachments and not vision:
                # Do not silently drop a reference the user explicitly attached.
                raise AgentError(tr('ai.copilot_no_vision_attachment'))
            waiting = tr('ai.copilot_wait', model=model)
            review_instruction = 'Do not skip the visual review.'
            rules = RULES
            if not vision:
                # Override both the default and any saved prompt requesting visual
                # review: this session's selected model has no declared vision.
                rules = RULES.replace(
                    'After editing, call create_screenshot and visually assess the actual rendered result; correct errors when needed.',
                    'After editing, inspect the actual draft JSON and correct errors when needed.')
                review_instruction = (
                    'This model cannot receive images. Even if earlier instructions request visual review, '
                    'never claim to see a screenshot. create_screenshot renders a preview for the user '
                    'and returns actual project JSON for you. Inspect the JSON instead (read smaller '
                    'regions or objects if needed) and correct errors before finalizing.')
                definitions = [
                    dict(tool, description='Render a preview for the user and return current draft JSON '
                         'for textual inspection. Correct errors before finishing. For 3D, rotation is 0–3.')
                    if tool['name'] == 'create_screenshot' else tool for tool in definitions]
            instructions = '\n\n'.join((rules, prefix, suffix,
                'Use the supplied editor context before calling read tools. For a simple sprite, '
                'prefer one complete rectangular set_pixels patch rather than many small calls.',
                review_instruction))
            session = await _copilot_stage(
                tr('ai.copilot_session', model=model), client.create_session(
                    model=model, system_message={'mode': 'replace', 'content': instructions},
                    tools={'definitions': [Tool(name=tool['name'], description=tool['description'],
                                                parameters=tool['parameters'], handler=handle, skip_permission=True)
                                           for tool in definitions],
                           'available_tools': ['custom:' + tool['name'] for tool in definitions],
                           'excluded_tools': ['builtin:*', 'mcp:*'],
                           'manage_schedule_enabled': False, 'search': {'enabled': False}},
                    inference={'allow_multiple_tool_calls': False},
                    working_directory=workspace, config_directory=workspace,
                    enable_config_discovery=False,
                    hooks={'enable_repository_hooks': False, 'enable_host_hooks': False, 'directories': []},
                    git={'enable_host_git_operations': False, 'coauthor_enabled': False},
                    instructions={'skip_custom_instructions': True, 'on_demand_discovery': False,
                                  'include_additional_directories': False, 'directories': []},
                    agents={'included_builtin_agents': [], 'definitions': [], 'local_discovery_only': True,
                            'directories': []},
                    skills={'enabled': False, 'included_builtin_skills': [], 'directories': []},
                    mcp={'servers': {}, 'oauth_token_storage': 'in-memory'},
                    state={'enable_cross_session_store': False, 'skip_embedding_retrieval': True,
                           'embedding_cache_storage': 'in-memory', 'memory': {'enabled': False}},
                    github={'telemetry_enabled': False},
                    extensions={'enabled': False}, plugins={'directories': []},
                    experiments={'enable_experimental_mode': False},
                    filesystem={'track_file_changes': False, 'additional_directories': []},
                    events={'streaming': True}),
                progress)
            session.on(handle_event)
            context = draft.summary()
            # Small pixel projects can be sent in one compact message to avoid multiple
            # network round trips just to read the dimensions, selection, palette and rows.
            if draft.kind == '2D' and draft.document.width * draft.document.height <= 4096:
                small_context = {'project': draft.read_project(), 'selection': draft.selection}
                try:
                    context_text = _json_text(small_context)
                except ValueError:
                    context_text = _json_text(context)
            else:
                context_text = _json_text(context)
            transcript = json.dumps(history, ensure_ascii=False)
            message = 'Previous chat (context only): ' + transcript + '\n\nCurrent editor: ' + context_text + '\n\n' + prompt
            blobs = [{'type': 'blob', 'data': image_input(image)['image_url'].split(',', 1)[1],
                      'mimeType': 'image/png', 'displayName': 'editor-image.png'} for image in attachments]
            for _ in range(self.max_calls + 2):
                response = await send_with_activity(message, blobs)
                if cancel.is_set() or limit_hit:
                    raise AgentError('Лимит инструментов или отмена. Черновик не применён.')
                if response is None:
                    raise AgentError('GitHub Copilot: ответ не получен.')
                reviewed = draft.reviewed_revision if vision else data_reviewed_revision
                if not draft.changed or reviewed == draft.revision:
                    result = getattr(response.data, 'content', '') or 'Готово.'
                    if not vision and (draft.changed or data_reviewed_revision >= 0):
                        result += '\n\n' + tr('ai.copilot_text_review_note')
                    return result
                if calls >= self.max_calls:
                    raise AgentError('Нет проверки черновика в пределах лимита инструментов.')
                calls += 1
                if vision:
                    progress('create_screenshot')
                    image = draft.screenshot()
                    on_image(image)
                    draft.reviewed_revision = draft.revision
                    blobs = [{'type': 'blob', 'data': image_input(image)['image_url'].split(',', 1)[1],
                              'mimeType': 'image/png', 'displayName': 'draft.png'}]
                    message = 'Inspect the attached actual draft render. Correct errors before finalizing.'
                else:
                    progress(tr('ai.copilot_data_review'))
                    message = render_for_data_review({})
                    blobs = []
            raise AgentError('Лимит запросов. Черновик не применён.')
        except (AgentError, asyncio.CancelledError):
            if session is not None:
                try:
                    await asyncio.wait_for(session.abort(), 3)
                except Exception:
                    pass
            raise
        finally:
            await _stop_copilot(client, session)
