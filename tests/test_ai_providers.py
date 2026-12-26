import asyncio
import base64
from io import BytesIO
from pathlib import Path
import os
from queue import Queue
from tempfile import TemporaryDirectory
import time
from threading import Event
from types import SimpleNamespace, ModuleType
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from PIL import Image

from pixel_studio.ai.client import AgentError, AgentSession, OpenAIProvider
from pixel_studio.ai.providers import (CopilotAgentSession, CopilotProvider, OllamaProvider, create_provider,
                                      create_session, launch_copilot_login, _prepare_copilot_runtime,
                                      _auto_copilot_model, _copilot_error, _copilot_client, _copilot_home,
                                      _select_copilot_model)
from pixel_studio.ui.panels.ai_agent import AgentPanel, AgentJob, Conversation
from pixel_studio.ui.dialogs.settings import SettingsMixin
from pixel_studio.core.localization import tr
from test_ai_agent import pixel_draft, voxel_draft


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
        self.assertEqual(popen.call_args.kwargs['env']['COPILOT_HOME'], str(_copilot_home()))

    def test_copilot_client_can_reuse_cli_keychain(self):
        module = ModuleType('copilot')
        module.CopilotClient = MagicMock()
        module.RuntimeConnection = MagicMock()
        with TemporaryDirectory() as home, TemporaryDirectory() as workspace, \
             patch.dict(os.environ, {'COPILOT_HOME': home}), \
             patch.dict(sys.modules, {'copilot': module}):
            _copilot_client('/runtime', workspace)
            module.RuntimeConnection.for_spawned_stdio.assert_called_once_with(
                path='/runtime', base_directory=str(Path(home).resolve()), working_directory=workspace)
        self.assertEqual(module.CopilotClient.call_args.kwargs['mode'], 'coding-agent')
        self.assertTrue(module.CopilotClient.call_args.kwargs['github']['use_logged_in_user'])

    def test_copilot_model_list_requires_sdk_authentication(self):
        client = MagicMock()
        client.start = AsyncMock()
        client.stop = AsyncMock()
        client.get_auth_status = AsyncMock(return_value=SimpleNamespace(is_authenticated=False))
        client.list_models = AsyncMock()
        with patch('pixel_studio.ai.providers._prepare_copilot_runtime', new=AsyncMock(return_value='/runtime')), \
             patch('pixel_studio.ai.providers._copilot_client', return_value=client):
            with self.assertRaisesRegex(AgentError, 'SDK не видит авторизацию'):
                CopilotProvider('auto').list_models()
            client.list_models.assert_not_awaited()
            client.get_auth_status.return_value = SimpleNamespace(is_authenticated=True)
            client.list_models.return_value = [
                SimpleNamespace(id='vision', capabilities=SimpleNamespace(supports=SimpleNamespace(vision=True))),
                SimpleNamespace(id='text', capabilities=SimpleNamespace(supports=SimpleNamespace(vision=False))),
                SimpleNamespace(id='auto'),
            ]
            self.assertEqual(CopilotProvider('auto').list_models(), ['auto', 'text', 'vision'])
        self.assertEqual(client.stop.await_count, 2)

    def test_cli_exit_only_starts_sdk_verification(self):
        dialog = MagicMock()
        button = MagicMock()
        status = MagicMock()
        process = MagicMock()
        process.poll.return_value = 0
        with patch('pixel_studio.ui.dialogs.settings.launch_copilot_login', return_value=process):
            SettingsMixin._login_github(dialog, button, status)
            dialog.after.call_args.args[1]()
        dialog._verify_github_login.assert_called_once_with(button, status)
        self.assertEqual(status.configure.call_args.kwargs['text'], tr('ai.github_login_wait'))
        button.state.assert_called_once_with(['disabled'])

    def test_login_feedback_reflects_sdk_verification(self):
        for result, text in [(['vision'], tr('ai.github_login_ok', count=1)),
                             (['text', 'auto'], tr('ai.github_login_ok', count=2)),
                             ([], tr('ai.github_login_no_models')),
                             (AgentError('SDK не видит авторизацию'), 'SDK не видит авторизацию')]:
            with self.subTest(result=result):
                dialog = MagicMock()
                button = MagicMock()
                status = MagicMock()
                provider = MagicMock()
                if isinstance(result, Exception):
                    provider.list_models.side_effect = result
                else:
                    provider.list_models.return_value = result
                with patch('pixel_studio.ui.dialogs.settings.create_provider', return_value=provider), \
                     patch('pixel_studio.ui.dialogs.settings.Thread') as thread:
                    thread.side_effect = lambda target, daemon: SimpleNamespace(start=target)
                    SettingsMixin._verify_github_login(dialog, button, status)
                    dialog.after.call_args.args[1]()
                self.assertEqual(status.configure.call_args.kwargs['text'], text)
                button.state.assert_called_once_with(['!disabled'])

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
        progress = []
        async def send(prompt, **options):
            received.append(options)
            if len(received) == 1:
                tools = {item.name: item for item in kwargs['tools']['definitions']}
                result = await tools['set_pixels'].handler(SimpleNamespace(
                    tool_name='set_pixels', arguments={'origin': [0, 0], 'palette': {'r': '#ff0000'}, 'rows': ['r']}))
                self.assertIn('canvas_bounds', result.text_result_for_llm)
                self.assertIn('"pixels"', prompt)
                kwargs_callback = session.on.call_args.args[0]
                kwargs_callback(SimpleNamespace(type='assistant.message_delta', data=SimpleNamespace(
                    delta_content='Готово'), agent_id=None))
            return SimpleNamespace(data=SimpleNamespace(content='Готово'))

        session.send_and_wait = AsyncMock(side_effect=send)
        client.create_session = AsyncMock(side_effect=create)
        with patch.dict(sys.modules, {'copilot.tools': module}), \
             patch('pixel_studio.ai.providers._prepare_copilot_runtime', new=AsyncMock(return_value='/runtime')), \
             patch('pixel_studio.ai.providers._copilot_client', return_value=client):
            result = CopilotAgentSession(CopilotProvider('auto')).run(
                draft, [], 'Рисуй', [], '', '', Event(), progress.append, lambda _: None)
        self.assertEqual(result, 'Готово')
        self.assertEqual(len(received), 2)
        self.assertEqual(received[-1]['attachments'][0]['mimeType'], 'image/png')
        self.assertEqual(kwargs['model'], 'gpt-vision')
        self.assertEqual(kwargs['tools']['excluded_tools'], ['builtin:*', 'mcp:*'])
        self.assertTrue(all(name.startswith('custom:') for name in kwargs['tools']['available_tools']))
        self.assertFalse(kwargs['enable_config_discovery'])
        self.assertEqual(kwargs['working_directory'], kwargs['config_directory'])
        self.assertFalse(Path(kwargs['working_directory']).exists())
        self.assertFalse(kwargs['hooks']['enable_host_hooks'])
        self.assertFalse(kwargs['hooks']['enable_repository_hooks'])
        self.assertFalse(kwargs['git']['enable_host_git_operations'])
        self.assertTrue(kwargs['instructions']['skip_custom_instructions'])
        self.assertFalse(kwargs['instructions']['on_demand_discovery'])
        self.assertFalse(kwargs['skills']['enabled'])
        self.assertFalse(kwargs['extensions']['enabled'])
        self.assertFalse(kwargs['state']['memory']['enabled'])
        self.assertFalse(kwargs['state']['enable_cross_session_store'])
        self.assertFalse(kwargs['github']['telemetry_enabled'])
        self.assertFalse(kwargs['tools']['manage_schedule_enabled'])
        self.assertFalse(kwargs['tools']['search']['enabled'])
        self.assertEqual(kwargs['mcp']['servers'], {})
        self.assertTrue(kwargs['events']['streaming'])
        self.assertIn(tr('ai.copilot_prepare'), progress)
        self.assertIn(tr('ai.copilot_auth'), progress)
        self.assertIn(tr('ai.copilot_answer', model='gpt-vision'), progress)
        self.assertIn('set_pixels', progress)
        self.assertEqual(original.pixels, ('....',) * 3)
        self.assertEqual(draft.reviewed_revision, draft.revision)
        client.stop.assert_awaited_once()


    def test_copilot_text_models_edit_and_review_json(self):
        for kind, requested, advertised, calls_screenshot in [
            ('2D', 'auto', 'gpt-text', False),
            ('2D', 'gpt-text', 'gpt-text', True),
            ('3D', 'auto', 'auto', False),
        ]:
            with self.subTest(kind=kind, requested=requested, advertised=advertised,
                              calls_screenshot=calls_screenshot):
                original, draft = pixel_draft() if kind == '2D' else voxel_draft()
                module = ModuleType('copilot.tools')
                module.Tool = module.ToolResult = module.ToolBinaryResult = SimpleNamespace
                client = MagicMock(start=AsyncMock(), stop=AsyncMock())
                client.get_auth_status = AsyncMock(return_value=SimpleNamespace(is_authenticated=True))
                client.list_models = AsyncMock(return_value=[SimpleNamespace(id=advertised)])
                session = MagicMock(abort=AsyncMock(), disconnect=AsyncMock())
                client.create_session = AsyncMock(return_value=session)
                seen = []
                previews = []
                statuses = []

                async def send(prompt, **options):
                    seen.append(prompt)
                    self.assertEqual(options['attachments'], [])
                    if len(seen) == 1:
                        config = client.create_session.call_args.kwargs
                        self.assertEqual(config['model'], advertised)
                        self.assertIn('never claim to see a screenshot', config['system_message']['content'])
                        tools = {item.name: item for item in config['tools']['definitions']}
                        if kind == '2D':
                            await tools['set_pixels'].handler(SimpleNamespace(
                                tool_name='set_pixels', arguments={
                                    'origin': [0, 0], 'palette': {'r': '#ff0000'}, 'rows': ['r']}))
                        else:
                            await tools['set_voxels'].handler(SimpleNamespace(
                                tool_name='set_voxels', arguments={
                                    'object_index': 0, 'origin': [2, 1, 1],
                                    'model': {'mode': 'voxel', 'size': [1, 1, 1],
                                              'palette': {'r': '#ff0000'},
                                              'layers': [{'z': 0, 'pixels': ['r']}]}}))
                        if calls_screenshot:
                            result = await tools['create_screenshot'].handler(SimpleNamespace(
                                tool_name='create_screenshot', arguments={}))
                            self.assertIn('Current draft JSON', result.text_result_for_llm)
                            self.assertIn('"pixels"', result.text_result_for_llm)
                            self.assertIsNone(getattr(result, 'binary_results_for_llm', None))
                    else:
                        self.assertIn('Current draft JSON', prompt)
                        self.assertIn('"pixels"', prompt)
                        self.assertIn('#ff0000', prompt)
                    return SimpleNamespace(data=SimpleNamespace(content='Готово'))

                session.send_and_wait = AsyncMock(side_effect=send)
                with patch.dict(sys.modules, {'copilot.tools': module}), \
                     patch('pixel_studio.ai.providers._prepare_copilot_runtime',
                           new=AsyncMock(return_value='/runtime')), \
                     patch('pixel_studio.ai.providers._copilot_client', return_value=client):
                    result = CopilotAgentSession(CopilotProvider(requested)).run(
                        draft, [], 'Рисуй', [], '', 'Проверь скриншот', Event(), statuses.append, previews.append)
                self.assertIn(tr('ai.copilot_text_review_note'), result)
                self.assertEqual(len(previews), 1)
                self.assertEqual(len(seen), 1 if calls_screenshot else 2)
                self.assertIn(tr('ai.copilot_data_review'), statuses)
                self.assertEqual(draft.reviewed_revision, -1)  # No image was seen by the model.
                self.assertTrue(draft.changed)
                if kind == '2D':
                    self.assertEqual(original.pixels, ('....',) * 3)
                    self.assertEqual(draft.document.to_image().getpixel((0, 0)), (255, 0, 0, 255))
                else:
                    self.assertEqual(len(original[0][0]['voxels']), 1)
                    self.assertEqual(len(draft.scene[0][0]['voxels']), 2)

    def test_copilot_text_only_does_not_silently_discard_attachments(self):
        _, draft = pixel_draft()
        module = ModuleType('copilot.tools')
        module.Tool = module.ToolResult = module.ToolBinaryResult = SimpleNamespace
        client = MagicMock(start=AsyncMock(), stop=AsyncMock(), create_session=AsyncMock())
        client.get_auth_status = AsyncMock(return_value=SimpleNamespace(is_authenticated=True))
        client.list_models = AsyncMock(return_value=[SimpleNamespace(id='text')])
        with patch.dict(sys.modules, {'copilot.tools': module}), \
             patch('pixel_studio.ai.providers._prepare_copilot_runtime', new=AsyncMock(return_value='/runtime')), \
             patch('pixel_studio.ai.providers._copilot_client', return_value=client):
            with self.assertRaisesRegex(AgentError, 'не поддерживает изображения'):
                CopilotAgentSession(CopilotProvider('auto')).run(
                    draft, [], 'Рисуй по референсу', [Image.new('RGBA', (2, 2))], '', '', Event(),
                    lambda _: None, lambda _: None)
        client.create_session.assert_not_awaited()
        self.assertFalse(draft.changed)

    def test_copilot_auto_accepts_text_and_runtime_auto(self):
        self.assertEqual(_select_copilot_model({'auto': False}, 'auto'), 'auto')
        self.assertEqual(_select_copilot_model({'gpt-text': False}, 'auto'), 'gpt-text')
        self.assertEqual(_select_copilot_model({'gpt-text': False, 'vision': True}, 'auto'), 'vision')
        self.assertEqual(_select_copilot_model({'gpt-text': False, 'vision': True}, 'gpt-text'), 'gpt-text')

    def test_prepare_runtime_uses_sdk_child_and_cache_path(self):
        with TemporaryDirectory() as temporary:
            runtime = Path(temporary) / 'copilot-runtime'
            runtime.touch()
            child = MagicMock(returncode=0)
            child.communicate = AsyncMock(return_value=(f'Runtime cached at: {runtime}\n'.encode(), b''))
            statuses = []
            with patch('pixel_studio.ai.providers._check_copilot_sdk'), \
                 patch('pixel_studio.ai.providers.asyncio.create_subprocess_exec',
                       new=AsyncMock(return_value=child)) as spawn:
                result = asyncio.run(_prepare_copilot_runtime(statuses.append))
            self.assertEqual(result, str(runtime.resolve()))
            self.assertEqual(spawn.call_args.args[1:], ('-m', 'copilot', 'download-runtime'))
            self.assertEqual(statuses, [tr('ai.copilot_prepare')])

    def test_runtime_download_timeout_kills_child(self):
        async def hang():
            await asyncio.sleep(10)
        child = MagicMock(returncode=None)
        child.communicate = AsyncMock(side_effect=hang)
        child.wait = AsyncMock()
        with patch('pixel_studio.ai.providers._check_copilot_sdk'), \
             patch('pixel_studio.ai.providers.COPILOT_RUNTIME_TIMEOUT', 0.01), \
             patch('pixel_studio.ai.providers.asyncio.create_subprocess_exec',
                   new=AsyncMock(return_value=child)):
            with self.assertRaisesRegex(AgentError, 'download-runtime'):
                asyncio.run(_prepare_copilot_runtime(lambda _: None))
        child.kill.assert_called_once()

    def test_copilot_startup_reports_stage_and_times_out(self):
        async def hang():
            await asyncio.sleep(10)
        _, draft = pixel_draft()
        module = ModuleType('copilot.tools')
        module.Tool = module.ToolResult = module.ToolBinaryResult = SimpleNamespace
        client = MagicMock()
        client.start = AsyncMock(side_effect=hang)
        client.stop = AsyncMock()
        statuses = []
        with patch.dict(sys.modules, {'copilot.tools': module}), \
             patch('pixel_studio.ai.providers._prepare_copilot_runtime', new=AsyncMock(return_value='/runtime')), \
             patch('pixel_studio.ai.providers._copilot_client', return_value=client):
            with self.assertRaisesRegex(AgentError, 'запуск среды'):
                CopilotAgentSession(CopilotProvider('auto'), timeout=0.01).run(
                    draft, [], 'меч', [], '', '', Event(), statuses.append, lambda _: None)
        self.assertIn(tr('ai.copilot_start'), statuses)
        client.stop.assert_awaited_once()

    def test_copilot_model_without_activity_times_out_and_aborts(self):
        async def hang(*_args, **_kwargs):
            await asyncio.sleep(10)
        _, draft = pixel_draft()
        module = ModuleType('copilot.tools')
        module.Tool = module.ToolResult = module.ToolBinaryResult = SimpleNamespace
        client = MagicMock()
        client.start = AsyncMock()
        client.stop = AsyncMock()
        client.get_auth_status = AsyncMock(return_value=SimpleNamespace(is_authenticated=True))
        client.list_models = AsyncMock(return_value=[
            SimpleNamespace(id='gpt-vision', capabilities=SimpleNamespace(supports=SimpleNamespace(vision=True))),
        ])
        session = MagicMock()
        session.send_and_wait = AsyncMock(side_effect=hang)
        session.abort = AsyncMock()
        session.disconnect = AsyncMock()
        client.create_session = AsyncMock(return_value=session)
        with patch.dict(sys.modules, {'copilot.tools': module}), \
             patch('pixel_studio.ai.providers._prepare_copilot_runtime', new=AsyncMock(return_value='/runtime')), \
             patch('pixel_studio.ai.providers._copilot_client', return_value=client), \
             patch('pixel_studio.ai.providers.COPILOT_IDLE_TIMEOUT', 0.01):
            with self.assertRaisesRegex(AgentError, 'gpt-vision'):
                CopilotAgentSession(CopilotProvider('auto')).run(
                    draft, [], 'меч', [], '', '', Event(), lambda _: None, lambda _: None)
        session.abort.assert_awaited_once()
        self.assertFalse(draft.changed)

    def test_copilot_error_categories_do_not_expose_raw_details(self):
        error = _copilot_error('Модель', RuntimeError('secret token ghp_EXAMPLE'), status=429)
        self.assertIn('429', str(error))
        self.assertIn(tr('ai.copilot_quota'), str(error))
        self.assertNotIn('secret', str(error))
        self.assertNotIn('ghp_', str(error))

    def test_auto_prioritizes_available_lightweight_model(self):
        self.assertEqual(_auto_copilot_model(['gpt-6', 'gpt-6-mini']), 'gpt-6-mini')
        self.assertEqual(_auto_copilot_model(['gpt-6', 'claude-haiku']), 'claude-haiku')
        self.assertEqual(_auto_copilot_model(['gpt-vision']), 'gpt-vision')

    def test_panel_ignores_late_events_from_cancelled_job(self):
        panel = MagicMock()
        old = AgentJob('project', Event(), time.monotonic() + 10)
        active = AgentJob('project', Event(), time.monotonic() + 10)
        old.cancel.set()
        panel.job = active
        panel.conversations = {'project': Conversation(status='waiting')}
        panel.events = Queue()
        panel.events.put((old, 'error', 'old request failed'))
        panel.events.put((active, 'progress', 'set_pixels'))
        AgentPanel._poll(panel)
        self.assertIs(panel.job, active)
        self.assertEqual(panel.conversations['project'].status, tr('ai.tool_set_pixels'))
        self.assertEqual(panel.conversations['project'].messages, [])

    def test_panel_stop_releases_chat_and_sets_cancel(self):
        panel = MagicMock()
        job = AgentJob('project', Event(), time.monotonic() + 10)
        panel.job = job
        panel.conversations = {'project': Conversation(status='waiting')}
        AgentPanel._stop_job(panel, tr('ai.cancelled'))
        self.assertTrue(job.cancel.is_set())
        self.assertIsNone(panel.job)
        self.assertEqual(panel.conversations['project'].status, tr('ai.cancelled'))

    def test_panel_recovers_draft_after_worker_error_and_keeps_retry_context(self):
        original, draft = pixel_draft()
        panel = MagicMock()
        panel.job = None
        panel.tab = 'project'
        panel.events = Queue()
        conversation = Conversation()
        panel.conversations = {panel.tab: conversation}
        panel._session.return_value = conversation
        panel._prompt.return_value = 'Нарисуй меч'
        panel._capture.return_value = draft
        panel._option.side_effect = {
            'ai_provider': 'GitHub Copilot', 'ai_github_model': 'auto',
            'ai_max_tokens': 6144, 'ai_ollama_url': 'http://127.0.0.1:11434',
            'ai_max_calls': 12, 'ai_prefix': '', 'ai_suffix': '',
        }.__getitem__
        panel._record_failure.side_effect = lambda *args: AgentPanel._record_failure(panel, *args)
        provider = SimpleNamespace(label='GitHub Copilot')
        worker = MagicMock(timeout=240)

        def run(current, _history, _prompt, _attachments, _prefix, _suffix, _cancel, _progress, image):
            current.set_pixels([0, 0], {'a': '#ff0000'}, ['a'])
            image(current.screenshot())
            current.set_pixels([0, 0], {'a': '#00ff00'}, ['a'])
            raise AgentError('connection failed')

        worker.run.side_effect = run
        with patch('pixel_studio.ui.panels.ai_agent.create_provider', return_value=provider), \
             patch('pixel_studio.ui.panels.ai_agent.create_session', return_value=worker), \
             patch('pixel_studio.ui.panels.ai_agent.Thread') as thread:
            thread.side_effect = lambda target, daemon: SimpleNamespace(start=target)
            AgentPanel.send(panel)
            AgentPanel._poll(panel)

        self.assertIsNone(panel.job)
        self.assertIsNotNone(conversation.pending)
        self.assertIsNot(conversation.pending, draft)
        self.assertEqual(conversation.pending.document.to_image().getpixel((0, 0)), (0, 255, 0, 255))
        self.assertEqual(conversation.preview.getpixel((0, 0)), (0, 255, 0, 255))
        self.assertEqual(original.pixels, ('....',) * 3)
        self.assertEqual(conversation.status, tr('ai.partial_draft'))
        self.assertIn('connection failed', conversation.messages[-2][1])
        self.assertEqual(conversation.history[-2]['content'], 'Нарисуй меч')
        self.assertIn(tr('ai.failed_history'), conversation.history[-1]['content'])
        panel.apply.assert_not_called()

    def test_panel_timeout_recovers_last_rendered_checkpoint(self):
        _, draft = pixel_draft()
        draft.set_pixels([0, 0], {'a': '#ff0000'}, ['a'])
        panel = MagicMock()
        job = AgentJob('project', Event(), time.monotonic() - 1, prompt='Рисуй')
        panel.job = job
        conversation = Conversation(status='waiting')
        panel.conversations = {'project': conversation}
        panel._record_failure.side_effect = lambda *args: AgentPanel._record_failure(panel, *args)
        job.checkpoint = (draft, draft.screenshot())
        AgentPanel._stop_job(panel, tr('ai.request_timeout'), show_error=True)
        self.assertTrue(job.cancel.is_set())
        self.assertIsNone(panel.job)
        self.assertIs(conversation.pending, draft)
        self.assertEqual(conversation.status, tr('ai.partial_draft'))
        panel.apply.assert_not_called()

    def test_panel_failure_with_no_new_edit_preserves_previous_draft(self):
        _, draft = pixel_draft()
        draft.set_pixels([0, 0], {'a': '#ff0000'}, ['a'])
        conversation = Conversation(pending=draft, preview=draft.screenshot())
        job = AgentJob('project', Event(), time.monotonic() + 10, prompt='Добавь рукоять')
        AgentPanel._record_failure(MagicMock(), job, conversation, 'offline')
        self.assertIs(conversation.pending, draft)
        self.assertEqual(conversation.status, tr('ai.previous_draft'))

    def test_panel_apply_command_is_local_and_reports_actual_status(self):
        _, draft = pixel_draft()
        draft.set_pixels([0, 0], {'a': '#ff0000'}, ['a'])
        for pending in (draft, None):
            with self.subTest(pending=pending is not None):
                panel = MagicMock()
                panel.job = None
                conversation = Conversation(pending=pending)
                panel._session.return_value = conversation
                panel._prompt.return_value = 'Примени изменения!'
                def apply():
                    conversation.pending = None
                    conversation.status = tr('ai.applied')
                panel.apply.side_effect = apply
                with patch('pixel_studio.ui.panels.ai_agent.create_provider') as provider:
                    AgentPanel.send(panel)
                provider.assert_not_called()
                if pending is None:
                    panel.apply.assert_not_called()
                    expected = tr('ai.no_pending')
                else:
                    panel.apply.assert_called_once()
                    expected = tr('ai.applied')
                self.assertEqual(conversation.messages[-1], ('hint', expected))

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
