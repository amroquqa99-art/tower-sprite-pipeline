import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from local_animation_import import AnimationImportError, ingest_gif, prepare, render
from sheet_workflow_state import sha_file


class LocalAnimationImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.raw = self.root / "input.gif"
        self.frames = []
        for x, y in ((8, 9), (11, 7), (9, 10)):
            frame = Image.new("RGBA", (40, 40), (110, 110, 110, 255))
            ImageDraw.Draw(frame).rectangle((x, y, x + 13, y + 16), fill=(60, 35, 19, 255))
            self.frames.append(frame)

    def save(self, durations=(70, 120, 110)):
        self.frames[0].save(self.raw, save_all=True, append_images=self.frames[1:],
                            duration=list(durations), loop=0, disposal=2)

    def test_ingest_preserves_bytes_and_native_delays(self):
        self.save()
        report = ingest_gif(self.raw, self.root / "intake")
        self.assertEqual(report["durations_ms"], [70, 120, 110])
        self.assertEqual(report["gif_loop"], 0)
        self.assertEqual(Path(report["raw_path"]).read_bytes(), self.raw.read_bytes())
        self.assertEqual(len(set(report["visible_frame_sha256"])), 3)
        self.assertEqual(ingest_gif(self.raw, self.root / "intake"), report)

    def test_refuses_static_and_png_disguised_as_gif(self):
        for kind in ("GIF", "PNG"):
            self.frames[0].save(self.raw, format=kind)
            with self.assertRaises(AnimationImportError):
                ingest_gif(self.raw, self.root / "intake")
            self.assertFalse((self.root / "intake").exists())

    def test_shared_processing_preserves_y_and_never_synthesizes_poses(self):
        self.save()
        raw = ingest_gif(self.raw, self.root / "intake")
        stage = self.root / "stage"
        with self.assertRaisesRegex(AnimationImportError, "INSUFFICIENT_DISTINCT_POSES"):
            prepare(raw["frame_paths"], stage, count=4, durations=raw["durations_ms"])
        report = prepare(raw["frame_paths"], stage, count=3, durations=raw["durations_ms"])
        self.assertEqual(report["ordinals"], [1, 2, 3])
        self.assertEqual(report["background"], ["flat_gray"] * 3)
        source = self.root / "source.png"
        self.frames[0].save(source)
        settings = {
            "source_sha256": sha_file(source), "prepared_sha256": sha_file(stage / "prepared.json"),
            "canvas": [64, 64], "frame_ms": 100, "loop": True, "pixel_art": True,
            "anchor_name": "test block center", "scale_anchor_name": "test block top edge",
            "source_scale_points": [[8, 9], [21, 9]],
            "frame_scale_points": [[8, 9], [21, 9]],
            "body_anchors": [[14, 15], [17, 13], [15, 16]],
        }
        result = render(source, stage / "prepared.json", settings, self.root / "processed")
        self.assertFalse(result["delivery_allowed"])
        self.assertEqual(result["preview"]["durations_ms"], [100] * 3)
        anchors = result["alignment"]["anchors_after"]
        self.assertEqual(len({point[0] for point in anchors}), 1)
        self.assertEqual([p[1] - anchors[0][1] for p in anchors], [0, -2, 1])
        settings["frame_ms"] = 110
        with self.assertRaisesRegex(AnimationImportError, "WOULD_SLOW_NATIVE_GIF"):
            render(source, stage / "prepared.json", settings, self.root / "too-slow")
        Path(report["frame_paths"][0]).write_bytes(b"changed")
        settings["frame_ms"] = 100
        with self.assertRaisesRegex(AnimationImportError, "EVIDENCE_CHANGED"):
            render(source, stage / "prepared.json", settings, self.root / "changed")
