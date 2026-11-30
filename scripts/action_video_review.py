"""Local phase selection and evidence-bound review for profiled action videos."""
from pathlib import Path

from sheet_workflow_state import WorkflowError, encoded, new_or_identical, read_json, scope_sha, sha_file


REQUIRED = "RAW_REVIEW_REQUIRED"
APPROVED = "RAW_APPROVED"
REJECTED = "RAW_REJECTED"


def applies(manifest):
    request = manifest["request"]
    return bool(request.get("motion_profile") and request["route"] == "video" and not manifest.get("derivation"))


def folder(manifest, attempt):
    return Path(manifest["source"]["path"]).parent / f"attempt-{attempt['index']:02d}" / "motion-review"


def options(request, indices=None):
    kwargs = dict(ffmpeg_exe=request["ffmpeg_exe"], frame_count=request["frames"], loop=request["loop"])
    if indices is None:
        kwargs.update(cycle_start_seconds=request["cycle_start_seconds"], cycle_duration_seconds=request["cycle_duration_seconds"])
    else:
        kwargs["frame_indices"] = indices
    return kwargs


def stride_indices(request, preview, contacts):
    """Sample one observed A-B-A stride, excluding its repeated closing contact."""
    if (request["action"] not in ("walk", "run") or not request["loop"]
            or not isinstance(contacts, (list, tuple)) or len(contacts) != 3
            or any(type(index) is not int for index in contacts)):
        raise WorkflowError("STRIDE_CONTACTS_INVALID")
    first, opposite, closing = contacts
    frames = request["frames"]
    if not 0 <= first < opposite < closing < preview["analysis_frame_count"] or closing - first < frames:
        raise WorkflowError("STRIDE_CONTACTS_INVALID")
    if request.get("cycle_start_seconds") is not None:
        fps = preview["analysis_fps"]
        start = round(request["cycle_start_seconds"] * fps)
        stop = start + round(request["cycle_duration_seconds"] * fps)
        if first < start or closing > stop:
            raise WorkflowError("CYCLE_OPTIONS_INVALID")
    first_length, second_length = opposite - first, closing - opposite
    period = closing - first
    minimum_per_half = 2 if frames >= 4 else 1
    if min(first_length, second_length) < minimum_per_half:
        raise WorkflowError("STRIDE_CONTACTS_INVALID")
    nearest = (2 * first_length * frames + period) // (2 * period)
    # Cover the passing/recovery after each load when four phase samples are requested.
    lower = max(minimum_per_half, frames - second_length)
    upper = min(first_length, frames - minimum_per_half)
    first_count = min(upper, max(lower, nearest))
    second_count = frames - first_count
    return ([first + i * first_length // first_count for i in range(first_count)] +
            [opposite + i * second_length // second_count for i in range(second_count)])


def _selection_folder(manifest, attempt, indices):
    return folder(manifest, attempt) / ("suggested" if indices is None else "indices-" + scope_sha(indices))


def _indices_valid(indices, count, length):
    return (isinstance(indices, list) and len(indices) == length and
            all(type(i) is int and 0 <= i < count for i in indices) and indices == sorted(set(indices)))


def prepare(manifest, attempt, raw, indices=None, *, stride_contacts=None):
    import sheet_video

    request = manifest["request"]
    root = folder(manifest, attempt)
    if "raw_preview" not in attempt:
        attempt["raw_preview"] = sheet_video.phase_preview(raw, root / "preview", ffmpeg_exe=request["ffmpeg_exe"])
    preview = attempt["raw_preview"]["preview"]
    if stride_contacts is not None:
        if indices is not None:
            raise WorkflowError("FRAME_INDICES_INVALID")
        indices = stride_indices(request, preview, stride_contacts)
    if indices is None:
        try:
            indices = sheet_video.propose_frame_indices(raw, **options(request))
        except sheet_video.VideoError as error:
            if not error.code.startswith("CYCLE_UNRELIABLE_"):
                raise
            attempt["sample_proposal_issue"] = error.code
            return
    if not _indices_valid(indices, preview["analysis_frame_count"], request["frames"]):
        raise WorkflowError("FRAME_INDICES_INVALID")
    if request["cycle_start_seconds"] is not None:
        start = round(request["cycle_start_seconds"] * preview["analysis_fps"])
        end = start + round(request["cycle_duration_seconds"] * preview["analysis_fps"])
        if indices[0] < start or indices[-1] >= end:
            raise WorkflowError("CYCLE_OPTIONS_INVALID")
    sampled = sheet_video.sample_video(raw, _selection_folder(manifest, attempt, indices), **options(request, indices))
    attempt["raw_candidate"] = dict(indices=indices, selection_sha256=sha_file(sampled["selection_path"]))
    if stride_contacts is not None:
        attempt["raw_candidate"]["stride_contacts"] = list(stride_contacts)
    attempt.pop("sample_proposal_issue", None)


def candidate(manifest, attempt):
    record = attempt.get("raw_candidate")
    if record is None:
        return None, None
    directory = _selection_folder(manifest, attempt, record["indices"])
    selection_file = directory / "selection.json"
    selection = read_json(selection_file)
    if (sha_file(selection_file) != record["selection_sha256"]
            or selection["raw_sha256"] != attempt["jobs"]["primary"]["raw_sha256"]
            or selection["grid_sha256"] != sha_file(directory / "sample-grid.png")
            or (record["indices"] is not None and selection["analysis_frame_indices"] != record["indices"])):
        raise WorkflowError("RAW_SELECTION_TAMPERED")
    if "stride_contacts" in record:
        try:
            expected = stride_indices(manifest["request"], attempt["raw_preview"]["preview"], record["stride_contacts"])
        except WorkflowError:
            raise WorkflowError("RAW_SELECTION_TAMPERED") from None
        if record["indices"] != expected:
            raise WorkflowError("RAW_SELECTION_TAMPERED")
    return directory, selection


def context(manifest, attempt):
    request = manifest["request"]
    profile = request["motion_profile"]
    root = folder(manifest, attempt) / "preview"
    entry = attempt["raw_preview"]
    preview = entry["preview"]
    if (Path(entry["preview_path"]) != root / "phase-preview.json" or read_json(entry["preview_path"]) != preview
            or preview["raw_sha256"] != attempt["jobs"]["primary"]["raw_sha256"]):
        raise WorkflowError("RAW_PREVIEW_TAMPERED")
    pages = []
    for page in preview["pages"]:
        filename = page["file"]
        path = root / filename
        if Path(filename).name != filename or sha_file(path) != page["sha256"]:
            raise WorkflowError("RAW_PREVIEW_TAMPERED")
        pages.append(str(path))
    if not pages or entry["page_paths"] != pages:
        raise WorkflowError("RAW_PREVIEW_TAMPERED")
    directory, selection = candidate(manifest, attempt)
    basis = dict(scope=manifest["authorization_scope_sha256"], attempt=attempt["index"],
                 preview=scope_sha(preview), candidate=attempt.get("raw_candidate"))
    if profile["schema"] == "directional_action_v1":
        basis["motion_profile_sha256"] = scope_sha(profile)
    target = scope_sha(basis)
    evidence = dict(target_sha256=target, raw_path=attempt["jobs"]["primary"]["raw_path"],
                source_path=manifest["source"]["path"], page_paths=pages, frame_count=preview["analysis_frame_count"],
                fps=preview["analysis_fps"], frame_indices=selection["analysis_frame_indices"] if selection else [],
                selection_grid=str(directory / "sample-grid.png") if directory else None,
                proposal_issue=attempt.get("sample_proposal_issue"), phases=[p["id"] for p in profile["phases"]],
                checks=[c["id"] for c in profile["checks"]], scale_anchors=profile["subject"]["scale_anchors"])
    if profile["schema"] == "directional_action_v1":
        evidence["check_descriptions"] = {c["id"]: c["description"] for c in profile["checks"]}
        evidence["phase_descriptions"] = {p["id"]: p["description"] for p in profile["phases"]}
        if profile["action"] == "walk_turn":
            evidence["turn_views"] = turn_views(profile)
    for field in ("free_arm", "equipment_span", "appearance"):
        if field in profile["subject"]:
            evidence[field] = profile["subject"][field]
    if selection and "stride_contacts" in attempt["raw_candidate"]:
        evidence["stride_contacts"] = attempt["raw_candidate"]["stride_contacts"]
    if "edge_contact_hints" in preview:
        evidence["edge_contact_hints"] = preview["edge_contact_hints"]
    return evidence


def _note(text):
    return isinstance(text, str) and 6 <= len(text.strip()) <= 1200


def turn_views(profile):
    return dict(turn_start=profile["start_orientation"], turn_mid=profile["intermediate_orientation"],
                turn_end=profile["orientation"])


def validate_turn_evidence(expected_views, report, selected):
    """Bind the observed orientation and pivot to frames that survive the export."""
    if report.get("turn_views") != expected_views:
        raise WorkflowError("TURN_VIEW_MISMATCH")
    phases = report.get("phases")
    if not isinstance(phases, dict) or set(phases) != set(expected_views):
        raise WorkflowError("RAW_REVIEW_INVALID")
    start, mid, end = (phases[name] for name in ("turn_start", "turn_mid", "turn_end"))
    if (len(selected) < 3 or any(type(i) is not int for i in (start, mid, end))
            or start != selected[0] or end != selected[-1] or mid not in selected[1:-1]):
        raise WorkflowError("TURN_PHASE_NOT_SAMPLED")
    phase_frames = {start, mid, end}
    for name in ("turn_progression", "turn_support", "identity_equipment"):
        observation = report["checks"][name]
        if observation["status"] != "pass" or not phase_frames.issubset(observation["frames"]):
            raise WorkflowError("TURN_PHASE_UNREVIEWED")


def validate(manifest, attempt, report):
    evidence = context(manifest, attempt)
    if not isinstance(report, dict) or report.get("target_sha256") != evidence["target_sha256"]:
        raise WorkflowError("RAW_REVIEW_STALE")
    decision = report.get("decision")
    checks = report.get("checks")
    if decision not in {"pass", "reject"} or not isinstance(checks, dict) or not checks or set(checks) - set(evidence["checks"]):
        raise WorkflowError("RAW_REVIEW_INVALID")
    count = evidence["frame_count"]
    defects = []
    for name, observation in checks.items():
        if (not isinstance(observation, dict) or observation.get("status") not in {"pass", "fail"}
                or not _note(observation.get("notes"))):
            raise WorkflowError("RAW_REVIEW_INVALID")
        indices = observation.get("frames")
        if not isinstance(indices, list) or not indices or not _indices_valid(indices, count, len(indices)):
            raise WorkflowError("RAW_REVIEW_INVALID")
        if observation["status"] == "fail":
            defects.append("raw_motion:" + name)
    if decision == "reject" and defects:
        return sorted(defects)
    if decision != "pass" or defects or set(checks) != set(evidence["checks"]) or not evidence["frame_indices"]:
        raise WorkflowError("RAW_REVIEW_INVALID")
    anchors = report.get("anchors")
    if (not isinstance(anchors, dict) or set(anchors) != set(evidence["scale_anchors"])
            or not all(_note(note) for note in anchors.values())):
        raise WorkflowError("RAW_REVIEW_INVALID")
    phases = report.get("phases")
    if not isinstance(phases, dict) or set(phases) != set(evidence["phases"]):
        raise WorkflowError("RAW_REVIEW_INVALID")
    order = [phases[name] for name in evidence["phases"]]
    if not _indices_valid(order, count, len(order)):
        raise WorkflowError("RAW_REVIEW_INVALID")
    if "turn_views" in evidence:
        validate_turn_evidence(evidence["turn_views"], report, evidence["frame_indices"])
    contacts = evidence.get("stride_contacts")
    if contacts and (order[0] != contacts[0] or order[2] != contacts[1] or order[-1] >= contacts[2]):
        raise WorkflowError("STRIDE_PHASE_MISMATCH")
    selected = set(evidence["frame_indices"])
    if len(selected) >= len(order):
        covered = selected.issuperset(order)
    elif manifest["request"]["action"] == "attack":
        covered = phases["impact"] in selected and bool(selected.intersection([order[0], order[-1]]))
    else:
        covered = selected.issuperset([order[0], order[2]])
    if not covered:
        raise WorkflowError("PHASE_NOT_SAMPLED")
    for name in ("identity_features", "surface_detail"):
        if name in checks and not selected.issubset(checks[name]["frames"]):
            raise WorkflowError("APPEARANCE_FRAMES_UNREVIEWED")
    if "visible_equipment_span" in checks and not selected.issubset(checks["visible_equipment_span"]["frames"]):
        raise WorkflowError("EQUIPMENT_FRAMES_UNREVIEWED")
    if "free_arm_swing" in checks:
        supports_and_seam = {order[0], order[2], min(selected), max(selected)}
        if contacts:
            supports_and_seam.add(contacts[2])
        if not supports_and_seam.issubset(checks["free_arm_swing"]["frames"]):
            raise WorkflowError("FREE_ARM_PHASES_UNREVIEWED")
    return []


def write_receipt(manifest, attempt, report):
    validate(manifest, attempt, report)
    path = folder(manifest, attempt) / "review.json"
    new_or_identical(path, encoded(report))
    return path


def receipt(manifest, attempt, *, require_pass=False):
    path = folder(manifest, attempt) / "review.json"
    if not path.exists():
        if require_pass or attempt.get("raw_review_sha256"):
            raise WorkflowError("RAW_APPROVAL_REQUIRED")
        return None
    digest = sha_file(path)
    if attempt.get("raw_review_sha256", digest) != digest:
        raise WorkflowError("RAW_REVIEW_TAMPERED")
    report = read_json(path)
    defects = validate(manifest, attempt, report)
    if require_pass and defects:
        raise WorkflowError("RAW_APPROVAL_REQUIRED")
    return path, digest, defects
