"""Bounded H3 source preparation and video-to-grid technical sampling."""
import io
import math
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import tempfile
from PIL import Image, ImageChops, ImageDraw, ImageStat
from sheet_workflow_state import WorkflowError, sha_file, new_or_identical, encoded, read_json

class VideoError(WorkflowError):pass

_FPS = 24
_ANALYSIS_LIMIT = 30 * _FPS
_PHASE_TIMELINE = f'setpts=PTS-STARTPTS,fps={_FPS}'
_PREVIEW_TILE = 160
_PREVIEW_LABEL_HEIGHT = 22
_PREVIEW_COLUMNS = 6
_FRAMES_PER_PAGE = 24
_PREVIEW_PAD = (35, 35, 40)
_PAD_MASK = [0 if value <= 6 else 255 for value in range(256)] * 3
_MAX_EDGE_RANGES = 32

def resolve_ffmpeg(explicit=None):
    candidate=explicit or os.environ.get('TOWER_SPRITE_FFMPEG_EXE') or shutil.which('ffmpeg')
    if not candidate:
        roots=[Path.home()/'.codex/work/tower-sprite-pipeline',Path.home()/'.cache/codex-runtimes']
        for root in roots:
            matches=sorted(root.glob('*/runtimes/video-analysis-*/imageio_ffmpeg/binaries/ffmpeg*')) if root.exists() else []
            if matches:candidate=str(matches[-1]);break
    if not candidate:raise VideoError('RUNTIME_REQUIRED')
    p=Path(candidate).expanduser().resolve()
    if not p.is_file():raise VideoError('RUNTIME_REQUIRED')
    try:r=subprocess.run([str(p),'-version'],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (OSError,subprocess.TimeoutExpired):raise VideoError('RUNTIME_REQUIRED') from None
    if r.returncode or len(r.stdout)>65536 or not r.stdout.startswith(b'ffmpeg version'):raise VideoError('RUNTIME_REQUIRED')
    return str(p)

def png_bytes(image):
    b=io.BytesIO();image.save(b,format='PNG');return b.getvalue()

def prepare_source(source, output_path, *, pixel_art=True):
    source=Path(source);dest=Path(output_path)
    with Image.open(source) as opened:im=opened.convert('RGBA')
    scale=min(1024/im.width,1024/im.height);size=(max(1,round(im.width*scale)),max(1,round(im.height*scale)))
    im=im.resize(size,Image.Resampling.NEAREST if pixel_art else Image.Resampling.LANCZOS)
    out=Image.new('RGB',(1024,1024),(110,110,110));offset=((1024-size[0])//2,(1024-size[1])//2);out.paste(im,offset,im.getchannel('A'));new_or_identical(dest,png_bytes(out))
    return {'path':str(dest),'sha256':sha_file(dest),'original_sha256':sha_file(source),'transform':{'scale':scale,'size':list(size),'offset':list(offset),'canvas':[1024,1024],'background_rgb':[110,110,110]}}

def _ffmpeg(exe,args,maximum,timeout=45):
    try:r=subprocess.run([exe,'-nostdin','-v','error',*args],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (OSError,subprocess.TimeoutExpired):raise VideoError('VIDEO_DECODE_FAILED') from None
    if r.returncode or len(r.stdout)>maximum or len(r.stderr)>65536:raise VideoError('VIDEO_DECODE_FAILED')
    return r.stdout

def _video_path(raw_path):
    raw = Path(raw_path)
    if not raw.is_file() or not 0 < raw.stat().st_size <= 100 * 1024 * 1024:
        raise VideoError('VIDEO_INVALID')
    return raw


def _rgb_distance(left, right):
    return max(abs(left[0] - right[0]), abs(left[1] - right[1]), abs(left[2] - right[2]))


def _corner_background(frame):
    width, height = frame.size
    if min(width, height) < 20:
        return None
    pixels = frame.load()
    corners = [[pixels[x + dx * i, y + dy * j] for i in (1, 3, 5) for j in (1, 3, 5)]
               for x, y, dx, dy in ((0, 0, 1, 1), (width - 1, 0, -1, 1),
                                      (0, height - 1, 1, -1), (width - 1, height - 1, -1, -1))]
    background = tuple(int(median(pixel[channel] for corner in corners for pixel in corner)) for channel in range(3))
    if any(sum(_rgb_distance(pixel, background) <= 12 for pixel in corner) < 8 for corner in corners):
        return None
    return background


def _shadow_tone(pixel, background, near_floor):
    # A darker version of the same background hue is ambiguous, especially near the floor.
    level, base = sum(pixel), sum(background)
    if level >= base or (not near_floor and 3 * level < base):
        return False
    return all(abs(actual * base - original * level) <= 12 * base for actual, original in zip(pixel, background))


def _edge_contacts(frame):
    background = _corner_background(frame)
    if background is None:
        return []
    if _rgb_distance(background, _PREVIEW_PAD) <= 12:
        # Only remove symmetric, full-width or full-height preview bars with distinct source corners.
        diff = ImageChops.difference(frame, Image.new('RGB', frame.size, _PREVIEW_PAD))
        box = diff.point(_PAD_MASK).getbbox()
        if box is None:
            return []
        left, top, right, bottom = box
        w, h = frame.size
        bars = ((left == 0 and right == w and top > 0 and bottom < h and abs(top - (h - bottom)) <= 2)
                or (top == 0 and bottom == h and left > 0 and right < w and abs(left - (w - right)) <= 2))
        if not bars:
            return []
        frame = frame.crop(box)
        background = _corner_background(frame)
        if background is None or _rgb_distance(background, _PREVIEW_PAD) <= 12:
            return []
    width, height = frame.size
    pixels = frame.load()
    # Four matching corners alone can surround a textured scene. Check the field and its perimeter.
    xs = [(2 * i + 1) * width // 16 for i in range(8)]
    ys = [(2 * i + 1) * height // 16 for i in range(8)]
    if sum(_rgb_distance(pixels[x, y], background) <= 16 for x in xs for y in ys) < 28:
        return []
    rim = [pixels[x, y] for x in (0, width - 1) for y in ys] + [pixels[x, y] for y in (0, height - 1) for x in xs]
    if sum(_rgb_distance(pixel, background) <= 16 for pixel in rim) < 24:
        return []

    found = []
    rows, columns = range(3, height - 3), range(3, width - 3)
    edges = (('left', 1, 0, ((0, y) for y in rows)),
             ('right', -1, 0, ((width - 1, y) for y in rows)),
             ('top', 0, 1, ((x, 0) for x in columns)),
             ('bottom', 0, -1, ((x, height - 1) for x in columns)))
    for edge, inward_x, inward_y, coordinates in edges:
        run = strong = 0
        material = False
        for x, y in coordinates:
            outer = pixels[x, y]
            contrast = _rgb_distance(outer, background)
            if contrast >= 18:
                middle = pixels[x + inward_x, y + inward_y]
                inner = pixels[x + 2 * inward_x, y + 2 * inward_y]
                supported = min(_rgb_distance(middle, background), _rgb_distance(inner, background)) >= 30
                if supported and inward_x and sum(_rgb_distance(pixels[column, y], outer) <= 14 for column in xs) >= 6:
                    supported = False  # flat horizontal background band seen on both sides
                if supported:
                    run += 1
                    strong += contrast >= 38
                    near_floor = y >= 3 * height // 4
                    material = material or any(not _shadow_tone(pixel, background, near_floor) for pixel in (outer, middle, inner))
                    if run >= 3 and strong >= 2 and material:
                        found.append(edge)
                        break
                    continue
            run = strong = 0
            material = False
    return found


def _preview_page(pixels, output_dir, first, stop, contacts):
    tile = _PREVIEW_TILE
    cell_height = tile + _PREVIEW_LABEL_HEIGHT
    rows = math.ceil((stop - first) / _PREVIEW_COLUMNS)
    sheet = Image.new('RGB', (_PREVIEW_COLUMNS * tile, rows * cell_height), _PREVIEW_PAD)
    draw = ImageDraw.Draw(sheet)
    for index in range(first, stop):
        row, column = divmod(index - first, _PREVIEW_COLUMNS)
        x, y = column * tile, row * cell_height
        frame = Image.frombytes('RGB', (tile, tile), pixels.read(tile * tile * 3))
        if contacts is not None:
            for edge in _edge_contacts(frame):
                intervals = contacts.setdefault(edge, [])
                if intervals and intervals[-1]['last_frame_index'] == index - 1:
                    intervals[-1]['last_frame_index'] = index
                else:
                    intervals.append(dict(edge=edge, first_frame_index=index, last_frame_index=index))
        sheet.paste(frame, (x, y))
        draw.text((x + 5, y + tile + 3), f'#{index:03d}    {index / _FPS:.3f} s', fill='white')
    path = output_dir / f'phase-{first // _FRAMES_PER_PAGE + 1:02d}.png'
    new_or_identical(path, png_bytes(sheet))
    return {'file': path.name, 'first_frame_index': first, 'last_frame_index': stop - 1,
            'sha256': sha_file(path)}


def phase_preview(raw_path, output_dir, *, ffmpeg_exe):
    """Render chronological 24 fps indices and times relative to the first visible frame."""
    exe = resolve_ffmpeg(ffmpeg_exe)
    raw = _video_path(raw_path)
    digest = sha_file(raw)
    out = Path(output_dir)
    path = out / 'phase-preview.json'
    existing = None
    if path.exists() or path.is_symlink():
        try:
            existing = read_json(path)
        except WorkflowError:
            raise VideoError('OUTPUT_CONFLICT') from None
        if not isinstance(existing, dict) or existing.get('raw_sha256') != digest:
            raise VideoError('OUTPUT_CONFLICT')
    # Replaying a sealed preview must reproduce its original schema and review hash.
    contacts = {} if existing is None or 'edge_contact_hints' in existing else None
    tile = _PREVIEW_TILE
    unit = tile * tile * 3
    filters = (f'{_PHASE_TIMELINE},scale={tile}:{tile}:force_original_aspect_ratio=decrease,'
               f'pad={tile}:{tile}:(ow-iw)/2:(oh-ih)/2:color=0x{bytes(_PREVIEW_PAD).hex()}')
    # One lookahead frame distinguishes a true 30-second end from a bounded preview.
    # Fixed output geometry and frame limit bound the scratch file. Read one tile at a time.
    with tempfile.TemporaryDirectory(prefix='tower-phase-') as temp:
        pixel_path = Path(temp) / 'thumbnails.rgb'
        _ffmpeg(exe, ['-i', str(raw), '-an', '-vf', filters, '-frames:v', str(_ANALYSIS_LIMIT + 1),
                      '-f', 'rawvideo', '-pix_fmt', 'rgb24', str(pixel_path)], 0)
        decoded, remainder = divmod(pixel_path.stat().st_size, unit)
        if remainder or not 1 <= decoded <= _ANALYSIS_LIMIT + 1:
            raise VideoError('VIDEO_ANALYSIS_INVALID')
        if sha_file(raw) != digest:
            raise VideoError('VIDEO_INVALID')
        count = min(decoded, _ANALYSIS_LIMIT)
        out.mkdir(parents=True, exist_ok=True)
        with pixel_path.open('rb') as pixels:
            pages = [_preview_page(pixels, out, first, min(first + _FRAMES_PER_PAGE, count), contacts)
                     for first in range(0, count, _FRAMES_PER_PAGE)]
    preview = {'schema_version': 1, 'raw_sha256': digest, 'analysis_fps': _FPS,
               'analysis_frame_count': count, 'analysis_truncated': decoded > count,
               'time_origin': 'first_video_frame',
               'frames_per_page': _FRAMES_PER_PAGE, 'columns': _PREVIEW_COLUMNS, 'pages': pages}
    if contacts:
        ranges = sorted((interval for side in contacts.values() for interval in side),
                        key=lambda interval: (interval['first_frame_index'], interval['edge']))
        hints = dict(ranges=ranges[:_MAX_EDGE_RANGES],
                     limitation='Diagnostic only. Inspect the raw frames for possible silhouette contact. '
                                'Approval, rejection and paid cleanup require the explicit visual review.')
        if len(ranges) > _MAX_EDGE_RANGES:
            hints['additional_range_count'] = len(ranges) - _MAX_EDGE_RANGES
        preview['edge_contact_hints'] = hints
    new_or_identical(path, encoded(preview))
    return {'preview_path': str(path), 'page_paths': [str(out / page['file']) for page in pages],
            'preview': preview}


def _rgb_frame(source):
    try:
        with Image.open(source) as image:
            if image.width > 960 or image.height > 960:
                raise VideoError('VIDEO_FRAME_INVALID')
            return image.convert('RGB')
    except (OSError, ValueError):
        raise VideoError('VIDEO_FRAME_INVALID') from None


def _indexed_frames(exe, raw, indices):
    # An input timestamp seek can return a different source frame on 12 fps or VFR clips.
    # Select after the same fps filter used by the preview, preserving the observed pixels.
    selected = '+'.join(f'eq(n,{index})' for index in indices)
    filters = (f"{_PHASE_TIMELINE},trim=end_frame={_ANALYSIS_LIMIT},select='{selected}',"
               'scale=960:960:force_original_aspect_ratio=decrease')
    with tempfile.TemporaryDirectory(prefix='tower-selected-') as temp:
        pattern = str(Path(temp) / 'selected-%02d.png')
        _ffmpeg(exe, ['-i', str(raw), '-an', '-vf', filters, '-vsync', '0',
                      '-frames:v', str(len(indices)), '-c:v', 'png', pattern], 0)
        return [_rgb_frame(Path(temp) / f'selected-{ordinal:02d}.png')
                for ordinal in range(1, len(indices) + 1)]


def _loop_period(data, count):
    unit = 96 * 96 * 3
    small = []
    for offset in range(0, len(data), unit):
        image = Image.frombytes('RGB', (96, 96), data[offset:offset + unit])
        small.append(image.crop((10, 38, 86, 91)).resize((32, 32), Image.Resampling.BILINEAR))

    def distance(a, b):
        return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3

    motion = sum(distance(a, b) for a, b in zip(small, small[1:])) / (count - 1)
    if motion < .1:
        raise VideoError('CYCLE_UNRELIABLE_ZERO_MOTION')
    candidates = []
    for lag in range(18, min(60, count // 2) + 1):
        pairs = [distance(small[i], small[i + lag]) for i in range(8, count - lag - 6)]
        if pairs:
            candidates.append({'period_frames': lag, 'mean_absolute_difference': sum(pairs) / len(pairs)})
    if not candidates:
        raise VideoError('CYCLE_UNRELIABLE_TOO_SHORT')
    candidates.sort(key=lambda c: (c['mean_absolute_difference'], c['period_frames']))
    best = candidates[0]
    median = sorted(c['mean_absolute_difference'] for c in candidates)[len(candidates) // 2]
    if median < .1 or best['mean_absolute_difference'] > median * .8:
        raise VideoError('CYCLE_UNRELIABLE_FLAT_SCORES')
    return best['period_frames'], candidates


def _frame_selection(raw, exe, frame_count, loop, cycle_start_seconds, cycle_duration_seconds, *,
                     phase_grid, frame_indices=None):
    if not isinstance(frame_count, int) or isinstance(frame_count, bool) or not 2 <= frame_count <= 16:
        raise VideoError('INPUT_INVALID')
    if (cycle_start_seconds is None) != (cycle_duration_seconds is None):
        raise VideoError('CYCLE_OPTIONS_INVALID')
    if frame_indices is not None:
        if cycle_start_seconds is not None:
            raise VideoError('CYCLE_OPTIONS_INVALID')
        if (not isinstance(frame_indices, list) or len(frame_indices) != frame_count
                or any(type(index) is not int or index < 0 for index in frame_indices)
                or any(a >= b for a, b in zip(frame_indices, frame_indices[1:]))):
            raise VideoError('FRAME_INDICES_INVALID')
    measure_loop = loop and cycle_start_seconds is None and frame_indices is None
    side = 96 if measure_loop or not phase_grid else 1
    unit = side * side * 3
    timeline = _PHASE_TIMELINE if phase_grid else 'fps=24'
    data = _ffmpeg(exe, ['-i', str(raw), '-t', '30', '-an', '-vf', f'{timeline},scale={side}:{side}',
                         '-frames:v', str(_ANALYSIS_LIMIT + 1), '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1'],
                   (_ANALYSIS_LIMIT + 1) * unit)
    count, remainder = divmod(len(data), unit)
    if remainder or not 1 <= count <= _ANALYSIS_LIMIT:
        raise VideoError('VIDEO_ANALYSIS_INVALID')
    if frame_indices is not None and frame_indices[-1] >= count:
        raise VideoError('FRAME_INDICES_INVALID')
    if count < frame_count:
        raise VideoError('VIDEO_ANALYSIS_INVALID')
    if frame_indices is not None:
        return count, list(frame_indices), None, []

    candidates = []
    if cycle_start_seconds is not None:
        window = (cycle_start_seconds, cycle_duration_seconds)
        if (not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in window)
                or cycle_start_seconds < 0 or cycle_duration_seconds <= 0):
            raise VideoError('CYCLE_OPTIONS_INVALID')
        start = round(cycle_start_seconds * _FPS)
        period = round(cycle_duration_seconds * _FPS)
        if start + period > count or period < frame_count:
            raise VideoError('CYCLE_OPTIONS_INVALID')
    elif loop:
        period, candidates = _loop_period(data, count)
        start = period if period * 2 <= count else (count - period) // 2
    else:
        indices = [round(i * (count - 1) / (frame_count - 1)) for i in range(frame_count)]
        return count, indices, None, []
    indices = [start + round(i * period / frame_count) for i in range(frame_count)]
    if len(set(indices)) != frame_count or min(indices) < 0 or max(indices) >= count:
        raise VideoError('CYCLE_OPTIONS_INVALID')
    return count, indices, period, candidates


def propose_frame_indices(raw_path, *, ffmpeg_exe, frame_count, loop, cycle_start_seconds=None,
                          cycle_duration_seconds=None):
    """Suggest candidate indices on the preview grid without writing full frames or a grid."""
    exe = resolve_ffmpeg(ffmpeg_exe)
    raw = _video_path(raw_path)
    _, indices, _, _ = _frame_selection(raw, exe, frame_count, loop, cycle_start_seconds,
                                        cycle_duration_seconds, phase_grid=True)
    return indices


def sample_video(raw_path, output_dir, *, ffmpeg_exe, frame_count, loop, cycle_start_seconds=None,
                 cycle_duration_seconds=None, frame_indices=None):
    out = Path(output_dir)
    exe = resolve_ffmpeg(ffmpeg_exe)
    raw = _video_path(raw_path)
    fps = _FPS
    count, indices, period, candidates = _frame_selection(
        raw, exe, frame_count, loop, cycle_start_seconds, cycle_duration_seconds,
        phase_grid=frame_indices is not None, frame_indices=frame_indices)
    limitation = ('Source frame selection requires visual review of support, weight transfer, action, and closure.'
                  if frame_indices is not None else
                  'Image repetition is a technical heuristic; it does not prove gait, contact alternation, identity, or artistic quality.')
    out.mkdir(parents=True,exist_ok=True);paths=[]
    frames = _indexed_frames(exe, raw, indices) if frame_indices is not None else []
    for i,index in enumerate(indices):
        if frame_indices is None:
            payload=_ffmpeg(exe,['-ss',format(index/fps,'.9f'),'-i',str(raw),'-an','-vf','scale=960:960:force_original_aspect_ratio=decrease','-frames:v','1','-f','image2pipe','-vcodec','png','pipe:1'],10*1024*1024)
            frames.append(_rgb_frame(io.BytesIO(payload)))
        dest=out/f'frame-{i+1:02d}.png';new_or_identical(dest,png_bytes(frames[i]));paths.append(str(dest))
    if len({f.size for f in frames})!=1:raise VideoError('VIDEO_FRAME_INVALID')
    cols=min(4,frame_count);rows=math.ceil(frame_count/cols);w,h=frames[0].size
    if cols*w*rows*h>64_000_000:raise VideoError('VIDEO_GRID_TOO_LARGE')
    grid=Image.new('RGB',(cols*w,rows*h),(110,110,110))
    for i,frame in enumerate(frames):grid.paste(frame,((i%cols)*w,(i//cols)*h))
    grid_path=out/'sample-grid.png';payload=png_bytes(grid)
    if len(payload)>10*1024*1024:raise VideoError('VIDEO_GRID_TOO_LARGE')
    new_or_identical(grid_path,payload)
    selection={'schema_version':3,'raw_sha256':sha_file(raw),'analysis_fps':24,'analysis_frame_count':count,'analysis_frame_indices':indices,'sample_times_seconds':[i/fps for i in indices],'period_frames':period,'period_candidates':candidates,'heuristic_limitation':limitation,'explicit_cycle':cycle_start_seconds is not None,'grid_sha256':sha_file(grid_path),'frame_sha256':[sha_file(p) for p in paths]}
    if frame_indices is not None:
        selection['selection_mode'] = 'explicit_frame_indices'
    selection_path=out/'selection.json';new_or_identical(selection_path,encoded(selection))
    return {'grid_path':str(grid_path),'frame_paths':paths,'selection_path':str(selection_path),'selection':selection}
