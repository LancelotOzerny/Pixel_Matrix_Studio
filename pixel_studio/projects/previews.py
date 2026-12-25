"""Project preview rendering without a running editor or a Tk canvas."""

import json
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw

from pixel_studio.core.project_format import project_type
from pixel_studio.editors.voxel.model import VoxelMap, parse_voxels, surface_faces
from .serialization import load_document


PREVIEW_SIZE = (320, 160)


def pixel_preview(document):
    image = document.to_image()
    scale = min(maximum / size for maximum, size in zip(PREVIEW_SIZE, image.size))
    if scale >= 1:
        scale = int(scale)
    size = tuple(max(1, round(value * scale)) for value in image.size)
    return image.resize(size, Image.Resampling.NEAREST)


def read_preview(path: Path):
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    kind = project_type(data)
    if kind == '3D':
        return kind, scene_preview(data)
    return kind, pixel_preview(load_document(path))


def scene_preview(data, size=PREVIEW_SIZE, rotation=0):
    if 'scene_objects' not in data:
        return voxel_preview(_rotate_voxels(parse_voxels(data)[1], rotation), size)

    geometry = VoxelMap()
    parents = data.get('group_parents', [])
    visibility = data.get('group_visibility', [])
    for obj in data['scene_objects']:
        if not obj.get('visible', True):
            continue
        group = obj['group']
        seen = set()
        while group is not None:
            if group in seen or (group < len(visibility) and not visibility[group]):
                break
            seen.add(group)
            group = parents[group] if group < len(parents) else None
        if group is not None:
            continue
        _, voxels = parse_voxels(obj['model'])
        offset_x, offset_y, offset_z = obj['offset']
        for (x, y, z), color in voxels.items():
            position = (x + offset_x, y + offset_y, z + offset_z)
            geometry[position] = color
            geometry.heights.pop(position, None)
            if (x, y, z) in voxels.heights:
                geometry.heights[position] = voxels.heights[x, y, z]
    return voxel_preview(_rotate_voxels(geometry, rotation), size)



def _rotate_voxels(voxels, rotation):
    if not rotation:
        return voxels
    result = VoxelMap()
    for point, color in voxels.items():
        x, y, z = point
        for _ in range(rotation % 4):
            x, y = -y, x
        rotated = (x, y, z)
        result[rotated] = color
        if point in voxels.heights:
            result.heights[rotated] = voxels.heights[point]
    return result

def voxel_preview(voxels, size=PREVIEW_SIZE):
    image = Image.new('RGBA', size)
    if not voxels:
        return image
    faces = []
    shading = {(1, 0, 0): .76, (0, 1, 0): .58, (0, 0, 1): 1}
    for axis, points, color in surface_faces(voxels):
        if axis not in shading:
            continue
        polygon = [(x - y, (x + y) / 2 - z) for x, y, z in points]
        depth = sum(x + y + z for x, y, z in points)
        fill = tuple(round(channel * shading[axis]) for channel in ImageColor.getrgb(color))
        faces.append((depth, polygon, fill))
    left = min(x for _, polygon, _ in faces for x, _ in polygon)
    right = max(x for _, polygon, _ in faces for x, _ in polygon)
    top = min(y for _, polygon, _ in faces for _, y in polygon)
    bottom = max(y for _, polygon, _ in faces for _, y in polygon)
    scale = min((size[0] - 4) / (right - left), (size[1] - 4) / (bottom - top))
    center_x, center_y = (right + left) / 2, (bottom + top) / 2
    draw = ImageDraw.Draw(image)
    for _, polygon, fill in sorted(faces, key=lambda face: face[0]):
        draw.polygon([(size[0] / 2 + (x - center_x) * scale,
                       size[1] / 2 + (y - center_y) * scale) for x, y in polygon], fill=fill)
    return image
