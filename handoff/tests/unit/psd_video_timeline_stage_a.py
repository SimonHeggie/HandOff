"""Isolated PSD Video Timeline authoring and precision fixtures."""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import json
import os
import subprocess
import tempfile
import unittest

import numpy as np
from psd_tools import PSDImage
from psd_tools.constants import Resource, Tag
from psd_tools.psd.descriptor import DescriptorBlock, Integer
from psd_tools.psd.image_resources import ImageResource
from psd_tools.psd.tagged_blocks import MetadataSetting, MetadataSettings, TaggedBlock

from handoff.formats.psd.timeline import Clip, Track, build_video_timeline, _set_layer_timeline


AG_PSD = os.environ.get("HANDOFF_AG_PSD_PATH")
AG_VALIDATOR = Path(__file__).resolve().parents[4] / "tests" / "validate_psd_timeline_agpsd.js"


def art(value: int, depth: int = 8) -> np.ndarray:
    dtype = np.uint8 if depth == 8 else np.uint16
    maximum = np.iinfo(dtype).max
    result = np.zeros((2, 3, 4), dtype=dtype)
    result[..., :3] = value * (257 if depth == 16 else 1)
    result[..., 3] = maximum
    return result


class PSDVideoTimelineStageATests(unittest.TestCase):
    def test_video_groups_sparse_clips_shared_embedded_art_and_initial_state(self):
        with tempfile.TemporaryDirectory(prefix="handoff-psd-timeline-") as temp:
            path = Path(temp) / "timeline.psd"
            a, b, c, static = art(30), art(90), art(150), art(210)
            report = build_video_timeline(path, size=(8, 8), depth=8,
                frame_rate=24, duration_frames=5, current_frame=2,
                tracks=(
                    Track("Main", (
                        Clip("A first", 0, 2, "art-A", a),
                        Clip("B", 2, 1, "art-B", b, opacity_keys=((2, 0.75),)),
                        Clip("A return", 3, 2, "art-A", a),
                    ), ("Collection",)),
                    Track("Overlay", (
                        Clip("Overlay early", 0, 1, "art-C", c),
                        Clip("Overlay late", 2, 3, "art-C", c),
                    )),
                    Track("Static", (
                        Clip("Static full duration", 0, 5, "static", static, left=5, top=5),
                    )),
                ))
            self.assertEqual(report["clip_count"], 6)
            self.assertEqual(report["unique_artwork_count"], 4)
            # A, B and C: every drawing of a sequenced track; the static clip stays pixels.
            self.assertEqual(report["shared_embedded_resource_count"], 3)
            self.assertGreater(report["embedded_source_bytes"], 0)
            self.assertGreater(report["instance_preview_channel_bytes"], 0)
            opened = {layer.name: layer for layer in PSDImage.open(path).descendants()}
            self.assertTrue(all(opened[n].kind == "smartobject" for n in
                                ("A first", "B", "A return", "Overlay early", "Overlay late")))
            self.assertEqual(opened["Static full duration"].kind, "pixel")
            self.assertGreater(report["psd_file_bytes"], report["embedded_source_bytes"])

            psd = PSDImage.open(path)
            self.assertEqual(psd.depth, 8)
            self.assertIn(Resource.TIMELINE_INFO, psd.image_resources)
            timeline = psd.image_resources[Resource.TIMELINE_INFO].data
            self.assertEqual(timeline[b"Vrsn"].value, 1)
            self.assertTrue(timeline[b"enab"].value)
            self.assertEqual(timeline[b"frameRate"].value, 24.0)
            groups = {layer.name: layer for layer in psd.descendants() if layer.is_group()}
            self.assertEqual(groups["Main"]._setting.sub_type, 1)
            self.assertEqual(groups["Overlay"]._setting.sub_type, 1)
            # A single clip is its own Timeline track: no wrapper Video Group (artist report 2026-12-09).
            self.assertNotIn("Static", groups)
            self.assertIn("Static full duration", [layer.name for layer in psd])
            clip_layers = [layer for layer in psd.descendants() if not layer.is_group()]
            self.assertEqual(len({layer.tagged_blocks.get_data(Tag.LAYER_ID) for layer in psd.descendants()}),
                             len(list(psd.descendants())))
            by_name = {layer.name: layer for layer in clip_layers}
            self.assertTrue(by_name["A first"].visible)
            self.assertTrue(by_name["B"].visible)
            self.assertTrue(by_name["A return"].visible)
            self.assertTrue(by_name["Overlay late"].visible)
            self.assertTrue(by_name["Static full duration"].visible)
            self.assertTrue(by_name["Overlay early"].visible)
            self.assertEqual(by_name["B"].opacity, 191)
            self.assertEqual(by_name["B"].kind, "smartobject")
            self.assertEqual(by_name["Static full duration"].kind, "pixel")
            preview = psd.composite()
            self.assertIn(preview.getpixel((0, 0))[0], (90, 150))
            self.assertEqual(preview.getpixel((5, 5))[0], 210)
            for clip_name in ("A first", "B", "A return", "Overlay early", "Overlay late", "Static full duration"):
                layer = by_name[clip_name]
                timeline_entries = layer.tagged_blocks.get_data(Tag.METADATA_SETTING)
                timeline_block = next(entry.data for entry in timeline_entries if entry.key == b"tmln")
                self.assertEqual(timeline_block[b"LyrI"].value, layer.tagged_blocks.get_data(Tag.LAYER_ID))
            ids = [by_name[name].smart_object.unique_id for name in ("A first", "A return")]
            self.assertEqual(ids[0], ids[1])
            self.assertEqual(by_name["A first"].smart_object.kind, "data")
            with by_name["A first"].smart_object.open() as embedded:
                embedded_bytes = embedded.read()
            inner = PSDImage.open(__import__("io").BytesIO(embedded_bytes))
            self.assertEqual((inner.width, inner.height, inner.depth), (3, 2, 8))
            self.assertEqual(sum(layer.name.startswith("A ") for layer in clip_layers), 2)

            if AG_PSD:
                env = dict(os.environ, HANDOFF_AG_PSD_PATH=AG_PSD)
                checked = subprocess.run(["node", str(AG_VALIDATOR), str(path)],
                    check=True, capture_output=True, text=True, env=env)
                data = json.loads(checked.stdout)
                self.assertEqual((data["width"], data["height"], data["bitsPerChannel"]), (8, 8, 8))
                self.assertTrue(data["timelineInformation"]["enabled"])
                self.assertEqual(data["timelineInformation"]["frameRate"], 24)
                self.assertEqual(data["timelineInformation"]["time"], {"numerator": 1, "denominator": 12})
                scene_groups = [layer for layer in data["layers"]
                                if layer["sectionDivider"] and layer["sectionDivider"].get("subType") == 1]
                self.assertEqual(len(scene_groups), 2)
                a_layers = [layer for layer in data["layers"] if layer["name"] in ("A first", "A return")]
                self.assertEqual(len(a_layers), 2)
                self.assertEqual([layer["timeline"]["start"] for layer in a_layers],
                                 [{"numerator": 0, "denominator": 1}, {"numerator": 1, "denominator": 8}])
                self.assertEqual(a_layers[0]["placedLayer"]["id"], a_layers[1]["placedLayer"]["id"])
                linked = [item for item in data["linkedFiles"] if item["id"] == a_layers[0]["placedLayer"]["id"]]
                self.assertEqual(len(linked), 1)
                self.assertGreater(linked[0]["dataBytes"], 0)
                self.assertEqual(linked[0]["type"], "8BPS")
                b_layer = next(layer for layer in data["layers"] if layer["name"] == "B")
                self.assertEqual(len(b_layer["timeline"]["tracks"]), 1)
                self.assertEqual(b_layer["timeline"]["tracks"][0]["keys"][0]["value"], 0.75)
            else:
                self.skipTest("Set HANDOFF_AG_PSD_PATH to run independent ag-psd validation")

    def test_fractional_frame_rate_and_genuine_sixteen_bit_layer_data(self):
        with tempfile.TemporaryDirectory(prefix="handoff-psd-timeline16-") as temp:
            path = Path(temp) / "fractional-16.psd"
            pixels = art(100, depth=16)
            report = build_video_timeline(path, size=(8, 8), depth=16,
                frame_rate=(24000, 1001), duration_frames=5,
                current_frame=0, tracks=(Track("16-bit track", (
                    Clip("16-bit source", 0, 5, "source16", pixels),
                )),))
            self.assertEqual(report["depth"], 16)
            self.assertEqual(report["frame_rate"], {"numerator": 24000, "denominator": 1001})
            psd = PSDImage.open(path)
            self.assertEqual(psd.depth, 16)
            layer = next(layer for layer in psd.descendants() if not layer.is_group())
            decoded = layer.numpy()
            self.assertEqual(decoded.dtype, np.float32)
            reconstructed = np.rint(decoded * 65535.0).astype(np.uint16)
            self.assertTrue(np.array_equal(reconstructed, pixels))
            resource = psd.image_resources[Resource.TIMELINE_INFO].data
            step = resource[b"frameStep"]
            self.assertEqual(Fraction(step[b"numerator"].value, step[b"denominator"].value),
                             Fraction(1001, 24000))
            if AG_PSD:
                checked = subprocess.run(["node", str(AG_VALIDATOR), str(path)],
                    check=True, capture_output=True, text=True,
                    env=dict(os.environ, HANDOFF_AG_PSD_PATH=AG_PSD))
                data = json.loads(checked.stdout)
                self.assertEqual(data["bitsPerChannel"], 16)
                self.assertAlmostEqual(data["timelineInformation"]["frameRate"], 24000 / 1001, places=10)

    def test_sixteen_bit_repeated_artwork_uses_one_embedded_source(self):
        with tempfile.TemporaryDirectory(prefix="handoff-psd-timeline16-shared-") as temp:
            path = Path(temp) / "shared-16.psd"
            pixels = art(173, depth=16)
            report = build_video_timeline(path, size=(8, 8), depth=16,
                frame_rate=24, duration_frames=3, tracks=(Track("Expressions", (
                    Clip("Expression first", 0, 1, "expression", pixels),
                    Clip("Other expression", 1, 1, "other", art(50, depth=16)),
                    Clip("Expression return", 2, 1, "expression", pixels),
                )),))
            self.assertEqual(report["shared_embedded_resource_count"], 2)
            self.assertGreater(report["embedded_source_bytes"], 0)
            psd = PSDImage.open(path)
            self.assertEqual(psd.depth, 16)
            layers = {layer.name: layer for layer in psd.descendants() if not layer.is_group()}
            first, last = layers["Expression first"], layers["Expression return"]
            self.assertEqual(first.smart_object.unique_id, last.smart_object.unique_id)
            self.assertEqual(first.kind, "smartobject")
            preview = first.numpy()
            self.assertTrue(np.array_equal(np.rint(preview * 65535.0).astype(np.uint16), pixels))
            with first.smart_object.open() as embedded:
                inner = PSDImage.open(__import__("io").BytesIO(embedded.read()))
            self.assertEqual(inner.depth, 16)
            source_layer = next(layer for layer in inner.descendants() if not layer.is_group())
            decoded = source_layer.numpy()
            self.assertTrue(np.array_equal(np.rint(decoded * 65535.0).astype(np.uint16), pixels))

    def test_layer_timeline_metadata_preserves_existing_entries(self):
        psd = PSDImage.new("RGB", (4, 4), depth=8)
        layer = psd.create_pixel_layer_from_array(art(12)[:1, :1], name="Existing")
        preserved = MetadataSetting(key=b"cust", data=DescriptorBlock(items={b"custom": Integer(7)}))
        layer.tagged_blocks[Tag.METADATA_SETTING] = TaggedBlock(
            key=Tag.METADATA_SETTING, data=MetadataSettings([preserved]))
        clip = Clip("Existing", 0, 2, "asset", art(12)[:1, :1])
        _set_layer_timeline(layer, clip, Fraction(24), 42)
        entries = layer.tagged_blocks.get_data(Tag.METADATA_SETTING)
        self.assertEqual([entry.key for entry in entries], [b"cust", b"tmln"])
        self.assertEqual(entries[0].data[b"custom"].value, 7)
        self.assertEqual(entries[1].data[b"LyrI"].value, 42)

    def test_rejects_invalid_intervals_and_resource_identity_collision(self):
        with tempfile.TemporaryDirectory(prefix="handoff-psd-timeline-invalid-") as temp:
            path = Path(temp) / "bad.psd"
            duplicate = art(30)
            with self.assertRaisesRegex(ValueError, "overlapping"):
                build_video_timeline(path, size=(8, 8), frame_rate=24,
                    duration_frames=3, tracks=(Track("bad", (
                        Clip("first", 0, 2, "a", duplicate),
                        Clip("second", 1, 2, "b", art(90)),
                    )),))
            with self.assertRaisesRegex(ValueError, "different pixels"):
                build_video_timeline(path, size=(8, 8), frame_rate=24,
                    duration_frames=3, tracks=(Track("bad", (
                        Clip("first", 0, 1, "same", duplicate),
                        Clip("second", 1, 2, "same", art(90)),
                    )),))

    def test_retained_vector_drawings_keep_timeline_links_preview_and_colour(self):
        from handoff.exports.pipeline import assemble
        from PIL import Image
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            capture = folder / 'capture'
            capture.mkdir()
            canvas = (4, 3)
            backdrop = Image.new('RGBA', canvas, (30, 80, 120, 255))
            drawing = Image.new('RGBA', canvas)
            drawing.putpixel((1, 1), (255, 255, 255, 255))
            body = dict(name='Body', slug='body_', collection_path='Character',
                        source_identity='body-source', oca_source_id='body-socket')
            capture_settings = dict(dir=str(capture), extension='.png', canvas_size=list(canvas),
                                    cache_kind='PNG8')
            frames = []
            for frame in range(3):
                entry = dict(name='Eyes.multiply', slug='eyes_', collection_path='Character',
                             source_identity='eyes-source', oca_source_id='eyes-socket',
                             oca_visible=frame != 1, collection_colors=['RED'])
                # The same rendered pixels can accompany two different vector drawings.
                # Retain graphics identity even if raster equality says reuse.
                svg = folder / f'eye{frame}.svg'
                x = 1 if frame == 0 else 2
                svg.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 4 3">'
                               f'<rect x="{x}" y="1" width="1" height="1" fill="red" />'
                               '</svg>')
                entry['vector_svg'] = str(svg)
                backdrop.save(capture/f'body_{frame:04d}.png')
                drawing.save(capture/f'eyes_{frame:04d}.png')
                frames.append(dict(capture_settings, frame=frame, cache_frame=frame, manifest=[entry, body]))
            job = dict(capture_settings, format='PSD', dest=str(folder/'Timeline.psd'), depth=8,
                       oca_frames=frames, oca_range=[0, 2, 1], hierarchy='GROUPS', trim_empty_pixels=True,
                       psd_save_svg_files=True)
            assemble(job)
            psd = PSDImage.open(job['dest'])
            self.assertIn(Resource.TIMELINE_INFO, psd.image_resources)
            self.assertEqual(psd.image_resources.get_data(Resource.ICC_PROFILE)[36:40], b'acsp')
            self.assertEqual([layer.name for layer in psd[0]], ['Body', 'Eyes'])
            eyes = list(psd[0][1])
            self.assertEqual(len(eyes), 2)
            self.assertEqual(eyes[0].bbox, (1, 1, 2, 2))
            self.assertEqual(eyes[0].topil().getpixel((0, 0)), (255, 255, 255, 255))
            self.assertEqual(eyes[0].blend_mode.name, 'MULTIPLY')
            self.assertEqual(eyes[0].sheet_color.name, 'RED')
            self.assertTrue(eyes[0].visible)
            self.assertTrue(eyes[1].visible)
            self.assertTrue(all(layer.kind == 'smartobject' for layer in eyes))
            # Each vector drawing's SVG is embedded once; with Save SVG Files the same
            # sources are also saved in Timeline.assets, in folders that follow the Collections.
            links = psd.tagged_blocks.get_data(Tag.LINKED_LAYER2)
            self.assertEqual(len(links), 2)
            sidecars = {path.read_bytes() for path in (folder / 'Timeline.assets').rglob('*.svg')}
            for link in links:
                self.assertIn(bytes(link.data), sidecars)
            self.assertNotIn(Tag.LINKED_LAYER_EXTERNAL, psd.tagged_blocks)
            self.assertNotIn(Tag.LINKED_LAYER1, psd.tagged_blocks)


if __name__ == "__main__":
    unittest.main()
