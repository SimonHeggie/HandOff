"""Test representation policy independently of Blender runtime."""
from dataclasses import replace
from fractions import Fraction
import unittest
from handoff.animation.model import AnimationDocument, FrameRange, Group, LogicalLayer
from handoff.animation.native_routes import plan_native_routes
from handoff.animation.native_presentation import document_name, layer_tag, group_path


class NativeRoutingTests(unittest.TestCase):
    def model(self):
        return AnimationDocument('fixture',16,12,Fraction(24),FrameRange(0,3),FrameRange(0,3),
            groups=(Group('g','Character',0,metadata={'collection_color':'BLUE'}),),
            layers=(LogicalLayer('a','Eyes',0,'g'),LogicalLayer('b','Shine',1,'g',metadata={
                'native_gp_candidate':True,'gp_transfer_contract':{'verified':True}})))

    def test_hybrid_and_baked_route_same_source_differently(self):
        doc=self.model()
        self.assertEqual(plan_native_routes(doc,'VSE_HYBRID'),{'a':'IMAGE_STRIP','b':'SCENE_STRIP'})
        self.assertEqual(plan_native_routes(doc,'VSE_BAKED'),{'a':'IMAGE_STRIP','b':'IMAGE_STRIP'})
        self.assertEqual(plan_native_routes(doc,'VSE_SCENE_STRIPS'),{'a':'SCENE_STRIP','b':'SCENE_STRIP'})
        self.assertEqual(plan_native_routes(doc,'SCENE_CONTENTS'),{'a':'RASTER_PLANE','b':'NATIVE_GP'})

    def test_fitted_plain_text_is_a_text_strip_in_the_vse_and_an_object_in_scene_contents(self):
        doc=self.model(); text=replace(doc.layers[1],metadata={**doc.layers[1].metadata,'text_strip_fit':{'body':'Hi'}})
        doc=replace(doc,layers=(doc.layers[0],text))
        for mode in ('VSE_BAKED','VSE_HYBRID','VSE_SCENE_STRIPS'):
            with self.subTest(mode=mode):
                self.assertEqual(plan_native_routes(doc,mode)['b'],'TEXT_STRIP')
        self.assertEqual(plan_native_routes(doc,'SCENE_CONTENTS')['b'],'NATIVE_GP')

    def test_unregistered_gp_is_not_silently_baked_in_hybrid(self):
        doc=self.model(); gp=replace(doc.layers[1],metadata={'native_gp_candidate':True})
        doc=replace(doc,layers=(doc.layers[0],gp))
        with self.assertRaisesRegex(ValueError,'camera/timeline registration'):
            plan_native_routes(doc,'VSE_HYBRID')

    def test_native_vse_blend_modes_do_not_change_representation_route(self):
        doc=self.model(); doc=replace(doc,layers=(doc.layers[0],replace(doc.layers[1],blend_mode='overlay')))
        self.assertEqual(plan_native_routes(doc,'VSE_BAKED'),{'a':'IMAGE_STRIP','b':'IMAGE_STRIP'})
        self.assertEqual(plan_native_routes(doc,'VSE_SCENE_STRIPS'),{'a':'SCENE_STRIP','b':'SCENE_STRIP'})
        self.assertEqual(plan_native_routes(doc,'VSE_HYBRID'),{'a':'IMAGE_STRIP','b':'SCENE_STRIP'})
        self.assertEqual(plan_native_routes(doc,'SCENE_CONTENTS'),{'a':'RASTER_PLANE','b':'NATIVE_GP'})
        unsupported=replace(doc.layers[1],blend_mode='unsupported_mode')
        doc=replace(doc,layers=(doc.layers[0],unsupported))
        for mode in ('VSE_BAKED','VSE_SCENE_STRIPS','VSE_HYBRID'):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError,'unsupported_mode'):
                plan_native_routes(doc,mode)

    def test_blend_registry_maps_native_vse_enums(self):
        from handoff.animation.native_vse_blends import blender_vse_blend
        expected={'normal':'ALPHA_OVER','multiply':'DARKEN','additive':'ADD',
                  'overlay':'OVERLAY','soft_light':'SOFT_LIGHT','hard_light':'HARD_LIGHT',
                  'color_dodge':'DODGE','color_burn':'BURN'}
        for source, target in expected.items():
            with self.subTest(source=source):
                self.assertEqual(blender_vse_blend(source),target)

    def test_baked_vse_supports_separable_group_blending_without_native_gp(self):
        doc=self.model()
        doc=replace(doc,groups=(replace(doc.groups[0],blend_mode='overlay',opacity=.5),),
                    layers=tuple(replace(layer,metadata={}) for layer in doc.layers))
        self.assertEqual(plan_native_routes(doc,'VSE_BAKED'),{'a':'IMAGE_STRIP','b':'IMAGE_STRIP'})
        self.assertEqual(plan_native_routes(doc,'VSE_SCENE_STRIPS'),{'a':'SCENE_STRIP','b':'SCENE_STRIP'})
        self.assertEqual(plan_native_routes(doc,'VSE_HYBRID'),{'a':'IMAGE_STRIP','b':'IMAGE_STRIP'})
        with self.assertRaisesRegex(ValueError,'group opacity or visibility: Character'):
            plan_native_routes(doc,'SCENE_CONTENTS')

    def test_authoring_labels_and_inheritance(self):
        doc=self.model()
        self.assertEqual(document_name(doc),'Document')
        self.assertEqual(document_name(replace(doc,provenance={'document_name':'Hatshepsut'})),'Hatshepsut')
        self.assertEqual(group_path(doc,doc.layers[0]),['Character'])
        self.assertEqual(layer_tag(doc,doc.layers[0]),'COLOR_05')
        self.assertEqual(layer_tag(doc,replace(doc.layers[0],metadata={'collection_color_tag':'COLOR_02'})),'COLOR_02')

    def test_native_colour_capture_avoids_psd_theme_conversion(self):
        from types import SimpleNamespace
        from handoff.sources.colours import source_collection_tags
        collections={'Character':SimpleNamespace(color_tag='COLOR_05'),
                     'Eyes':SimpleNamespace(color_tag='NONE')}
        self.assertEqual(source_collection_tags('Character/Eyes',collections),['COLOR_05',''])
        self.assertEqual(source_collection_tags('Character/Missing',collections),['COLOR_05',''])

    def test_model_preserves_native_tags_and_ungroup_inheritance(self):
        import tempfile
        from pathlib import Path
        from handoff.tests.unit.capture_animation_model import CaptureAnimationModelTests
        from handoff.animation.capture_model import from_capture_job
        with tempfile.TemporaryDirectory() as tmp:
            job=CaptureAnimationModelTests().fixture(Path(tmp))
            for frame in job['oca_frames']:
                for entry in frame['manifest']:
                    entry.update(collection_path='Character.ungroup/Face',
                        collection_colors=['RED','NO_COLOR'],collection_color_tags=['COLOR_05',''])
            doc=from_capture_job(job)
            self.assertEqual([group.name for group in doc.groups],['Face'])
            self.assertTrue(all(layer_tag(doc,l)=='COLOR_05' for l in doc.layers))
