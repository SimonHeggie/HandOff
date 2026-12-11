"""Tests for the format-neutral, disk-backed animation model."""
import unittest
from fractions import Fraction

from handoff.animation.model import (AnimationDocument, AnimationTrack,
    ArtworkResource, Exposure, FrameRange, Group, LogicalLayer)


class AnimationModelTests(unittest.TestCase):
    def document(self):
        resource = ArtworkResource(
            id="art-body", uri="cache/layer-0001/body.exr", kind="raster",
            width=32, height=48, precision="float32",
            colour={"space": "scene_linear", "alpha": "premultiplied"},
            alpha_bounds=(2, 3, 30, 45), exact_identity="sha256:abc")
        body = LogicalLayer(id="layer-body", name="Body", order=0,
                            group_id="group-character", blend_mode="normal")
        track = AnimationTrack(id="track-body", layer_id=body.id, name="Body",
            order=0, exposures=(Exposure(start=0, end=8, resource_id=resource.id,
                source_start=-3, source_step=1, position=(10.0, 20.0)),
                Exposure(start=8, end=10, resource_id=None, source_start=-1)))
        return AnimationDocument(id="doc-1", width=320, height=240,
            fps=Fraction(24000, 1001), source_range=FrameRange(-3, 5, 2),
            playback_range=FrameRange(0, 10), groups=(Group("group-character",
                "Character", 0),), layers=(body,), tracks=(track,),
            resources=(resource,), blender_fps=24,
            blender_fps_base=Fraction(1001, 1000), frame_step=2,
            provenance={"analysis": "fixture"},
            extensions={"future_transform": {"pivot": [16, 24]}})

    def test_roundtrip_keeps_rational_rate_negative_sources_and_disk_references(self):
        original = self.document()
        restored = AnimationDocument.from_json(original.to_json())
        self.assertEqual(restored.fps, Fraction(24000, 1001))
        self.assertEqual(restored.blender_fps_base, Fraction(1001, 1000))
        self.assertEqual(restored.source_range.frames(), (-3, -1, 1, 3))
        self.assertEqual(restored.tracks[0].exposures[0].source_start, -3)
        self.assertIsNone(restored.tracks[0].exposures[1].resource_id)
        self.assertEqual(restored.resources[0].uri, "cache/layer-0001/body.exr")
        self.assertEqual(restored.extensions["future_transform"]["pivot"], [16, 24])
        self.assertNotIn("pixels", restored.to_dict())

    def test_rejects_bad_intervals_references_and_cycles(self):
        with self.assertRaises(ValueError):
            Exposure(3, 3, None)
        with self.assertRaises(ValueError):
            AnimationTrack("t", "l", "L", 0, (Exposure(0, 4, None), Exposure(3, 5, None)))
        with self.assertRaises(ValueError):
            AnimationDocument(id="d", width=1, height=1, fps=Fraction(24),
                source_range=FrameRange(0, 1), playback_range=FrameRange(0, 1),
                groups=(Group("a", "A", 0, "b"), Group("b", "B", 1, "a")))

    def test_requires_explicit_resources_and_unique_identities(self):
        layer = LogicalLayer("l", "L", 0)
        with self.assertRaises(ValueError):
            AnimationDocument(id="d", width=1, height=1, fps=24,
                source_range=FrameRange(0, 1), playback_range=FrameRange(0, 1),
                layers=(layer,), tracks=(AnimationTrack("t", "l", "L", 0,
                    (Exposure(0, 1, "missing"),)),))
        with self.assertRaises(ValueError):
            ArtworkResource("r", "r.exr", "raster", 1, 1,
                            alpha_bounds=(1, 0, 0, 1))

    def test_rejects_invalid_resource_dimensions_opacity_and_nonfinite_positions(self):
        with self.assertRaises(ValueError):
            ArtworkResource("r", "r.exr", "raster", 0, 2)
        with self.assertRaises(ValueError):
            LogicalLayer("l", "L", 0, opacity=float("nan"))
        with self.assertRaises(ValueError):
            Group("g", "G", 0, opacity=1.1)
        with self.assertRaises(ValueError):
            Exposure(0, 1, None, position=(float("inf"), 0))


if __name__ == "__main__":
    unittest.main()
