"""Standalone offline rigid-piece review/export; parent approval is never inherited."""
import argparse
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import io
import json
import math
from pathlib import Path

from PIL import Image, ImageChops

import sheet_images as codec
from sheet_workflow_state import WorkflowError, encoded, new_or_identical, run_lock, scope_sha

CHECKS = {
    'identity', 'scale', 'orientation', 'framing', 'background',
    'motion', 'loop', 'rigid_piece', 'grip', 'edit_scope',
}
ATTESTATIONS = (
    'rigid_piece_consistent', 'grip_preserved',
    'motion_continuity', 'edit_mask_correct',
)


def _fail(code):
    raise WorkflowError(code)


def _sha(payload):
    return hashlib.sha256(payload).hexdigest()


def _text(value):
    return isinstance(value, str) and 10 <= len(value.strip()) <= 4000


def _capture(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or (not 0 < path.stat().st_size <= codec.MAX_INPUT_BYTES):
        _fail('INPUT_FILE_INVALID')
    return path.read_bytes()


def _png(payload):
    with Image.open(io.BytesIO(payload)) as image:
        if image.format != 'PNG' or image.width > 4096 or image.height > 4096 or (image.width * image.height > codec.MAX_PIXELS):
            _fail('PNG_INVALID')
        return image.convert('RGBA')


def _mask(payload, size):
    with Image.open(io.BytesIO(payload)) as image:
        if image.format != 'PNG' or image.mode not in ('1', 'L') or image.size != size:
            _fail('MASK_INVALID')
        return image.convert('L').point(lambda v: 255 if v >= 128 else 0)


def _canonical(image):
    image = image.convert('RGBA').copy()
    image.paste((0, 0, 0, 0), mask=image.getchannel('A').point(lambda v: 255 if v == 0 else 0))
    return image


def _outside_equal(left, right, mask):
    difference = ImageChops.difference(_canonical(left), _canonical(right))
    outside = ImageChops.invert(mask)
    return all((ImageChops.multiply(channel, outside).getbbox() is None for channel in difference.split()))


def _box(value, size):
    if (
        not isinstance(value, list)
        or len(value) != 4
        or any(type(v) is not int for v in value)
        or not 0 <= value[0] < value[2] <= size[0]
        or not 0 <= value[1] < value[3] <= size[1]
    ):
        _fail('BOX_INVALID')
    return tuple(value)


def support_width(image, mask, normal):
    """Metal support max(p dot n)-min(p dot n), over pixel centers at alpha>=128."""
    if (
        not isinstance(normal, list)
        or len(normal) != 2
        or any(type(v) not in (int, float) or not math.isfinite(v) for v in normal)
        or abs(math.hypot(*normal) - 1) > 1e-6
    ):
        _fail('NORMAL_INVALID')
    selected = ImageChops.multiply(mask, image.getchannel('A').point(lambda v: 255 if v >= 128 else 0))
    bounds = selected.getbbox()
    if bounds is None:
        _fail('METAL_MASK_EMPTY')
    raw = selected.tobytes()
    low = math.inf
    high = -math.inf
    for y in range(bounds[1], bounds[3]):
        for x in range(bounds[0], bounds[2]):
            if raw[y * image.width + x]:
                projected = x * normal[0] + y * normal[1]
                low = min(low, projected)
                high = max(high, projected)
    if high <= low:
        _fail('METAL_SUPPORT_INVALID')
    return high - low


def _rounded(width):
    return str(Decimal(str(width)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))


def _rigid_transfer(piece, mapping, canvas):
    if not isinstance(mapping, dict):
        _fail('RIGID_MAP_INVALID')
    linear = mapping.get('linear')
    offset = mapping.get('offset')
    if (
        not isinstance(linear, list) or len(linear) != 2
        or any(not isinstance(row, list) or len(row) != 2 for row in linear)
        or not isinstance(offset, list) or len(offset) != 2
    ):
        _fail('RIGID_MAP_INVALID')
    values = linear[0] + linear[1] + offset
    if any(type(value) not in (int, float) for value in values):
        _fail('RIGID_MAP_INVALID')
    try:
        a, b, c, d, tx, ty = map(float, values)
    except (OverflowError, ValueError):
        _fail('RIGID_MAP_INVALID')
    if not all(math.isfinite(value) for value in (a, b, c, d, tx, ty)):
        _fail('RIGID_MAP_INVALID')
    determinant = a * d - b * c
    if (
        not math.isfinite(determinant)
        or abs(a * a + c * c - 1) > 1e-6
        or abs(b * b + d * d - 1) > 1e-6
        or abs(a * b + c * d) > 1e-6
        or abs(abs(determinant) - 1) > 1e-6
    ):
        _fail('RIGID_MAP_INVALID')
    inverse_a, inverse_b = d / determinant, -b / determinant
    inverse_c, inverse_d = -c / determinant, a / determinant
    # Evidence maps integer pixel centers; Pillow samples in edge coordinates.
    inverse_tx = 0.5 - inverse_a * (tx + 0.5) - inverse_b * (ty + 0.5)
    inverse_ty = 0.5 - inverse_c * (tx + 0.5) - inverse_d * (ty + 0.5)
    try:
        transferred = piece.transform(
            canvas,
            Image.Transform.AFFINE,
            (inverse_a, inverse_b, inverse_tx, inverse_c, inverse_d, inverse_ty),
            resample=Image.Resampling.BICUBIC,
            fillcolor=(0, 0, 0, 0),
        )
    except (ValueError, OverflowError):
        _fail('RIGID_MAP_INVALID')
    return transferred.getchannel('A').point(lambda value: 255 if value >= 128 else 0), determinant


def _gif(payload, size, loop, frame_count, frame_ms):
    frames = []
    with Image.open(io.BytesIO(payload)) as image:
        if image.format != 'GIF' or image.mode == 'L':
            _fail('GIF_DECODER_UNSUPPORTED')
        if (
            image.size != size
            or image.n_frames != frame_count
            or (image.info.get('loop') != 0 if loop else 'loop' in image.info)
        ):
            _fail('GIF_CONTRACT_MISMATCH')
        for i in range(frame_count):
            image.seek(i)
            if image.info.get('duration') != frame_ms:
                _fail('GIF_CONTRACT_MISMATCH')
            frame = image.convert('RGBA')
            if any(frame.getchannel('A').histogram()[1:255]):
                _fail('GIF_ALPHA_INVALID')
            frames.append(frame)
    return frames


def _verify_inputs(evidence_path):
    evidence_path = Path(evidence_path).resolve()
    raw = _capture(evidence_path)
    data = json.loads(raw)
    if (
        not isinstance(data, dict)
        or data.get('schema') != 'local_rigid_edit_candidate_v1'
        or type(data.get('frame_ms')) is not int
        or not 20 <= data['frame_ms'] <= 1000
        or data['frame_ms'] % 10
        or type(data.get('loop')) is not bool
        or not isinstance(data.get('frames'), list)
    ):
        _fail('EVIDENCE_INVALID')
    frame_count = data.get('frame_count', len(data['frames']))
    if type(frame_count) is not int or not 2 <= frame_count <= 16 or frame_count != len(data['frames']):
        _fail('EVIDENCE_INVALID')
    frame_ms = data['frame_ms']
    payloads = {'evidence.json': raw}
    input_paths = {evidence_path}

    def checked(value, name):
        if not isinstance(value, dict) or not isinstance(value.get('path'), str) or (not isinstance(value.get('sha256'), str)):
            _fail('EVIDENCE_INVALID')
        path = Path(value['path'])
        if not path.is_absolute():
            path = evidence_path.parent / path
        payload = _capture(path)
        if _sha(payload) != value['sha256']:
            _fail('INPUT_HASH_MISMATCH')
        payloads[name] = payload
        input_paths.add(path.resolve())
        return payload
    parent_context = json.loads(checked(data['parent_context'], 'provenance/parent-context.json'))
    if not isinstance(parent_context, dict):
        _fail('EVIDENCE_INVALID')
    first = _png(checked(data['frames'][0]['parent_png'], 'provenance/parent-01.png'))
    size = first.size
    if math.prod(size) * frame_count > codec.MAX_PIXELS:
        _fail('PIXEL_LIMIT')
    parent_gif = _gif(checked(data['parent_gif'], 'provenance/parent.gif'), size, data['loop'], frame_count, frame_ms)
    candidate_gif = _gif(checked(data['candidate_gif'], 'candidate.gif'), size, data['loop'], frame_count, frame_ms)
    reference = data['reference']
    source = _png(checked(reference['source'], 'provenance/reference-source.png'))
    source_box = _box(reference['source_box'], source.size)
    crop = source.crop(source_box)
    reference_mask_bytes = checked(reference['metal_mask_png'], 'provenance/reference-metal-mask.png')
    with Image.open(io.BytesIO(reference_mask_bytes)) as opened:
        mask_size = opened.size
    reference_mask = _mask(reference_mask_bytes, mask_size)
    if mask_size == source.size:
        reference_mask = reference_mask.crop(source_box)
    elif mask_size != crop.size:
        _fail('MASK_INVALID')
    piece = None
    if reference.get('piece_png'):
        piece = _png(checked(reference['piece_png'], 'provenance/reference-piece.png'))
        if piece.size != crop.size or not _outside_equal(piece, crop, ImageChops.invert(reference_mask)):
            _fail('REFERENCE_PIECE_MISMATCH')
    rigid_mode = piece is not None and any(
        isinstance(row, dict) and 'rigid_map' in row for row in data['frames']
    )
    if rigid_mode:
        original_metal = ImageChops.multiply(
            reference_mask, crop.getchannel('A').point(lambda value: 255 if value >= 128 else 0)
        )
        isolated_metal = piece.getchannel('A').point(lambda value: 255 if value >= 128 else 0)
        if ImageChops.difference(original_metal, isolated_metal).getbbox():
            _fail('REFERENCE_PIECE_MASK_MISMATCH')
    reference_width = support_width(crop, reference_mask, reference['normal'])
    target = _rounded(reference_width)
    findings = []
    head_states = set()
    handedness = None
    for i, row in enumerate(data['frames']):
        if not isinstance(row, dict) or type(row.get('frame')) is not int or row['frame'] != i + 1:
            _fail('FRAME_ORDER_INVALID')
        parent = _png(checked(row['parent_png'], f'provenance/parent-{i + 1:02d}.png'))
        corrected = _png(checked(row['corrected_png'], f'frames/frame-{i + 1:02d}.png'))
        if parent.size != size or corrected.size != size:
            _fail('MIXED_CANVAS')
        mask = _mask(checked(row['mask_png'], f'provenance/intervention-{i + 1:02d}.png'), size)
        if not mask.getbbox() or mask.getextrema() == (255, 255):
            _fail('INTERVENTION_MASK_INVALID')
        if not _outside_equal(parent, corrected, mask):
            _fail('PNG_EDIT_OUTSIDE_MASK')
        gif = candidate_gif[i]
        if not _outside_equal(parent_gif[i], gif, mask):
            _fail('GIF_EDIT_OUTSIDE_MASK')
        expected_alpha = corrected.getchannel('A').point(lambda v: 255 if v >= 128 else 0)
        if ImageChops.difference(gif.getchannel('A'), expected_alpha).getbbox():
            _fail('GIF_PNG_ALPHA_MISMATCH')
        visible_edit = ImageChops.multiply(mask, expected_alpha)
        rgb_difference = ImageChops.difference(corrected.convert('RGB'), gif.convert('RGB'))
        if any(ImageChops.multiply(channel, visible_edit).getbbox() for channel in rgb_difference.split()):
            _fail('GIF_PNG_EDIT_RGB_MISMATCH')
        head = _mask(checked(row['head_mask_png'], f'provenance/head-{i + 1:02d}.png'), size)
        roi = _box(row['head_roi'], size)
        colors = row['head_colors']
        if (
            not isinstance(colors, list)
            or not 1 <= len(colors) <= 256
            or any(
                not isinstance(color, list)
                or len(color) != 3
                or any(type(v) is not int or not 0 <= v <= 255 for v in color)
                for color in colors
            )
            or len({tuple(color) for color in colors}) != len(colors)
        ):
            _fail('HEAD_COLORS_INVALID')
        palette = {bytes(c) for c in colors}
        region = gif.crop(roi)
        pixels = region.tobytes()
        underlay_pixels = None
        if 'underlay_png' in row:
            underlay = _png(checked(row['underlay_png'], f'provenance/underlay-{i + 1:02d}.png'))
            if underlay.size != region.size:
                _fail('UNDERLAY_INVALID')
            underlay_pixels = underlay.tobytes()
        selected = bytearray(region.width * region.height)
        for j in range(len(selected)):
            offset = j * 4
            differs_from_underlay = (
                underlay_pixels is None
                or pixels[offset:offset + 4] != underlay_pixels[offset:offset + 4]
            )
            if pixels[offset + 3] and pixels[offset:offset + 3] in palette and differs_from_underlay:
                selected[j] = 255
        actual_head = Image.new('L', size)
        actual_head.paste(Image.frombytes('L', region.size, bytes(selected)), roi[:2])
        if ImageChops.difference(actual_head, head).getbbox():
            _fail('HEAD_MASK_GIF_MISMATCH')
        if rigid_mode:
            if 'rigid_map' not in row:
                _fail('RIGID_MAP_REQUIRED')
            transferred_mask, determinant = _rigid_transfer(piece, row['rigid_map'], size)
            sign = 1 if determinant > 0 else -1
            if handedness is not None and sign != handedness:
                _fail('RIGID_HANDEDNESS_MISMATCH')
            handedness = sign
            if ImageChops.difference(transferred_mask, head).getbbox():
                _fail('RIGID_MASK_MISMATCH')
        width = support_width(gif, actual_head, row['normal'])
        if _rounded(width) != target:
            _fail('RIGID_SUPPORT_MISMATCH')
        visible_head = Image.new('RGBA', size)
        visible_head.paste(gif, mask=actual_head)
        head_states.add(_sha(visible_head.tobytes()))
        findings.append({
            'frame': i + 1,
            'support_px': width,
            'support_rounded': _rounded(width),
            'intervention_pixels': sum(mask.histogram()[128:]),
            'head_pixels': sum(actual_head.histogram()[128:]),
        })
    if len(head_states) < 2:
        _fail('HEAD_MOTION_MISSING')
    hashes = {name: _sha(payload) for name, payload in payloads.items()}
    result = {
        'schema': 'local_rigid_edit_validation_v1',
        'state': 'LOCAL_EDIT_REVIEW_REQUIRED',
        'delivery_allowed': False,
        'parent_approval_inherited': False,
        'parent_state_observed': parent_context.get('state'),
        'human_acceptance': False,
        'evidence_sha256': _sha(raw),
        'artifact_set_sha256': scope_sha({'evidence_sha256': _sha(raw), 'inputs': hashes}),
        'reference_support_px': reference_width,
        'reference_support_rounded': target,
        'rigid_geometry_verified': rigid_mode,
        'frames': findings,
        'input_sha256': hashes,
        'frame_ms': frame_ms,
        'frame_count': frame_count,
        'loop': data['loop'],
        'block_reason': None,
    }
    return (result, payloads, input_paths)


def _review(result, payload):
    report = json.loads(payload)
    if not isinstance(report, dict) or report.get('schema') != 'local_rigid_edit_review_v1':
        _fail('LOCAL_REVIEW_INVALID')
    if any((report.get(k) != result[k] for k in ('evidence_sha256', 'artifact_set_sha256'))):
        _fail('REVIEW_STALE')
    checks = report.get('checks')
    decision = report.get('decision')
    if decision not in ('pass', 'reject') or not isinstance(checks, dict) or set(checks) != CHECKS:
        _fail('LOCAL_REVIEW_INVALID')
    for check in checks.values():
        if not isinstance(check, dict) or check.get('status') not in ('pass', 'fail') or (not _text(check.get('notes'))):
            _fail('LOCAL_REVIEW_INVALID')
    failed = any((c['status'] == 'fail' for c in checks.values()))
    if decision == 'pass' and failed or (decision == 'reject' and (not failed)) or (not _text(report.get('reference_notes'))):
        _fail('LOCAL_REVIEW_INVALID')
    frames = report.get('frame_findings')
    if not isinstance(frames, list) or len(frames) != result['frame_count']:
        _fail('LOCAL_REVIEW_INVALID')
    seen = set()
    for item in frames:
        if (
            not isinstance(item, dict)
            or type(item.get('frame')) is not int
            or not 1 <= item['frame'] <= result['frame_count']
            or item['frame'] in seen
            or not _text(item.get('notes'))
            or any(
                type(item.get(key)) is not bool or (decision == 'pass' and item[key] is not True)
                for key in ATTESTATIONS
            )
        ):
            _fail('LOCAL_REVIEW_INVALID')
        seen.add(item['frame'])
    result.update(
        state='LOCAL_EDIT_READY_FOR_DELIVERY' if decision == 'pass' else 'LOCAL_EDIT_REJECTED',
        delivery_allowed=decision == 'pass',
        review_sha256=_sha(payload),
    )


def _validate(evidence_path, review_path=None):
    result, payloads, inputs = _verify_inputs(evidence_path)
    if review_path is not None:
        review = _capture(review_path)
        _review(result, review)
        payloads['visual-review.json'] = review
        inputs.add(Path(review_path).resolve())
    return (result, payloads, inputs)


def _blocked(error):
    return {
        'schema': 'local_rigid_edit_validation_v1',
        'state': 'BLOCKED',
        'delivery_allowed': False,
        'parent_approval_inherited': False,
        'block_reason': getattr(error, 'code', 'LOCAL_EDIT_INVALID'),
    }


def verify_candidate(evidence_path, review_path=None):
    try:
        return _validate(evidence_path, review_path)[0]
    except (OSError, ValueError, KeyError, TypeError, IndexError, Image.DecompressionBombError) as error:
        return _blocked(error)


def export_candidate(evidence_path, review_path, output_dir):
    try:
        result, payloads, inputs = _validate(evidence_path, review_path)
        if not result['delivery_allowed']:
            _fail(result['state'])
        output = Path(output_dir).resolve()
        skill = Path(__file__).resolve().parent.parent
        if output == skill or skill in output.parents:
            _fail('WORKSPACE_NOT_ALLOWED')
        payloads['validation.json'] = encoded(result)

        def preflight():
            if output.exists() and (not output.is_dir()):
                _fail('OUTPUT_CONFLICT')
            for name, payload in payloads.items():
                directory = output
                for part in Path(name).parts[:-1]:
                    directory = directory / part
                    if directory.is_symlink() or (directory.exists() and (not directory.is_dir())):
                        _fail('OUTPUT_CONFLICT')
                target = output / name
                if target.resolve() in inputs:
                    _fail('OUTPUT_OVERLAPS_INPUT')
                if target.is_symlink() or (target.exists() and (not target.is_file() or target.read_bytes() != payload)):
                    _fail('OUTPUT_CONFLICT')
        preflight()
        output.mkdir(parents=True, exist_ok=True)
        with run_lock(output):
            preflight()
            for name, payload in payloads.items():
                target = output / name
                target.parent.mkdir(parents=True, exist_ok=True)
                new_or_identical(target, payload)
            if any(((output / name).read_bytes() != payload for name, payload in payloads.items())):
                _fail('OUTPUT_CONFLICT')
        return {
            **result,
            'export_directory': str(output),
            'delivery_gif': str(output / 'candidate.gif'),
            'validation_path': str(output / 'validation.json'),
        }
    except (OSError, ValueError, KeyError, TypeError, IndexError, Image.DecompressionBombError) as error:
        return _blocked(error)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('verify', 'export'):
        command = sub.add_parser(name)
        command.add_argument('--evidence', required=True)
        command.add_argument('--review', required=name == 'export')
        if name == 'export':
            command.add_argument('--output-dir', required=True)
    args = parser.parse_args(argv)
    if args.command == 'verify':
        result = verify_candidate(args.evidence, args.review)
    else:
        result = export_candidate(args.evidence, args.review, args.output_dir)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['state'] != 'BLOCKED' else 2

if __name__ == '__main__':
    raise SystemExit(main())
