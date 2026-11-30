"""Offline viewpoint parsing, motion profiles and evidence for a visible walking turn."""
from copy import deepcopy
from importlib.util import find_spec
import unittest

import action_video_review as video_review
import opaque_sheet_review as sheet_review
from sheet_workflow_state import WorkflowError, sha_file
import sprite_action_profiles as profiles
import test_opaque_sheet_review as sheet_fixtures
import test_sheet_video as video_fixtures

if find_spec("sprite_views"):
    import sprite_views as views
else:
    views = None


SUBJECT = {"anatomy": "biped", "equipment": "Round lamp attached to the anatomical left wrist.",
           "scale_anchors": ["head height", "lamp diameter"]}
TURNS = {("left", "front"): "front_left", ("front", "left"): "front_left",
         ("right", "front"): "front_right", ("front", "right"): "front_right",
         ("left", "back"): "back_left", ("back", "left"): "back_left",
         ("right", "back"): "back_right", ("back", "right"): "back_right"}


class ViewRequestTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(views, "Missing bilingual viewpoint parser")

    def test_only_one_target_from_a_single_action_with_a_camera_direction(self):
        for text, action, orientation in (
            ("Caminando hacia el jugador", "walk", "front"),
            ("Walk away from the camera", "walk", "back"),
            ("Walk facing away", "walk", "back"),
            ("Un mordisco de espaldas", "attack", "back"),
            ("Caminar 3/4 frontal izquierda", "walk", "front_left"),
            ("Attack in a rear-right three-quarter view", "attack", "back_right"),
            ("Camina en tres cuartos posterior izquierdo", "walk", "back_left"),
            ("Camina en tres cuartos espalda izquierda", "walk", "back_left"),
            ("Caminar en vista frente-derecha", "walk", "front_right"),
            ("Walking in a three-quarter rear view facing screen left", "walk", "back_left"),
            ("Ataque frontal con su mano derecha", "attack", "front"),
            ("ataca de frente con el puño izquierdo", "attack", "front"),
            ("attack in front view with a right fist", "attack", "front"),
            ("Ataca con un golpe descendente de cara al jugador", "attack", "front"),
            ("Attack the target in front view with the left paw", "attack", "front"),
            ("walk in right profile", "walk", "right"),
            ("camina hacia la izquierda", "walk", "left"),
            ("camina mostrando la espalda al jugador", "walk", "back"),
        ):
            with self.subTest(text=text):
                parsed = views.parse_request(text)
                self.assertEqual([(p["action"], p["orientation"]) for p in parsed], [(action, orientation)])

    def test_actor_motion_and_target_location_do_not_choose_a_rear_camera(self):
        for text in ("retroceder", "camina hacia atrás", "walk backwards",
                     "camina hacia atrás alejándose del jugador", "walk backwards away from the camera",
                     "atacar por la espalda", "attack from behind"):
            with self.subTest(text=text):
                self.assertIsNone(views.normalize_view(text))
        self.assertEqual(views.parse_request("atacar por la espalda", "front")[0]["orientation"], "front")
        self.assertEqual(views.normalize_view("camina de frente hacia atrás alejándose del jugador"), "front")
        self.assertEqual(views.normalize_view("walk backwards facing away from the camera"), "back")

    def test_partial_views_require_enough_information_to_identify_one_camera_view(self):
        for text, source, expected in (("perfil", "left", "left"), ("tres cuartos", "back_right", "back_right"),
                                       ("3/4 frontal", "left", "front_left"),
                                       ("tres cuartos derecho", "back", "back_right")):
            self.assertEqual(views.normalize_view(text, source), expected)
        for text, source in (("de perfil", None), ("de perfil", "front"), ("3/4", None),
                             ("3/4", "right"), ("frontal tres cuartos", "back"),
                             ("perfil izquierdo o derecho", None), ("de frente o de espaldas", None),
                             ("de frente o tres cuartos a la izquierda", None), ("side", None)):
            with self.subTest(text=text, source=source), self.assertRaises(ValueError):
                views.normalize_view(text, source)

    def test_chained_requests_inherit_the_outgoing_view_and_keep_the_strike_variant(self):
        for text in ("camina de perfil, gira hacia mí y ataca con un tajo descendente",
                     "camina, gira y ataca con un tajo descendente",
                     "walk in profile, turn toward me and attack with a downward slash"):
            stages = views.parse_request(text, source_orientation="right")
            self.assertEqual([(s["action"], s.get("start_orientation"), s["orientation"]) for s in stages],
                             [("walk", None, "right"), ("walk_turn", "right", "front"),
                              ("attack", None, "front")])
            self.assertIn("descendente" if "camina" in text else "downward slash", stages[-1]["requested_action"])
        with self.assertRaises(ValueError):
            views.parse_request("camina de perfil, gira hacia mí y ataca")

    def test_an_explicit_turn_does_not_reverse_the_outgoing_side_of_a_previous_clip(self):
        with self.assertRaisesRegex(ValueError, "giro"):
            views.parse_request("Camina a la derecha, gira de izquierda a frontal y ataca")
        stages = views.parse_request("Camina a la derecha, gira de derecha a frontal y ataca")
        self.assertEqual([stage["orientation"] for stage in stages], ["right", "front", "front"])

    def test_turn_keeps_its_requested_equipment_and_motion_modifiers(self):
        for clause in ("gira hacia mí manteniendo la espada baja", "gira manteniendo la espada baja"):
            with self.subTest(clause=clause):
                stages = views.parse_request(f"camina de perfil, {clause} y ataca", "right")
                turn = stages[1]
                self.assertEqual((turn["action"], turn["start_orientation"], turn["orientation"]),
                                 ("walk_turn", "right", "front"))
                self.assertEqual(turn["requested_action"], clause)

    def test_all_eight_turns_include_a_real_intermediate_angle_in_both_directions(self):
        for (start, end), mid in TURNS.items():
            with self.subTest(start=start, end=end):
                self.assertEqual(views.validate_turn(start, end), mid)
                step, = views.parse_request(f"turn from {start} to {end}")
                self.assertEqual((step["action"], step["start_orientation"], step["orientation"]),
                                 ("walk_turn", start, end))
        for start, end in (("front", "front"), ("right", "left"), ("back", "front"), ("left", "back_left")):
            with self.assertRaises(ValueError):
                views.validate_turn(start, end)

    def test_an_explicit_profile_endpoint_can_use_a_known_side_but_an_unknown_endpoint_cannot(self):
        turn, = views.parse_request("gira de frente a perfil", source_orientation="right")
        self.assertEqual((turn["start_orientation"], turn["orientation"]), ("front", "right"))
        with self.assertRaises(ValueError):
            views.parse_request("gira de una estrella a frente", source_orientation="right")

    def test_dorsal_actions_and_turns_toward_an_explicit_front(self):
        for text, action in (("ataque dorsal", "attack"), ("caminata dorsal", "walk")):
            with self.subTest(text=text):
                stage, = views.parse_request(text)
                self.assertEqual((stage["action"], stage["orientation"]), (action, "back"))
        for text, guide, start in (("gira hacia el frente", "right", "right"),
                                   ("gira caminando desde la izquierda hacia el frente", None, "left")):
            with self.subTest(text=text):
                stage, = views.parse_request(text, guide)
                self.assertEqual((stage["action"], stage["start_orientation"], stage["orientation"]),
                                 ("walk_turn", start, "front"))
        self.assertEqual(views.normalize_view("de tres cuartos dorsal", "right"), "back_right")
        self.assertEqual(views.normalize_view("vista frontal con una aleta dorsal"), "front")


class DirectionalProfileTests(unittest.TestCase):
    def test_appearance_notes_preserve_specific_features_and_surface_in_the_generation_prompt(self):
        appearance = {'features': 'Open uneven jaw with two chipped lower teeth.',
                      'surface': 'Small stepped highlights in the mottled charcoal hood.'}
        for action, facing, start in [('walk', 'left', None), ('attack', 'front', None), ('walk_turn', 'back', 'right')]:
            with self.subTest(action=action, facing=facing):
                subject = SUBJECT | {'appearance': appearance, 'attack_method': 'A single downward swing.'}
                profile = profiles.build_profile(action, facing, subject, start_orientation=start)
                self.assertEqual(profile['subject']['appearance'], appearance)
                self.assertTrue({'identity_features', 'surface_detail'}.issubset(c['id'] for c in profile['checks']))
                for observed in appearance.values():
                    self.assertIn(observed, profiles.profile_prompt(profile))
        historical = profiles.build_profile('walk', 'left', SUBJECT)
        self.assertNotIn('appearance', historical['subject'])
        for invalid in (None, 'smooth', {'surface': 'enamel'}, {'features': 'mask', 'surface': '  '}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                profiles.build_profile('walk', 'front', SUBJECT | {'appearance': invalid})

    def test_depth_walk_and_attack_use_view_specific_phases_and_anatomy(self):
        for orientation in ("front", "back", "front_left", "front_right", "back_left", "back_right"):
            for anatomy in ("biped", "quadruped"):
                for action, ids in (("walk", ["contact_a", "passing_a", "contact_b", "passing_b"]),
                                    ("attack", ["anticipation", "impact", "recovery"])):
                    with self.subTest(view=orientation, action=action, anatomy=anatomy):
                        self.assertTrue(profiles.supports_profile(action, orientation))
                        subject = SUBJECT | {"anatomy": anatomy, "attack_method": "One shoulder bump."}
                        profile = profiles.build_profile(action, orientation, subject)
                        self.assertEqual(profile["schema"], "directional_action_v1")
                        self.assertEqual([p["id"] for p in profile["phases"]], ids)
                        prompt = profiles.profile_prompt(profile).lower()
                        for word in ("anatomical", "foreshortening", "comparable", "fixed camera", "mirror"):
                            self.assertIn(word, prompt)
                        self.assertNotIn("facing screen " + orientation, prompt)
                        if action == "attack":
                            self.assertIn("single_impact", [c["id"] for c in profile["checks"]])
                        if anatomy == "quadruped" and action == "walk":
                            self.assertIn("hind", prompt)

    def test_turn_profile_includes_normalized_views_and_pivot_support(self):
        for (start, end), mid in TURNS.items():
            with self.subTest(start=start, end=end):
                self.assertTrue(profiles.supports_profile("walk_turn", end))
                profile = profiles.build_profile("walk_turn", end, SUBJECT, start_orientation=start)
                self.assertEqual((profile["start_orientation"], profile["intermediate_orientation"],
                                  profile["orientation"]), (start, mid, end))
                self.assertEqual([p["id"] for p in profile["phases"]], ["turn_start", "turn_mid", "turn_end"])
                self.assertTrue({"turn_progression", "turn_support"} <= {c["id"] for c in profile["checks"]})
        with self.assertRaises(ValueError):
            profiles.build_profile("walk_turn", "front", SUBJECT)
        self.assertEqual(profiles.build_profile("walk", "right", SUBJECT)["schema"], "lateral_action_v1")


class TurnEvidenceTests(unittest.TestCase):
    def start(self, *, sheet=False, count=8, subject=None):
        self.assertTrue(profiles.supports_profile("walk_turn", "front"))
        host = sheet_fixtures.OpaqueSheetReviewTests()
        host.setUp()
        self.addCleanup(host.doCleanups)
        profile = profiles.build_profile("walk_turn", "front", SUBJECT if subject is None else subject, start_orientation="left")
        host.request.update(action="walk_turn", orientation="front", start_orientation="left",
                            frames=count, columns=4, rows=2, loop=False, motion_profile=profile)
        if sheet:
            return sheet_review, host.manifest, host.attempt, host.prepare()
        video = video_fixtures.VideoTests()
        video.setUp()
        self.addCleanup(video.tearDown)
        raw = video.video()
        host.request.update(route="video", ffmpeg_exe=str(video_fixtures.FFMPEG),
                            cycle_start_seconds=None, cycle_duration_seconds=None)
        host.attempt["jobs"]["primary"].update(path=str(raw.parent), raw_path=str(raw), raw_sha256=sha_file(raw))
        video_review.prepare(host.manifest, host.attempt, raw)
        return video_review, host.manifest, host.attempt, video_review.context(host.manifest, host.attempt)

    def report(self, evidence, selected):
        return dict(target_sha256=evidence["target_sha256"], decision="pass",
                    checks={name: dict(status="pass", frames=selected, notes="Fixture observation at the marked poses.")
                            for name in evidence["checks"]},
                    phases=dict(zip(("turn_start", "turn_mid", "turn_end"),
                                    [selected[0], selected[len(selected) // 2], selected[-1]])),
                    turn_views=dict(turn_start="left", turn_mid="front_left", turn_end="front"),
                    anchors={name: "Fixture marks at comparable angles." for name in SUBJECT["scale_anchors"]})

    def test_turn_pass_binds_both_selected_endpoints_and_a_genuinely_observed_interior_frame(self):
        for sheet in (False, True):
            reviewer, manifest, attempt, evidence = self.start(sheet=sheet)
            selected = evidence["frames"] if sheet else evidence["frame_indices"]
            report = self.report(evidence, selected)
            self.assertEqual(reviewer.validate(manifest, attempt, report), [])
            for field, replacement in (
                ("turn_views", {"turn_start": "left", "turn_mid": "back_left", "turn_end": "front"}),
                ("phases", dict(report["phases"], turn_start=selected[1])),
                ("phases", dict(report["phases"], turn_end=selected[-2])),
                ("phases", dict(report["phases"], turn_mid=selected[0])),
            ):
                with self.subTest(sheet=sheet, field=field), self.assertRaises(WorkflowError):
                    reviewer.validate(manifest, attempt, dict(report, **{field: replacement}))
            for name in ("turn_support", "turn_progression"):
                stale = deepcopy(report)
                stale["checks"][name]["frames"] = [selected[0], selected[-1]]
                with self.subTest(sheet=sheet, check=name), self.assertRaises(WorkflowError):
                    reviewer.validate(manifest, attempt, stale)
            if not sheet:
                changed = dict(report, phases=dict(report["phases"], turn_mid=selected[1] + 1))
                with self.assertRaises(WorkflowError):
                    reviewer.validate(manifest, attempt, changed)

    def test_appearance_is_reviewed_on_every_selected_pose_before_cleanup(self):
        facts = SUBJECT | {'appearance': {'features': 'Open chipped jaw when visible.',
                                          'surface': 'Rough steel and stepped highlights on the hood.'}}
        for sheet in (False, True):
            reviewer, manifest, attempt, evidence = self.start(sheet=sheet, subject=facts)
            chosen = evidence['frames'] if sheet else evidence['frame_indices']
            complete = self.report(evidence, chosen)
            self.assertEqual(reviewer.validate(manifest, attempt, complete), [])
            for name in ('identity_features', 'surface_detail'):
                partial = deepcopy(complete)
                partial['checks'][name]['frames'] = chosen[:1]
                with self.subTest(sheet=sheet, missing=name), self.assertRaises(WorkflowError):
                    reviewer.validate(manifest, attempt, partial)
                failed = deepcopy(complete)
                failed.update(decision='reject')
                failed['checks'][name].update(status='fail', frames=[chosen[2]], notes='The observed source mark disappears in this pose.')
                defects = reviewer.validate(manifest, attempt, failed)
                self.assertEqual(defects, [('raw_sheet:' if sheet else 'raw_motion:') + name])

    def test_three_distinct_frames_suffice_for_a_short_turn(self):
        for sheet in (False, True):
            reviewer, manifest, attempt, evidence = self.start(sheet=sheet, count=3)
            selected = evidence["frames"] if sheet else evidence["frame_indices"]
            self.assertEqual(reviewer.validate(manifest, attempt, self.report(evidence, selected)), [])
            reviewer, manifest, attempt, evidence = self.start(sheet=sheet, count=2)
            selected = evidence["frames"] if sheet else evidence["frame_indices"]
            with self.assertRaises(WorkflowError):
                reviewer.validate(manifest, attempt, self.report(evidence, selected))

    def test_turn_observes_equipment_ownership_and_loaded_support_in_all_three_views(self):
        for sheet in (False, True):
            reviewer, manifest, attempt, evidence = self.start(sheet=sheet)
            selected = evidence["frames"] if sheet else evidence["frame_indices"]
            report = self.report(evidence, selected)
            phases = [report["phases"][name] for name in ("turn_start", "turn_mid", "turn_end")]
            report["checks"]["identity_equipment"].update(
                frames=phases, notes="Left wrist at entry, lamp occluded by torso at pivot, same cuff visible on exit.")
            report["checks"]["turn_support"].update(
                frames=phases, notes="Left contact at entry, right toe occluded on the pivot, right foot loaded on exit.")
            self.assertEqual(reviewer.validate(manifest, attempt, report), [])
            for name, partial in (("identity_equipment", phases[:1]), ("turn_support", phases[1:2])):
                incomplete = deepcopy(report)
                incomplete["checks"][name]["frames"] = partial
                with self.subTest(sheet=sheet, name=name), self.assertRaisesRegex(WorkflowError, "TURN_PHASE_UNREVIEWED"):
                    reviewer.validate(manifest, attempt, incomplete)


if __name__ == "__main__":
    unittest.main()
