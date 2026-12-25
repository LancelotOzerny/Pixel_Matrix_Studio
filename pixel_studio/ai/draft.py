"""Isolated AI edits: never mutate a live project from a model tool call."""
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
import base64
import re

from PIL import Image, ImageColor

from pixel_studio.editors.pixel.editor import Editor
from pixel_studio.editors.voxel.editor import model_data, normalize_with_shift
from pixel_studio.editors.voxel.model import VoxelMap, parse_voxels
from pixel_studio.projects.bounds import canvas_bounds, contains, enclosing_canvas
from pixel_studio.projects.previews import scene_preview

MAX_PIXELS = 65_536
MAX_CONTEXT = 100_000


def image_url(image):
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')


def image_input(image):
    return {'type': 'input_image', 'image_url': image_url(image), 'detail': 'high'}


def _coordinates(value, count):
    if not isinstance(value, list) or len(value) != count or any(
            type(n) is not int or abs(n) > 1_000_000 for n in value):
        raise ValueError(f'Expected {count} integer coordinates.')
    return tuple(value)


def _pixel_color(value):
    if value is None or value == 'transparent':
        return (0, 0, 0, 0)
    if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?', value):
        raise ValueError('Use #RRGGBB, #RRGGBBAA or null.')
    return ImageColor.getcolor(value, 'RGBA')


def _hex(color):
    return None if color[3] == 0 else '#' + bytes(color[:3] if color[3] == 255 else color).hex()


def _scene_data(snapshot):
    objects, names, parents, visibility, active, selected, bounds = snapshot
    return {
        'mode': 'voxel', 'canvas_bounds': bounds, 'group_names': list(names),
        'group_parents': list(parents), 'group_visibility': list(visibility),
        'active_object': active, 'selected_group': selected,
        'scene_objects': [
            {'name': obj['name'], 'group': obj['group'], 'offset': list(obj['offset']),
             'visible': obj.get('visible', True), 'model': model_data(obj['size'], obj['voxels'])}
            for obj in objects
        ],
    }


class ProjectDraft:
    def __init__(self, *, document=None, scene=None, selection=None):
        if (document is None) == (scene is None):
            raise ValueError('Open a 2D or 3D project first.')
        self.document = deepcopy(document)
        self.scene = deepcopy(scene)
        self.selection = deepcopy(selection)
        self.kind = '2D' if document is not None else '3D'
        self.original = self.project()
        self.revision = 0
        self.reviewed_revision = -1

    def project(self):
        if self.document is not None:
            doc = self.document
            return {'mode': '2D', 'width': doc.width, 'height': doc.height,
                    'canvas_bounds': {'mode': doc.canvas_mode, 'size': [doc.width, doc.height],
                                      'origin': list(doc.canvas_origin)},
                    'palette': {key: _hex(color) for key, color in doc.palette.items()},
                    'pixels': list(doc.pixels)}
        return _scene_data(self.scene)

    def summary(self):
        data = self.project()
        if self.kind == '2D':
            return {key: data[key] for key in ('mode', 'width', 'height', 'canvas_bounds')}
        return {key: data[key] for key in ('mode', 'canvas_bounds', 'active_object', 'group_names')} | {
            'objects': [{'index': i, 'name': obj['name'], 'offset': obj['offset'],
                         'size': obj['model']['size']} for i, obj in enumerate(data['scene_objects'])]
        }

    @property
    def changed(self):
        return self.project() != self.original

    def palette(self):
        if self.kind == '2D':
            return {symbol: _hex(color) for symbol, color in self.document.palette.items()}
        return sorted({color for obj in self.scene[0] for color in obj['voxels'].values()})

    def read_project(self, object_index=None, region=None):
        data = self.project()
        if region is not None:
            if self.kind != '2D':
                raise ValueError('Use object_index to read a 3D object.')
            x, y, width, height = _coordinates(region, 4)
            if not (0 <= x < self.document.width and 0 <= y < self.document.height
                    and 1 <= width <= self.document.width - x
                    and 1 <= height <= self.document.height - y and width * height <= MAX_PIXELS):
                raise ValueError('Invalid or too large 2D region.')
            return {'origin': [x, y], 'palette': data['palette'],
                    'pixels': [row[x:x + width] for row in data['pixels'][y:y + height]]}
        if object_index is not None:
            if self.kind != '3D' or type(object_index) is not int or not 0 <= object_index < len(data['scene_objects']):
                raise ValueError('Invalid object index.')
            return data['scene_objects'][object_index]
        return data

    def set_pixels(self, origin, palette, rows):
        if self.kind != '2D':
            raise ValueError('This is not a 2D project.')
        x, y = _coordinates(origin, 2)
        if not isinstance(palette, dict) or not palette or any(
                not isinstance(key, str) or len(key) != 1 for key in palette):
            raise ValueError('Palette needs single-character keys.')
        if not isinstance(rows, list) or not rows or not all(isinstance(row, str) and row for row in rows):
            raise ValueError('Rows must be nonempty strings.')
        width = len(rows[0])
        if width * len(rows) > MAX_PIXELS or any(len(row) != width for row in rows):
            raise ValueError('Patch must be rectangular and at most 65536 pixels.')
        colors = {key: _pixel_color(value) for key, value in palette.items()}
        if any(symbol not in colors for row in rows for symbol in row):
            raise ValueError('Unknown palette symbol.')
        doc = self.document
        editor = Editor(doc)
        if not (0 <= x and 0 <= y and x + width <= doc.width and y + len(rows) <= doc.height):
            if doc.canvas_mode != 'dynamic':
                raise ValueError('Patch exceeds fixed canvas.')
            ox, oy = doc.canvas_origin
            bounds = enclosing_canvas(canvas_bounds('2D', 'dynamic', (doc.width, doc.height), (ox, oy)),
                                      ((ox + x, oy + y), (ox + x + width - 1, oy + y + len(rows) - 1)))
            bounds = canvas_bounds('2D', 'dynamic', bounds['size'], bounds['origin'])
            editor.document = editor._reframe(bounds)
            x += ox - bounds['origin'][0]
            y += oy - bounds['origin'][1]
        doc = editor.document
        new_palette = dict(doc.palette)
        symbols = {key: editor._symbol(new_palette, color) for key, color in colors.items()}
        result = list(doc.pixels)
        for dy, row in enumerate(rows):
            old = result[y + dy]
            result[y + dy] = old[:x] + ''.join(symbols[c] for c in row) + old[x + width:]
        self.document = replace(doc, palette=new_palette, pixels=tuple(result))
        self.revision += 1
        return self.summary()

    def resize_canvas(self, size):
        if self.kind != '2D':
            raise ValueError('Only 2D canvas resize is supported.')
        w, h = _coordinates(size, 2)
        editor = Editor(self.document)
        bounds = editor.resize_bounds(w, h, ('left', 'top'), self.document.canvas_mode)
        if editor.cropped_pixel_count(bounds):
            raise ValueError('Resize would crop existing pixels.')
        editor.resize_canvas(w, h, ('left', 'top'))
        self.document = editor.document
        self.revision += 1
        return self.summary()

    def set_voxels(self, object_index, origin, model):
        """Apply a compact patch in world coordinates, preserving unrelated scene objects."""
        if self.kind != '3D':
            raise ValueError('This is not a 3D project.')
        start = _coordinates(origin, 3)
        if not isinstance(model, dict):
            raise ValueError('Model must be a voxel JSON object.')
        size, patch = parse_voxels(model)
        objects, names, parents, visibility, active, selected, bounds = deepcopy(self.scene)
        if type(object_index) is not int or not -1 <= object_index < len(objects):
            raise ValueError('Invalid object index; use -1 to create one object.')
        if object_index == -1:
            if not patch:
                raise ValueError('New object must contain voxels.')
            if not names:
                names, parents, visibility = ('AI',), (None,), (True,)
            obj = {'name': f'AI {len(objects) + 1}', 'group': selected if selected is not None else 0,
                   'size': (1, 1, 1), 'voxels': VoxelMap(), 'offset': start, 'visible': True}
            objects.append(obj)
            object_index = len(objects) - 1
        else:
            obj = objects[object_index]
        geometry = VoxelMap()
        offset = obj['offset']
        for point, color in obj['voxels'].items():
            world = tuple(a + b for a, b in zip(point, offset))
            geometry[world] = color
            if point in obj['voxels'].heights:
                geometry.heights[world] = obj['voxels'].heights[point]
        for layer in model['layers']:
            z = layer['z']
            for y in range(size[1]):
                for x in range(size[0]):
                    local = (x, y, z)
                    world = tuple(a + b for a, b in zip(start, local))
                    if local in patch:
                        if bounds['mode'] == 'fixed' and not contains(bounds, world):
                            raise ValueError('Voxel outside fixed canvas.')
                        geometry[world] = patch[local]
                        geometry.heights.pop(world, None)
                        if local in patch.heights:
                            geometry.heights[world] = patch.heights[local]
                    else:
                        geometry.pop(world, None)
                        geometry.heights.pop(world, None)
        if not geometry:
            raise ValueError('Cannot erase the last voxel of an object.')
        if bounds['mode'] == 'dynamic':
            bounds = enclosing_canvas(bounds, geometry)
        obj['size'], obj['voxels'], obj['offset'] = normalize_with_shift(geometry)
        self.scene = (objects, names, parents, visibility, object_index if active is None else active, selected, bounds)
        self.revision += 1
        return self.summary()

    def screenshot(self, rotation=0):
        """Render only artwork, including the draft, without capturing the desktop."""
        if type(rotation) is not int or not 0 <= rotation <= 3:
            raise ValueError('Rotation must be 0, 1, 2 or 3.')
        if self.kind == '3D':
            return scene_preview(_scene_data(self.scene), size=(768, 768), rotation=rotation)
        image = self.document.to_image()
        scale = min(768 / max(image.size), 32)
        if scale >= 1:
            scale = int(scale)
        target = tuple(max(1, round(length * scale)) for length in image.size)
        return image.resize(target, Image.Resampling.NEAREST)
