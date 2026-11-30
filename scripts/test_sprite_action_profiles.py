"""Offline action recognition, source facts and provider-facing motion contracts."""
import json
import unittest

import sprite_action_profiles as profiles


BIPED = {
    "anatomy": "biped",
    "equipment": "The near hand holds the round copper lantern by its ring.",
    "scale_anchors": ["helmet height", "lantern diameter"],
}
QUADRUPED = {
    "anatomy": "quadruped",
    "equipment": "A blue collar is attached at the neck. No held equipment.",
    "scale_anchors": ["muzzle length", "ribcage depth"],
}


class ActionRecognitionTests(unittest.TestCase):
    def test_all_existing_exact_aliases(self):
        aliases = {
            "walk": ["walk", "walking", "caminar", "caminando", "camina"],
            "run": ["run", "running", "correr", "corriendo"],
            "idle": ["idle", "reposo", "quieto"],
            "attack": ["attack", "atacar", "ataque"],
            "hit": ["hit", "golpe", "herido"],
            "death": ["death", "morir", "muerte"],
            "fly": ["fly", "flying", "volar", "volando"],
        }
        for expected, words in aliases.items():
            for word in words:
                with self.subTest(word=word):
                    self.assertEqual(profiles.resolve_action(" " + word.upper() + " "), expected)

    def test_request_phrases_in_both_languages(self):
        cases = {
            "Quiero que camine despacio con su linterna": "walk",
            "Una caminata pesada hacia la izquierda": "walk",
            "Walking slowly, with a limp": "walk",
            "Camina sin saltar": "walk",
            "Walk without running": "walk",
            "Que corra sin deslizar los pies": "run",
            "Que corra sin atacar": "run",
            "Don't walk, run": "run",
            "Trotando rápido hacia la derecha": "run",
            "a galloping run with the original saddle": "run",
            "running with a limp": "run",
            "Que ataque con su propia cola": "attack",
            "Un mordisco hacia la izquierda": "attack",
            "Una animación de dar un golpe con su escudo": "attack",
            "Golpe fuerte con su martillo": "attack",
            "Golpe descendente con la espada": "attack",
            "Que dé un golpe": "attack",
            "Que golpee con su escudo": "attack",
            "The knight swings her sword once": "attack",
            "hit the dummy once": "attack",
            "Reacciona al ataque recibido": "hit",
            "Que reciba un golpe": "hit",
            "Recibir un golpe descendente con la espada": "hit",
            "Getting hit by the incoming rock": "hit",
            "Recibió un espadazo": "hit",
            "takes a sword strike": "hit",
            "Golpe recibido": "hit",
        }
        for request, expected in cases.items():
            with self.subTest(request=request):
                self.assertEqual(profiles.resolve_action(request), expected)

    def test_ambiguous_negated_and_unknown_requests_preserve_the_original(self):
        requests = [
            "No quiero que corra",
            "DON’T attack",
            "Sin atacar, con la espada visible",
            "Camina y luego corre",
            "Run, then attack with the lantern",
            "Walk and jump",
            "Recibe un golpe y ataca",
            "Que ataque dos veces con la espada",
            "Two-hit attack",
            "A double slash",
            "Una patada y luego un mordisco",
            "Combo de ataques",
            "Una espada y un escudo",
            "Una pose de ataque",
            "Ready to run",
            "Make the shield glow",
            "Runningwater glows",
            "Resplandor en espiral",
        ]
        for request in requests:
            with self.subTest(request=request):
                self.assertEqual(profiles.resolve_action("  " + request + " "), request)


class LateralProfileTests(unittest.TestCase):
    def test_only_recognized_lateral_motion_has_a_profile(self):
        for action, orientation in [("run", "front"), ("atacar", "north"),
                                    ("idle", "right"), ("light the lantern", "left")]:
            with self.subTest(action=action, orientation=orientation):
                self.assertFalse(profiles.supports_profile(action, orientation))
                self.assertIsNone(profiles.build_profile(action, orientation, None))
        self.assertTrue(profiles.supports_profile("quiero que camine", "left"))

    def test_requires_actual_source_facts_and_distinct_named_lengths(self):
        invalid = [
            None,
            BIPED | {"anatomy": "unknown"},
            BIPED | {"equipment": " "},
            BIPED | {"scale_anchors": "helmet height"},
            BIPED | {"scale_anchors": ["helmet height"]},
            BIPED | {"scale_anchors": ["helmet height", "Helmet-height"]},
            BIPED | {"scale_anchors": ["helmet height", 25]},
            BIPED | {"scale_anchors": ["head", "torso", "fist", "ring", "shaft"]},
            BIPED | {"scale_anchors": ["head", "a" * 97]},
            BIPED | {"equipment": "a" * 481},
        ]
        for subject in invalid:
            with self.subTest(subject=subject), self.assertRaises(ValueError):
                profiles.build_profile("walk", "left", subject)
        with self.assertRaises(ValueError):
            profiles.build_profile("attack", "left", BIPED)
        with self.assertRaises(ValueError):
            profiles.build_profile("attack", "left", BIPED | {"attack_method": "a" * 481})

    def test_biped_walk_observes_opposite_supports_in_actual_order(self):
        profile = profiles.build_profile("caminar con un poco de cojera", "left", BIPED)
        self.assertEqual(profile, json.loads(json.dumps(profile)))
        self.assertEqual(profile["action"], "walk")
        self.assertEqual(profile["orientation"], "left")
        phases = {p["id"]: p["description"].lower() for p in profile["phases"]}
        self.assertEqual(list(phases), ["contact_a", "passing_a", "contact_b", "passing_b"])
        self.assertIn("near or far", phases["contact_a"])
        self.assertIn("foot a", phases["passing_a"])
        self.assertIn("foot b", phases["contact_b"])
        self.assertIn("foot b", phases["passing_b"])
        prompt = profiles.profile_prompt(profile)
        for fact in [BIPED["equipment"], *BIPED["scale_anchors"]]:
            self.assertIn(fact, prompt)
        checks = {check["id"] for check in profile["checks"]}
        self.assertTrue({"alternating_support", "weight_transfer", "stable_scale"} <= checks)

    def test_walk_and_run_use_all_four_legs_of_quadruped_without_changing_its_lead(self):
        for action in ["walk", "run"]:
            with self.subTest(action=action):
                profile = profiles.build_profile(action, "right", QUADRUPED)
                motion = " ".join(phase["description"] for phase in profile["phases"]).lower()
                self.assertIn("fore", motion)
                self.assertIn("hind", motion)
                self.assertNotIn("hand", motion)
                if action == "run":
                    self.assertIn("gallop", motion)
                    self.assertIn("diagonal", motion)
                    self.assertEqual([p["id"] for p in profile["phases"]],
                                     ["support_a", "recovery_a", "support_b", "recovery_b"])

    def test_running_requires_drive_and_recovery_and_allows_a_heavy_grounded_gait(self):
        for subject in [BIPED, QUADRUPED]:
            with self.subTest(anatomy=subject["anatomy"]):
                profile = profiles.build_profile("run", "right", subject)
                self.assertEqual([p["id"] for p in profile["phases"]],
                                 ["support_a", "recovery_a", "support_b", "recovery_b"])
                checks = {check["id"]: check["description"].lower() for check in profile["checks"]}
                self.assertIn("grounded", checks["drive_recovery"])
                self.assertIn("alternating_support", checks)

    def test_only_declared_carry_observations_add_equipment_checks(self):
        span = {"part": "lantern ring", "axis": "along its widest diameter", "target_px": "13.50"}
        for action in ("walk", "run"):
            profile = profiles.build_profile(action, "left", BIPED | {"free_arm": "The left glove is empty.",
                                                                     "equipment_span": span})
            self.assertEqual(profile["subject"]["equipment_span"], span)
            self.assertIn("13.50", profiles.profile_prompt(profile))
            self.assertIn("The left glove is empty.", profiles.profile_prompt(profile))
            ids = {c["id"] for c in profile["checks"]}
            self.assertTrue({"visible_equipment_span", "free_arm_swing"} <= ids)
        for subject in (BIPED, QUADRUPED):
            ids = {c["id"] for c in profiles.build_profile("run", "left", subject)["checks"]}
            self.assertFalse({"visible_equipment_span", "free_arm_swing"} & ids)
        quad = profiles.build_profile("run", "left", QUADRUPED | {"equipment_span": span})
        self.assertNotIn("free_arm_swing", [c["id"] for c in quad["checks"]])
        for bad in (True, 0, -1, "NaN", "Infinity", "1e1000000", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                profiles.build_profile("run", "right", BIPED | {"equipment_span": span | {"target_px": bad}})

    def test_attack_uses_the_source_method_and_observes_one_full_body_event(self):
        cases = [(QUADRUPED, "One snap with the visible blue muzzle."),
                 (BIPED, "One bump with its armored shoulder; keep the lantern attached.")]
        for source, method in cases:
            with self.subTest(anatomy=source["anatomy"]):
                subject = source | {"attack_method": method}
                profile = profiles.build_profile("attack", "left", subject)
                self.assertEqual([phase["id"] for phase in profile["phases"]],
                                 ["anticipation", "impact", "recovery"])
                checks = {check["id"] for check in profile["checks"]}
                self.assertTrue({"single_impact", "whole_body_recovery", "identity_equipment"} <= checks)
                prompt = profiles.profile_prompt(profile)
                self.assertIn(method, prompt)
                self.assertIn(source["equipment"], prompt)
                self.assertNotIn("sword", prompt.lower())

    def test_attack_keeps_both_extremes_and_rigid_features_in_scale_as_joints_move(self):
        for source in (BIPED, QUADRUPED):
            for direction in ('left', 'right'):
                with self.subTest(anatomy=source['anatomy'], direction=direction):
                    subject = source | {'attack_method': 'One shoulder bump with a small forward lean.'}
                    profile = profiles.build_profile('attack', direction, subject)
                    checks = {c['id']: c['description'].lower() for c in profile['checks']}
                    framing = checks['facing_framing']
                    for term in ('torso', 'horizontally', 'ahead and behind', 'windup', 'impact', 'travel is requested'):
                        self.assertIn(term, framing)
                    movement = checks['whole_body_recovery']
                    for term in ('rock', 'rise', 'weight'):
                        self.assertIn(term, movement)
                    scale = checks['stable_scale']
                    for term in ('joint', 'exposed length', 'rigid', 'source anchors', 'comparable angles'):
                        self.assertIn(term, scale)
                    prompt = profiles.profile_prompt(profile)
                    for fact in (subject['attack_method'], source['equipment'], *source['scale_anchors']):
                        self.assertIn(fact, prompt)
                    self.assertNotIn('tusk', prompt.lower())

    def test_equipped_attack_preserves_gripping_and_free_hands_and_explicit_grip_changes(self):
        for equipment, method in [
            ('The gloved hand holds a mallet. The hand below the round shoulder pad hangs free.', 'One downward swing.'),
            ('Both hands hold the mallet shaft.', 'Make one two-handed downward swing.'),
            ('The left hand holds the lantern and the right is free.', 'Pass the lantern to the right hand before the bump.'),
        ]:
            with self.subTest(method=method):
                profile = profiles.build_profile('attack', 'right', BIPED | dict(equipment=equipment, attack_method=method))
                grip = next(c['description'].lower() for c in profile['checks'] if c['id'] == 'identity_equipment')
                for term in ('for held items', 'same hands', 'originally free hands', 'unless a grip change is requested'):
                    self.assertIn(term, grip)
                prompt = profiles.profile_prompt(profile)
                self.assertIn(equipment, prompt)
                self.assertIn(method, prompt)


if __name__ == "__main__":
    unittest.main()
