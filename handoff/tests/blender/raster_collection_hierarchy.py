"""Scene Contents raster layers: no duplicated wrapper for a Collection rendered to one same-named layer.

Usage: blender -b --factory-startup --python raster_collection_hierarchy.py -- OUTPUT_DIR
RC2 installed validation showed ForeArm_L > ForeArm_L.001 > plane (the raster counterpart of the
Shine report). Expected: ForeArm_L > plane; multi-layer and differently named groups keep their
layer collections. Each layer stays isolatable by its handoff_layer_id. Prints RASTER_COLLECTION_HIERARCHY_PASS.
"""
import sys
from fractions import Fraction
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACKAGE_ROOT.parent))

import bpy

from handoff.animation.blender_authoring import create_scene_contents
from handoff.animation.model import (AnimationDocument, AnimationTrack, ArtworkResource, Exposure,
                                     FrameRange, Group, LogicalLayer)

W = H = 8


def png(path):
    image = bpy.data.images.new(path.stem, W, H, alpha=True)
    image.pixels.foreach_set([1.0, 0.5, 0.25, 1.0] * (W * H))
    image.filepath_raw = str(path)
    image.file_format = 'PNG'
    image.save()
    bpy.data.images.remove(image)


def main():
    output = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
    output.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    groups = (Group('g-arm', 'ForeArm_L', 0, metadata=dict(collection_color_tag='COLOR_03')),
              Group('g-body', 'Body', 1), Group('g-eye', 'Eye', 2))
    stack = (('ForeArm_L', 'g-arm'), ('Head', 'g-body'), ('Neck', 'g-body'), ('Eyes_Base', 'g-eye'))
    resources, layers, tracks = [], [], []
    for order, (name, group) in enumerate(stack):
        path = output / f'{name}.png'
        png(path)
        resources.append(ArtworkResource(id=f'r-{order}', uri=str(path), kind='raster', width=W, height=H,
                                         precision='uint8', colour={'interpretation': 'display-referred-png'}))
        layers.append(LogicalLayer(id=f'l-{order}', name=name, order=order, group_id=group))
        tracks.append(AnimationTrack(id=f't-{order}', layer_id=f'l-{order}', name=name, order=order,
                                     exposures=(Exposure(start=0, end=1, resource_id=f'r-{order}'),)))
    span = FrameRange(0, 1)
    doc = AnimationDocument(id='raster-hierarchy', width=W, height=H, fps=Fraction(24), source_range=span,
                            playback_range=span, groups=groups, layers=tuple(layers), tracks=tuple(tracks),
                            resources=tuple(resources))
    scene = bpy.context.scene
    import handoff
    assert Path(handoff.__file__).resolve().parent == PACKAGE_ROOT, handoff.__file__
    create_scene_contents(doc, scene=scene, base_directory=output, media_directory=output / 'media')

    def edges(collection, prefix=''):
        rows = []
        for child in collection.children:
            rows.append(f'{prefix}{child.name}')
            rows.extend(edges(child, prefix + child.name + ' > '))
        return rows
    tree = sorted(edges(scene.collection))
    expected = sorted(['ForeArm_L', 'Body', 'Body > Head', 'Body > Neck', 'Eye', 'Eye > Eyes_Base'])
    failures = []
    if tree != expected:
        failures.append(f'collections {tree}, expected {expected}')
    arm = bpy.data.collections['ForeArm_L']
    if [o.name for o in arm.objects if o.type == 'MESH'] != ['ForeArm_L'] or arm.get('handoff_layer_id') != 'l-0':
        failures.append(f'ForeArm_L holds {[o.name for o in arm.objects]} id {arm.get("handoff_layer_id")}')
    if arm.color_tag != 'COLOR_03':
        failures.append(f'ForeArm_L colour {arm.color_tag}')
    ids = {c.get('handoff_layer_id') for c in bpy.data.collections if c.get('handoff_layer_id')}
    if ids != {'l-0', 'l-1', 'l-2', 'l-3'}:
        failures.append(f'layer ids {sorted(ids)}')
    print('\n'.join(failures) or 'tree ok', tree)
    print('RASTER_COLLECTION_HIERARCHY_FAIL' if failures else 'RASTER_COLLECTION_HIERARCHY_PASS')


main()
