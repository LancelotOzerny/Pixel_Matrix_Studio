"""OpenAI Responses API adapter and bounded function-call loop."""
import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .draft import MAX_CONTEXT, image_input


class AgentError(RuntimeError):
    pass


def _tool(name, description, properties=None, required=()):
    return {'type': 'function', 'name': name, 'description': description,
            'parameters': {'type': 'object', 'properties': properties or {},
                           'required': list(required), 'additionalProperties': False},
            'strict': False}


COORDINATES = {'type': 'array', 'items': {'type': 'integer'}}
TOOL_DEFINITIONS = [
    _tool('get_project', 'Read compact project JSON. Large projects: request a 2D region [x,y,w,h] or a 3D object index.',
          {'object_index': {'type': 'integer'}, 'region': COORDINATES}),
    _tool('get_selection', 'Get current 2D selection bounds (right and bottom exclusive) or selected 3D local cells and object index.'),
    _tool('get_palette', 'Get the current color palette.'),
    _tool('set_pixels', 'Edit a 2D rectangular patch. origin is local [x,y], top left, zero-based. '
          'All characters must occur in palette (single-character keys, #RRGGBB or #RRGGBBAA or null for erasure). '
          'Unspecified pixels remain intact; fixed bounds cannot be exceeded.',
          {'origin': COORDINATES, 'palette': {'type': 'object', 'additionalProperties': {'type': ['string', 'null']}},
           'rows': {'type': 'array', 'items': {'type': 'string'}}}, ('origin', 'palette', 'rows')),
    _tool('resize_canvas', 'Resize 2D canvas anchored on top-left without cropping existing opaque pixels.',
          {'size': COORDINATES}, ('size',)),
    _tool('set_voxels', 'Edit one 3D object by a voxel JSON patch; origin is world [x,y,z]. '
          'object_index -1 creates a new object; null palette entries erase cells in supplied layers. '
          'model uses mode=voxel, size=[width,depth,height], palette, optional heights (0.25/0.5/0.75/1), '
          'layers=[{z,pixels:[row,...]}]. Only supplied z layers are changed.',
          {'object_index': {'type': 'integer'}, 'origin': COORDINATES, 'model': {'type': 'object',
              'properties': {
                  'mode': {'type': 'string', 'enum': ['voxel']},
                  'size': COORDINATES,
                  'palette': {'type': 'object', 'additionalProperties': {'type': ['string', 'null']}},
                  'heights': {'type': 'object', 'additionalProperties': {'type': 'number'}},
                  'layers': {'type': 'array', 'items': {'type': 'object', 'properties': {
                      'z': {'type': 'integer'}, 'pixels': {'type': 'array', 'items': {'type': 'string'}}},
                      'required': ['z', 'pixels'], 'additionalProperties': False}},
              }, 'required': ['size', 'palette', 'layers'], 'additionalProperties': False}},
          ('object_index', 'origin', 'model')),
    _tool('create_screenshot', 'Render the current draft as a real image for visual inspection. '
          'For 3D choose rotation 0–3 (quarter turns) to inspect different sides. '
          'Call this after editing, and correct any visible mistakes before finishing.',
          {'rotation': {'type': 'integer', 'minimum': 0, 'maximum': 3}}),
]

RULES = (
    'You are operating only on an isolated draft in Pixel Matrix Studio. Use the provided tools, not code execution. '
    'Never claim to have edited the project without a successful tool call. '
    'Only edit what the user asks for. Coordinates and canvas bounds are provided by the tools. '
    'After editing, call create_screenshot and visually assess the actual rendered result; correct errors when needed. '
    'You can edit only the draft; you cannot apply it to the live project. Never claim that changes have been applied. '
    'The editor applies the draft only on explicit user approval. Do not generate full JSON in chat when a tool can edit the draft.'
)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class OpenAIProvider:
    label = 'ChatGPT'
    endpoint = 'https://api.openai.com/v1/responses'
    models_endpoint = 'https://api.openai.com/v1/models'

    def __init__(self, api_key, model, max_tokens=6144):
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.max_tokens = max_tokens

    def _redact(self, value):
        # Even a legitimate OpenAI error can quote an invalid credential.
        text = str(value)
        if self.api_key:
            text = text.replace(self.api_key, '[redacted]')
        text = re.sub(r'(?i)\b(?:sk|sess)-[a-z0-9_*.\-]+', '[redacted]', text)
        text = re.sub(r'(?i)\bBearer\s+\S+', 'Bearer [redacted]', text)
        return ' '.join(text.split())[:600]

    def _http_error(self, exc, *, generation):
        detail = {
            400: 'Model or request is unsupported.',
            401: 'Invalid API key.',
            403: 'Access denied.',
            404: 'Model or endpoint not found. Check the model in AI Agent settings.',
            429: 'Rate or billing limit reached.',
        }.get(exc.code, 'Request failed.')
        code = ''
        try:
            # Only display a bounded, sanitized JSON error message, not HTML or raw headers.
            payload = json.loads(exc.read(65536))
            error = payload.get('error', {})
            if isinstance(error, dict):
                if isinstance(error.get('message'), str) and error['message'].strip():
                    detail = self._redact(error['message'])
                raw_code = error.get('code') or error.get('type')
                if isinstance(raw_code, str):
                    code = self._redact(raw_code)
        except (ValueError, TypeError, OSError, AttributeError):
            pass
        finally:
            exc.close()
        if generation and exc.code == 404 and self.model in ('gpt-5-mini', 'gpt-5-mini-2025-08-07'):
            detail += ' GPT-5 mini was retired. Select an available model (e.g. gpt-6.1-terra) in settings.'
        elif code == 'model_not_found':
            detail += ' Load the available models in AI Agent settings.'
        if exc.code == 429:
            if code in ('rate_limit_exceeded', 'slow_down'):
                detail += ' Wait before retrying or reduce the token limit.'
                delay = exc.headers.get('Retry-After', '') if exc.headers else ''
                if re.fullmatch(r'\d{1,8}', delay):
                    detail += f' Retry after {delay} sec.'
            elif code in ('insufficient_quota', 'billing_not_active', 'credit_balance_exhausted',
                          'api_key_spend_limit_exceeded', 'project_spend_limit_exceeded',
                          'organization_spend_limit_exceeded', 'organization_usage_limit_exceeded'):
                detail += ' Check API billing and usage limits before retrying.'
        return AgentError(f'OpenAI HTTP {exc.code}' + (f' [{code}]' if code else '') + f': {detail}')

    def _request_json(self, url, method, timeout, payload=None):
        if not self.api_key:
            raise AgentError('OpenAI API key is missing.')
        request = Request(url, data=json.dumps(payload).encode() if payload is not None else None,
                          headers={'Authorization': 'Bearer ' + self.api_key,
                                   'Content-Type': 'application/json'}, method=method)
        try:
            with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            raise self._http_error(exc, generation=method == 'POST') from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise AgentError('OpenAI connection failed or timed out.') from None

    def list_models(self, timeout=15):
        """Read the real model IDs for this key, without submitting a generation request."""
        result = self._request_json(self.models_endpoint, 'GET', timeout)
        models = result.get('data') if isinstance(result, dict) else None
        if not isinstance(models, list):
            raise AgentError('OpenAI returned an invalid model list.')
        ids = {item['id'] for item in models
               if isinstance(item, dict) and isinstance(item.get('id'), str)
               and re.fullmatch(r'[A-Za-z0-9._:-]{1,256}', item['id'])}
        # The API list does not advertise capabilities. Keep manual entry and show all
        # available IDs; the editor needs an image-capable model with function tools.
        return sorted(ids)

    def request(self, items, instructions, tools, timeout):
        payload = {'model': self.model, 'instructions': instructions, 'input': items,
                   'tools': tools, 'parallel_tool_calls': False, 'store': False,
                   'include': ['reasoning.encrypted_content'], 'max_output_tokens': self.max_tokens}
        return self._request_json(self.endpoint, 'POST', timeout, payload)


def _json_text(data):
    text = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    if len(text) > MAX_CONTEXT:
        raise ValueError('Too much project data. Read a smaller region or object.')
    return text


def execute_tool(draft, name, arguments, on_image):
    if not isinstance(arguments, dict):
        raise ValueError('Expected JSON object arguments.')
    if name == 'create_screenshot':
        image = draft.screenshot(**arguments)
        draft.reviewed_revision = draft.revision
        on_image(image)
        return [{'type': 'input_text', 'text': f'Actual draft render, revision {draft.revision}.'}, image_input(image)]
    if name == 'get_project':
        return _json_text(draft.read_project(**arguments))
    if name == 'get_selection':
        return _json_text(draft.selection)
    if name == 'get_palette':
        return _json_text(draft.palette())
    if name in ('set_pixels', 'set_voxels', 'resize_canvas'):
        return _json_text(getattr(draft, name)(**arguments))
    raise ValueError('Unknown tool.')


def editor_tools(draft):
    return [tool for tool in TOOL_DEFINITIONS
            if tool['name'] not in (('set_voxels',) if draft.kind == '2D'
                                    else ('set_pixels', 'resize_canvas'))]


class AgentSession:
    """Provider-independent tool orchestration, with explicit request and time budgets."""

    def __init__(self, provider, *, max_calls=12, timeout=240):
        self.provider = provider
        self.max_calls = max_calls
        self.timeout = timeout

    def run(self, draft, history, prompt, attachments, prefix, suffix, cancel, progress, on_image):
        context = _json_text(draft.summary())
        instructions = '\n\n'.join((RULES, prefix, suffix))
        content = [{'type': 'input_text', 'text': prompt + '\n\nCurrent editor: ' + context}]
        content.extend(image_input(image) for image in attachments)
        items = list(history) + [{'role': 'user', 'content': content}]
        definitions = editor_tools(draft)
        allowed = {tool['name'] for tool in definitions}
        calls = 0
        deadline = time.monotonic() + self.timeout
        for _ in range(self.max_calls + 3):
            remaining = deadline - time.monotonic()
            if cancel.is_set() or remaining <= 0:
                raise AgentError('Request cancelled or time limit reached.')
            progress(getattr(self.provider, 'label', 'ChatGPT') + '…')
            response = self.provider.request(items, instructions, definitions,
                                             min(getattr(self.provider, 'request_timeout', 90), remaining))
            if cancel.is_set():
                raise AgentError('Request cancelled.')
            if response.get('status') != 'completed':
                raise AgentError('Model response incomplete. Try a smaller request or increase the output limit.')
            output = response.get('output', [])
            items.extend(output)
            function_calls = [item for item in output if item.get('type') == 'function_call']
            if function_calls:
                for call in function_calls:
                    calls += 1
                    if calls > self.max_calls or cancel.is_set() or time.monotonic() >= deadline:
                        raise AgentError('Tool-call limit reached. Draft was not applied.')
                    name = call.get('name', '')
                    progress(name)
                    try:
                        if name not in allowed:
                            raise ValueError('Tool unavailable in this project.')
                        result = execute_tool(draft, name, json.loads(call['arguments']), on_image)
                    except (ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
                        result = _json_text({'error': str(exc)[:500]})
                    items.append({'type': 'function_call_output', 'call_id': call['call_id'], 'output': result})
                continue
            messages = [part for item in output if item.get('type') == 'message'
                        for part in item.get('content', [])]
            if any(part.get('type') == 'refusal' for part in messages):
                raise AgentError('The model declined this request.')
            text = '\n'.join(part['text'] for part in messages if part.get('type') == 'output_text').strip()
            if draft.changed and draft.reviewed_revision != draft.revision:
                # A model occasionally forgets to inspect its work. Send an actual image,
                # not a description or an unrendered JSON string, before accepting any result.
                calls += 1
                if calls > self.max_calls:
                    raise AgentError('No visual check within the tool-call limit. Draft was not applied.')
                progress('create_screenshot')
                image = draft.screenshot()
                on_image(image)
                draft.reviewed_revision = draft.revision
                items.append({'role': 'user', 'content': [
                    {'type': 'input_text', 'text': 'Inspect this actual draft render. Correct any errors before finalizing.'},
                    image_input(image)]})
                continue
            return text or 'Готово.'
        raise AgentError('Request limit reached. Draft was not applied.')
