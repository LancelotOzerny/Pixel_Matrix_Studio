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

    def test_partial_heights(self):
        doc=self.sample()
        doc['palette']['2']='#aabbcc'
        doc['heights']={'2':0.25}
        doc['layers'][0]['pixels']=['12']
        _,vox=parse_voxels(json.dumps(doc))
        faces=list(surface_faces(vox))
        self.assertTrue(any(n==(1,0,0) and min(p[2] for p in pts)==0.25 and max(p[2] for p in pts)==1 for n,pts,c in faces))
        self.assertTrue(any(n==(0,0,1) and all(p[2]==0.25 for p in pts) for n,pts,c in faces))
        self.assertEqual(vox.layer(0).heights,vox.heights)

    def test_partial_below_full(self):
        doc=self.sample()
        doc['size']=[1,1,2]
        doc['heights']={'1':0.75}
        doc['layers']=[{'z':0,'pixels':['1']},{'z':1,'pixels':['1']}]
        _,vox=parse_voxels(json.dumps(doc))
        self.assertEqual(len(list(surface_faces(vox))),12)

    def test_invalid_height(self):
        doc=self.sample()
        doc['heights']={'1':0.3}
        with self.assertRaises(ValueError):
            parse_voxels(json.dumps(doc))
