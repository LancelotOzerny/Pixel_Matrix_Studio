"""Regression tests for scene-linear OBJ/MTL material export."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pixel_studio.editors.voxel.editor import model_data
from pixel_studio.editors.voxel.model import (
    VoxelMap, export_obj, export_obj_faces, srgb_to_linear, surface_faces,
)
from pixel_studio.editors.voxel.object_transforms import object_faces


class MtlColorTests(unittest.TestCase):
    def test_srgb_transfer_function(self):
        for value, expected in (
            (0, 0),
            (10 / 255, 0.00303526983549),
            (0.04045, 0.00313080495356),
            (11 / 255, 0.00334653576390),
            (0.5, 0.21404114048223),
            (1, 1),
        ):
            with self.subTest(value=value):
                self.assertAlmostEqual(srgb_to_linear(value), expected, places=12)

    def test_every_8bit_channel_survives_mtl_precision(self):
        for channel in range(256):
            linear = float(f'{srgb_to_linear(channel / 255):.6f}')
            srgb = (12.92 * linear if linear <= 0.0031308
                    else 1.055 * linear ** (1 / 2.4) - 0.055)
            self.assertEqual(round(srgb * 255), channel)

    def test_export_preserves_names_geometry_and_palette(self):
        voxels = VoxelMap()
        voxels[0, 0, 0] = '#568a18'
        voxels[1, 0, 0] = '#0a0b0c'
        voxels.set_shape((1, 0, 0), 2, 2)
        original = model_data((2, 1, 1), voxels)
        geometry = list(surface_faces(voxels))
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'sample.obj'
            export_obj(path, voxels)
            obj = path.read_bytes()
            mtl = path.with_suffix('.mtl').read_bytes()
            self.assertEqual(mtl.decode(), (
                'newmtl c0a0b0c\nKd 0.003035 0.003347 0.003677\n\n'
                'newmtl c568a18\nKd 0.093059 0.254152 0.009134\n'
            ))
            lines = obj.decode().splitlines()
            self.assertEqual(lines[0], 'mtllib sample.mtl')
            self.assertEqual({line for line in lines if line.startswith('usemtl ')},
                             {'usemtl c0a0b0c', 'usemtl c568a18'})
            self.assertEqual(sum(line.startswith('f ') for line in lines), len(geometry))

            # A second export must not convert material colors again.
            export_obj(path, voxels)
            self.assertEqual(path.read_bytes(), obj)
            self.assertEqual(path.with_suffix('.mtl').read_bytes(), mtl)
            self.assertEqual(model_data((2, 1, 1), voxels), original)
            self.assertEqual(list(surface_faces(voxels)), geometry)

            # The shared face exporter also handles scaled scene objects.
            scaled = dict(size=(2, 1, 1), voxels=voxels, offset=(1, 0, 0), scale=(.5, .5, .5))
            scaled_path = Path(directory) / 'scaled.obj'
            export_obj_faces(scaled_path, object_faces(scaled))
            self.assertEqual(scaled_path.with_suffix('.mtl').read_bytes(), mtl)
            self.assertEqual(model_data((2, 1, 1), voxels), original)
