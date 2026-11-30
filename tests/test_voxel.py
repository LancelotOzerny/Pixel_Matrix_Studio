import json
import tempfile
import unittest
from pathlib import Path
from pixel_studio.voxel import parse_voxels, surface_faces, export_obj

class VoxelTests(unittest.TestCase):
    def sample(self):
        return {'size':[2,1,1],'palette':{'0':None,'1':'#aabbcc'},'layers':[{'z':0,'pixels':['11']}]}
    def test_adjacent_faces(self):
        size,vox=parse_voxels(json.dumps(self.sample()))
        self.assertEqual(size,(2,1,1))
        self.assertEqual(len(list(surface_faces(vox))),10)
    def test_invalid_width(self):
        doc=self.sample()
        doc['layers'][0]['pixels']=['1']
        with self.assertRaises(ValueError):
            parse_voxels(json.dumps(doc))
    def test_export(self):
        _,vox=parse_voxels(json.dumps(self.sample()))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'test.obj'
            export_obj(p,vox)
            self.assertEqual(sum(l.startswith('f ') for l in p.read_text().splitlines()),10)
            self.assertTrue(p.with_suffix('.mtl').exists())
