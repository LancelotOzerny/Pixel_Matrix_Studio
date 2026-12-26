import unittest

from pixel_studio.editors.voxel.editor import normalize_model
from pixel_studio.editors.voxel.model import VoxelMap
from pixel_studio.editors.voxel.transforms import extrude_selection, move_selection, paste_near_selection


def model(*entries):
    voxels = VoxelMap()
    for cell, color, height in entries:
        voxels[cell] = color
        if height != 4:
            voxels.heights[cell] = height
    return voxels


def world_geometry(result):
    (size, voxels, shift), selected = result
    world = {tuple(p[i] + shift[i] for i in range(3)): (color, voxels.heights.get(p, 4))
             for p, color in voxels.items()}
    return world, selected


class SelectionTransformTests(unittest.TestCase):
    def setUp(self):
        self.voxels = model(((0, 0, 0), '#112233', 2),
                            ((1, 0, 0), '#445566', 4),
                            ((2, 0, 0), '#667788', 4))

    def test_move_is_atomic_and_preserves_partial_height(self):
        original = dict(self.voxels)
        world, selected = world_geometry(move_selection(self.voxels, {(0, 0, 0)}, (-2, 0, 0)))
        self.assertEqual(selected, {(-2, 0, 0)})
        self.assertEqual(world[(-2, 0, 0)], ('#112233', 2))
        self.assertNotIn((0, 0, 0), world)
        self.assertEqual(dict(self.voxels), original)
        with self.assertRaises(ValueError):
            move_selection(self.voxels, {(0, 0, 0)}, (1, 0, 0))

    def test_paste_is_adjacent_and_reselects_new_cells(self):
        selected = {(0, 0, 0), (1, 0, 0)}
        stamp = normalize_model(model(((0, 0, 0), '#112233', 2), ((1, 0, 0), '#445566', 4)))
        world, cells = world_geometry(paste_near_selection(self.voxels, selected, stamp))
        # +X is occupied, so the copy goes to -X, not to the mouse or through the model.
        self.assertEqual(cells, {(-2, 0, 0), (-1, 0, 0)})
        self.assertEqual(world[(-2, 0, 0)], ('#112233', 2))
        self.assertEqual(len(world), 5)

    def test_paste_respects_canvas_and_reports_no_space(self):
        stamp = normalize_model(self.voxels)
        with self.assertRaises(ValueError):
            paste_near_selection(self.voxels, self.voxels, stamp,
                                 lambda cells: all(0 <= p[0] < 3 and p[1:] == (0, 0) for p in cells))
        world, cells = world_geometry(paste_near_selection(
            self.voxels, self.voxels, stamp, lambda cells: all(p[0] >= 0 for p in cells)))
        self.assertEqual(cells, {(3, 0, 0), (4, 0, 0), (5, 0, 0)})
        self.assertEqual(len(world), 6)

    def test_extrusion_repeats_selected_pattern_not_just_one_color(self):
        selected = {(1, 0, 0), (2, 0, 0)}
        world, cells = world_geometry(extrude_selection(self.voxels, selected, 0, 4))
        self.assertEqual(cells, {(x, 0, 0) for x in range(3, 7)})
        self.assertEqual([world[(x, 0, 0)][0] for x in range(3, 7)],
                         ['#445566', '#667788', '#445566', '#667788'])
        self.assertEqual(len(self.voxels), 3)

    def test_negative_extrusion_with_gaps_and_height(self):
        voxels = model(((0, 0, 0), '#112233', 2), ((0, 0, 2), '#445566', 1))
        world, cells = world_geometry(extrude_selection(voxels, voxels, 2, -3))
        self.assertEqual(cells, {(0, 0, -3), (0, 0, -1)})
        self.assertEqual(world[(0, 0, -3)], ('#112233', 2))
        self.assertEqual(world[(0, 0, -1)], ('#445566', 1))
        self.assertNotIn((0, 0, -2), world)

    def test_extrusion_rejects_collision_and_oversize(self):
        with self.assertRaises(ValueError):
            extrude_selection(self.voxels, {(0, 0, 0)}, 0, 1)
        with self.assertRaises(ValueError):
            extrude_selection(self.voxels, self.voxels, 1, 200)
