import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pixel_studio.editors.voxel.editor import (apply_brush, edit_cell, model_data,
                                              make_template, pick_voxel, stamp_template)
from pixel_studio.editors.voxel.model import VoxelMap, cell_bounds, export_obj, parse_voxels, surface_faces
from pixel_studio.editors.voxel.transforms import extrude_selection, move_selection, paste_near_selection


def cube():
    voxels = VoxelMap()
    voxels[0, 0, 0] = '#112233'
    return voxels


def world(result):
    size, voxels, shift = result
    return {tuple(p[i] + shift[i] for i in range(3)): color for p, color in voxels.items()}


class BrushTests(unittest.TestCase):
    def test_square_stamp_on_each_face(self):
        for normal in ((0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0),
                       (0, 1, 0), (0, -1, 0)):
            with self.subTest(normal=normal):
                result, touched = apply_brush(cube(), (0, 0, 0), normal, '1', '#ffffff', 3)
                positions = world(result)
                axis = next(i for i, n in enumerate(normal) if n)
                self.assertEqual(len(positions), 10)
                self.assertTrue(all(p[axis] == normal[axis] for p in positions if p != (0, 0, 0)))
                self.assertEqual(positions[(0, 0, 0)], '#112233')

    def test_volume_stamp_dimensions_on_every_face(self):
        for normal in ((0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0),
                       (0, 1, 0), (0, -1, 0)):
            with self.subTest(normal=normal):
                result, _ = apply_brush(cube(), (0, 0, 0), normal, '1', '#ffffff', (3, 4, 5))
                positions = [p for p, color in world(result).items() if color == '#ffffff']
                self.assertEqual(len(positions), 60)
                self.assertEqual(tuple(max(p[i] for p in positions) - min(p[i] for p in positions) + 1
                                       for i in range(3)), (3, 4, 5))
                axis = next(i for i, n in enumerate(normal) if n)
                self.assertTrue(all(p[axis] * normal[axis] > 0 for p in positions))

    def test_sphere_and_ellipsoid_brush(self):
        for dims in ((5, 5, 5), (3, 5, 7), (1, 1, 1)):
            for normal in ((0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0)):
                with self.subTest(dims=dims, normal=normal):
                    result, _ = apply_brush(cube(), (0, 0, 0), normal, '1', '#ffffff', dims, shape='sphere')
                    cells = {p for p, color in world(result).items() if color == '#ffffff'}
                    axis = next(i for i, n in enumerate(normal) if n)
                    center = tuple(normal[i] * (dims[i] + 1) / 2 if i == axis else
                                   (dims[i] - 1) / 2 - dims[i] // 2 for i in range(3))
                    self.assertTrue(all(sum(((p[i] - center[i]) / (dims[i] / 2)) ** 2 for i in range(3)) <= 1 + 1e-12
                                        for p in cells))
                    self.assertEqual(tuple(max(p[i] for p in cells) - min(p[i] for p in cells) + 1 for i in range(3)), dims)
                    if dims == (5, 5, 5):
                        self.assertEqual(len(cells), 81)

    def test_volume_paint_and_erase_inward(self):
        voxels = VoxelMap()
        for z in range(5):
            for y in range(5):
                for x in range(5):
                    voxels[x, y, z] = '#112233'
        result, _ = apply_brush(voxels, (2, 2, 4), (0, 0, 1), 'paint', '#ffffff',
                                (3, 3, 3), shape='sphere')
        self.assertEqual(len(result[1]), 125)
        self.assertEqual(sum(color == '#ffffff' for color in result[1].values()), 19)
        result, _ = apply_brush(result[1], (2, 2, 4), (0, 0, 1), 'erase', '#ffffff',
                                (3, 3, 3), shape='sphere')
        self.assertEqual(len(result[1]), 106)
        self.assertTrue(all(color == '#112233' for color in result[1].values()))

    def test_maximum_brush_and_no_repeated_stamp(self):
        result, touched = apply_brush(cube(), (0, 0, 0), (0, 0, 1), '0.5', '#ffffff', 50)
        size, voxels, shift = result
        self.assertEqual(size, (50, 50, 2))
        self.assertEqual(len(voxels), 2501)
        self.assertEqual(len(voxels.heights), 2500)
        source = tuple(-n for n in shift)
        skip = {tuple(p[i] - shift[i] for i in range(3)) for p in touched}
        next_result, _ = apply_brush(voxels, source, (0, 0, 1), '0.5', '#ffffff', 50, skip=skip)
        self.assertIsNone(next_result)

    def test_paint_and_erase_footprints_preserve_geometry(self):
        voxels = cube()
        for x in range(1, 4):
            voxels[x, 0, 0] = '#ffffff'
            voxels.set_shape((x, 0, 0), 0, 2)
        result, _ = apply_brush(voxels, (1, 0, 0), (0, 0, 1), 'paint', '#ee0000', 3)
        self.assertEqual(result[1].slabs, voxels.slabs)
        self.assertEqual(result[1][2, 0, 0], '#ee0000')
        result, _ = apply_brush(result[1], (1, 0, 0), (0, 0, 1), 'erase', '#ee0000', 3)
        self.assertEqual(len(result[1]), 1)
        self.assertEqual(result[1].slabs, {(0, 0, 0): (0, 2, False)})


class SlabTests(unittest.TestCase):
    def test_placement_orientation_and_round_trip(self):
        for axis in (0, 1, 2):
            for quarters in (1, 2, 3, 4):
                result, _ = apply_brush(cube(), (0, 0, 0), (0, 0, 1), str(quarters / 4),
                                        '#ffffff', axis=axis)
                size, voxels, _ = result
                self.assertEqual(size, (1, 1, 2))
                low, high = cell_bounds(voxels, (0, 0, 1))
                self.assertEqual(high[axis] - low[axis], quarters / 4)
                size2, decoded = parse_voxels(model_data(size, voxels))
                self.assertEqual(size, size2)
                self.assertEqual(decoded, voxels)
                self.assertEqual(decoded.heights, voxels.heights)
                self.assertEqual(decoded.slabs, voxels.slabs)

    def test_picking_and_partial_face_occlusion(self):
        voxels = cube()
        voxels[1, 0, 0] = '#ffffff'
        voxels.set_shape((1, 0, 0), 1, 1)
        self.assertEqual(pick_voxel(voxels, (3, .1, .5), (-1, 0, 0), (2, 1, 1)),
                         ((1, 0, 0), (1, 0, 0)))
        self.assertEqual(pick_voxel(voxels, (3, .8, .5), (-1, 0, 0), (2, 1, 1)),
                         ((0, 0, 0), (1, 0, 0)))
        exposed = [(normal, face) for normal, face, color in surface_faces(voxels)
                   if color == '#112233' and normal == (1, 0, 0)]
        self.assertEqual(len(exposed), 1)
        ys = [p[1] for p in exposed[0][1]]
        self.assertEqual((min(ys), max(ys)), (.25, 1))

    def test_negative_side_and_stacking(self):
        result, _ = apply_brush(cube(), (0, 0, 0), (-1, 0, 0), '0.25', '#ffffff', axis=0)
        size, voxels, shift = result
        self.assertEqual(shift, (-1, 0, 0))
        self.assertEqual(voxels.slabs[(0, 0, 0)], (0, 1, True))
        self.assertEqual(cell_bounds(voxels, (0, 0, 0))[0][0], .75)
        result, _ = apply_brush(voxels, (0, 0, 0), (-1, 0, 0), '0.5', '#ffffff', axis=0)
        self.assertEqual(result[1].slabs[(0, 0, 0)], (0, 3, True))

    def test_transforms_templates_paint_and_export_keep_slabs(self):
        voxels = cube()
        voxels.set_shape((0, 0, 0), 1, 2, True)
        result, cells = move_selection(voxels, voxels, (-1, 0, 0))
        self.assertEqual(result[1].slabs, voxels.slabs)
        result, cells = extrude_selection(voxels, voxels, 0, 2)
        self.assertEqual(len(result[1].slabs), 3)
        result, cells = paste_near_selection(voxels, voxels, ((1, 1, 1), voxels))
        self.assertEqual(len(result[1].slabs), 2)
        template = make_template(voxels, voxels)
        _, stamped, _ = stamp_template(voxels, (0, 0, 0), (1, 0, 0), template)
        self.assertEqual(len(stamped.slabs), 2)
        doc = model_data((1, 1, 1), voxels)
        self.assertTrue(edit_cell(doc, 0, 0, 0, 'paint', '#ffffff'))
        self.assertEqual(parse_voxels(doc)[1].slabs, voxels.slabs)
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'slab.obj'
            export_obj(path, voxels)
            self.assertIn(' -0.5', path.read_text())

    def test_bad_metadata_is_rejected(self):
        raw = model_data((1, 1, 1), cube())
        symbol = raw['layers'][0]['pixels'][0]
        for slab in ({'axis': 'z', 'thickness': .5}, {'axis': 'x', 'thickness': .3},
                     {'axis': 'y', 'thickness': .75, 'side': 'invalid'}):
            raw['slabs'] = {symbol: slab}
            with self.assertRaises(ValueError):
                parse_voxels(json.dumps(raw))
