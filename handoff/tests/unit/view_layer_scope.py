import os
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
from handoff.runtime.view_layer_scope import restrict,reason


class Scope(unittest.TestCase):
    def fixture(self):
        gp=NS(name='Shine',type='GREASEPENCIL',hide_render=False);mesh=NS(name='Body',type='MESH',hide_render=False)
        view=NS(name='Shine',objects=[gp]);other=NS(name='Combined',objects=[gp,mesh]);scene=NS(objects=[gp,mesh],view_layers=[view,other],background_set=None)
        class ID:
            animation_data=None
        # Blender IDs are hashable, unlike SimpleNamespace.
        class Scene(ID):pass
        sc=Scene();sc.__dict__.update(scene.__dict__)
        bpy=NS(app=NS(background=True),data=NS(scenes=[sc],user_map=lambda:{sc:[]}))
        return bpy,sc,view,other
    def test_scope_removes_only_unrelated_layers(self):
        bpy,scene,view,other=self.fixture();before=list(scene.objects)
        self.assertTrue(restrict(bpy,scene,view));self.assertEqual(scene.view_layers,[view]);self.assertEqual(scene.objects,before)
    def test_explicit_and_cross_scene_fallbacks(self):
        bpy,scene,view,other=self.fixture()
        with patch.dict(os.environ,{'HANDOFF_UNSCOPED_GP':'1'}):self.assertFalse(restrict(bpy,scene,view))
        bpy.data.scenes.append(object());self.assertFalse(restrict(bpy,scene,view));self.assertEqual(len(scene.view_layers),2)
    def test_driver_view_layer_dependency_fallback(self):
        bpy,scene,view,other=self.fixture()
        scene.animation_data=NS(drivers=[NS(data_path='location',driver=NS(expression='v',variables=[NS(targets=[NS(data_path='view_layers["Combined"].use')])]))],action=None,nla_tracks=[])
        self.assertIn('driver target',reason(bpy,scene,view));self.assertEqual(len(scene.view_layers),2)
    def test_mixed_art_and_interactive_fallback(self):
        bpy,scene,view,other=self.fixture();self.assertFalse(restrict(bpy,scene,other))
        bpy.app.background=False;self.assertFalse(restrict(bpy,scene,view))
