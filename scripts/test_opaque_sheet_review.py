"""Opaque raw-sheet review using a synthetic, fully opaque grid at game cadence."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest
from pathlib import Path

from PIL import Image

import opaque_sheet_review as review
from sheet_workflow_state import WorkflowError, encoded, read_json, sha_file
from sprite_action_profiles import build_profile


class OpaqueSheetReviewTests(unittest.TestCase):
    # Deliberately uneven grid. The sixth, unused cell is still opaque.
    boxes = [(0, 0, 4, 4), (4, 0, 9, 4), (9, 0, 14, 4),
             (0, 4, 4, 9), (4, 4, 9, 9)]

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="opaque-sheet-review-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source.png"
        Image.new("RGBA", (16, 16), (120, 60, 10, 255)).save(self.source)
        self.raw = self.root / "attempt-01" / "primary" / "raw.png"
        self.raw.parent.mkdir(parents=True)
        sheet = Image.new("RGB", (14, 9))
        for y in range(9):
            for x in range(14):
                sheet.putpixel((x, y), (25, 25, 25) if (x + y) % 2 else (210, 210, 210))
        marks = [(3, 0), (4, 2), (11, 2), (1, 8), (8, 8)]
        for point, color in zip(marks, ["red", "green", "blue", "yellow", "purple"]):
            sheet.paste(color, (*point, point[0] + 1, point[1] + 1))
        sheet.save(self.raw)
        self.request = dict(sheet_review_policy="opaque_sheet_v1", route="sheet", action="run",
                            requested_action="trote corto", orientation="northwest", frames=5,
                            columns=3, rows=2, frame_ms=90, loop=True, pixel_art=True)
        self.manifest = dict(run_id="synthetic-run", authorization_scope_sha256="a" * 64,
                             source=dict(path=str(self.source), sha256=sha_file(self.source)),
                             request=self.request)
        self.attempt = dict(index=1, jobs=dict(primary=dict(path=str(self.raw.parent),
                            raw_path=str(self.raw), raw_sha256=sha_file(self.raw))))

    def prepare(self):
        review.prepare(self.manifest, self.attempt, self.raw)
        return review.context(self.manifest, self.attempt)

    def report(self):
        evidence = self.prepare()
        checks = {name: dict(status="pass", frames=[1, 2, 3, 4, 5],
                             notes="The marked pixels stay inside their source cells.")
                  for name in evidence["checks"]}
        if "loop_seam" in checks:
            checks["loop_seam"]["frames"] = [5, 1]
        return dict(target_sha256=evidence["target_sha256"], decision="pass", checks=checks)

    def validate(self, report):
        return review.validate(self.manifest, self.attempt, report)

    def test_preview_keeps_native_cells_checkerboard_order_and_game_timing(self):
        raw_hash = sha_file(self.raw)
        context = self.prepare()
        self.assertEqual(context["frames"], [1, 2, 3, 4, 5])
        self.assertEqual(context["raw_path"], str(self.raw))
        self.assertEqual(context["source_path"], str(self.source))
        self.assertEqual(context["orientation"], "northwest")
        self.assertEqual(context["requested_action"], "trote corto")
        with Image.open(context["preview_path"]) as gif, Image.open(self.raw) as original:
            self.assertEqual((gif.size, gif.n_frames, gif.info["loop"]), ((5, 5), 5, 0))
            for index, box in enumerate(self.boxes):
                gif.seek(index)
                self.assertEqual(gif.info["duration"], 90)
                expected = original.crop(box)
                visible = gif.convert("RGB").crop((0, 0, *expected.size))
                self.assertEqual(visible.tobytes(), expected.tobytes(), box)
        self.assertEqual(sha_file(self.raw), raw_hash)

    def test_preview_keeps_identical_frames_and_plays_a_one_shot_once(self):
        Image.new("RGBA", (15, 10), (100, 30, 70, 255)).save(self.raw)
        self.attempt["jobs"]["primary"]["raw_sha256"] = sha_file(self.raw)
        self.request.update(loop=False, action="death", orientation="back")
        context = self.prepare()
        self.assertNotIn("loop_seam", context["checks"])
        self.assertIn("requested_motion", context["checks"])
        with Image.open(context["preview_path"]) as gif:
            self.assertNotIn("loop", gif.info)
            self.assertEqual(gif.n_frames, 5)
            for index in range(5):
                gif.seek(index)
                self.assertEqual(gif.info["duration"], 90)

    def test_low_contrast_motion_survives_the_common_gif_palette(self):
        sheet = Image.new("RGB", (48, 32), (16, 16, 16))
        sheet.putpixel((16 + 7, 9), (19, 19, 19))
        sheet.save(self.raw)
        self.attempt["jobs"]["primary"]["raw_sha256"] = sha_file(self.raw)
        with Image.open(self.prepare()["preview_path"]) as gif:
            self.assertEqual(gif.convert("RGB").getpixel((7, 9)), (16, 16, 16))
            gif.seek(1)
            self.assertEqual(gif.convert("RGB").getpixel((7, 9)), (19, 19, 19))

    def test_only_new_primary_sheet_scopes_apply(self):
        self.assertTrue(review.applies(self.manifest))
        for patch in ({"route": "video"}, {"sheet_review_policy": None}, {"sheet_review_policy": "future"}):
            self.assertFalse(review.applies(self.manifest | {"request": self.request | patch}))
        self.assertFalse(review.applies(self.manifest | {"derivation": {"parent": "another run"}}))

    def test_profile_includes_original_equipment_anchors_and_gait_review(self):
        subject = dict(anatomy="biped", equipment="Right hand carries a short rod.",
                       scale_anchors=["head width", "rod length"], free_arm="Left arm, green cuff.",
                       equipment_span=dict(part="rod", axis="longest visible end-to-end length", target_px="9.5"))
        self.request.update(action="walk", orientation="left", motion_profile=build_profile("walk", "left", subject))
        evidence = self.prepare()
        self.assertEqual(set(evidence["checks"]), {"identity_equipment", "stable_scale", "facing_framing",
                         "alternating_support", "weight_transfer", "free_arm_swing", "visible_equipment_span",
                         "loop_seam"})
        self.assertEqual(evidence["scale_anchors"], subject["scale_anchors"])
        self.assertEqual(evidence["equipment_span"], subject["equipment_span"])
        report = self.report()
        report["checks"]["visible_equipment_span"]["frames"] = [1, 3]
        with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
            self.validate(report)

    def test_attack_tracks_impact_recovery_and_has_no_automatic_seam(self):
        self.request.update(action="attack", orientation="front", loop=False)
        context = self.prepare()
        self.assertEqual(set(context["checks"]), {"identity_equipment", "facing_framing", "stable_scale",
                                                 "single_impact", "whole_body_recovery"})

    def test_pass_requires_all_checks_all_facing_and_scale_and_the_loop_transition(self):
        report = self.report()
        self.assertEqual(self.validate(report), [])
        for name, frames in (("facing_framing", [1, 2, 4, 5]), ("stable_scale", [4, 5]),
                             ("loop_seam", [1]), ("alternating_support", [3])):
            with self.subTest(name=name):
                changed = deepcopy(report)
                changed["checks"][name]["frames"] = frames
                with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
                    self.validate(changed)
        del report["checks"]["drive_recovery"]
        with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
            self.validate(report)

    def test_reject_requires_a_located_failure_and_blocks_cleanup(self):
        submitted = self.report()
        bad_facing = dict(status="fail", frames=[3], notes="The nose faces southeast in cell three.")
        report = submitted | {"decision": "reject", "checks": {"facing_framing": bad_facing}}
        self.assertEqual(self.validate(report), ["raw_sheet:facing_framing"])
        for frames in ([], [0], [6], [True], [2, 2], [1.0]):
            with self.subTest(frames=frames):
                changed = deepcopy(report)
                changed["checks"]["facing_framing"]["frames"] = frames
                with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
                    self.validate(changed)
        for change in (dict(status="pass"), dict(notes=" ")):
            with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
                self.validate(report | {"checks": {"facing_framing": bad_facing | change}})
        path = review.write_receipt(self.manifest, self.attempt, report)
        self.assertEqual(review.receipt(self.manifest, self.attempt), (path, sha_file(path), ["raw_sheet:facing_framing"]))
        with self.assertRaisesRegex(WorkflowError, "RAW_APPROVAL_REQUIRED"):
            review.receipt(self.manifest, self.attempt, require_cleanup=True)

    def test_cleanup_exception_requires_reexamining_a_specific_obscured_check(self):
        report = self.report() | {"decision": "needs_cleanup"}
        with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
            self.validate(report)
        report["checks"]["alternating_support"].update(status="obscured",
            notes="The rear toes share the dark grid color at both apparent contacts.")
        for reason in (None, " ", "unclear"):
            with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
                self.validate(report | {"cleanup_reason": reason})
        report["cleanup_reason"] = "Removing the grid will separate the rear toes from the two dark contact squares."
        for name, change in (("drive_recovery", dict(status="fail")), ("stable_scale", dict(frames=[2])),
                             ("loop_seam", dict(frames=[1]))):
            changed = deepcopy(report)
            changed["checks"][name].update(change)
            with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
                self.validate(changed)
        with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
            self.validate(report | {"decision": "pass"})
        path = review.write_receipt(self.manifest, self.attempt, report)
        self.assertEqual(review.receipt(self.manifest, self.attempt, require_cleanup=True), (path, sha_file(path), []))
        self.assertEqual(read_json(path), report)

    def test_obscured_frames_narrow_followup_to_part_of_an_inspected_sequence(self):
        report = self.report() | {"decision": "needs_cleanup",
            "cleanup_reason": "Removing the dark background will reveal the toe in cell four."}
        scale = report["checks"]["stable_scale"]
        scale.update(status="obscured", obscured_frames=[4],
                     notes="Body width is visible in every cell except where the dark toe meets cell four's background.")
        self.assertEqual(self.validate(report), [])
        for subset in ([], [6], [4, 4], [True], [4.0], "4"):
            with self.subTest(subset=subset):
                changed = deepcopy(report)
                changed["checks"]["stable_scale"]["obscured_frames"] = subset
                with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
                    self.validate(changed)
        changed = deepcopy(report)
        changed["checks"]["alternating_support"].update(status="obscured", frames=[1, 2], obscured_frames=[4])
        with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
            self.validate(changed)
        for status in ("pass", "fail"):
            changed = deepcopy(report)
            changed["checks"]["identity_equipment"].update(status=status, obscured_frames=[2])
            changed["decision"] = "reject" if status == "fail" else "needs_cleanup"
            with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_INVALID"):
                self.validate(changed)
        path = review.write_receipt(self.manifest, self.attempt, report)
        finding = read_json(path)["checks"]["stable_scale"]
        self.assertEqual(finding["frames"], [1, 2, 3, 4, 5])
        self.assertEqual(finding["obscured_frames"], [4])

    def test_receipt_is_immutable_and_the_digest_is_checked_before_cleanup(self):
        report = self.report()
        self.assertIsNone(review.receipt(self.manifest, self.attempt))
        with self.assertRaisesRegex(WorkflowError, "RAW_APPROVAL_REQUIRED"):
            review.receipt(self.manifest, self.attempt, require_cleanup=True)
        path = review.write_receipt(self.manifest, self.attempt, report)
        self.assertEqual(path, review.write_receipt(self.manifest, self.attempt, report))
        self.attempt["raw_review_sha256"] = sha_file(path)
        changed = deepcopy(report)
        changed["checks"]["stable_scale"]["notes"] = "An altered claim about the source body diameter."
        with self.assertRaisesRegex(WorkflowError, "OUTPUT_CONFLICT"):
            review.write_receipt(self.manifest, self.attempt, changed)
        path.write_bytes(encoded(changed))
        with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_TAMPERED"):
            review.receipt(self.manifest, self.attempt, require_cleanup=True)

    def interrupt_publication(self, filename):
        report = self.report() if filename == "review.json" else None
        # Abrupt process death leaves the actual on-disk prefix. It skips
        # context managers and finally blocks, like a lost writer process.
        child = """
import json, os, stat, sys
import opaque_sheet_review as review
manifest, attempt, report, stop_at = json.load(sys.stdin)
original_fsync = os.fsync
file_writes = 0
def lose_writer(fd):
    global file_writes
    entry = os.fstat(fd)
    if stat.S_ISREG(entry.st_mode):
        file_writes += 1
        if file_writes == stop_at:
            os.ftruncate(fd, max(1, entry.st_size // 2))
            original_fsync(fd)
            os._exit(71)
    original_fsync(fd)
os.fsync = lose_writer
if report is None:
    review.prepare(manifest, attempt, attempt['jobs']['primary']['raw_path'])
else:
    review.write_receipt(manifest, attempt, report)
"""
        result = subprocess.run([sys.executable, "-B", "-c", child], cwd=Path(review.__file__).parent,
                                input=encoded([self.manifest, self.attempt, report, 2 if filename == "preview.json" else 1]),
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 71, result.stderr)
        destination = review.folder(self.manifest, self.attempt) / filename
        self.assertFalse(destination.exists(), f"An interrupted prefix was published as {filename}")
        if report:
            self.assertIsNone(review.receipt(self.manifest, self.attempt))
            self.assertEqual(review.write_receipt(self.manifest, self.attempt, report), destination)
            self.assertEqual(read_json(destination), report)
            self.assertEqual(review.receipt(self.manifest, self.attempt, require_cleanup=True)[1], sha_file(destination))
        else:
            before = sha_file(destination.with_name("raw-sheet.gif")) if filename == "preview.json" else None
            context = self.prepare()
            with Image.open(context["preview_path"]) as gif:
                self.assertEqual(gif.n_frames, 5)
            self.assertEqual(context["target_sha256"], sha_file(destination.with_name("preview.json")))
            if before:
                self.assertEqual(before, context["preview_sha256"])

    def test_interrupted_gif_publication_resumes_from_the_raw(self):
        self.interrupt_publication("raw-sheet.gif")

    def test_interrupted_metadata_publication_resumes_with_the_completed_gif(self):
        self.interrupt_publication("preview.json")

    def test_interrupted_receipt_can_be_submitted_again(self):
        self.interrupt_publication("review.json")

    def test_competing_decisions_publish_one_complete_receipt_and_allow_identical_retries(self):
        passed = self.report()
        rejected = passed | {"decision": "reject", "checks": {
            "facing_framing": dict(status="fail", frames=[3], notes="The nose faces southeast in the third cell.")}}
        barrier = Barrier(4)
        def submit(report):
            barrier.wait(timeout=10)
            try:
                review.write_receipt(self.manifest, self.attempt, report)
                return "recorded"
            except WorkflowError as error:
                return error.code
        contenders = [passed, rejected, passed, rejected]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(submit, contenders))
        path, digest, _ = review.receipt(self.manifest, self.attempt)
        winner = read_json(path)
        self.assertIn(winner, (passed, rejected))
        self.assertEqual(results, ["recorded" if item == winner else "OUTPUT_CONFLICT" for item in contenders])
        self.assertEqual(digest, sha_file(path))

    def test_published_receipt_digest_blocks_adoption_of_replaced_or_deleted_decisions(self):
        original = self.report()
        path = review.write_receipt(self.manifest, self.attempt, original)
        self.attempt["raw_review_sha256"] = sha_file(path)
        replacement = deepcopy(original)
        replacement["checks"]["stable_scale"]["notes"] = "This valid observation belongs to a different review."
        path.write_bytes(encoded(replacement))
        with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_TAMPERED"):
            review.write_receipt(self.manifest, self.attempt, replacement)
        self.assertEqual(read_json(path), replacement)
        path.unlink()
        with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_TAMPERED"):
            review.write_receipt(self.manifest, self.attempt, replacement)
        self.assertFalse(path.exists())

    def test_report_cannot_move_between_attempts_and_cannot_use_a_foreign_raw(self):
        report = self.report()
        second = deepcopy(self.attempt)
        del second["sheet_preview"]
        second["index"] = 2
        second_raw = self.root / "attempt-02" / "primary" / "raw.png"
        second_raw.parent.mkdir(parents=True)
        second_raw.write_bytes(self.raw.read_bytes())
        with self.assertRaisesRegex(WorkflowError, "RAW_TAMPERED"):
            review.prepare(self.manifest, second, self.raw)
        second["jobs"]["primary"].update(path=str(second_raw.parent), raw_path=str(second_raw))
        review.prepare(self.manifest, second, second_raw)
        with self.assertRaisesRegex(WorkflowError, "RAW_REVIEW_STALE"):
            review.validate(self.manifest, second, report)

    def test_context_detects_modified_preview_raw_scope_and_timing(self):
        context = self.prepare()
        for field, value in (("frame_ms", 100), ("columns", 4), ("orientation", "front")):
            with self.subTest(field=field):
                other = self.manifest | {"request": self.request | {field: value}}
                with self.assertRaisesRegex(WorkflowError, "RAW_PREVIEW_TAMPERED"):
                    review.context(other, self.attempt)
        with self.assertRaisesRegex(WorkflowError, "RAW_PREVIEW_TAMPERED"):
            review.context(self.manifest | {"authorization_scope_sha256": "b" * 64}, self.attempt)
        gif = Path(context["preview_path"])
        gif.write_bytes(gif.read_bytes() + b"changed")
        with self.assertRaisesRegex(WorkflowError, "RAW_PREVIEW_TAMPERED"):
            review.receipt(self.manifest, self.attempt)
        self.raw.write_bytes(b"substituted")
        with self.assertRaisesRegex(WorkflowError, "RAW_TAMPERED"):
            review.context(self.manifest, self.attempt)


if __name__ == "__main__":
    unittest.main()
