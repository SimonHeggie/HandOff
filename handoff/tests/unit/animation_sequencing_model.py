"""Round-trip a representative layered animation model through JSON."""
import json
import unittest
from fractions import Fraction

from handoff.animation.model import (AnimationDocument, AnimationTrack,
    ArtworkResource, Exposure, FrameRange, Group, LogicalLayer)
from handoff.animation.sequencing import coalesce_holds, sample_duration


class SequencingModelTests(unittest.TestCase):
    def test_synthetic_character_tracks_keep_identity_separate_from_position(self):
        resources = (
            ArtworkResource("body", "assets/body.png", "raster", 16, 12,
                            precision="uint8", colour={"colorspace": "sRGB"}),
            ArtworkResource("eyes-open", "assets/eyes.png", "raster", 4, 2,
                            precision="uint8", exact_identity="hash-open"),
            ArtworkResource("eyes-blink", "assets/blink.png", "raster", 4, 1,
                            precision="uint8", exact_identity="hash-blink"),
            ArtworkResource("mouth-smile", "assets/smile.png", "raster", 3, 2,
                            precision="uint8", exact_identity="hash-smile"),
            ArtworkResource("logo-vector", "assets/logo.svg", "vector", 4, 3),
        )
        layers = (
            LogicalLayer("mouth", "Mouth", 0, "face", "normal"),
            LogicalLayer("eyes", "Eyes", 1, "face", "normal"),
            LogicalLayer("body", "Body", 2, "character", "normal"),
        )
        tracks = (
            AnimationTrack("mouth-track", "mouth", "Mouth", 0, (
                Exposure(-2, 0, "mouth-smile", source_start=-2, position=(6, 8)),
                Exposure(0, 2, None, source_start=0),
                Exposure(2, 3, "mouth-smile", source_start=2, position=(6, 8)),
                Exposure(3, 6, "mouth-smile", source_start=3, position=(6, 8)),
            )),
            AnimationTrack("eyes-track", "eyes", "Eyes", 0, (
                Exposure(-2, 0, "eyes-open", source_start=-2, position=(5, 3)),
                Exposure(0, 1, "eyes-blink", source_start=0, position=(5, 3)),
                Exposure(1, 3, "eyes-open", source_start=1, position=(5, 3)),
                Exposure(3, 5, "eyes-open", source_start=3, position=(6, 3)),
                Exposure(5, 6, None, source_start=5),
            )),
            AnimationTrack("body-track", "body", "Body", 0,
                (Exposure(-2, 6, "body", source_start=-2),)),
        )
        doc = AnimationDocument("fixture-character", 16, 12, Fraction(24000, 1001),
            FrameRange(-2, 6), FrameRange(-2, 6),
            groups=(Group("character", "Character", 0), Group("face", "Face", 0, "character"),
                    Group("face-inner", "Face", 1, "face")),
            layers=layers, tracks=tracks, resources=resources,
            blender_fps=24, blender_fps_base=Fraction(1001, 1000),
            provenance={"fixture": "procedural", "expected": "numpy-reference"})
        decoded = AnimationDocument.from_json(doc.to_json())
        self.assertEqual(decoded.fps, Fraction(24000, 1001))
        self.assertEqual(decoded.source_range.frames(), tuple(range(-2, 6)))
        self.assertEqual(len(decoded.resources), 5)
        self.assertEqual(decoded.tracks[0].exposures[1].resource_id, None)
        self.assertEqual(decoded.tracks[1].exposures[3].position, (6, 3))
        self.assertEqual(decoded.groups[1].name, decoded.groups[2].name)
        self.assertEqual(decoded.groups[2].parent_id, decoded.groups[1].id)
        json.loads(doc.to_json())

    def test_step_duration_and_hold_identity_include_blend_placement_opacity(self):
        self.assertEqual([sample_duration((1, 4, 7), i, 9) for i in range(3)], [3, 3, 2])
        base = {"resource_id": "same", "exact_identity": "sha256:a",
                "colour_identity": "display-srgb", "position": [0, 0], "opacity": 1,
                "blend_mode": "normal", "visible": True, "layer_id": "layer",
                "group_id": None, "group_blend_mode": "normal", "group_opacity": 1,
                "group_visible": True, "dimensions": [4, 2],
                "trim_registration": [0, 0], "metadata": {}}
        rows = [dict(base, start=0, end=2), dict(base, start=2, end=4),
                dict(base, start=4, end=5, position=[1, 0])]
        self.assertEqual([(r["start"], r["end"]) for r in coalesce_holds(rows)],
                         [(0, 4), (4, 5)])

    def test_each_display_property_prevents_incorrect_hold_coalescing(self):
        from handoff.animation.sequencing import exposure_state_identity
        base = {"resource_id": "art-a", "exact_identity": "sha256:a",
                "colour_identity": "display-srgb", "visible": True, "blend_mode": "normal",
                "position": [0, 0], "opacity": 1.0, "layer_id": "layer-a",
                "group_id": "group-a", "group_blend_mode": "normal",
                "group_opacity": 1.0, "group_visible": True, "dimensions": [4, 2],
                "trim_registration": [0, 0], "metadata": {"colour": "sRGB"}}
        changed = {
            "resource_id": "art-b", "exact_identity": "sha256:b",
            "colour_identity": "scene-linear", "visible": False, "blend_mode": "multiply",
            "position": [1, 0], "opacity": 0.5, "layer_id": "layer-b",
            "group_id": "group-b", "group_blend_mode": "multiply",
            "group_opacity": 0.5, "group_visible": False, "dimensions": [5, 2],
            "trim_registration": [1, 0], "metadata": {"colour": "linear"},
        }
        for key, value in changed.items():
            with self.subTest(key=key):
                other = dict(base, **{key: value})
                self.assertNotEqual(exposure_state_identity(base),
                                    exposure_state_identity(other))
                rows = [dict(base, start=0, end=1), dict(other, start=1, end=2)]
                self.assertEqual(len(coalesce_holds(rows)), 2)

    def test_oca_fields_require_explicit_format_adapter(self):
        from handoff.animation.sequencing import (exposure_state_identity,
            oca_exposure_state_identity)
        legacy = {"fileName": "art.png", "position": [1, 2], "width": 4,
                  "height": 3, "name": "Art", "opacity": 1, "meta": {"a": 1}}
        with self.assertRaises(ValueError):
            exposure_state_identity(legacy)
        self.assertEqual(oca_exposure_state_identity(legacy),
                         ("art.png", (1, 2), 4, 3, 1, False, '{"a": 1}'))

    def test_hold_validation_applies_to_singletons_and_separated_rows(self):
        from handoff.animation.sequencing import exposure_state_identity
        complete = {"resource_id": "a", "exact_identity": "a",
                    "colour_identity": "sRGB", "visible": True,
                    "blend_mode": "normal", "position": [0, 0], "opacity": 1,
                    "layer_id": "layer", "group_id": None,
                    "group_blend_mode": "normal", "group_opacity": 1,
                    "group_visible": True, "dimensions": [4, 2],
                    "trim_registration": [0, 0], "metadata": {}}
        with self.assertRaisesRegex(ValueError, 'Incomplete shared exposure state'):
            coalesce_holds([{"start": 0, "end": 1}])
        with self.assertRaisesRegex(ValueError, 'Incomplete shared exposure state'):
            coalesce_holds([dict(complete, start=0, end=1),
                            {"start": 3, "end": 4}])
        with self.assertRaisesRegex(ValueError, 'overlap'):
            coalesce_holds([dict(complete, start=0, end=2),
                            dict(complete, start=1, end=3)])
        self.assertIsInstance(exposure_state_identity(complete), tuple)


if __name__ == "__main__":
    unittest.main()
