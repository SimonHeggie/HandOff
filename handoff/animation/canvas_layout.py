"""Native 2D canvas coordinates, matching Bluik Plus's world convention.

Document coordinates are top-left pixel coordinates; the world is centred,
with X right, Z up and positive Y away from the camera. No add-on dependency.
"""
from math import pi

PIXELS_PER_UNIT = 100.0
LAYER_SPACING = 0.01


def canvas_camera(width, height, max_order=0):
    distance = max(1.0, float(width) / 50.0)
    return dict(location=(0.0, -distance, 0.0), rotation=(pi/2, 0.0, 0.0),
                ortho_scale=max(width, height)/PIXELS_PER_UNIT,
                clip_end=max(1000.0, distance + max_order * LAYER_SPACING + 1.0))


def artwork_location(width, height, artwork_width, artwork_height, position, order):
    x, y = position
    return ((float(x) + artwork_width/2 - width/2)/PIXELS_PER_UNIT,
            float(order)*LAYER_SPACING,
            (height/2 - float(y) - artwork_height/2)/PIXELS_PER_UNIT)


def artwork_vertices(width, height):
    w, h = width/(2*PIXELS_PER_UNIT), height/(2*PIXELS_PER_UNIT)
    # Local XY keeps familiar mesh UV orientation; object rotation stands it upright.
    return [(-w,-h,0), (w,-h,0), (w,h,0), (-w,h,0)]
