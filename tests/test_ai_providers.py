import base64
from io import BytesIO
from threading import Event
from types import SimpleNamespace, ModuleType
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from PIL import Image

from pixel_studio.ai.client import AgentError, AgentSession, OpenAIProvider
from pixel_studio.ai.providers import (CopilotAgentSession, CopilotProvider, OllamaProvider, create_provider,
                                      create_session, launch_copilot_login)
from pixel_studio.ui.panels.ai_agent import AgentPanel
from test_ai_agent import pixel_draft


class ProviderTests(unittest.TestCase):
    def test_select_provider(self):
        self.assertIsInstance(create_provider('OpenAI', 'gpt-test'), OpenAIProvider)
        self.assertIsInstance(create_provider('Ollama', 'qwen3-vl:4b'), OllamaProvider)
        provider = create_provider('GitHub Copilot', 'auto')
        self.assertIsInstance(create_session(provider, 12), CopilotAgentSession)
        with self.assertRaises(AgentError):
            create_provider('other', 'test')

    def test_local_only(self):
        for url in ('https://localhost:11434', 'http://example.org:11434',
                    'http://localhost@evil.example', 'http://127.0.0.1/api', 'http://localhost:70000'):
            with self.subTest(url=url), self.assertRaises(AgentError):
                OllamaProvider(url, 'test')
        self.assertEqual(OllamaProvider('http://localhost:11434/', 'test').base_url,
                         'http://127.0.0.1:11434')

    def test_ollama_draft_and_screenshot(self):
        _, draft = pixel_draft()
        provider = OllamaProvider('http://localhost:11434', 'local')
        calls = [
            {'models': [{'name': 'local'}, {'name': 'model:cloud', 'remote_host': 'example.org'}]},
            {'capabilities': ['vision', 'tools']},
            {'done': True, 'message': {'tool_calls': [{'function': {'name': 'set_pixels', 'arguments':
                {'origin': [0, 0], 'palette': {'r': '#ff0000'}, 'rows': ['r']}}}]}},
            {'done': True, 'message': {'tool_calls': [{'function': {'name': 'create_screenshot', 'arguments': {}}}]}},
            {'done': True, 'message': {'content': 'Готово'}},
        ]
        seen = []
        with patch.object(provider, '_request_json', side_effect=calls) as request:
            result = AgentSession(provider).run(draft, [], 'Рисуй', [], '', '', Event(), lambda _: None, seen.append)
        self.assertEqual(result, 'Готово')
        self.assertEqual(draft.document.to_image().getpixel((0, 0)), (255, 0, 0, 255))
        self.assertEqual(len(seen), 1)
        payload = request.call_args_list[-1].args[2]
        self.assertEqual(payload['messages'][-2]['role'], 'tool')
        self.assertEqual(payload['messages'][-1]['role'], 'user')
        image = Image.open(BytesIO(base64.b64decode(payload['messages'][-1]['images'][0])))
        self.assertEqual(image.size, seen[0].size)
        self.assertEqual(draft.reviewed_revision, draft.revision)

    def test_ollama_rejects_text_only_and_remote_model(self):
        for metadata in ({'capabilities': ['tools']}, {'capabilities': ['vision', 'tools'], 'remote_host': 'remote'}):
            provider = OllamaProvider('http://localhost:11434', 'local')
            with patch.object(provider, '_request_json', side_effect=[
                {'models': [{'name': 'local'}]}, metadata
            ]), self.assertRaises(AgentError):
                provider.request([], '', [], 30)

    def test_copilot_login_launches_official_web_flow(self):
        with patch('pixel_studio.ai.providers.shutil.which', return_value='/usr/bin/copilot'), \
             patch('pixel_studio.ai.providers.subprocess.Popen') as popen:
            launch_copilot_login()
        self.assertEqual(popen.call_args.args[0], ['/usr/bin/copilot', 'login', '--web-flow'])

    def test_copilot_editor_only_and_screenshot_attachment(self):
        original, draft = pixel_draft()
        module = ModuleType('copilot.tools')
        module.Tool = module.ToolResult = module.ToolBinaryResult = SimpleNamespace
        client = MagicMock()
        client.start = AsyncMock()
        client.stop = AsyncMock()
        client.get_auth_status = AsyncMock(return_value=SimpleNamespace(is_authenticated=True))
        client.list_models = AsyncMock(return_value=[
            SimpleNamespace(id='gpt-vision', capabilities=SimpleNamespace(supports=SimpleNamespace(vision=True))),
            SimpleNamespace(id='text-only', capabilities=SimpleNamespace(supports=SimpleNamespace(vision=False))),
        ])
        session = MagicMock()
        session.abort = AsyncMock()
        session.disconnect = AsyncMock()
        kwargs = {}

        async def create(**options):
            kwargs.update(options)
            return session

        received = []
        async def send(prompt, **options):
            received.append(options)
            if len(received) == 1:
                tools = {item.name: item for item in kwargs['tools']['definitions']}
                result = await tools['set_pixels'].handler(SimpleNamespace(
                    tool_name='set_pixels', arguments={'origin': [0, 0], 'palette': {'r': '#ff0000'}, 'rows': ['r']}))
                self.assertIn('canvas_bounds', result.text_result_for_llm)
            return SimpleNamespace(data=SimpleNamespace(content='Готово'))

        session.send_and_wait = AsyncMock(side_effect=send)
        client.create_session = AsyncMock(side_effect=create)
        with patch.dict(sys.modules, {'copilot.tools': module}), \
             patch('pixel_studio.ai.providers._copilot_client', return_value=client):
            result = CopilotAgentSession(CopilotProvider('auto')).run(
                draft, [], 'Рисуй', [], '', '', Event(), lambda _: None, lambda _: None)
        self.assertEqual(result, 'Готово')
        self.assertEqual(len(received), 2)
        self.assertEqual(received[-1]['attachments'][0]['mimeType'], 'image/png')
        self.assertEqual(kwargs['model'], 'gpt-vision')
        self.assertEqual(kwargs['tools']['excluded_tools'], ['builtin:*', 'mcp:*'])
        self.assertTrue(all(name.startswith('custom:') for name in kwargs['tools']['available_tools']))
        self.assertFalse(kwargs['enable_config_discovery'])
        self.assertEqual(original.pixels, ('....',) * 3)
        self.assertEqual(draft.reviewed_revision, draft.revision)
        client.stop.assert_awaited_once()

    def test_enter_and_shift_enter_handlers(self):
        panel = MagicMock()
        panel.job = None
        self.assertEqual(AgentPanel._send_key(panel, None), 'break')
        panel.send.assert_called_once()
        panel.job = ('active', Event())
        AgentPanel._send_key(panel, None)
        panel.send.assert_called_once()
        panel.input.tag_ranges.return_value = ()
        self.assertEqual(AgentPanel._newline_key(panel, None), 'break')
        panel.input.insert.assert_called_once_with('insert', '\n')


if __name__ == '__main__':
    unittest.main()
