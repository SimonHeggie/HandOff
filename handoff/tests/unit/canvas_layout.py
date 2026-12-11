import unittest
from math import pi
from handoff.animation.canvas_layout import canvas_camera, artwork_location, artwork_vertices


class CanvasLayoutTests(unittest.TestCase):
    def test_landscape_and_portrait_center_and_fit(self):
        for width, height in ((3840,2160),(2160,3840),(16,12),(12,16)):
            with self.subTest(canvas=(width,height)):
                self.assertEqual(artwork_location(width,height,width,height,(0,0),0),(0,0,0))
                camera = canvas_camera(width,height)
                self.assertEqual(camera['ortho_scale'],max(width,height)/100)
                self.assertEqual(camera['rotation'],(pi/2,0,0))
                self.assertLess(camera['location'][1],0)
                vertices=artwork_vertices(width,height)
                self.assertAlmostEqual(vertices[2][0]-vertices[0][0],width/100)
                self.assertAlmostEqual(vertices[2][1]-vertices[0][1],height/100)

    def test_pixel_translation_and_depth(self):
        self.assertEqual(artwork_location(100,80,100,80,(2,3),4),(.02,.04,-.03))
        self.assertEqual(artwork_location(100,80,20,10,(40,35),0),(0,0,0))
        self.assertLess(artwork_location(100,80,100,80,(0,0),0)[1],
                        artwork_location(100,80,100,80,(0,0),1)[1])
