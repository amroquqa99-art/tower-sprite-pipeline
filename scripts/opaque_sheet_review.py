"""Agent review of the downloaded primary sheet before background removal."""
import hashlib
import io
import os
from pathlib import Path
import tempfile

from PIL import GifImagePlugin, Image

from action_video_review import APPROVED, REJECTED, REQUIRED, turn_views, validate_turn_evidence
from sheet_images import MAX_INPUT_BYTES, MAX_PIXELS, _axis_bounds
from sheet_workflow_state import WorkflowError, encoded, read_json, scope_sha, sha_file


POLICY = "opaque_sheet_v1"
UNCERTAIN = "RAW_CLEANUP_NEEDED"


def applies(manifest):
    request = manifest["request"]
    return request.get("sheet_review_policy") == POLICY and request.get("route") == "sheet" and not manifest.get("derivation")


def folder(manifest, attempt):
    return Path(manifest["source"]["path"]).parent / f"attempt-{attempt['index']:02d}" / "sheet-review"


def _checks(request):
    checks = dict(
        identity_equipment="Compare anatomy, markings, equipment and attachments to the original source.",
        facing_framing="Identify the requested facing and camera angle in every cell. Check the entire body and equipment for clipping.",
        stable_scale="Compare the same visible anatomical or rigid lengths with the source at comparable angles in every frame.",
    )
    action = request["action"]
    if action in ("walk", "run"):
        checks["alternating_support"] = "Identify the two distinct loaded contacts or limb groups and the intervening passing or recovery poses."
        if action == "walk":
            checks["weight_transfer"] = "Track support and release in both steps, including weight transfer, passing and foot sliding."
        else:
            checks["drive_recovery"] = "Identify the push, reach and recovery that make this animal or character run."
    elif action == "attack":
        checks["single_impact"] = "Identify the frame of the requested strike between its preparation and recovery."
        checks["whole_body_recovery"] = "Track how the acting limb or item, body and supporting limbs move through the strike and finish."
    else:
        checks["requested_motion"] = {
            "idle": "Identify the subtle movement and the stable resting pose across the requested idle.",
            "fly": "Identify the flight motion appropriate to the source anatomy and the requested movement.",
            "hit": "Identify the incoming impact response and the successive recoil or recovery poses.",
            "death": "Identify the progression into the final death pose and check the ending.",
        }.get(action, "Describe how the visible changes across frames perform the original requested action.")
    profile = request.get("motion_profile", {})
    if profile.get("schema") == "directional_action_v1":
        checks = {item["id"]: item["description"] for item in profile["checks"]}
    else:
        for item in profile.get("checks", []):
            checks.setdefault(item["id"], item["description"])
    if "free_arm_swing" in checks:
        checks["free_arm_swing"] = "Follow the identified free wrist relative to the pelvis through both loaded supports."
        if request["loop"]:
            checks["free_arm_swing"] += " Include the final-to-first transition."
    if request["loop"]:
        checks["loop_seam"] = "Inspect the final frame transitioning directly to the first at the requested game cadence."
    return checks


def _verified_hash(path, expected, error):
    try:
        if sha_file(path) == expected:
            return expected
    except (OSError, WorkflowError):
        pass
    raise WorkflowError(error)


def _basis(manifest, attempt):
    if not applies(manifest):
        raise WorkflowError("RAW_REVIEW_NOT_PENDING")
    request = manifest["request"]
    source = manifest["source"]
    primary = attempt["jobs"]["primary"]
    raw = folder(manifest, attempt).parent / "primary" / "raw.png"
    if Path(primary["raw_path"]) != raw or Path(primary.get("path", raw.parent)) != raw.parent:
        raise WorkflowError("RAW_TAMPERED")
    if raw.resolve() != raw:
        raise WorkflowError("RAW_TAMPERED")
    profile = request.get("motion_profile", {})
    subject = profile.get("subject", {})
    basis = dict(policy=POLICY, scope_sha256=manifest["authorization_scope_sha256"], attempt=attempt["index"],
                raw_path=str(raw), raw_sha256=_verified_hash(raw, primary["raw_sha256"], "RAW_TAMPERED"),
                source_path=source["path"], source_sha256=_verified_hash(source["path"], source["sha256"], "SOURCE_TAMPERED"),
                frame_count=request["frames"], columns=request["columns"], rows=request["rows"],
                frame_ms=request["frame_ms"], loop=request["loop"], pixel_art=request.get("pixel_art", True),
                action=request["action"], orientation=request["orientation"],
                requested_action=request.get("requested_action", request["action"]), description=request.get("description"),
                subject=subject, other_anatomy=request.get("other_anatomy"), checks=list(_checks(request)))
    if profile.get("schema") == "directional_action_v1":
        basis["motion_profile_sha256"] = scope_sha(profile)
        if profile["action"] == "walk_turn":
            basis["turn_views"] = turn_views(profile)
            basis["phases"] = [p["id"] for p in profile["phases"]]
    return basis


def _cells(raw, basis):
    columns, rows, count = basis["columns"], basis["rows"], basis["frame_count"]
    if (any(type(value) is not int for value in (columns, rows, count, basis["frame_ms"]))
            or not 2 <= count <= 16 or min(columns, rows) < 1 or columns * rows < count
            or not 20 <= basis["frame_ms"] <= 1000 or basis["frame_ms"] % 10 or type(basis["loop"]) is not bool):
        raise WorkflowError("GRID_INVALID")
    if not 0 < raw.stat().st_size <= MAX_INPUT_BYTES:
        raise WorkflowError("RAW_SHEET_INVALID")
    frames, bounds = [], []
    try:
        with Image.open(raw) as source:
            width, height = source.size
            if source.format != "PNG" or width * height > MAX_PIXELS:
                raise WorkflowError("RAW_SHEET_INVALID")
            if columns > width or rows > height:
                raise WorkflowError("GRID_INVALID")
            cell_size = ((width + columns - 1) // columns, (height + rows - 1) // rows)
            for index in range(count):
                left, right = _axis_bounds(index % columns, columns, width)
                top, bottom = _axis_bounds(index // columns, rows, height)
                box = (left, top, right, bottom)
                cell = source.crop(box).convert("RGBA")
                # Only real file alpha is composited. Printed patterns stay visible.
                frame = Image.new("RGB", cell_size, (128, 128, 128))
                frame.paste(cell, (0, 0), cell.getchannel("A"))
                frame.thumbnail((512, 512), Image.Resampling.NEAREST if basis["pixel_art"] else Image.Resampling.LANCZOS)
                frames.append(frame)
                bounds.append(list(box))
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise WorkflowError("RAW_SHEET_INVALID") from None
    return frames, bounds


def _gif(frames, frame_ms, loop):
    # A common palette keeps static colors stable. Explicit full frames preserve
    # repeated poses as separate, addressable frames even when every pixel matches.
    width, height = frames[0].size
    atlas = Image.new("RGB", (width * len(frames), height))
    for index, frame in enumerate(frames):
        atlas.paste(frame, (index * width, 0))
    indexed_atlas = atlas.quantize(colors=256, method=Image.Quantize.MEDIANCUT)
    output = io.BytesIO()
    for index in range(len(frames)):
        indexed = indexed_atlas.crop((index * width, 0, (index + 1) * width, height))
        if index == 0:
            info = dict(optimize=False, duration=frame_ms)
            if loop:
                info["loop"] = 0
            header, _ = GifImagePlugin.getheader(indexed, info=info)
            output.writelines(header)
        output.writelines(GifImagePlugin.getdata(indexed, duration=frame_ms, disposal=1))
    output.write(b";")
    return output.getvalue()


def _publish(path, payload):
    """Publish complete bytes once; a racing writer may only reuse identical bytes."""
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".partial")
    try:
        with os.fdopen(fd, "wb") as stream:
            if stream.write(payload) != len(payload):
                raise OSError("Incomplete raw-sheet review artifact write")
            stream.flush()
            os.fsync(stream.fileno())
        try:
            if os.name == "nt":
                os.rename(temporary, path)  # Windows rename fails if the destination exists.
            else:
                os.link(temporary, path)  # POSIX rename would replace a competing final.
        except FileExistsError:
            if (path.is_symlink() or not path.is_file() or path.stat().st_size != len(payload)
                    or path.read_bytes() != payload):
                raise WorkflowError("OUTPUT_CONFLICT") from None
        if os.name != "nt":
            directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


def prepare(manifest, attempt, raw):
    basis = _basis(manifest, attempt)
    if Path(raw) != Path(basis["raw_path"]):
        raise WorkflowError("RAW_TAMPERED")
    if "sheet_preview" in attempt:
        context(manifest, attempt)
        return
    root = folder(manifest, attempt)
    if root.resolve() != root:
        raise WorkflowError("RAW_PREVIEW_TAMPERED")
    frames, bounds = _cells(Path(raw), basis)
    root.mkdir(parents=True, exist_ok=True)
    preview = root / "raw-sheet.gif"
    gif = _gif(frames, basis["frame_ms"], basis["loop"])
    _publish(preview, gif)
    record = dict(**basis, preview_path=str(preview), preview_sha256=hashlib.sha256(gif).hexdigest(),
                  preview_size=list(frames[0].size), cell_bounds=bounds)
    _publish(root / "preview.json", encoded(record))
    attempt["sheet_preview"] = dict(target_sha256=scope_sha(record), preview_path=str(preview))


def context(manifest, attempt):
    basis = _basis(manifest, attempt)
    root = folder(manifest, attempt)
    preview, metadata = root / "raw-sheet.gif", root / "preview.json"
    try:
        record = read_json(metadata)
        target = sha_file(metadata)
        if (root.resolve() != root or not isinstance(record, dict) or target != scope_sha(record)
                or attempt.get("sheet_preview") != dict(target_sha256=target, preview_path=str(preview))
                or any(record.get(key) != value for key, value in basis.items())
                or record.get("preview_path") != str(preview) or record.get("preview_sha256") != sha_file(preview)):
            raise WorkflowError("RAW_PREVIEW_TAMPERED")
    except (OSError, WorkflowError):
        raise WorkflowError("RAW_PREVIEW_TAMPERED") from None
    evidence = dict(record, target_sha256=target, frames=list(range(1, basis["frame_count"] + 1)),
                    check_descriptions=_checks(manifest["request"]),
                    native_inspection="Inspect raw_path at native resolution using cell_bounds for each frame; use preview_path for motion and cadence.")
    for field in ("scale_anchors", "equipment_span", "free_arm", "appearance"):
        if field in record["subject"]:
            evidence[field] = record["subject"][field]
    return evidence


def _note(value):
    return isinstance(value, str) and 6 <= len(value.strip()) <= 1200 and any(char.isalnum() for char in value)


def _frame_set(frames, allowed):
    if (not isinstance(frames, list) or not frames or any(type(f) is not int or f not in allowed for f in frames)
            or len(set(frames)) != len(frames)):
        raise WorkflowError("RAW_REVIEW_INVALID")
    return set(frames)


def validate(manifest, attempt, report):
    evidence = context(manifest, attempt)
    if not isinstance(report, dict) or report.get("target_sha256") != evidence["target_sha256"]:
        raise WorkflowError("RAW_REVIEW_STALE")
    decision, checks = report.get("decision"), report.get("checks")
    if (decision not in ("pass", "reject", "needs_cleanup") or not isinstance(checks, dict) or not checks
            or set(checks).difference(evidence["checks"])):
        raise WorkflowError("RAW_REVIEW_INVALID")
    all_frames = set(evidence["frames"])
    defects, obscured, inspected = [], [], {}
    for name, finding in checks.items():
        if (not isinstance(finding, dict) or finding.get("status") not in ("pass", "fail", "obscured")
                or not _note(finding.get("notes"))):
            raise WorkflowError("RAW_REVIEW_INVALID")
        inspected[name] = _frame_set(finding.get("frames"), all_frames)
        if "obscured_frames" in finding:
            if finding["status"] != "obscured":
                raise WorkflowError("RAW_REVIEW_INVALID")
            _frame_set(finding["obscured_frames"], inspected[name])
        if finding["status"] == "fail":
            defects.append("raw_sheet:" + name)
        if finding["status"] == "obscured":
            obscured.append(name)
    if decision == "reject" and defects:
        return sorted(defects)
    if decision == "reject" or defects or set(checks) != set(evidence["checks"]):
        raise WorkflowError("RAW_REVIEW_INVALID")
    if decision == "needs_cleanup":
        reason = report.get("cleanup_reason")
        if not obscured or not _note(reason) or len(reason.strip()) < 16 or len(reason.split()) < 3:
            raise WorkflowError("RAW_REVIEW_INVALID")
    elif obscured:
        raise WorkflowError("RAW_REVIEW_INVALID")
    if "turn_views" in evidence:
        validate_turn_evidence(evidence["turn_views"], report, evidence["frames"])
    for name in ("stable_scale", "facing_framing", "visible_equipment_span", "identity_features", "surface_detail"):
        if name in inspected and inspected[name] != all_frames:
            raise WorkflowError("RAW_REVIEW_INVALID")
    seam = {1, evidence["frame_count"]} if evidence["loop"] else set()
    if seam and not seam.issubset(inspected["loop_seam"]):
        raise WorkflowError("RAW_REVIEW_INVALID")
    for name in ("alternating_support", "weight_transfer", "drive_recovery", "whole_body_recovery", "requested_motion"):
        if name in inspected and name not in obscured and len(inspected[name]) < 2:
            raise WorkflowError("RAW_REVIEW_INVALID")
    if "free_arm_swing" in inspected and "free_arm_swing" not in obscured:
        if not (inspected["alternating_support"] | seam).issubset(inspected["free_arm_swing"]):
            raise WorkflowError("RAW_REVIEW_INVALID")
    return []


def write_receipt(manifest, attempt, report):
    validate(manifest, attempt, report)
    path = folder(manifest, attempt) / "review.json"
    if "raw_review_sha256" in attempt:
        _verified_hash(path, attempt["raw_review_sha256"], "RAW_REVIEW_TAMPERED")
    _publish(path, encoded(report))
    return path


def receipt(manifest, attempt, *, require_cleanup=False):
    path = folder(manifest, attempt) / "review.json"
    if not path.exists():
        if "sheet_preview" in attempt:
            context(manifest, attempt)
        if require_cleanup or attempt.get("raw_review_sha256"):
            raise WorkflowError("RAW_APPROVAL_REQUIRED")
        return None
    try:
        digest = sha_file(path)
        if attempt.get("raw_review_sha256", digest) != digest:
            raise WorkflowError("RAW_REVIEW_TAMPERED")
        report = read_json(path)
    except (OSError, WorkflowError):
        raise WorkflowError("RAW_REVIEW_TAMPERED") from None
    defects = validate(manifest, attempt, report)
    if require_cleanup and report["decision"] not in ("pass", "needs_cleanup"):
        raise WorkflowError("RAW_APPROVAL_REQUIRED")
    return path, digest, defects
