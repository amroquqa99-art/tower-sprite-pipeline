"""Compose a one-play sequence from reviewed local runs without resampling their artwork.

A plan pins each approved artifact set and locates one named source pivot in each
clip's canvas. Coordinates are integers measured from the top-left. An approved
loop can start at its optional one-based entry_frame and wrap once. Timeline
entries identify original clip frames. Seam review numbers refer to positions in
the composed preview. No provider entry point is used.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile

from PIL import GifImagePlugin, Image, ImageDraw

import generic_sprite_workflow as workflow
from native_exports import safe_path
import sheet_images
from sheet_workflow_state import WorkflowError, encoded, read_json, run_lock, scope_sha, sha_file


MAX_SEQUENCE_FRAMES = 300
MAX_SEQUENCE_PIXELS = 256_000_000
SKILL = Path(__file__).resolve().parent.parent


def _sha(payload):
    return hashlib.sha256(payload).hexdigest()


def _hash_string(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def _text(value):
    return isinstance(value, str) and 6 <= len(value.strip()) <= 2000


def _point(value, size):
    # A pivot on the bottom or right edge is a valid image-space registration origin.
    return (isinstance(value, list) and len(value) == 2
            and all(type(n) is int and 0 <= n <= limit for n, limit in zip(value, size)))


def _read_bytes(path, expected):
    p = safe_path(path)
    if not p.is_file() or not 0 < p.stat().st_size <= sheet_images.MAX_INPUT_BYTES:
        raise WorkflowError('CLIP_FILE_INVALID')
    data = p.read_bytes()
    if _sha(data) != expected:
        raise WorkflowError('CLIP_CHANGED')
    return data


def _canonical(image):
    rgba = image.convert('RGBA')
    alpha = rgba.getchannel('A')
    if alpha.getextrema()[0] == 0:
        rgba.paste((0, 0, 0, 0), mask=alpha.point(lambda a: 0 if a else 255))
    return rgba


def _placed(image, canvas, offset):
    rgba = _canonical(image)
    if rgba.size == canvas and offset == [0, 0]:
        return rgba
    result = Image.new('RGBA', canvas)
    result.paste(rgba, tuple(offset))
    return result


def _indexed(rgba):
    """Assign an exact local palette: the union of colors across clips is unrestricted."""
    alpha = rgba.getchannel('A')
    if any(alpha.histogram()[1:255]):
        raise WorkflowError('SEQUENCE_GIF_ALPHA_INVALID')
    colors = rgba.getcolors(maxcolors=256)
    visible = sorted(c for _, c in colors if c[3]) if colors is not None else []
    if colors is None or len(visible) > 255:
        raise WorkflowError('SEQUENCE_GIF_PALETTE_LIMIT')
    indices = {color: i for i, color in enumerate(visible)}
    indices[(0, 0, 0, 0)] = 255
    indexed = Image.new('P', rgba.size, 255)
    bounds = alpha.getbbox()
    if bounds:
        left, top, right, bottom = bounds
        for y in range(top, bottom, 64):
            strip = rgba.crop((left, y, right, min(y + 64, bottom)))
            pixels = strip.get_flattened_data() if hasattr(strip, 'get_flattened_data') else strip.getdata()
            indexed.paste(Image.frombytes('P', strip.size, bytes(map(indices.__getitem__, pixels))), (left, y))
    palette = [channel for color in visible for channel in color[:3]]
    indexed.putpalette(palette + [0] * (768 - len(palette)))
    return indexed


class _PreviewWriter:
    """Write explicit frame descriptors so Pillow cannot coalesce intentional interior holds."""

    def __init__(self):
        self.stream = io.BytesIO()
        self.expected = []
        self.size = None

    def add(self, frame, delay):
        if type(delay) is not int or not 10 <= delay <= 655350 or delay % 10:
            raise WorkflowError('SEQUENCE_DELAY_INVALID')
        if self.size is None:
            self.size = frame.size
        count = len(self.expected) + 1
        if (frame.size != self.size or max(self.size) > 4096 or count > MAX_SEQUENCE_FRAMES
                or frame.width * frame.height * count > MAX_SEQUENCE_PIXELS):
            raise WorkflowError('SEQUENCE_SIZE_LIMIT')
        rgba = _canonical(frame)
        indexed = _indexed(rgba)
        if not self.expected:
            header, _ = GifImagePlugin.getheader(indexed.copy(), info={'background': 255, 'transparency': 255})
            for block in header:
                self.stream.write(block)
        for block in GifImagePlugin.getdata(indexed, duration=delay, disposal=2,
                                             transparency=255, include_color_table=True):
            self.stream.write(block)
        visible_sha = _sha(rgba.tobytes())
        self.expected.append((delay, visible_sha))
        return visible_sha

    def finish(self):
        if not self.expected:
            raise WorkflowError('SEQUENCE_EMPTY')
        self.stream.write(b';')
        result = self.stream.getvalue()
        with Image.open(io.BytesIO(result)) as gif:
            if gif.size != self.size or gif.n_frames != len(self.expected) or 'loop' in gif.info:
                raise WorkflowError('SEQUENCE_GIF_ROUNDTRIP_FAILED')
            for index, (delay, digest) in enumerate(self.expected):
                gif.seek(index)
                if gif.info.get('duration') != delay or _sha(_canonical(gif).tobytes()) != digest:
                    raise WorkflowError('SEQUENCE_GIF_ROUNDTRIP_FAILED')
        return result


def encode_preview(frames, durations):
    if len(frames) != len(durations):
        raise WorkflowError('SEQUENCE_DELAY_INVALID')
    writer = _PreviewWriter()
    for frame, duration in zip(frames, durations):
        writer.add(frame, duration)
    return writer.finish()


def _clip_approval(path, manifest):
    if manifest.get('schema_version') == 3 and manifest.get('mode') == 'whole_sheet':
        return workflow.inspect(path)
    if manifest.get('schema') == 'native_sheet_v1':
        import native_sprite_workflow
        return native_sprite_workflow.inspect(path)
    if manifest.get('schema') == 'native_articulated_workflow_v1':
        import native_articulated_workflow as native
        # This facade's public inspect can revoke exports on corrupt input. Run its identical
        # locked verification read-only so composing a derivative never writes a parent's state.
        with run_lock(path.parent):
            path, current = native._load(path)
            verified = native._verify(path, current, mutate_on_error=False)
            if current['attempts'][-1].get('visual_review'):
                native._sync_reviews(path, current, verified)
            return native._result(path, current)
    raise WorkflowError('CLIP_SCHEMA_UNSUPPORTED')


def _clip_views(request, source_sha):
    end = request['orientation']
    start = request.get('start_orientation', end)
    guide = request.get('view_guides')
    refs = {}
    if guide is not None:
        if (not isinstance(guide, dict) or guide.get('original_sha256') != source_sha
                or not isinstance(guide.get('start'), dict)):
            raise WorkflowError('CLIP_VIEW_GUIDES_CHANGED')
        for role, facing in [('start', start), ('end', end)]:
            if role in guide:
                view = guide[role]
                if (not isinstance(view, dict) or not _hash_string(view.get('sha256'))
                        or view.get('orientation') != facing):
                    raise WorkflowError('CLIP_VIEW_GUIDES_CHANGED')
                refs[role] = {'orientation': facing, 'sha256': view['sha256'], 'support': view['support'],
                              'review_sha256': scope_sha(view['review'])}
    if request['action'] == 'walk_turn':
        if start == end or 'end' not in refs:
            raise WorkflowError('CLIP_TURN_ENDPOINTS_REQUIRED')
    elif start != end:
        raise WorkflowError('CLIP_FACING_INVALID')
    return start, end, refs


def _pin(entry, base, reference):
    if (not isinstance(entry, dict) or set(entry) - {'run_manifest', 'artifact_set_sha256', 'pivot', 'export_directory', 'entry_frame'}
            or not isinstance(entry.get('run_manifest'), str) or not entry['run_manifest'].strip()
            or not _hash_string(entry.get('artifact_set_sha256'))):
        raise WorkflowError('CLIP_REFERENCE_INVALID')
    path = safe_path(base / entry['run_manifest'])
    manifest = read_json(path)
    snapshot = scope_sha(manifest)
    try:
        approval = _clip_approval(path, manifest)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise WorkflowError('CLIP_VERIFICATION_FAILED:' + str(error)) from error
    if approval.get('state') != 'READY_FOR_DELIVERY' or approval.get('delivery_allowed') is not True:
        reason = approval.get('block_reason') or approval.get('state') or 'UNKNOWN'
        raise WorkflowError('CLIP_APPROVAL_REQUIRED:' + reason)
    if approval.get('artifact_set_sha256') != entry['artifact_set_sha256']:
        raise WorkflowError('CLIP_CHANGED')
    request = manifest['request']
    attempt = manifest['attempts'][-1]
    paths = approval['artifact_paths']
    hashes = manifest['artifact_hashes'] if 'artifact_hashes' in manifest else attempt['artifact_hashes']
    source = manifest['source']
    source_data = _read_bytes(source['path'], source['sha256'])
    with Image.open(io.BytesIO(source_data)) as original:
        source_size = original.size
        if original.format != 'PNG' or not _point(reference['source_point'], source_size):
            raise WorkflowError('PIVOT_INVALID')
    canvas = request['canvas']
    if not _point(entry.get('pivot'), canvas):
        raise WorkflowError('PIVOT_INVALID')
    geometry = attempt.get('geometry_summary', {})
    if manifest.get('schema') == 'native_articulated_workflow_v1':
        geometry = {'source_pivot': manifest['source_geometry']['pivot'],
                    'pivot_top_left_px': attempt['visual_review']['geometry']['pivot']}
    if 'pivot_top_left_px' in geometry and geometry['pivot_top_left_px'] != entry['pivot']:
        raise WorkflowError('PIVOT_CONFLICT_WITH_APPROVED_GEOMETRY')
    start, end, views = _clip_views(request, source['sha256'])
    review_hash = (manifest['visual_review']['sha256'] if 'visual_review' in manifest
                   else scope_sha(attempt['visual_review']))
    destination = entry.get('export_directory')
    if destination is not None:
        if not isinstance(destination, str) or not destination.strip():
            raise WorkflowError('CLIP_EXPORT_INVALID')
        destination = safe_path(base / destination)
        # V3 exports have no independent delivery receipt; compare every exported artifact
        # and review to the live approved run. Native exports also have a registration.
        for value in paths.values():
            for artifact in value if isinstance(value, list) else [value]:
                if not (destination / Path(artifact).name).is_file() or _sha_file(destination / Path(artifact).name) != hashes[artifact]:
                    raise WorkflowError('CLIP_EXPORT_CHANGED')
        if _sha_file(destination / 'visual-review.json') != review_hash:
            raise WorkflowError('CLIP_EXPORT_CHANGED')
        if 'schema' in manifest:
            matches = [r for r in manifest.get('exports', []) if r['destination'] == str(destination)]
            if (len(matches) != 1 or matches[0]['status'] != 'EXPORTED'
                    or matches[0]['artifact_set_sha256'] != entry['artifact_set_sha256']
                    or _sha_file(destination / 'delivery.json') != matches[0]['hashes']['delivery.json']):
                raise WorkflowError('CLIP_EXPORT_CHANGED')

    def file_ref(name):
        return {'path': str(destination / Path(name).name) if destination else name, 'sha256': hashes[name]}

    result = {
        'run_manifest': str(path), 'run_id': manifest['run_id'], 'attempt': len(manifest['attempts']),
        'artifact_set_sha256': entry['artifact_set_sha256'], 'visual_review_sha256': review_hash,
        'source': {'path': source['path'], 'sha256': source['sha256']}, 'source_size': list(source_size),
        'action': request['action'], 'start_orientation': start, 'orientation': end, 'view_guides': views,
        'canvas': canvas, 'pivot': entry['pivot'], 'frames': [file_ref(name) for name in paths['frames']],
        'preview': file_ref(paths.get('preview_gif') or paths['preview']),
    }
    if destination:
        result['export_directory'] = str(destination)
    if 'source_pivot' in geometry:
        result['approved_source_pivot'] = geometry['source_pivot']
    if len(result['frames']) != request['frames'] or len(result['frames']) < 2:
        raise WorkflowError('CLIP_FRAME_COUNT_INVALID')
    entry_frame = entry.get('entry_frame', 1)
    if type(entry_frame) is not int or not 1 <= entry_frame <= len(result['frames']):
        raise WorkflowError('CLIP_ENTRY_INVALID')
    if entry_frame > 1:
        if request.get('loop') is not True:
            raise WorkflowError('CLIP_ENTRY_REQUIRES_LOOP')
        # Omit the default so historical sequence and review digests remain valid.
        result['entry_frame'] = entry_frame
    if scope_sha(read_json(path)) != snapshot:
        raise WorkflowError('CLIP_CHANGED')
    return result


def _sha_file(path):
    return sha_file(safe_path(path))


def _connect(clips):
    guided_sources = {c['source']['sha256'] for c in clips if c['view_guides']}
    if len(guided_sources) > 1:
        raise WorkflowError('CHARACTER_MISMATCH')
    original = next(iter(guided_sources), clips[0]['source']['sha256'])
    views = {}
    for index, clip in enumerate(clips, 1):
        for role, view in clip['view_guides'].items():
            views.setdefault((view['orientation'], view['sha256']), (index, role))
    for index, clip in enumerate(clips):
        digest = clip['source']['sha256']
        if digest == original:
            clip['identity_reference'] = {'kind': 'canonical_source', 'sha256': original}
        else:
            # An older, unguided clip can have the exact PNG of a now-reviewed view as its source.
            # The registered view binds those bytes to the original and to this specific facing.
            key = (clip['start_orientation'], digest)
            if clip['view_guides'] or key not in views:
                raise WorkflowError('CHARACTER_MISMATCH')
            owner, role = views[key]
            clip['identity_reference'] = {'kind': 'reviewed_view_snapshot', 'clip': owner, 'role': role, 'sha256': digest}
        if index and clips[index - 1]['orientation'] != clip['start_orientation']:
            raise WorkflowError('FACING_MISMATCH')
    return original


def _plan(path):
    path = safe_path(path)
    data = read_json(path)
    required = {'schema', 'clips', 'pivot_reference'}
    if (not isinstance(data, dict) or not required <= data.keys() <= required | {'center_pivot_x', 'retained_layout'}
            or type(data.get('center_pivot_x', False)) is not bool
            or data['schema'] != 'sprite_sequence_v1' or not isinstance(data['clips'], list)
            or not 2 <= len(data['clips']) <= MAX_SEQUENCE_FRAMES):
        raise WorkflowError('SEQUENCE_PLAN_INVALID')
    reference = data['pivot_reference']
    if (not isinstance(reference, dict) or set(reference) != {'landmark', 'source_point'}
            or not _text(reference['landmark'])):
        raise WorkflowError('PIVOT_INVALID')
    clips = [_pin(entry, path.parent, reference) for entry in data['clips']]
    original = _connect(clips)
    if any(c['source']['sha256'] == original and 'approved_source_pivot' in c
           and c['approved_source_pivot'] != reference['source_point'] for c in clips):
        raise WorkflowError('PIVOT_CONFLICT_WITH_APPROVED_GEOMETRY')
    pivot = [max(clip['pivot'][axis] for clip in clips) for axis in (0, 1)]
    canvas = tuple(pivot[axis] + max(clip['canvas'][axis] - clip['pivot'][axis] for clip in clips)
                   for axis in (0, 1))
    center_pivot_x = data.get('center_pivot_x', False)
    if 'retained_layout' in data:
        layout = data['retained_layout']
        if not isinstance(layout, dict) or set(layout) != {'canvas', 'pivot'}:
            raise WorkflowError('SEQUENCE_LAYOUT_INVALID')
        size, origin = layout['canvas'], layout['pivot']
        if (not isinstance(size, list) or len(size) != 2 or any(type(n) is not int or n <= 0 for n in size)
                or not _point(origin, size) or (center_pivot_x and origin[0] != size[0] // 2)):
            raise WorkflowError('SEQUENCE_LAYOUT_INVALID')
        # The same registration must hold on both sides of the pivot, including in Y.
        if any(origin[i] < pivot[i] or size[i] - origin[i] < canvas[i] - pivot[i] for i in (0, 1)):
            raise WorkflowError('SEQUENCE_LAYOUT_INVALID')
        canvas, pivot = tuple(size), list(origin)
    elif center_pivot_x:
        # Keep both extents and pad the shorter one until pivot X equals width // 2.
        right_extent = canvas[0] - pivot[0]
        pivot[0] = max(pivot[0], right_extent - 1)
        canvas = (pivot[0] + max(right_extent, pivot[0]), canvas[1])
    count = sum(len(clip['frames']) for clip in clips)
    if max(canvas) > 4096 or count > MAX_SEQUENCE_FRAMES or canvas[0] * canvas[1] * count > MAX_SEQUENCE_PIXELS:
        raise WorkflowError('SEQUENCE_SIZE_LIMIT')
    for clip in clips:
        clip['offset'] = [pivot[0] - clip['pivot'][0], pivot[1] - clip['pivot'][1]]
    return clips, reference, canvas, pivot, original, center_pivot_x


def _png_visible_hash(ref, canvas, offset, input_canvas):
    raw = _read_bytes(ref['path'], ref['sha256'])
    with Image.open(io.BytesIO(raw)) as frame:
        if frame.format != 'PNG' or frame.size != tuple(input_canvas):
            raise WorkflowError('CLIP_FRAME_INVALID')
        return _sha(_placed(frame, canvas, offset).tobytes())


def _render(clips, canvas):
    writer = _PreviewWriter()
    timeline, joins = [], []
    for clip_index, clip in enumerate(clips, 1):
        ref = clip['preview']
        with Image.open(io.BytesIO(_read_bytes(ref['path'], ref['sha256']))) as gif:
            # Pillow may treat a linear global palette as L and ignore later local palettes.
            # Reject that decoder mode rather than assigning an unverifiable color identity.
            if (gif.format != 'GIF' or gif.mode == 'L' or gif.size != tuple(clip['canvas'])
                    or gif.n_frames != len(clip['frames'])):
                raise WorkflowError('CLIP_PREVIEW_INVALID')
            first_index = clip.get('entry_frame', 1) - 1
            if first_index and gif.info.get('loop') != 0:
                raise WorkflowError('CLIP_ENTRY_REQUIRES_LOOP')
            frame_count = len(clip['frames'])
            for position in range(frame_count):
                index = (first_index + position) % frame_count
                frame_ref = clip['frames'][index]
                gif.seek(index)
                png_sha = _png_visible_hash(frame_ref, canvas, clip['offset'], clip['canvas'])
                delay = gif.info.get('duration')
                rgba = _placed(gif, canvas, clip['offset'])
                if position == 0 and timeline:
                    duplicate = timeline[-1]['png_visible_sha256'] == png_sha
                    joins.append({'join': clip_index - 1, 'cut_after': len(timeline),
                                  'duplicate_removed': duplicate, 'incoming_frame': index + 1,
                                  'incoming_png_visible_sha256': png_sha,
                                  'incoming_preview_visible_sha256': _sha(rgba.tobytes()), 'incoming_duration_ms': delay})
                    if duplicate:
                        # Keep the outgoing contact and its own delay. No cross-fade or invented pose.
                        continue
                preview_sha = writer.add(rgba, delay)
                timeline.append({'clip': clip_index, 'frame': index + 1, 'duration_ms': delay,
                                 'png_visible_sha256': png_sha, 'preview_visible_sha256': preview_sha})
    for join in joins:
        cut = join['cut_after']
        if cut < 2 or cut + 2 > len(timeline):
            raise WorkflowError('SEAM_NEIGHBORS_REQUIRED')
        join['frames'] = [cut - 1, cut, cut + 1, cut + 2]
    return writer.finish(), timeline, joins


def _join_images(preview, joins):
    images = {}
    with Image.open(io.BytesIO(preview)) as gif:
        for join in joins:
            frames = []
            for number in join['frames']:
                gif.seek(number - 1)
                frames.append(_canonical(gif))
            sheet = sheet_images._contact_image(frames, pixel_art=True)
            cell_width = sheet.width // 4
            draw = ImageDraw.Draw(sheet)
            for ordinal, number in enumerate(join['frames']):
                x, y = ordinal * cell_width, sheet.height - 20
                draw.rectangle((x, y, x + cell_width - 1, sheet.height - 1), fill=(64, 64, 64, 255))
                draw.text((x + 2, y + 3), str(number), fill='white')
            name = f"join-{join['join']:02d}.png"
            value = sheet_images._png_bytes(sheet)
            join['contact_sheet'] = {'file': name, 'sha256': _sha(value)}
            images[name] = value
    return images


def _template(metadata):
    return {'sequence_sha256': metadata['sequence_sha256'], 'decision': None, 'played_at_recorded_timing': False,
            'joins': [{'join': join['join'], 'status': None, 'facing': '', 'contact_transition': '', 'pivot_scale': '', 'equipment': '',
                       'contacts': [{'frame': n, 'support': ''} for n in join['frames']]} for join in metadata['joins']]}


def _candidate(plan, output):
    clips, reference, canvas, pivot, original, center_pivot_x = _plan(plan)
    roots = [SKILL, Path.home() / '.codex/skills', *(Path(c['run_manifest']).parent for c in clips)]
    roots.extend(Path(c['export_directory']) for c in clips if 'export_directory' in c)
    if any(output == p or p in output.parents for p in roots):
        raise WorkflowError('WORKSPACE_NOT_ALLOWED')
    preview, timeline, joins = _render(clips, canvas)
    payloads = _join_images(preview, joins)
    metadata = {'schema': 'sprite_sequence_candidate_v1', 'source_sha256': original,
                'pivot_reference': reference, 'canvas': list(canvas), 'pivot': pivot, 'clips': clips,
                'timeline': timeline, 'joins': joins, 'duration_ms': sum(f['duration_ms'] for f in timeline),
                'loop': False, 'preview_sha256': _sha(preview)}
    if center_pivot_x:
        metadata['center_pivot_x'] = True
    metadata['sequence_sha256'] = scope_sha(metadata)
    payloads['preview.gif'] = preview
    payloads['review-template.json'] = encoded(_template(metadata))
    payloads['sequence.json'] = encoded(metadata)
    return metadata, payloads


def _verify_live(plan, metadata):
    # Rendering a large sequence takes time. Do a fresh read of each approval and its
    # artifacts immediately before publishing, including reviews revoked in the meantime.
    clips, reference, canvas, pivot, original, center_pivot_x = _plan(plan)
    if (clips != metadata['clips'] or reference != metadata['pivot_reference']
            or center_pivot_x != metadata.get('center_pivot_x', False)
            or list(canvas) != metadata['canvas'] or pivot != metadata['pivot'] or original != metadata['source_sha256']):
        raise WorkflowError('CLIP_CHANGED')


def _verify_review(report, metadata):
    if (not isinstance(report, dict) or report.get('sequence_sha256') != metadata['sequence_sha256']
            or report.get('played_at_recorded_timing') is not True or report.get('decision') not in ('pass', 'reject')
            or not isinstance(report.get('joins'), list) or len(report['joins']) != len(metadata['joins'])):
        raise WorkflowError('SEQUENCE_REVIEW_INVALID')
    statuses = []
    for entry, join in zip(report['joins'], metadata['joins']):
        if (not isinstance(entry, dict) or type(entry.get('join')) is not int or entry['join'] != join['join']
                or entry.get('status') not in ('pass', 'reject')
                or not all(_text(entry.get(item)) for item in ('facing', 'contact_transition', 'pivot_scale', 'equipment'))
                or not isinstance(entry.get('contacts'), list) or len(entry['contacts']) != 4):
            raise WorkflowError('SEQUENCE_REVIEW_INVALID')
        for item, number in zip(entry['contacts'], join['frames']):
            if (not isinstance(item, dict) or type(item.get('frame')) is not int
                    or item['frame'] != number or not _text(item.get('support'))):
                raise WorkflowError('SEQUENCE_REVIEW_CONTACT_INVALID')
        statuses.append(entry['status'])
    if ('reject' in statuses) != (report['decision'] == 'reject'):
        raise WorkflowError('SEQUENCE_REVIEW_INVALID')


def _publish(path, payload):
    """Create a complete file exclusively; an interrupted write leaves no partial final file."""
    path = safe_path(path)
    if path.exists():
        if not path.is_file() or path.read_bytes() != payload:
            raise WorkflowError('OUTPUT_CONFLICT')
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.sequence-', delete=False) as temp:
        name = Path(temp.name)
        try:
            temp.write(payload)
            temp.flush()
            os.fsync(temp.fileno())
        except BaseException:
            temp.close()
            name.unlink(missing_ok=True)
            raise
    try:
        if os.name == 'nt':
            os.rename(name, path)  # Windows rename never replaces an existing destination.
        else:
            os.link(name, path)
    except FileExistsError:
        if not path.is_file() or path.read_bytes() != payload:
            raise WorkflowError('OUTPUT_CONFLICT') from None
    finally:
        name.unlink(missing_ok=True)


def _preflight(output, payloads, *, required):
    for name, payload in payloads.items():
        path = safe_path(output / name)
        if path.exists():
            if not path.is_file() or _sha_file(path) != _sha(payload):
                raise WorkflowError('OUTPUT_CONFLICT')
        elif required:
            raise WorkflowError('SEQUENCE_OUTPUT_MISSING')


def _receipt(output, metadata):
    path = safe_path(output / 'seam-review.json')
    receipt = safe_path(output / 'review-receipt.json')
    if not receipt.exists():
        if path.exists():
            _verify_review(read_json(path), metadata)
        return None
    expected = read_json(receipt)
    if (not path.is_file() or not isinstance(expected, dict) or expected.get('sequence_sha256') != metadata['sequence_sha256']
            or expected.get('review_sha256') != _sha_file(path)):
        raise WorkflowError('SEQUENCE_REVIEW_CHANGED')
    report = read_json(path)
    _verify_review(report, metadata)
    return report


def _result(output, metadata):
    approved = _receipt(output, metadata)
    status = ('SEQUENCE_REVIEW_REQUIRED' if approved is None else
              'SEQUENCE_READY_FOR_DELIVERY' if approved['decision'] == 'pass' else 'SEQUENCE_REJECTED')
    return {'state': status, 'delivery_allowed': status == 'SEQUENCE_READY_FOR_DELIVERY', 'human_acceptance': False,
            'sequence_sha256': metadata['sequence_sha256'], 'sequence_manifest': str(output / 'sequence.json'),
            'preview_gif': str(output / 'preview.gif'), 'review_template': str(output / 'review-template.json'),
            'frame_count': len(metadata['timeline']), 'duration_ms': metadata['duration_ms']}


def compose(plan, output):
    output = safe_path(output)
    metadata, payloads = _candidate(plan, output)
    output.mkdir(parents=True, exist_ok=True)
    with run_lock(output):
        _preflight(output, payloads, required=False)
        _receipt(output, metadata)
        _verify_live(plan, metadata)
        for name, payload in payloads.items():
            _publish(output / name, payload)
        return _result(output, metadata)


def inspect(plan, output):
    output = safe_path(output)
    metadata, payloads = _candidate(plan, output)
    _preflight(output, payloads, required=True)
    _verify_live(plan, metadata)
    return _result(output, metadata)


def review(plan, output, report_file):
    output = safe_path(output)
    metadata, payloads = _candidate(plan, output)
    report = read_json(safe_path(report_file))
    _verify_review(report, metadata)
    if not output.is_dir():
        raise WorkflowError('SEQUENCE_OUTPUT_MISSING')
    with run_lock(output):
        _preflight(output, payloads, required=True)
        _receipt(output, metadata)
        record = encoded(report)
        receipt = encoded({'sequence_sha256': metadata['sequence_sha256'], 'review_sha256': _sha(record)})
        files = {'seam-review.json': record, 'review-receipt.json': receipt}
        _preflight(output, files, required=False)
        _verify_live(plan, metadata)
        for name, data in files.items():
            _publish(output / name, data)
        return _result(output, metadata)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('compose', 'inspect', 'review'):
        command = sub.add_parser(name)
        command.add_argument('--plan', required=True)
        command.add_argument('--output', required=True)
        if name == 'review':
            command.add_argument('--report', required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'review':
            result = review(args.plan, args.output, args.report)
        else:
            result = (compose if args.command == 'compose' else inspect)(args.plan, args.output)
    except (OSError, ValueError, TypeError, KeyError, IndexError, Image.DecompressionBombError) as error:
        result = {'state': 'BLOCKED', 'delivery_allowed': False, 'block_reason': getattr(error, 'code', str(error))}
        print(json.dumps(result, ensure_ascii=True))
        return 1
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
