"""Camera-relative sprite views and ordered requests for one action per clip."""
import re
import unicodedata


_SIDES = ("left", "right")
_AXIAL = ("front", "back")
_QUARTERS = {f"{depth}_{side}" for depth in _AXIAL for side in _SIDES}
_VIEWS = _QUARTERS.union(_AXIAL, _SIDES)
_EXACT = {
    "frente": "front", "frontal": "front", "espalda": "back", "espaldas": "back",
    "atras": "back", "detras": "back", "rear": "back", "trasera": "back",
    "posterior": "back", "oeste": "left", "west": "left", "este": "right", "east": "right",
}
_QUARTER = re.compile(r"\b(?:3\s*/\s*4|3\s+4|tres\s+cuartos?|three\s+quarters?|quarters?)\b")
_PROFILE = re.compile(r"\b(?:perfil|profile|lateral|de\s+(?:lado|costado)|side\s+(?:view|on|profile|facing))\b|^side$")
_SIDE = re.compile(r"\b(izquierd[oa]|izq|left|derech[oa]|der|right)\b")
_CHOICE = re.compile(r"\b(?:o|or)\s+(?:(?:de|en|a|la|el|hacia|the|from)\s+)*"
                     r"(?:3\s*/\s*4|tres\s+cuartos?|three\s+quarters?|perfil|profile|lateral|side|"
                     r"frente|frontal|front|espaldas?|dorsal|traser[oa]|back|rear|izquierd[oa]|left|derech[oa]|right)\b")
_CAMERA = r"(?:the\s+)?(?:camera|viewer|player|screen(?!\s+(?:left|right)))|me|us|you"
_OBSERVADOR = r"(?:a\s+|al?\s+)?(?:el\s+|la\s+)?(?:camara|jugador|espectador|mi|ti|nosotros)"
_FRONT = re.compile(
    rf"\b(?:frontal(?:es)?|de\s+frente|(?:hacia\s+el|al)\s+frente|(?:vista|viendo)\s+de\s+frente|front|frente\s+al?\s+jugador|"
    rf"(?:de\s+cara|mirando|mira)\s+(?:hacia\s+)?{_OBSERVADOR}|"
    rf"(?:facing|faces?)\s+(?:towards?\s+)?(?:{_CAMERA})|head\s+on)\b")
_BACK = re.compile(
    rf"\b(?:de\s+espaldas?|(?:vista|visto|view)\s+(?:(?:desde|from)\s+)?(?:atras|detras|behind)|"
    rf"(?:vista\s+)?(?:posterior|dorsal|traser[oa])|espaldas?\s+(?:al|a\s+la)\s+(?:camara|jugador)|"
    rf"rear|back\s+(?:view|facing|to\s+(?:the\s+)?(?:camera|viewer|player))|"
    rf"from\s+the\s+back|facing\s+back|facing\s+away(?:\s+from\s+(?:{_CAMERA})|(?!\s+from)))\b")
_TOWARD = re.compile(rf"\b(?:hacia\s+{_OBSERVADOR}|(?:towards?|^to|walk(?:s|ing)?\s+to)\s+(?:{_CAMERA}))\b")
_AWAY = re.compile(rf"\b(?:alej[a-z]+\s+de(?:l|\s+la)?\s+(?:jugador|camara|espectador|mi|ti)|"
                   rf"away\s+from\s+(?:{_CAMERA}))\b")
_BACKSTEP = re.compile(r"\b(?:retroced[a-z]*|(?:hacia|para|marcha)\s+atras|backward(?:s)?|backpedal[a-z]*)\b")
# These describe the actor's anatomy, movement or target, not a camera angle.
_NOT_VIEW = re.compile(
    r"\b(?:por\s+(?:la\s+)?espalda|(?:attack(?:s|ing)?|strike(?:s)?)\s+from\s+behind|"
    r"backward(?:s)?|hacia\s+atras|with\s+(?:her|his|its|the|their)\s+(?:left|right)\b|"
    r"(?:aleta|espina|cresta|placa)\s+dorsal|dorsal\s+(?:fin|spine|plate)|"
    r"(?:anatomical\s+)?(?:left|right)\s+(?:hand|fist|arm|paw|foot|leg|wrist|shoulder|flank|eye|wing|elbow)\b|"
    r"(?:mano|puno|brazo|pata|pie|pierna|muneca|hombro|flanco|ojo|ala|codo)\s+(?:izquierd[oa]|derech[oa])|"
    r"con\s+(?:su|la)\s+(?:izquierda|derecha))\b")
_TURN = re.compile(r"\b(?:turn(?:s|ing)?|pivot(?:s|ing)?|gira(?:r|n|ndo)?|gir[eo]|gir[eé]n|"
                   r"pivota(?:r|n|ndo)?|transicion|transition)\b")
_TURN_MODIFIER = re.compile(r"^(?:manteniendo|caminando|mientras|con|sin|despacio|lentamente|rapidamente|"
                            r"keeping|holding|walking|while|with|without|slowly|quickly)\b")
_SEPARATOR = re.compile(r"\s*[,;]\s*(?:(?:(?:y\s+)?(?:luego|despu[eé]s)|(?:and\s+)?then|y|and)\b)?\s*|"
                        r"\s+(?:y\s+luego|and\s+then|y|and|luego|despu[eé]s|then)\s+", re.IGNORECASE)


def _fold(text):
    plain = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in plain if not unicodedata.combining(c)).replace("⁄", "/")


def is_depth_view(orientation):
    return orientation in _AXIAL or orientation in _QUARTERS


def validate_turn(start, end):
    """Return the intermediate three-quarter view for a supported quarter-turn."""
    if start in _SIDES and end in _AXIAL:
        return f"{end}_{start}"
    if end in _SIDES and start in _AXIAL:
        return f"{start}_{end}"
    raise ValueError("Giro no definido. Indica un perfil izquierdo o derecho y una vista frontal o de espaldas.")


def _source_axes(source):
    if not source:
        return None, None
    depth, _, side = source.partition("_")
    if depth in _SIDES:
        return None, depth
    return (depth if depth in _AXIAL else None), (side or None)


def normalize_view(text, source_orientation=None):
    """Read a camera view. Incomplete side/three-quarter requests need a matching source axis."""
    guide = normalize_view(source_orientation) if source_orientation is not None else None
    if text is None or text == "":
        return guide
    if not isinstance(text, str):
        raise ValueError("La vista debe ser texto.")
    text = re.sub(r"^(?:el|la|the)\s+", "", _fold(text.strip()))
    if text in _VIEWS:
        return text
    if text in _EXACT:
        return _EXACT[text]
    backstep = _BACKSTEP.search(text)
    text = _NOT_VIEW.sub(" ", text.replace("_", " ").replace("-", " "))
    if _CHOICE.search(text):
        raise ValueError("Indica una única vista para este clip.")
    found_sides = {"left" if x.startswith(("izq", "left")) else "right" for x in _SIDE.findall(text)}
    if len(found_sides) > 1:
        raise ValueError("Indica un único lado, izquierdo o derecho.")
    side = next(iter(found_sides), None)
    quarter = _QUARTER.search(text)
    front = _FRONT.search(text) or not backstep and _TOWARD.search(text)
    back = _BACK.search(text) or not backstep and _AWAY.search(text)
    if side or quarter:
        front = front or bool(re.search(r"\bfrente\b", text))
        back = back or bool(re.search(r"\b(?:back|espaldas?)\b", text))
    if front and back:
        raise ValueError("Indica si la vista muestra el frente o la espalda del personaje.")
    depth = "front" if front else "back" if back else None
    guide_depth, guide_side = _source_axes(guide)
    if quarter or depth and side:
        depth, side = depth or guide_depth, side or guide_side
        if depth and side:
            return f"{depth}_{side}"
        raise ValueError("Vista 3/4 ambigua. Indica frontal o de espaldas e izquierda o derecha.")
    if _PROFILE.search(text):
        if side or guide_side:
            return side or guide_side
        raise ValueError("Perfil ambiguo. Indica si mira a la izquierda o a la derecha.")
    return depth or side or guide


def view_description(orientation):
    """Use a sprite's screen facing for profiles and its depth axis for camera views."""
    if orientation in _SIDES:
        return f"a side profile facing screen {orientation}"
    depth, side = _source_axes(orientation)
    if not depth:
        raise ValueError("Vista de cámara desconocida.")
    depth_text = "toward the viewer" if depth == "front" else "away from the viewer, with the back visible"
    if side:
        return f"a three-quarter view facing {depth_text} and screen {side}"
    return f"a {'frontal' if depth == 'front' else 'rear'} view facing straight {depth_text}"


def _action(clause):
    # The legacy recognizer also disambiguates outgoing strikes, received hits and combos.
    from sprite_action_profiles import resolve_action

    turn = _TURN.search(_fold(clause).replace("_", " "))
    if turn and not re.search(r"\b(?:sin|no|not|without|never)\s+(?:que\s+)?$", _fold(clause)[:turn.start()]):
        return "walk_turn"
    return resolve_action(clause)


def _clauses(text):
    """An action separator starts a stage only if what follows names another action."""
    pieces = []
    start = 0
    separators = list(_SEPARATOR.finditer(text))
    for index, separator in enumerate(separators):
        stop = separators[index + 1].start() if index + 1 < len(separators) else len(text)
        clause = text[separator.end():stop].strip()
        if clause and _action(clause) in ("walk", "walk_turn", "attack", "run", "idle", "death", "fly", "hit"):
            if text[start:separator.start()].strip():
                pieces.append(text[start:separator.start()].strip())
            start = separator.end()
    if text[start:].strip():
        pieces.append(text[start:].strip())
    return pieces


def _turn_views(clause, current):
    text = _fold(clause).replace("_", " ")
    tail = text[_TURN.search(text).end():].strip()
    endpoints = re.search(r"\b(?:from|de|del|desde)\s+(.+?)\s+(?:to|into|a|al|hacia)\s+(.+)$", tail)
    if endpoints:
        start = _explicit_view(endpoints[1], current)
        end = _explicit_view(endpoints[2], current)
    else:
        start = current
        end = _explicit_view(tail, current)
        if end is None and start in _SIDES and (not tail or _TURN_MODIFIER.match(tail)):
            end = "front"
    validate_turn(start, end)
    return start, end


def _explicit_view(text, guide):
    """Only a named, incomplete view may borrow an axis from the source."""
    try:
        return normalize_view(text)
    except ValueError:
        if not guide:
            raise
        return normalize_view(text, guide)


def parse_request(text, source_orientation=None):
    """Return one target per ordered action. A later stage inherits the outgoing view."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Indica la acción solicitada.")
    current = normalize_view(source_orientation)
    stages = []
    for clause in _clauses(text.strip()):
        action = _action(clause)
        if action == "walk_turn":
            start, end = _turn_views(clause, current)
            if stages and current != start:
                raise ValueError("El inicio del giro debe coincidir con la vista final del clip anterior.")
            stage = dict(action=action, start_orientation=start, orientation=end)
            current = end
        else:
            if action not in ("walk", "run", "attack"):
                raise ValueError(f"Indica una caminata, carrera lateral, giro o ataque único para «{clause}».")
            current = normalize_view(clause, current)
            if current is None:
                raise ValueError("Indica hacia dónde mira el personaje o utiliza una guía con vista identificada.")
            if action == "run" and current not in _SIDES:
                raise ValueError("El perfil de carrera admite una vista lateral izquierda o derecha.")
            stage = dict(action=action, orientation=current)
        if len(clause.split()) > 1:
            stage["requested_action"] = clause
        stages.append(stage)
    if not stages:
        raise ValueError("Indica la acción solicitada.")
    return stages
