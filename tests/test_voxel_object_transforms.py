import unittest

from pixel_studio.voxel import VoxelMap, parse_voxels
from pixel_studio.voxel_edit import model_data
from pixel_studio.editors.voxel.object_transforms import combine_objects, merge_on_grid, object_faces, object_scale, physical_size, rotate_object, scale_object


def shape(offset=(0, 0, 0)):
    voxels = VoxelMap()
    voxels[0, 0, 0] = '#112233'
    voxels[1, 0, 0] = '#445566'
    voxels.set_shape((1, 0, 0), 2, 2)
    return dict(name='Model', size=(2, 1, 1), voxels=voxels, offset=offset)


class ObjectTransformTests(unittest.TestCase):
    def test_rotate_three_axes_and_inverse(self):
        obj = shape((3, 5, 7))
        low, high = (3, 5, 7), (5, 6, 8)
        for axis in range(3):
            rotated = rotate_object(obj, low, high, axis, 1)
            end = tuple(low[i] + rotated['size'][i] for i in range(3))
            original = rotate_object(rotated, low, end, axis, -1)
            self.assertEqual(original['size'], obj['size'])
            self.assertEqual(original['offset'], obj['offset'])
            self.assertEqual(original['voxels'], obj['voxels'])
            self.assertEqual(original['voxels'].heights, obj['voxels'].heights)
            self.assertEqual(original['voxels'].slabs, obj['voxels'].slabs)

    def test_upper_slab_survives_rotation_and_json(self):
        obj = shape()
        once = rotate_object(obj, (0, 0, 0), (2, 1, 1), 0, 1)
        twice = rotate_object(once, (0, 0, 0), (2, 1, 1), 0, 1)
        self.assertEqual(twice['voxels'].slabs, {(1, 0, 0): (2, 2, True)})
        _, parsed = parse_voxels(model_data(twice['size'], twice['voxels']))
        self.assertEqual(parsed.slabs, twice['voxels'].slabs)

    def test_scale_retains_colors_and_shapes_and_checks_limits(self):
        obj = shape((4, 0, 0))
        scaled = scale_object(obj, (0, 0, 0), (.5, .5, .5))
        self.assertEqual(scaled['size'], obj['size'])
        self.assertEqual(scaled['offset'], (2, 0, 0))
        self.assertEqual(scaled['scale'], (.5, .5, .5))
        self.assertEqual(physical_size(scaled), (1, .5, .5))
        self.assertIs(scaled['voxels'], obj['voxels'])
        self.assertIs(scaled['voxels'].heights, obj['voxels'].heights)
        restored = scale_object(scaled, (0, 0, 0), (2, 2, 2))
        self.assertEqual(restored['offset'], obj['offset'])
        self.assertEqual(restored['scale'], (1, 1, 1))
        self.assertIs(restored['voxels'], obj['voxels'])
        with self.assertRaises(ValueError):
            scale_object(obj, (0, 0, 0), (1e-8, 1, 1))

    def test_scaled_rotation_and_faces_keep_physical_dimensions(self):
        obj = dict(shape((3, 5, 7)), scale=(.5, .25, 2))
        low, high = obj['offset'], (4, 5.25, 9)
        rotated = rotate_object(obj, low, high, 1, 1)
        self.assertEqual(rotated['scale'], (2, .25, .5))
        self.assertEqual(physical_size(rotated), (2, .25, 1))
        restored = rotate_object(rotated, low, (5, 5.25, 8), 1, -1)
        self.assertEqual(restored['offset'], obj['offset'])
        self.assertEqual(restored['scale'], obj['scale'])
        self.assertEqual(restored['voxels'].heights, obj['voxels'].heights)
        points = [p for _, pts, _ in object_faces(obj) for p in pts]
        self.assertEqual(tuple(min(p[i] for p in points) for i in range(3)), low)
        self.assertEqual(tuple(max(p[i] for p in points) for i in range(3)), high)

    def test_scaled_merge_requires_aligned_grid(self):
        a = dict(shape(), scale=(.5, .5, .5))
        b = dict(shape((1, 0, 0)), scale=(.5, .5, .5))
        merged, conflicts = merge_on_grid([a, b])
        self.assertEqual(conflicts, 0)
        self.assertEqual(merged['size'], (4, 1, 1))
        self.assertEqual(merged['scale'], (.5, .5, .5))
        self.assertEqual(len(merged['voxels']), 4)
        with self.assertRaises(ValueError):
            merge_on_grid([a, dict(b, scale=(1, 1, 1))])
        with self.assertRaises(ValueError):
            merge_on_grid([a, dict(b, offset=(1.25, 0, 0))])

    def test_merge_reports_conflicting_overlap(self):
        first, second = shape(), shape((1, 0, 0))
        combined, conflicts = combine_objects([first, second])
        self.assertEqual(conflicts, 1)
        self.assertEqual(len(combined), 3)
        self.assertEqual(combined[(1, 0, 0)], '#112233')
        self.assertNotIn((1, 0, 0), combined.heights)
