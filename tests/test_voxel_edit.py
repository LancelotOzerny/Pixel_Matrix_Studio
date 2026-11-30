import unittest
import json
from pixel_studio.voxel import parse_voxels
from pixel_studio.voxel_edit import edit_cell

class VoxelEditTests(unittest.TestCase):
    def test_add_paint_remove(self):
        doc={'size':[2,1,2],'palette':{'0':None},'layers':[]}
        self.assertTrue(edit_cell(doc,0,0,1,'0.75','#aabbcc'))
        self.assertTrue(edit_cell(doc,0,0,1,'paint','#112233'))
        _,v=parse_voxels(json.dumps(doc))
        self.assertEqual(v[0,0,1],'#112233')
        self.assertEqual(v.heights[0,0,1],3)
        self.assertTrue(edit_cell(doc,0,0,1,'erase','#112233'))
        self.assertFalse(parse_voxels(json.dumps(doc))[1])
    def test_empty_paint(self):
        doc={'size':[1,1,1],'palette':{'0':None},'layers':[]}
        self.assertFalse(edit_cell(doc,0,0,0,'paint','#112233'))
