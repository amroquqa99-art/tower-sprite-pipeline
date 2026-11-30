"""Offline tests of the public workflow, with the normal managed Node transport and a fake network."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import generic_sprite_workflow as workflow
import test_sheet_task_workflow as managed
import test_sheet_video as video


SUBJECT = managed.WALK_SUBJECT
report_for = managed.walk_observations


class ActionVideoWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.host = managed.ManagedWorkflowTests()
        self.host.setUp()
        self.addCleanup(self.host.doCleanups)
        self.options = self.host.options | dict(strategy="video", ffmpeg_exe=str(video.FFMPEG))

    def start(self):
        source = video.VideoTests()
        source.setUp()
        self.addCleanup(source.tearDown)
        self.host.scene["video"] = str(source.video())
        return workflow.generate(self.options | dict(subject=SUBJECT), transport=self.host.video_transport)

    def allow_two_attempts(self):
        previous = self.host.state()
        self.host.task = managed.ledger.create_task(self.host.root / "higher-cap",
            previous["authorization"] | {"cap_usd":"3"}, list(previous["targets"].values()))
        self.options.update(task_manifest=self.host.task["task_manifest"], max_cost_usd=2)

    def submit(self, result, report):
        path = self.host.root / "observation.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        return workflow.review_raw(result["run_manifest"], path)

    def test_new_video_requests_source_observations_before_spend(self):
        result = workflow.generate(self.options, transport=self.host.video_transport)
        self.assertEqual(result["state"], "NEEDS_SOURCE_REVIEW", result)
        self.assertEqual(self.host.calls(), [])

    def test_possible_clipping_is_visible_during_raw_review_and_does_not_release_cleanup(self):
        source = video.VideoTests()
        source.setUp()
        self.addCleanup(source.tearDown)
        self.host.scene["video"] = str(source.edge_video())
        result = workflow.generate(self.options | dict(subject=SUBJECT), transport=self.host.video_transport)
        self.assertEqual(result["state"], "RAW_REVIEW_REQUIRED", result)
        hints = result["raw_review"].get("edge_contact_hints", {})
        self.assertIn(dict(edge="right", first_frame_index=17, last_frame_index=26), hints.get("ranges", []))
        self.assertIn("diagnostic", hints["limitation"].lower())
        resumed = workflow.resume(result["run_manifest"], transport=self.host.video_transport)
        self.assertEqual(resumed["state"], "RAW_REVIEW_REQUIRED", resumed)
        self.assertEqual(len(self.host.posts()), 1)

    def test_natural_auto_run_requests_source_facts_before_a_sheet_purchase(self):
        previous=self.host.state()
        target=next(iter(previous["targets"].values())) | {"action":"run"}
        task=managed.ledger.create_task(self.host.root/"run-target", previous["authorization"], [target])
        result=workflow.generate(self.options | dict(strategy="auto", action="correr de manera salvaje",
                task_manifest=task["task_manifest"]), transport=self.host.transport)
        self.assertEqual(result["state"], "NEEDS_SOURCE_REVIEW", result)
        self.assertEqual(self.host.calls(), [])

    def test_reselect_and_approve_real_frames_before_cleanup(self):
        result = self.start()
        self.assertEqual(result["state"], "RAW_REVIEW_REQUIRED", result)
        self.assertEqual(len(self.host.posts()), 1)
        manifest = result["run_manifest"]
        self.assertEqual(workflow.resume(manifest, transport=lambda *_:self.fail("offline review"))["state"], result["state"])
        old = report_for(result)
        chosen = [24, 26, 30, 33, 36, 40, 42, 46]
        selected = workflow.select_frames(manifest, chosen)
        self.assertEqual(selected["raw_review"]["frame_indices"], chosen, selected)
        self.assertNotEqual(selected["raw_review"]["target_sha256"], old["target_sha256"])
        self.assertEqual(self.submit(selected, old)["block_reason"], "RAW_REVIEW_STALE")
        incomplete = report_for(selected)
        incomplete["phases"][next(iter(incomplete["phases"]))] = 25
        self.assertEqual(self.submit(selected, incomplete)["block_reason"], "PHASE_NOT_SAMPLED")
        ready = self.submit(selected, report_for(selected))
        self.assertEqual(ready["state"], "RAW_APPROVED", ready)
        self.assertEqual(len(self.host.posts()), 1)
        assembled = workflow.resume(manifest, transport=self.host.video_transport, poll_seconds=0)
        self.assertEqual(assembled["state"], workflow.READY, assembled)
        self.assertFalse(assembled["delivery_allowed"])
        self.assertEqual(len(self.host.posts()), 2)
        self.assertEqual(self.host.read(assembled)["attempts"][0]["sampling"]["selection"]["analysis_frame_indices"], chosen)
        self.assertEqual(workflow.inspect(manifest)["state"], workflow.READY)
        # Replay the protected transport directly after substituting a different
        # explanation in both the receipt and its mutable facade mirror.
        from sprite_task_bridge import check_context
        stored = self.host.read(assembled)
        attempt = stored["attempts"][0]
        receipt = Path(manifest).parent / "attempt-01/motion-review/review.json"
        changed = json.loads(receipt.read_text())
        changed["anchors"]["head width"] = "A different observation about the same frame."
        receipt.write_bytes(managed.encoded(changed))
        attempt["raw_review_sha256"] = managed.sha_file(receipt)
        Path(manifest).write_bytes(managed.encoded(stored))
        job = attempt["jobs"]["cleanup"]
        binding = self.host.state()["operations"][job["operation_id"]]["execution_binding"]
        with self.assertRaisesRegex(ValueError, "RAW_REVIEW_TAMPERED"):
            check_context(dict(schema="sprite_transport_context_v1",job_dir=job["path"],
                config_sha256=binding["config_sha256"],config_file_sha256=job["config_file_sha256"],
                source_sha256=binding["source_sha256"]))

    def test_rejected_raw_releases_cleanup_and_requires_directed_retry(self):
        result = self.start()
        self.assertEqual(result["state"], "RAW_REVIEW_REQUIRED", result)
        rejected = self.submit(result, report_for(result, "reject"))
        self.assertEqual(rejected["state"], "RAW_REJECTED", rejected)
        self.assertFalse(rejected["delivery_allowed"])
        self.assertEqual(len(self.host.posts()), 1)
        state = self.host.state()
        self.assertEqual(next(v for k,v in state["operations"].items() if k.endswith(":cleanup"))["status"], "released")
        attempt = next(iter(state["attempts"].values()))
        self.assertEqual(attempt["effective_defects"], ["raw_motion:alternating_support"])
        self.assertEqual(workflow.resume(result["run_manifest"], transport=lambda *_:self.fail("reject must remain offline"))["state"], "RAW_REJECTED")
        blocked = workflow.revise(result["run_manifest"], "try again", transport=self.host.video_transport)
        self.assertEqual(blocked["block_reason"], "TASK_CORRECTION_REQUIRED", blocked)
        wrong = dict(defect=attempt["effective_defects"][0], plan="Show two visibly opposing support phases",
                     evidence="unrelated case")
        blocked = workflow.revise(result["run_manifest"], "new contact sequence", correction=wrong,
                                  transport=self.host.video_transport)
        self.assertEqual(blocked["block_reason"], "TASK_CORRECTION_REQUIRED", blocked)
        self.assertEqual(len(self.host.posts()), 1)

    def test_profiled_public_video_reaches_aligned_png_and_timed_gif_export(self):
        from PIL import Image
        from test_sprite_alignment_workflow import aligned, body_review
        result = self.start()
        self.assertEqual(self.host.read(result)["request"].get("video_scale_policy"), "source_video_projection_v1")
        assembled = self.host.finish_video(result, self.host.video_transport)
        self.assertEqual(assembled["state"], workflow.READY, assembled)
        qa = json.loads(Path(assembled["artifact_paths"]["qa_report"]).read_text())
        self.assertTrue(qa["normalization"]["video_scale"]["applied"])
        self.assertAlmostEqual(qa["normalization"]["scale"], 96 / 960)
        derived = aligned(assembled, self.host.root)
        self.assertEqual(derived["state"], workflow.READY, derived)
        report = self.host.report(derived, None)
        report["body_alignment"] = body_review(derived)
        report["scale_anchors"] = [dict(name=name,notes="Same source dimension at matched phases of this fixture.")
                                   for name in SUBJECT["scale_anchors"]]
        observation = self.host.root / "final-observation.json"
        observation.write_bytes(managed.encoded(report))
        reviewed = workflow.record_visual_review(derived["run_manifest"], observation)
        self.assertTrue(reviewed["delivery_allowed"], reviewed)
        export_dir = self.host.root / "user-export"
        exported = workflow.export_artifacts(derived["run_manifest"], export_dir)
        self.assertTrue(exported["delivery_allowed"], exported)
        with Image.open(export_dir / "preview.gif") as gif:
            self.assertEqual(gif.n_frames, 8)
            for frame in range(8):
                gif.seek(frame)
                self.assertEqual(gif.info["duration"],100)
        self.assertTrue((export_dir / "sprite-sheet.png").is_file())
        self.assertEqual(len(self.host.posts()),2)

    def test_custom_canvas_static_sheet_and_no_profile_keep_legacy_scaling(self):
        for change in (dict(canvas="80x64"), dict(strategy="sheet"), dict(subject=None)):
            options = self.options | dict(subject=SUBJECT) | change
            prepared, _ = workflow._options(options)
            self.assertNotIn("video_scale_policy", prepared["request"])

    def test_existing_profiled_run_reopens_and_assembles_under_its_original_scale_policy(self):
        original_options = workflow._options
        def historical(options):
            prepared, missing = original_options(options)
            prepared["request"].pop("video_scale_policy", None)
            return prepared, missing
        with patch.object(workflow, "_options", historical):
            old = self.start()
        self.assertEqual(old["state"], "RAW_REVIEW_REQUIRED", old)
        opened = workflow.generate(self.options | dict(subject=SUBJECT), transport=self.host.video_transport)
        self.assertEqual(opened["run_manifest"], old["run_manifest"], opened)
        assembled = self.host.finish_video(old, self.host.video_transport)
        qa = json.loads(Path(assembled["artifact_paths"]["qa_report"]).read_text())
        self.assertNotIn("video_scale", qa["normalization"])
        self.assertEqual(len(self.host.posts()), 2)

    def test_repeating_generate_returns_the_pending_review_without_second_post(self):
        self.allow_two_attempts()
        first = self.start()
        self.assertEqual(first["state"], "RAW_REVIEW_REQUIRED", first)
        calls = len(self.host.calls())
        second = workflow.generate(self.options | dict(subject=SUBJECT), transport=self.host.video_transport)
        self.assertEqual(second["run_manifest"], first["run_manifest"], second)
        self.assertEqual(second["state"], "RAW_REVIEW_REQUIRED", second)
        self.assertEqual(len(self.host.calls()), calls)
        reduced = workflow.generate(self.options | dict(subject=SUBJECT, max_cost_usd=0),
                                    transport=self.host.video_transport)
        self.assertEqual(reduced["block_reason"], "EXISTING_RUN_AUTHORIZATION_MISMATCH", reduced)
        self.assertEqual(reduced["run_manifest"], first["run_manifest"])
        self.assertEqual(len(self.host.calls()), calls)

    def test_directed_retry_uses_previous_receipt_and_returns_for_fresh_review(self):
        self.allow_two_attempts()
        first = self.start()
        rejected = self.submit(first, report_for(first, "reject"))
        correction = dict(defect=rejected["effective_defects"][0], evidence=rejected["raw_review"]["review_evidence"],
                          plan="Make the far foot take the second support before the near leg swings.")
        second = workflow.revise(first["run_manifest"], "Adjust the cycle", correction=correction,
                                 transport=self.host.video_transport, poll_seconds=0)
        self.assertEqual(second["state"], "RAW_REVIEW_REQUIRED", second)
        self.assertNotEqual(first["raw_review"]["target_sha256"], second["raw_review"]["target_sha256"])
        self.assertEqual(len(self.host.posts()), 2)
        self.assertIn(correction["plan"], self.host.read(second)["attempts"][-1]["prompt"])

    def test_modifiers_loop_and_staged_auto(self):
        q = workflow._options(self.host.options | dict(action="correr de manera salvaje", strategy="auto"))[0]["request"]
        self.assertEqual(q["action"], "run")
        self.assertTrue(q["loop"])
        self.assertEqual(q["route"], "sheet")
        self.assertIn("de manera salvaje", workflow._prompt(q, None))

    def test_final_scale_review_reuses_the_original_named_anchors(self):
        request=workflow._options(self.options | dict(subject=SUBJECT))[0]["request"]
        manifest=dict(run_id="example",attempts=[{}],artifact_hashes={},request=request,consistency={"flagged_frames":[]})
        report=dict(artifact_set_sha256=workflow._review_target(manifest),decision="pass",
                    checks={name:dict(status="pass",notes="Verified in the displayed final sequence.") for name in workflow.VISUAL_CHECKS},
                    scale_anchors=[dict(name=s,notes="Observed in comparable contacts of the sequence.") for s in ("foot","knee")])
        with self.assertRaisesRegex(ValueError,"SOURCE_SCALE_ANCHORS_REQUIRED"):
            workflow._validate_visual_report(manifest,report)
        for anchor,name in zip(report["scale_anchors"],SUBJECT["scale_anchors"]):
            anchor["name"]=name
        self.assertEqual(workflow._validate_visual_report(manifest,report),[])

    def test_measured_carry_checks_the_selected_cycle_before_cleanup_and_again_at_export(self):
        from PIL import Image
        from test_sprite_alignment_workflow import aligned, body_review
        source = video.VideoTests()
        source.setUp()
        self.addCleanup(source.tearDown)
        self.host.scene["video"] = str(source.video())
        subject = SUBJECT | {
            "free_arm": "The arm with the shoulder cap has an empty hand.",
            "equipment_span": {"part": "metal head", "axis": "perpendicular to the wooden handle", "target_px": "19.5"},
        }
        started = workflow.generate(self.options | {"subject": subject}, transport=self.host.video_transport)
        self.assertEqual(started["state"], "RAW_REVIEW_REQUIRED", started)
        self.assertEqual(started["raw_review"]["equipment_span"], subject["equipment_span"])
        self.assertEqual(started["raw_review"]["free_arm"], subject["free_arm"])
        indices = [24, 26, 30, 33, 36, 40, 42, 46]
        result = workflow.select_frames(started["run_manifest"], indices)
        raw = report_for(result)
        self.assertIn("visible_equipment_span", raw["checks"])
        self.assertIn("free_arm_swing", raw["checks"])
        self.assertEqual(self.submit(result, raw)["block_reason"], "EQUIPMENT_FRAMES_UNREVIEWED")
        raw["checks"]["visible_equipment_span"]["frames"] = indices
        self.assertEqual(self.submit(result, raw)["block_reason"], "FREE_ARM_PHASES_UNREVIEWED")
        raw["checks"]["free_arm_swing"]["frames"] = [24, 36, 46]
        self.assertEqual(len(self.host.posts()), 1)
        ready = self.submit(result, raw)
        self.assertEqual(ready["state"], "RAW_APPROVED", ready)
        assembled = workflow.resume(ready["run_manifest"], transport=self.host.video_transport, poll_seconds=0)
        derived = aligned(assembled, self.host.root)
        report = self.host.report(derived, None)
        report["body_alignment"] = body_review(derived)
        report["scale_anchors"] = [dict(name=s, notes="Measured at matching poses in the decoded fixture.")
                                   for s in SUBJECT["scale_anchors"]]
        observation = self.host.root / "equipment-final.json"
        def submit_final():
            observation.write_bytes(managed.encoded(report))
            return workflow.record_visual_review(derived["run_manifest"], observation)

        self.assertEqual(submit_final()["block_reason"], "EQUIPMENT_FRAME_EVIDENCE_REQUIRED")
        rows = [dict(frame=i, span_px=["19.46", "19.54"], grip="confirmed", free_wrist_xy=[i * 2, 3])
                for i in range(1, 9)]
        report["equipment_frames"] = rows
        rows[7]["span_px"] = None
        self.assertEqual(submit_final()["block_reason"], "EQUIPMENT_SPAN_UNVERIFIED")
        rows[7]["span_px"] = ["19.49", "19.55"]
        self.assertEqual(submit_final()["block_reason"], "EQUIPMENT_SPAN_UNVERIFIED")
        rows[7]["span_px"] = ["19.45", "19.54"]
        rows[7]["grip"] = "changed_hands"
        self.assertEqual(submit_final()["block_reason"], "EQUIPMENT_GRIP_UNVERIFIED")
        for row in rows:
            row["grip"] = "occluded"
        self.assertEqual(submit_final()["block_reason"], "EQUIPMENT_GRIP_UNVERIFIED")
        rows[0]["grip"], rows[4]["grip"] = "confirmed", "confirmed"
        for row in rows:
            row["free_wrist_xy"] = [9, row["frame"]]
        self.assertEqual(submit_final()["block_reason"], "FREE_ARM_MOTION_UNVERIFIED")
        for row in rows:
            row["free_wrist_xy"] = None
        self.assertEqual(submit_final()["block_reason"], "FREE_ARM_MOTION_UNVERIFIED")
        rows[0]["free_wrist_xy"], rows[4]["free_wrist_xy"] = [9, 2], [-4, 1]
        final = submit_final()
        self.assertTrue(final["delivery_allowed"], final)
        dest = self.host.root / "measured-export"
        self.assertTrue(workflow.export_artifacts(derived["run_manifest"], dest)["delivery_allowed"])
        with Image.open(dest / "preview.gif") as gif:
            self.assertEqual(gif.n_frames, len(rows))
        self.assertEqual(len(self.host.posts()), 2)

    def test_sheet_order_does_not_set_the_characters_facing(self):
        for side in ("left", "right"):
            opts = self.options | {"orientation": side, "strategy": "sheet"}
            q = workflow._options(opts)[0]["request"]
            self.assertIn(f"toward the {side} edge of its own cell", workflow._prompt(q, None))
            legacy = {k: v for k, v in q.items() if k != "cell_facing"}
            self.assertNotIn("edge of its own cell", workflow._prompt(legacy, None))

    def test_choose_one_stride_from_three_observed_contacts_without_another_post(self):
        result = self.start()
        path = result["run_manifest"]
        for invalid in ([20, 20, 40], [20, 28, 26], [20, 22, 24], [20, 40, 1000]):
            rejected = workflow.select_frames(path, stride_contacts=invalid)
            self.assertEqual(rejected["block_reason"], "STRIDE_CONTACTS_INVALID")
        # Unequal half-strides still include both loaded supports at the right time.
        chosen = workflow.select_frames(path, stride_contacts=[20, 26, 40])
        self.assertEqual(chosen["raw_review"]["frame_indices"], [20, 23, 26, 28, 30, 33, 35, 37])
        self.assertEqual(len(self.host.posts()), 1)
        short_half = workflow.select_frames(path, stride_contacts=[20, 24, 44])
        self.assertEqual(short_half["raw_review"]["frame_indices"][:3], [20, 22, 24])
        first = workflow.select_frames(path, stride_contacts=[24, 36, 48])
        second = workflow.select_frames(path, stride_contacts=[24, 36, 49])
        self.assertEqual(first["raw_review"]["frame_indices"], second["raw_review"]["frame_indices"])
        self.assertNotEqual(first["raw_review"]["target_sha256"], second["raw_review"]["target_sha256"])
        self.assertEqual(second["raw_review"]["stride_contacts"], [24, 36, 49])
        self.assertEqual(self.submit(second, report_for(first))["block_reason"], "RAW_REVIEW_STALE")
        wrong = report_for(second)
        wrong["phases"] = dict(zip(second["raw_review"]["phases"], [27, 30, 33, 39]))
        self.assertEqual(self.submit(second, wrong)["block_reason"], "STRIDE_PHASE_MISMATCH")
        reject = report_for(second, "reject")
        reject["checks"]["alternating_support"]["frames"] = [24, 36]
        self.assertEqual(self.submit(chosen, reject)["state"], "RAW_REJECTED")
        self.assertEqual(workflow.select_frames(path, stride_contacts=[20, 26, 40])["block_reason"], "RAW_REVIEW_CLOSED")

    def test_impossible_measured_equipment_is_blocked_before_pricing(self):
        span = {"part": "rigid piece", "axis": "widest visible diameter", "target_px": "100.0"}
        result = workflow.generate(self.options | {"canvas": "16x16", "subject": SUBJECT | {"equipment_span": span}},
                                   transport=self.host.video_transport)
        self.assertEqual(result["block_reason"], "EQUIPMENT_SPAN_OUTSIDE_CANVAS")
        self.assertFalse(self.host.calls())
        self.assertTrue(workflow._span_at_requested_precision("22.6", ["22.61", "22.62"], [16, 16]))
        self.assertFalse(workflow._span_at_requested_precision("22.6", ["22.63", "22.64"], [16, 16]))
        other = {"anatomy": "other", "description": "A many-limbed creature with a rigid plate."}
        unsupported = workflow.generate(self.options | {"subject": other | {"equipment_span": span}},
                                        transport=self.host.video_transport)
        self.assertEqual(unsupported["block_reason"], "ACTION_PROFILE_UNSUPPORTED")
        self.assertFalse(self.host.calls())
        for route in ("sheet", "video"):
            for width in (128, 192):
                options = self.options | {"strategy": route, "canvas": f"{width}x160",
                                          "subject": SUBJECT | {"equipment_span": span}}
                request = workflow._options(options)[0]["request"]
                self.assertIn(f"one final {width} x 160 pixel frame", workflow._prompt(request, None))


if __name__ == "__main__":
    unittest.main()
