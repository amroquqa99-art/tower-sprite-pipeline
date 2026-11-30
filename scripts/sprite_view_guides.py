"""Reviewed single-pose PNGs, keyed by original identity, camera angle and foot support."""
import argparse
from collections import Counter
import hashlib
import io
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from sheet_video import prepare_source
from sheet_workflow_state import WorkflowError, encoded, new_or_identical, read_json, scope_sha, sha_file
from sprite_views import normalize_view, validate_turn

VIEWS = {"left", "right", "front", "back", "front_left", "front_right", "back_left", "back_right"}
SUPPORTS = {"neutral", "left_contact", "right_contact", "left_passing", "right_passing",
            "left_diagonal_contact", "right_diagonal_contact", "left_fore_contact", "right_fore_contact"}
LIBRARY = Path.home() / ".codex/work/tower-sprite-pipeline/view-guides"


def _png(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 20 * 1024**2:
        raise WorkflowError("VIEW_GUIDE_INVALID")
    data = path.read_bytes()
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format != "PNG" or im.width * im.height > 16_777_216 or im.n_frames != 1:
                raise WorkflowError("VIEW_GUIDE_INVALID")
            rgba = im.convert("RGBA")
            if not rgba.getchannel("A").getbbox():
                raise WorkflowError("VIEW_GUIDE_INVALID")
            visible = Image.new("RGB", rgba.size, (110,110,110))
            visible.paste(rgba, mask=rgba.getchannel("A"))
            return data, rgba.size, hashlib.sha256(visible.tobytes()).hexdigest()
    except (OSError, Image.DecompressionBombError):
        raise WorkflowError("VIEW_GUIDE_INVALID") from None


def _words(value, minimum=2):
    return isinstance(value, str) and minimum <= len(value.strip()) <= 600


def _length(points, size):
    if (not isinstance(points, list) or len(points) != 2 or
            any(not isinstance(p, list) or len(p) != 2 or
                any(type(n) is not int or not 0 <= n < bound for n, bound in zip(p, size)) for p in points)):
        raise WorkflowError("VIEW_GUIDE_ANCHORS_INVALID")
    length = math.dist(*points)
    if length < 2:
        raise WorkflowError("VIEW_GUIDE_ANCHORS_INVALID")
    return length


def _validate(report, original_sha, guide_sha, size):
    if not isinstance(report, dict) or (report.get("original_sha256"), report.get("guide_sha256")) != (original_sha, guide_sha):
        raise WorkflowError("VIEW_GUIDE_TAMPERED")
    if (report.get("source_orientation") not in VIEWS or report.get("orientation") not in VIEWS
            or report.get("support") not in SUPPORTS
            or any(not _words(report.get(key), 8) for key in ("identity", "angle", "support_observation"))):
        raise WorkflowError("VIEW_GUIDE_OBSERVATIONS_REQUIRED")
    if "appearance" in report:
        notes = report["appearance"]
        if (not isinstance(notes, dict) or set(notes) != {"features", "surface"}
                or any(not _words(notes[key], 8) for key in ("features", "surface"))):
            raise WorkflowError("VIEW_GUIDE_APPEARANCE_INVALID")
    anchors = report.get("anchors")
    if (not isinstance(anchors, list) or len(anchors) != 2 or
            any(not isinstance(a, dict) or not _words(a.get("name")) for a in anchors) or
            len({a["name"].strip().casefold() for a in anchors}) != 2):
        raise WorkflowError("VIEW_GUIDE_ANCHORS_INVALID")
    for anchor in anchors:
        before, after = (_length(anchor.get(key), size) for key in ("original", "guide"))
        # Homologous, comparable lengths only. Weapons pointing into depth are not scale anchors.
        if abs(after - before) > max(1, before * 0.03):
            raise WorkflowError("VIEW_GUIDE_SCALE_MISMATCH")
    equipment = report.get("equipment")
    if not isinstance(equipment, list) or len(equipment) > 16:
        raise WorkflowError("VIEW_GUIDE_EQUIPMENT_INVALID")
    for item in equipment:
        if (not isinstance(item, dict) or any(not _words(item.get(k)) for k in ("item","original_limb","guide_limb")) or
                not _words(item.get("observation"), 8) or item["original_limb"].strip().casefold() != item["guide_limb"].strip().casefold()):
            raise WorkflowError("VIEW_GUIDE_EQUIPMENT_INVALID")
    if len({item["item"].strip().casefold() for item in equipment}) != len(equipment):
        raise WorkflowError("VIEW_GUIDE_EQUIPMENT_INVALID")


def register(library, original, guide, report):
    raw, size, original_pixels = _png(original)
    pose, guide_size, guide_pixels = _png(guide)
    source_sha, pose_sha = (hashlib.sha256(d).hexdigest() for d in (raw, pose))
    if guide_size != size:
        raise WorkflowError("VIEW_GUIDE_CANVAS_MISMATCH")
    _validate(report, source_sha, pose_sha, size)
    if original_pixels == guide_pixels and report["source_orientation"] != report["orientation"]:
        raise WorkflowError("VIEW_GUIDE_ANGLE_UNCHANGED")
    root = Path(library).expanduser().resolve() / source_sha / report["orientation"] / report["support"] / scope_sha(report)
    root.mkdir(parents=True, exist_ok=True)
    new_or_identical(root / "guide.png", pose)
    receipt = root / "review.json"
    new_or_identical(receipt, encoded(report))
    return str(receipt)


def _receipts(library, original_sha, view, support, explicit):
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise WorkflowError("VIEW_GUIDE_INVALID")
        return [path.resolve()]
    folder = Path(library).expanduser() / original_sha / view
    return sorted(folder.glob((support or "*") + "/*/review.json"))


def _equipment(report):
    return Counter((item["item"].strip().casefold(), item["original_limb"].strip().casefold()) for item in report["equipment"])


def _read_receipt(path):
    report = read_json(path)
    if not isinstance(report, dict) or path.name != "review.json" or path.parent.name != scope_sha(report):
        raise WorkflowError("VIEW_GUIDE_TAMPERED")
    return report


def _appearance_receipts(rows, required):
    if not rows or (not required and len(rows) == 1):
        return rows
    reports = [(path, _read_receipt(path)) for path in rows]
    if required:
        reviewed = [path for path, report in reports if "appearance" in report]
        if not reviewed:
            raise WorkflowError("VIEW_GUIDE_APPEARANCE_REVIEW_REQUIRED")
        return reviewed
    # An added appearance review of the same pose should not displace a legacy receipt.
    legacy = {path.parent.name for path, report in reports if "appearance" not in report}
    return [path for path, report in reports if "appearance" not in report
            or scope_sha({k: v for k, v in report.items() if k != "appearance"}) not in legacy]


def _pair(records):
    if "end" not in records:
        return
    start, end = (records[key]["review"] for key in ("start", "end"))
    if start["support"] == "neutral" or start["support"] != end["support"]:
        raise WorkflowError("TURN_SUPPORT_MISMATCH")
    if (start["source_orientation"] != end["source_orientation"] or _equipment(start) != _equipment(end)
            or {a["name"].casefold(): a["original"] for a in start["anchors"]} !=
               {a["name"].casefold(): a["original"] for a in end["anchors"]}):
        raise WorkflowError("TURN_GUIDE_IDENTITY_MISMATCH")


def resolve(original, request, options):
    original_sha = sha_file(original)
    _, size, original_pixels = _png(original)
    records, inputs = {"original_sha256": original_sha}, {}
    positions = {"start": request.get("start_orientation", request["orientation"])}
    if request["action"] == "walk_turn":
        positions["end"] = request["orientation"]
    elif options.get("end_guide"):
        raise WorkflowError("VIEW_GUIDE_UNEXPECTED_END")
    support = options.get("support")
    if support is not None and support not in SUPPORTS:
        raise WorkflowError("VIEW_GUIDE_SUPPORT_INVALID")
    library = options.get("guide_library") or LIBRARY
    choices = {role: _receipts(library, original_sha, view, support, options.get(role + "_guide"))
               for role, view in positions.items()}
    missing = [view for role, view in positions.items() if not choices[role]]
    if missing:
        return records, inputs, missing
    needs_appearance = "appearance" in (request.get("motion_profile") or {}).get("subject", {})
    if needs_appearance:
        choices = {role: _appearance_receipts(rows, True) for role, rows in choices.items()}
    if support is None and "end" in choices:
        possible = set.intersection(*({p.parent.parent.name for p in rows} for rows in choices.values())) - {"neutral"}
        if not possible:
            raise WorkflowError("TURN_SUPPORT_MISMATCH")
        if len(possible) == 1:
            support = possible.pop()
    for role, view in positions.items():
        rows = choices[role]
        if support and not options.get(role + "_guide"):
            rows = [p for p in rows if p.parent.parent.name == support]
        elif len(rows) > 1 and "end" not in choices:
            neutral = [p for p in rows if p.parent.parent.name == "neutral"]
            rows = neutral or rows
        if not needs_appearance:
            rows = _appearance_receipts(rows, False)
        if len(rows) != 1:
            raise WorkflowError("VIEW_GUIDE_AMBIGUOUS")
        location = rows[0]
        report = _read_receipt(location)
        png, dimensions, guide_pixels = _png(location.parent / "guide.png")
        digest = hashlib.sha256(png).hexdigest()
        _validate(report, original_sha, digest, size)
        if (dimensions != size or report["orientation"] != view or support and report["support"] != support or
                options.get("source_orientation") and normalize_view(options["source_orientation"]) != report["source_orientation"]):
            raise WorkflowError("VIEW_GUIDE_SCOPE_MISMATCH")
        if original_pixels == guide_pixels and view != report["source_orientation"]:
            raise WorkflowError("VIEW_GUIDE_ANGLE_UNCHANGED")
        records[role] = {"sha256": digest, "orientation": view, "support": report["support"], "review": report,
                         "equals_original_pixels": guide_pixels == original_pixels}
        inputs[role] = png
    _pair(records)
    if "end" in inputs and records["start"]["sha256"] == records["end"]["sha256"]:
        raise WorkflowError("VIEW_GUIDE_ANGLE_UNCHANGED")
    return records, inputs, []


def verify_snapshots(root, request):
    root = Path(root)
    records = request["view_guides"]
    source_sha = sha_file(root / "source.png")
    _, size, original_pixels = _png(root / "source.png")
    turn = request["action"] == "walk_turn"
    roles = ("start", "end") if turn else ("start",)
    if set(records) != {"original_sha256", *roles} or records["original_sha256"] != source_sha:
        raise WorkflowError("VIEW_GUIDE_TAMPERED")
    pixels = {}
    for role in roles:
        rec = records[role]
        path = root / ("view-" + role + ".png")
        if not path.is_file() or sha_file(path) != rec["sha256"]:
            raise WorkflowError("VIEW_GUIDE_TAMPERED")
        _, dimensions, pixels[role] = _png(path)
        expected = request["start_orientation"] if turn and role == "start" else request["orientation"]
        _validate(rec["review"], source_sha, rec["sha256"], size)
        if "appearance" in (request.get("motion_profile") or {}).get("subject", {}) and "appearance" not in rec["review"]:
            raise WorkflowError("VIEW_GUIDE_APPEARANCE_REVIEW_REQUIRED")
        if ("equals_original_pixels" in rec and rec["equals_original_pixels"] is not (original_pixels == pixels[role])
                or dimensions != size or expected != rec["orientation"] or expected != rec["review"]["orientation"]
                or rec["support"] != rec["review"]["support"] or
                original_pixels == pixels[role] and expected != rec["review"]["source_orientation"]):
            raise WorkflowError("VIEW_GUIDE_TAMPERED")
    if turn:
        validate_turn(request["start_orientation"], request["orientation"])
        if pixels["start"] == pixels["end"]:
            raise WorkflowError("VIEW_GUIDE_ANGLE_UNCHANGED")
        _pair(records)


def verify_prepared(root, attempt, request, *, pixel_art):
    root = Path(root)
    verify_snapshots(root, request)
    roles = [("start","prepared","prepared-source.png")]
    if "end" in request["view_guides"]:
        roles.append(("end","prepared_end","prepared-end.png"))
    with TemporaryDirectory() as scratch:
        for role, field, filename in roles:
            dest = root / f"attempt-{attempt['index']:02d}" / filename
            expected = prepare_source(root / ("view-" + role + ".png"), Path(scratch) / filename, pixel_art=pixel_art)
            expected["path"] = str(dest)
            if (attempt.get(field) != expected or not dest.is_file() or sha_file(dest) != expected["sha256"]):
                raise WorkflowError("TASK_SOURCE_PROVENANCE_MISMATCH")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", default=str(LIBRARY))
    for key in ("original", "guide", "review"):
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args()
    try:
        path = register(args.library, args.original, args.guide, read_json(args.review))
        print(json.dumps({"state":"VIEW_GUIDE_REGISTERED","receipt":path}))
        return 0
    except (OSError, ValueError, KeyError) as err:
        print(json.dumps({"state":"BLOCKED","block_reason":getattr(err,"code","VIEW_GUIDE_INVALID")}))
        return 2

if __name__ == "__main__":
    raise SystemExit(main())

