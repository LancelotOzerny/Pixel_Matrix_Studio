import base64
import json
from io import BytesIO
from threading import Event
import unittest

from PIL import Image

from pixel_studio.ai.client import AgentError, AgentSession, execute_tool
from pixel_studio.ai.draft import ProjectDraft
from pixel_studio.editors.pixel.model import PixelDocument
from pixel_studio.editors.voxel.model import VoxelMap
from pixel_studio.projects.bounds import canvas_bounds


def pixel_draft(mode='fixed'):
    doc = PixelDocument(4, 3, {'.': (0, 0, 0, 0)}, ('....',) * 3, 'test', None,
                        {'canvas_bounds': canvas_bounds('2D', mode, (4, 3), (0, 0))})
    return doc, ProjectDraft(document=doc)


def voxel_draft():
    voxels = VoxelMap()
    voxels[(0, 0, 0)] = '#ffaa00'
    voxels.heights[(0, 0, 0)] = 2
    obj = dict(name='Cube', group=0, size=(1, 1, 1), voxels=voxels, offset=(1, 1, 1))
    scene = ([obj], ('Root',), (None,), (True,), 0, None,
             canvas_bounds('3D', 'fixed', (5, 5, 5), (0, 0, 0)))
    return scene, ProjectDraft(scene=scene)


def call(name, arguments):
    return {'status': 'completed', 'output': [{'type': 'function_call', 'name': name,
            'arguments': json.dumps(arguments), 'call_id': 'call_1'}]}


def answer(text='Done'):
    return {'status': 'completed', 'output': [{'type': 'message',
             'content': [{'type': 'output_text', 'text': text}]}]}


class MockProvider:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.requests = []

    def request(self, items, instructions, tools, timeout):
        self.requests.append(json.loads(json.dumps(items)))
        return next(self.responses)


class DraftTests(unittest.TestCase):
    def test_pixel_edit_is_isolated_and_renders_actual_color(self):
        source, draft = pixel_draft()
        draft.set_pixels([1, 1], {'r': '#ff0000'}, ['rr'])
        self.assertTrue(draft.changed)
        self.assertEqual(source.pixels, ('....',) * 3)
        self.assertEqual(draft.document.to_image().getpixel((1, 1)), (255, 0, 0, 255))
        self.assertEqual(draft.screenshot().getpixel((40, 40)), (255, 0, 0, 255))
        with self.assertRaises(ValueError):
            draft.set_pixels([3, 0], {'a': '#ffffff'}, ['aa'])
        self.assertEqual(draft.document.width, 4)

    def test_dynamic_pixel_patch_preserves_world_coordinates(self):
        _, draft = pixel_draft('dynamic')
        draft.set_pixels([-1, -1], {'r': '#00ff00'}, ['r'])
        self.assertEqual(draft.document.canvas_origin, (-1, -1))
        self.assertEqual(draft.document.width, 5)
        self.assertEqual(draft.document.to_image().getpixel((0, 0)), (0, 255, 0, 255))

    def test_voxel_patch_preserves_source_partial_heights_and_other_cells(self):
        scene, draft = voxel_draft()
        model = {'mode': 'voxel', 'size': [1, 1, 1], 'palette': {'x': '#ff0000'},
                 'heights': {'x': 0.25}, 'layers': [{'z': 0, 'pixels': ['x']}]}
        draft.set_voxels(0, [2, 1, 1], model)
        self.assertEqual(len(scene[0][0]['voxels']), 1)
        obj = draft.scene[0][0]
        self.assertEqual(obj['voxels'].heights[(0, 0, 0)], 2)
        self.assertEqual(obj['voxels'].heights[(1, 0, 0)], 1)
        self.assertIsNotNone(draft.screenshot(2).getbbox())
        with self.assertRaises(ValueError):
            draft.set_voxels(0, [6, 1, 1], model)
        self.assertEqual(len(draft.scene[0][0]['voxels']), 2)

    def test_screenshot_tool_returns_real_png(self):
        _, draft = pixel_draft()
        received = []
        output = execute_tool(draft, 'create_screenshot', {}, received.append)
        image = Image.open(BytesIO(base64.b64decode(output[1]['image_url'].split(',', 1)[1])))
        self.assertEqual(image.size, received[0].size)
        self.assertEqual(draft.reviewed_revision, draft.revision)


class AgentSessionTests(unittest.TestCase):
    def run_agent(self, provider, draft, max_calls=12):
        return AgentSession(provider, max_calls=max_calls).run(
            draft, [], 'Draw red', [], 'prefix', 'suffix', Event(), lambda _: None, lambda _: None)

    def test_forces_visual_review_when_model_skips_screenshot(self):
        _, draft = pixel_draft()
        provider = MockProvider([call('set_pixels', {'origin': [0, 0], 'palette': {'r': '#ff0000'}, 'rows': ['r']}),
                                 answer('Done too early'), answer('Reviewed')])
        self.assertEqual(self.run_agent(provider, draft), 'Reviewed')
        content = provider.requests[-1][-1]['content']
        self.assertEqual(content[1]['type'], 'input_image')
        self.assertTrue(content[1]['image_url'].startswith('data:image/png;base64,'))
        self.assertEqual(draft.reviewed_revision, draft.revision)

    def test_model_can_review_and_correct_then_review_again(self):
        _, draft = pixel_draft()
        paint = lambda color: call('set_pixels', {'origin': [0, 0], 'palette': {'r': color}, 'rows': ['r']})
        provider = MockProvider([paint('#ff0000'), call('create_screenshot', {}), paint('#00ff00'),
                                 call('create_screenshot', {}), answer('Corrected')])
        self.assertEqual(self.run_agent(provider, draft), 'Corrected')
        self.assertEqual(draft.document.to_image().getpixel((0, 0)), (0, 255, 0, 255))
        self.assertEqual(provider.requests[2][-1]['output'][1]['type'], 'input_image')
        self.assertEqual(draft.reviewed_revision, draft.revision)

    def test_limit_prevents_unreviewed_draft(self):
        _, draft = pixel_draft()
        provider = MockProvider([call('set_pixels', {'origin': [0, 0], 'palette': {'r': '#ff0000'}, 'rows': ['r']}),
                                 answer()])
        with self.assertRaises(AgentError):
            self.run_agent(provider, draft, max_calls=1)


class CredentialStorageTests(unittest.TestCase):
    def test_api_key_is_not_part_of_settings_serialization(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from pixel_studio.settings import EditorSettings, SettingsStore
        with TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / 'settings.json')
            store.save(EditorSettings().with_value('ai', 'credentials', 'remember', True))
            data = store.path.read_text()
            self.assertNotIn('api_key', data)
            self.assertTrue(store.load().get('ai', 'credentials', 'remember'))


if __name__ == '__main__':
    unittest.main()
