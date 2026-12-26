import unittest

from pixel_studio.voxel import VoxelMap, parse_voxels
from pixel_studio.voxel_edit import model_data
from pixel_studio.editors.voxel.object_transforms import combine_objects, rotate_object, scale_object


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
        scaled = scale_object(obj, (0, 0, 0), (2, 2, 1))
        self.assertEqual(scaled['size'], (4, 2, 1))
        self.assertEqual(scaled['offset'], (8, 0, 0))
        self.assertEqual(len(scaled['voxels']), 8)
        self.assertEqual(len(scaled['voxels'].heights), 4)
        self.assertEqual(scale_object(scaled, (0, 0, 0), (.5, .5, 1))['voxels'], obj['voxels'])
        with self.assertRaises(ValueError):
            scale_object(obj, (0, 0, 0), (100, 1, 1))

    def test_merge_reports_conflicting_overlap(self):
        first, second = shape(), shape((1, 0, 0))
        combined, conflicts = combine_objects([first, second])
        self.assertEqual(conflicts, 1)
        self.assertEqual(len(combined), 3)
        self.assertEqual(combined[(1, 0, 0)], '#112233')
        self.assertNotIn((1, 0, 0), combined.heights)
