"""Serializable conversion evidence for private, scene-linear EXR derivatives."""
from dataclasses import asdict, dataclass
from hashlib import sha256, file_digest
import json
from pathlib import Path

VIEW_FIELDS = ('view_transform', 'look', 'exposure', 'gamma', 'use_white_balance',
               'white_balance_temperature', 'white_balance_tint')


def view_parameters(view):
    return {name: getattr(view, name) for name in VIEW_FIELDS}


def identity(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()).hexdigest()


def source_pixel_id(bottom_up_rgba, context):
    """Decoded source identity independent of EXR compression and display settings."""
    import numpy as np
    pixels=np.asarray(bottom_up_rgba,dtype='<f4',order='C')
    if pixels.ndim!=3 or pixels.shape[2]!=4:
        raise ValueError('Expected bottom-up RGBA')
    return identity(['linear-pixels-v1',pixels.shape,context.source_space,context.domain,
                     context.association,context.source_depth,context.semantics,
                     sha256(memoryview(pixels)).hexdigest()])


def bundled_config_id(directory):
    """Include LUT contents and paths. A version string alone cannot identify OCIO."""
    directory = Path(directory)
    if not (directory / 'config.ocio').is_file():
        raise ValueError('Bundled OCIO config missing')
    manifest = {}
    for p in sorted(directory.rglob('*')):
        if p.is_file():
            with p.open('rb') as stream:
                manifest[p.relative_to(directory).as_posix()] = file_digest(stream, 'sha256').hexdigest()
    return identity(manifest)


@dataclass(frozen=True)
class ColourContext:
    source_space: str
    domain: str
    association: str
    source_depth: int
    semantics: str
    ocio: str
    blender_build: str
    display: str
    emulation: str
    view: dict
    curve_mapping: bool
    hdr: bool
    socket_policy: str
    animated: bool
    dither: float
    destination_depth: int
    profile_policy: str

    def unsupported(self):
        if (self.source_space, self.domain, self.association, self.source_depth, self.semantics) != (
                'Linear Rec.709', 'scene-linear', 'PREMUL', 32, 'colour'):
            return 'Unsupported source interpretation'
        if self.curve_mapping or self.hdr or self.animated or self.socket_policy != 'FOLLOW_SCENE':
            return 'Unresolved curve, HDR, animated settings or socket override'
        if (len(self.ocio) != 64 or not self.blender_build or self.display != 'sRGB' or
                set(self.view) != set(VIEW_FIELDS) or self.destination_depth != 16 or
                self.profile_policy != 'Blender save_render; verify PNG colour chunks'):
            return 'Incomplete or unsupported conversion context'
        return None

    def derivative_id(self, source_digest, bounds):
        reason = self.unsupported()
        if reason:
            raise ValueError(reason)
        return identity(['blender-compact-png16-v1', source_digest, asdict(self), bounds])
