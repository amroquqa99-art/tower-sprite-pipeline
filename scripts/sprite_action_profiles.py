"""Action recognition and source-informed motion guides for directional sprites."""
from decimal import Decimal
import json
import re
import unicodedata

from sprite_views import is_depth_view, validate_turn, view_description


def _fold(text):
    decomposed = unicodedata.normalize("NFKD", text.casefold().replace("’", "'"))
    return "".join(char for char in decomposed if not unicodedata.combining(char))


# A gear name alone never chooses an attack. Phrases such as "takes a hit" cover
# the whole event so that an incoming blow cannot also match an outgoing attack.
_WORDS = {
    "hit": "hurt wounded herido herida heridos heridas golpeado golpeada golpeados golpeadas",
    "attack": (
        "attack attacks attacking strike strikes striking slash slashes slashing stab stabs stabbing "
        "punch punches punching kick kicks kicking bite bites biting clawing headbutt headbutts "
        "atacar ataca atacan atacando ataque ataques ataquen golpear golpea golpee golpean golpeen golpeando "
        "morder muerde muerda mordiendo mordida mordisco zarpazo garrazo hachazo "
        "espadazo punetazo patada estocada embestida embestir embiste embista embistiendo"
    ),
    "walk": (
        "walk walks walking stroll strolls strolling march marches marching limps limping "
        "caminar camina caminan camine caminen caminando caminata andar anda ande andando "
        "pasear pasea paseando marchar marcha marchando"
    ),
    "run": (
        "run runs running sprint sprints sprinting jog jogs jogging trot trots trotting "
        "gallop gallops galloping correr corre corren corra corran corriendo carrera "
        "trotar trota trote troten trotando galopar galopa galope galopando esprintar"
    ),
    "idle": "idle idling reposo quieto quieta",
    "death": "death die dies dying morir muere muriendo muerte",
    "fly": "fly flies flying volar vuela vuele volando",
    "ambiguous_hit": "hit hits golpe golpes",
    "other_motion": (
        "jump jumps jumping leap leaps leaping dance dances dancing dodge dodges dodging "
        "spin spins spinning turn turns turning sit sits sitting sleep sleeps sleeping "
        "saltar salta salte saltando salto bailar baila baile bailando girar gira gire girando "
        "esquivar esquiva esquivando sentarse dormir duerme"
    ),
}
_PHRASES = {
    "hit": (
        r"(?:gets?|getting|got|being|was|is)\s+(?:hit|struck|attacked)",
        r"(?:takes?|taking|receives?|receiving|react(?:s|ing)?\s+to|reaction\s+to)\s+"
        r"(?:(?:an?|the|one|hard|heavy|incoming|sword|axe|shield)\s+)*(?:hit|blow|attack|strike)",
        r"hit\s+(?:reaction|response|stun)",
        r"(?:golpes?|impactos?|ataques?)\s+recibid[oa]s?",
        r"(?:recib(?:ir|e|a|en|an|iendo|io)|sufr(?:ir|e|a|iendo)|reaccion(?:a|e|ando)?\s+(?:a|al|ante))\s+"
        r"(?:(?:un[oa]?|el|la|los|fuerte)\s+)*(?:golpes?|ataques?|impactos?|dano|espadazo|hachazo|punetazo|patada|mordisco|zarpazo)",
    ),
    "attack": (
        r"(?:atac(?:ar|a|an|ando)|ataque[n]?)\s+con\s+un\s+(?:(?:solo|unico|fuerte)\s+)*golpe",
        r"(?:da|dar|dando|asesta|asestar|pega|pegar|lanza|lanzar)\s+"
        r"(?:(?:un|el|solo|unico|fuerte)\s+)*golpe",
        r"de\s+un\s+(?:(?:solo|unico|fuerte)\s+)*golpe",
        r"golpes?\s+(?:(?:fuerte|seco|rapido|descendente|ascendente|lateral|diagonal)\s+)*(?:con|de)\s+(?:(?:su|el|la|un|una)\s+)?"
        r"(?:espada|hacha|martillo|escudo|lanza|baston|cola|garra|pata|cabeza|mano|puno)",
        r"(?:swings?|swinging|swipes?|swiping)\s+(?:(?:an?|the|its|her|his|their|own|heavy)\s+)*"
        r"(?:sword|axe|hammer|staff|mace|club|tail|paw|claws?)",
        r"(?:sword|axe|hammer|staff|mace|club|tail|paw|claw)\s+(?:swings?|swipes?)",
        r"(?:lands?|landing|delivers?|delivering)\s+(?:(?:an?|one|single|heavy)\s+)*(?:hit|blow)",
        r"hits?\s+(?:the|that|an?)\s+\w+",
    ),
    "walk": (
        r"(?:da|dar|dando)\s+(?:un|unos|varios|dos|pequenos)\s+pasos?",
        r"(?:takes?|taking)\s+(?:a|two|several|a\s+few)\s+steps?",
    ),
}
_EVENT = re.compile(
    r"\b(?:" + "|".join(
        f"(?P<{action}>" + "|".join((*_PHRASES.get(action, ()), *words.split())) + ")"
        for action, words in _WORDS.items()
    ) + r")\b"
)
_NEGATION = re.compile(
    r"\b(?:no|not|never|without|avoid(?:s|ing)?|sin|nunca|jamas|ni|evit(?:a|ar|ando)|"
    r"instead\s+of|rather\s+than|en\s+(?:vez|lugar)\s+de)\b|n't\b"
)
_CLAUSE = re.compile(r"[,.;:!?]|\b(?:but|pero)\b")
_COORDINATION = re.compile(r"[,;/+&]|\b(?:and|then|or|while|y|o|luego|despues|mientras)\b")
_PREPARATION = re.compile(
    r"\b(?:(?:ready|preparing)\s+to|(?:pose|postura|posicion)\s+de|(?:list[oa]|preparad[oa])\s+para)\s*$"
)
_MULTIPLE_IMPACTS = re.compile(
    r"\b(?:twice|thrice|repeatedly|repetidamente|reiteradamente|combos?|multigolpe|multi[- ]?hit|"
    r"(?:two|three|four|several|multiple|many|dos|tres|cuatro|varios?|varias?|multiples|[2-9]\d*|1\d+)[- ]+"
    r"(?:veces|golpes?|ataques?|impactos?|times?|hits?|blows?|strikes?|attacks?)|"
    r"(?:double|triple|doble)\s+(?:strike|attack|slash|swing|punch|kick|bite|golpe|ataque|estocada)|"
    r"(?:golpe|ataque|estocada)\s+(?:doble|triple)|serie\s+de\s+(?:ataques|golpes))\b"
)


def _negated(text, match):
    return _NEGATION.search(_CLAUSE.split(text[:match.start()])[-1])


def resolve_action(text):
    """Resolve one identifiable action; preserve the caller's wording if ambiguous."""
    if not isinstance(text, str):
        raise ValueError("action must be text")
    original = text.strip()
    normalized = _fold(original)
    if normalized in {"hit", "golpe"}:
        return "hit"  # Both exact labels predate natural-language action requests.
    if normalized in {"attacks", "ataques"}:
        return original
    matches = [match for match in _EVENT.finditer(normalized) if not _negated(normalized, match)]
    events = {match.lastgroup for match in matches}
    actions = events - {"other_motion", "ambiguous_hit"}
    if len(actions) != 1 or "ambiguous_hit" in events:
        return original
    action = actions.pop()
    if action == "attack":
        if any(not _negated(normalized, match) for match in _MULTIPLE_IMPACTS.finditer(normalized)):
            return original
        attacks = [match for match in matches if match.lastgroup == action]
        if any(_COORDINATION.search(normalized[first.end():second.start()])
               for first, second in zip(attacks, attacks[1:])):
            return original
    if "other_motion" in events:
        # "Jump attack" can be one action; "jump, then attack" asks for two.
        between = normalized[matches[0].end():matches[-1].start()]
        if action != "attack" or _COORDINATION.search(between):
            return original
    for match in matches:
        preceding_clause = _CLAUSE.split(normalized[:match.start()])[-1]
        if (_PREPARATION.search(preceding_clause)
                or re.match(r"\s+(?:stance|pose)\b", normalized[match.end():])):
            return original
    return action


# Stable phase IDs are shared with the review of the decoded source video.
# They describe observations over the full action, independent of output frame count.
_PHASES = {
    "walk": {
        "biped": (
            ("contact_a", "Identify the first forward foot, near or far, as foot A. It accepts weight while the opposite foot trails."),
            ("passing_a", "Foot A bears weight as the lifted opposite foot passes under the hips."),
            ("contact_b", "The opposite foot B now reaches forward and accepts weight while foot A trails."),
            ("passing_b", "Foot B bears weight as the lifted foot A passes it toward the next contact."),
        ),
        "quadruped": (
            ("contact_a", "Identify the first forepaw accepting weight, near or far, as A. Track each hind paw separately."),
            ("passing_a", "Forepaw A bears weight while the opposite forepaw passes it. Stagger the hind contacts for this animal's walking gait."),
            ("contact_b", "The opposite forepaw B reaches forward and accepts weight while A trails. The hind paws have also exchanged roles."),
            ("passing_b", "Forepaw B bears weight while A passes it. Show the complementary hind support and swing."),
        ),
    },
    "run": {
        "biped": (
            ("support_a", "Identify the first loading foot, near or far, as A. It catches the body, compresses under load and drives it forward in place."),
            ("recovery_a", "Leg A releases and folds as the opposite foot reaches ahead for the next load."),
            ("support_b", "The opposite foot B now catches and drives the body while leg A trails."),
            ("recovery_b", "Leg B releases and folds as foot A reaches to repeat its contact."),
        ),
        "quadruped": (
            ("support_a", "Show the hind push in a gallop or one identifiable loaded diagonal pair in a trot."),
            ("recovery_a", "Release that support and show the legs reaching into the next distinct fore or diagonal contact."),
            ("support_b", "The forelegs receive the galloping body, or the opposite diagonal pair loads in a trot. Retain the animal's lead."),
            ("recovery_b", "Release the fore or diagonal support, gather the hind legs under the body and lead into the next drive."),
        ),
    },
    "attack": {
        "biped": (
            ("anticipation", "Show the ready pose and the visible preparation in the legs, hips and torso for the specified action."),
            ("impact", "Make one clear impact pose. The body and acting limb or attached item arrive together at the action's accent."),
            ("recovery", "Carry the body's momentum through the accent, then settle the torso and limbs into a balanced finish."),
        ),
        "quadruped": (
            ("anticipation", "Show the animal gathering its body and shifting weight through identifiable paws for the specified action."),
            ("impact", "Make one clear impact pose with the specified body part or attached item. Its motion follows through the trunk and supporting limbs."),
            ("recovery", "Show the body following through, shifting weight back onto its paws and settling into a balanced finish."),
        ),
    },
}
_COMMON_CHECKS = (
    ("identity_equipment", "Keep the source anatomy and limb identities. Preserve each rigid item's shape, scale and original hand-to-grip or attachment throughout."),
    ("stable_scale", "Keep the named source lengths consistent through the movement, including the widest pose and the transition back."),
    ("facing_framing", "Keep the requested facing and source viewing angle. Hold the camera fixed, the whole body and any equipment inside the picture."),
)
_ACTION_CHECKS = {
    "walk": (
        ("alternating_support", "Show two distinct opposing supports and passing poses, with the original limbs identifiable through occlusion."),
        ("weight_transfer", "Let the body settle over each supporting foot and rise as weight transfers. Keep the walking gait grounded and prevent foot sliding."),
    ),
    "run": (
        ("alternating_support", "Show two distinct load-bearing limbs or groups, each followed by a recovery. Keep near/far identities consistent."),
        ("drive_recovery", "Show a clear push, reach and quicker recovery than a walk. Use suspension when the gait calls for it. A heavy grounded run can transfer weight continuously."),
    ),
    "attack": (
        ("identity_equipment", "Preserve anatomy and attachments. For held items, keep the same hands on the grip and originally free hands clear unless a grip change is requested."),
        ("stable_scale", "As joints move or a jaw opens, keep the exposed length of rigid features proportional to the named source anchors at comparable angles."),
        ("facing_framing", "Keep the source side view. Center the torso horizontally unless travel is requested. Leave space ahead and behind the full silhouette at windup and impact."),
        ("single_impact", "Show one decisive impact between preparation and recovery."),
        ("whole_body_recovery", "Let the torso rock, rise and settle as weight shifts through the supporting limbs."),
    ),
}


_DEPTH_WALK = {
    "biped": (
        ("contact_a", "Identify contact A by the character's anatomical left or right foot. Show its sole accepting weight in depth while the other heel releases."),
        ("passing_a", "Keep A planted as the opposite knee and foot advance past it in depth. Allow the toes to overlap in projection."),
        ("contact_b", "Show the opposite foot B touching down and loading while foot A releases. Its anatomical identity survives the overlap."),
        ("passing_b", "Carry foot A past the planted foot B toward the next contact. Restore the first support naturally across the loop."),
    ),
    "quadruped": (
        ("contact_a", "Identify loaded forepaw A by its anatomical left or right side. Locate the hind support as the other forepaw releases."),
        ("passing_a", "Keep forepaw A planted as the opposite forepaw passes in depth. Follow the hind paws separately through occlusion."),
        ("contact_b", "The opposite forepaw B accepts weight while A releases. Identify the complementary hind contact by its original anatomical side."),
        ("passing_b", "Keep B planted while A advances in depth and the hind support changes. Restore the first contact naturally across the loop."),
    ),
}
_DIRECTIONAL_CHECKS = (
    ("identity_equipment", "Track anatomical left and right by the original markings and attachment points. Keep equipment on its original hand or body part through occlusion and reappearance, unless the request specifies a grip change. Never mirror the character or invent equipment on its hidden side."),
    ("stable_scale", "Compare named anatomical and rigid scale anchors with the source at comparable angles. Preserve body dimensions while allowing natural foreshortening and occlusion in projection. Hold camera distance and framing constant; never resize individual poses to simulate depth."),
)


def _directional_motion(action, orientation, anatomy, start, mid):
    view = view_description(orientation)
    framing = ("facing_framing", f"Maintain {view} through the action. Use a fixed camera, centered framing and clear margins around the full silhouette including equipment.")
    if action == "walk":
        return _DEPTH_WALK[anatomy], (*_DIRECTIONAL_CHECKS, framing, *_ACTION_CHECKS["walk"])
    if action == "attack":
        phases = list(_PHASES["attack"][anatomy])
        phases[1] = ("impact", f"Show one clear impact in {view}. Follow the requested limb, jaw or carried item through its projected path, including any overlap with the torso.")
        return phases, (*_DIRECTIONAL_CHECKS, framing, *_ACTION_CHECKS["attack"][-2:])

    support = "supporting foot and its opposite" if anatomy == "biped" else "load-bearing fore and hind paws"
    phases = (
        ("turn_start", f"Open in {view_description(start)} on a walking contact. Identify the {support} and the visible body markings."),
        ("turn_mid", f"Plant the {support} for the weight transfer. Rotate hips, shoulders and head through {view_description(mid)} while the camera stays fixed."),
        ("turn_end", f"Complete the weight transfer and exit the walking turn in {view}. Let the last selected pose clearly establish this facing and support."),
    )
    ownership, scale = _DIRECTIONAL_CHECKS
    checks = ((ownership[0], ownership[1] + " Identify the same owner and attachment at entry, pivot and exit. Record observed occlusions and how the item reappears."),
              scale,
              ("facing_framing", "Use a fixed camera. Keep the turning body centered, at the source scale and within clear margins throughout the quarter-turn."),
              ("turn_progression", f"Observe the opening in {view_description(start)}, the intermediate pose in {view_description(mid)} and the exit in {view}. Look for continuous rotation of the character and overlapping landmarks."),
              ("turn_support", f"Identify the {support} at entry, pivot and exit. Track each planted contact and transfer, noting any observed occlusion. A camera orbit, flip, abrupt cut or sliding feet cannot supply this support."))
    return phases, checks


def supports_profile(action, orientation):
    """The facade passes its canonical orientation after resolving direction aliases."""
    action = resolve_action(action)
    if action == "walk_turn":
        return orientation in ("left", "right", "front", "back")
    return ((orientation in ("left", "right") and action in _PHASES)
            or (is_depth_view(orientation) and action in ("walk", "attack")))


def _source_text(value, field, limit):
    if (not isinstance(value, str) or len(value.strip()) > limit
            or not any(char.isalnum() for char in value)):
        raise ValueError(f"source subject requires a named {field}")
    return value.strip()


def positive_pixels(value):
    """Keep the requested decimal precision, including significant trailing zeroes."""
    if type(value) not in (str, int, float):
        raise ValueError("expected a positive length in pixels")
    text = str(value).strip()
    if len(text) > 48 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        raise ValueError("expected a fixed-point pixel length")
    length = Decimal(text)
    if length <= 0:
        raise ValueError("expected a positive length in pixels")
    return length


def build_profile(action, orientation, subject, *, start_orientation=None):
    """Build from human/agent observations of the PNG. Unsupported routes get None."""
    action = resolve_action(action)
    mid = validate_turn(start_orientation, orientation) if action == "walk_turn" else None
    if not supports_profile(action, orientation):
        return None
    if not isinstance(subject, dict):
        raise ValueError("source subject observations are required")
    anatomy = _source_text(subject.get("anatomy"), "anatomy", 16).lower()
    if anatomy not in ("biped", "quadruped"):
        raise ValueError("source anatomy must be biped or quadruped")
    anchors = subject.get("scale_anchors")
    if not isinstance(anchors, list) or not 2 <= len(anchors) <= 4:
        raise ValueError("source subject needs two to four distinct named scale anchors")
    anchors = [_source_text(anchor, "scale anchor", 96) for anchor in anchors]
    distinct = {"".join(char for char in _fold(anchor) if char.isalnum()) for anchor in anchors}
    if len(distinct) != len(anchors):
        raise ValueError("source scale anchors must be distinct")
    facts = {
        "anatomy": anatomy,
        "equipment": _source_text(subject.get("equipment"), "equipment or grip description", 480),
        "scale_anchors": anchors,
    }
    if action == "attack":
        facts["attack_method"] = _source_text(subject.get("attack_method"), "attack method", 480)
    directional = mid is not None or is_depth_view(orientation)
    if directional:
        phases, checks = _directional_motion(action, orientation, anatomy, start_orientation, mid)
    else:
        phases = _PHASES[action][anatomy]
        checks = _ACTION_CHECKS[action] if action == "attack" else (*_COMMON_CHECKS, *_ACTION_CHECKS[action])
    if "appearance" in subject:
        cues = subject["appearance"]
        if not isinstance(cues, dict) or set(cues) != {"features", "surface"}:
            raise ValueError("source appearance needs features and surface observations")
        facts["appearance"] = {key: _source_text(cues[key], key, 320) for key in ("features", "surface")}
        checks = (*checks,
                  ("identity_features", "Keep the named features and intended expression throughout the action. At each selected pose compare their visible shape, including during turns and recovery. Where hidden, follow a visible identifying mark."),
                  ("surface_detail", "Preserve the named material, stroke or pixel cluster size and local contrast. Compare interior detail at native scale with the original and the angle guide through every selected pose."))
    if action in ("walk", "run") and anatomy == "biped" and "free_arm" in subject:
        facts["free_arm"] = _source_text(subject["free_arm"], "free arm and its marking", 240)
        checks = (*checks, ("free_arm_swing",
                  "Keep each arm's markings on its original limb. Swing the identified empty arm from the shoulder "
                  "in time with the opposite leg. Follow its wrist relative to the pelvis at both supports and across the loop seam."))
    if "equipment_span" in subject:
        span = subject["equipment_span"]
        if not isinstance(span, dict):
            raise ValueError("equipment span needs a part, an axis and a target in delivery pixels")
        facts["equipment_span"] = {
            "part": _source_text(span.get("part"), "rigid part", 96),
            "axis": _source_text(span.get("axis"), "measurement axis", 180),
            "target_px": format(positive_pixels(span.get("target_px")), "f"),
        }
        checks = (*checks, ("visible_equipment_span",
                  "Keep the named rigid part at the specified delivery scale. Stage its path so both measured ends "
                  "are visible at every sampled pose while the original grip and action remain readable."))
    profile = {
        "schema": "directional_action_v1" if directional else "lateral_action_v1",
        "action": action,
        "orientation": orientation,
        "subject": facts,
        "phases": [{"id": key, "description": desc} for key, desc in phases],
        "checks": [{"id": key, "description": desc} for key, desc in checks],
    }
    if mid:
        profile.update(start_orientation=start_orientation, intermediate_orientation=mid)
    return profile


def profile_prompt(profile):
    """Use the same source facts and ordered motion criteria as the visual review."""
    phases = " ".join(phase["description"] for phase in profile["phases"])
    checks = " ".join(check["description"] for check in profile["checks"])
    facts = json.dumps(profile["subject"], ensure_ascii=False)
    variant = ("Use the exact attack variant requested. Where the request leaves the method open, "
               "use the source-based attack method. ") if profile["action"] == "attack" else ""
    facing = f"facing screen {profile['orientation']}"
    if profile["schema"] == "directional_action_v1":
        facing = "in " + view_description(profile["orientation"])
        if profile["action"] == "walk_turn":
            facing = f"from {view_description(profile['start_orientation'])} into {view_description(profile['orientation'])}"
    return (
        f"Animate this {profile['action']} {facing} in the requested style. "
        f"{variant}Use the following source observations. {facts}. "
        f"Show these action phases in order. {phases} {checks}"
    )
