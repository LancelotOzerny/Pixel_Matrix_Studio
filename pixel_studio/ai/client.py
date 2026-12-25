"""OpenAI Responses API adapter and bounded function-call loop."""
import json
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
    'The user must approve the draft before it changes the editor. Do not generate full JSON in chat when a tool can apply it.'
)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class OpenAIProvider:
    endpoint = 'https://api.openai.com/v1/responses'

    def __init__(self, api_key, model, max_tokens=6144):
        self.api_key = api_key
        self.model = model
        self.max_tokens = max_tokens

    def request(self, items, instructions, tools, timeout):
        payload = {'model': self.model, 'instructions': instructions, 'input': items,
                   'tools': tools, 'parallel_tool_calls': False, 'store': False,
                   'include': ['reasoning.encrypted_content'], 'max_output_tokens': self.max_tokens}
        request = Request(self.endpoint, data=json.dumps(payload).encode(),
                          headers={'Authorization': 'Bearer ' + self.api_key,
                                   'Content-Type': 'application/json'}, method='POST')
        try:
            with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            # Never include the raw provider payload or credentials in logs/UI.
            detail = {401: 'Invalid API key.', 403: 'Access denied.',
                      429: 'Rate or billing limit reached.', 400: 'Model or request is unsupported.'}
            raise AgentError(f'OpenAI HTTP {exc.code}: {detail.get(exc.code, "Request failed.")}') from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise AgentError('OpenAI connection failed or timed out.') from None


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
        definitions = [tool for tool in TOOL_DEFINITIONS
                       if tool['name'] not in (('set_voxels',) if draft.kind == '2D'
                                               else ('set_pixels', 'resize_canvas'))]
        calls = 0
        deadline = time.monotonic() + self.timeout
        for _ in range(self.max_calls + 3):
            remaining = deadline - time.monotonic()
            if cancel.is_set() or remaining <= 0:
                raise AgentError('Request cancelled or time limit reached.')
            progress('ChatGPT…')
            response = self.provider.request(items, instructions, definitions, min(90, remaining))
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
