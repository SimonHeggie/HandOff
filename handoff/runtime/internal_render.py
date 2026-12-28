"""Scenes HandOff renders for its own conversions.

The render handlers skip these scenes, so an internal conversion render is
never captured as an artist render.
"""
_INTERNAL_RENDER_SCENES = set()


def is_internal_render(scene):
    return scene is not None and scene.as_pointer() in _INTERNAL_RENDER_SCENES
