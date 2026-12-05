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


class PickTests(unittest.TestCase):
    def test_nearest_and_face(self):
        from pixel_studio.voxel_edit import pick_voxel
        vox={(0,0,0):'#ffffff',(1,0,0):'#ffffff'}
        self.assertEqual(pick_voxel(vox,(3,.5,.5),(-1,0,0),(2,1,1)),((1,0,0),(1,0,0)))
    def test_partial_pass_through(self):
        from pixel_studio.voxel_edit import pick_voxel
        from pixel_studio.voxel import VoxelMap
        vox=VoxelMap()
        vox.update({(0,0,0):'#ffffff',(1,0,0):'#ffffff'})
        vox.heights[(1,0,0)]=1
        self.assertEqual(pick_voxel(vox,(3,.5,.8),(-1,0,0),(2,1,1)),((0,0,0),(1,0,0)))
        self.assertEqual(pick_voxel(vox,(1.5,.5,3),(0,0,-1),(2,1,1)),((1,0,0),(0,0,1)))


class DynamicModelTests(unittest.TestCase):
    def test_stack_and_carry(self):
        from pixel_studio.voxel_edit import apply_model_tool, model_json
        _,v=parse_voxels('{"size":[1,1,1],"palette":{"a":"#ffffff"},"heights":{"a":0.25},"layers":[{"z":0,"pixels":["a"]}]}')
        for expected in (2,3):
            size,v=apply_model_tool(v,(0,0,0),(0,0,1),'0.25','#ffffff')
            self.assertEqual(v.heights[(0,0,0)],expected)
        size,v=apply_model_tool(v,(0,0,0),(0,0,1),'0.5','#aaaaaa')
        self.assertEqual(size,(1,1,2))
        self.assertNotIn((0,0,0),v.heights)
        self.assertEqual(v.heights[(0,0,1)],1)
        self.assertEqual(parse_voxels(model_json(size,v))[1].heights,v.heights)
    def test_negative_growth_and_last(self):
        from pixel_studio.voxel_edit import apply_model_tool
        from pixel_studio.voxel import VoxelMap
        v=VoxelMap()
        v[(0,0,0)]='#ffffff'
        self.assertIsNone(apply_model_tool(v,(0,0,0),(1,0,0),'erase','#ffffff'))
        size,v=apply_model_tool(v,(0,0,0),(-1,0,0),'1','#aaaaaa')
        self.assertEqual(size,(2,1,1))
        self.assertEqual(v[(0,0,0)],'#aaaaaa')
        size,v=apply_model_tool(v,(0,0,0),(1,0,0),'erase','#ffffff')
        self.assertEqual(size,(1,1,1))
        self.assertEqual(v[(0,0,0)],'#ffffff')


class TemplateTests(unittest.TestCase):
    def test_template_preserves_height_and_color(self):
        from pixel_studio.voxel import VoxelMap
        from pixel_studio.voxel_edit import make_template,stamp_template
        v=VoxelMap()
        v[(0,0,0)]='#ffffff'
        v[(1,0,0)]='#112233'
        v.heights[(1,0,0)]=2
        template=make_template(v,{(0,0,0),(1,0,0)})
        size,result,shift=stamp_template(v,(0,0,0),(0,0,1),template)
        self.assertEqual(size,(2,1,2))
        self.assertEqual(result[(1,0,1)],'#112233')
        self.assertEqual(result.heights[(1,0,1)],2)
        self.assertEqual(shift,(0,0,0))
    def test_growth_reports_translation(self):
        from pixel_studio.voxel import VoxelMap
        from pixel_studio.voxel_edit import apply_model_tool
        v=VoxelMap()
        v[(0,0,0)]='#ffffff'
        size,result,shift=apply_model_tool(v,(0,0,0),(-1,0,0),'1','#112233',with_shift=True)
        self.assertEqual(shift,(-1,0,0))
        self.assertEqual(result[(1,0,0)],'#ffffff')


class PreviewTests(unittest.TestCase):
    def test_preview_matches_stamp(self):
        from pixel_studio.voxel import VoxelMap,parse_voxels
        from pixel_studio.voxel_edit import make_template,template_placement,placement_valid,stamp_template
        v=VoxelMap()
        v[(0,0,0)]='#ffffff'
        v.heights[(0,0,0)]=2
        template=make_template(v,v)
        size,stamp=parse_voxels(json.dumps(template))
        preview=template_placement((0,0,0),(0,0,1),size,stamp)
        self.assertTrue(placement_valid(v,preview))
        _,result,shift=stamp_template(v,(0,0,0),(0,0,1),template)
        self.assertEqual(result[(0,0,1)],preview[(0,0,1)])
        self.assertEqual(result.heights[(0,0,1)],preview.heights[(0,0,1)])
        self.assertFalse(placement_valid(result,preview))
