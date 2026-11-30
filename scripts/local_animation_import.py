"""Offline GIF intake and common comparison processing for existing animations."""

import argparse
from bisect import bisect_right
import hashlib
import io
from itertools import accumulate
import json
import math
from pathlib import Path

from PIL import Image, ImageSequence

from sequential_reconstruction import PipelineBlocked, recover_alpha
import sheet_images as codec
from sheet_video import sample_video
from sheet_workflow_state import encoded, new_or_identical, read_json, run_lock, sha_file
from sprite_alignment import align_body_x
from sprite_alignment_workflow import _artifacts


class AnimationImportError(ValueError):
    pass


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _visible_digest(image):
    return _digest(codec._canonical_rgba_bytes(image))


def _capture(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= codec.MAX_INPUT_BYTES:
        raise AnimationImportError("INPUT_FILE_INVALID")
    return path.read_bytes()


def _write(output, payloads, manifest, report):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    files = {**payloads, manifest: encoded(report)}
    with run_lock(output):
        for name, payload in files.items():
            path = output / name
            if path.is_symlink() or (path.exists() and path.read_bytes() != payload):
                raise AnimationImportError("OUTPUT_CONFLICT")
        for name, payload in files.items():
            new_or_identical(output / name, payload)


def ingest_gif(path, output):
    """Decode the GIF as composited by Pillow and preserve its actual timeline."""
    raw = _capture(path)
    if not raw.startswith((b"GIF87a", b"GIF89a")):
        raise AnimationImportError("GIF_FORMAT_INVALID")
    payloads = {"raw.gif": raw}
    paths, delays, visible_hashes = [], [], []
    output = Path(output).resolve()
    try:
        with Image.open(io.BytesIO(raw)) as gif:
            width, height = gif.size
            loop = gif.info.get("loop")
            for ordinal, frame in enumerate(ImageSequence.Iterator(gif), 1):
                if ordinal > 300 or width * height * ordinal > codec.MAX_PIXELS:
                    raise AnimationImportError("GIF_DECODE_LIMIT")
                duration = frame.info.get("duration")
                if type(duration) is not int or duration <= 0:
                    raise AnimationImportError("GIF_DELAY_INVALID")
                rgba = frame.convert("RGBA")
                name = f"raw-frame-{ordinal:03d}.png"
                payloads[name] = codec._png_bytes(rgba)
                paths.append(str(output / name))
                delays.append(duration)
                visible_hashes.append(_visible_digest(rgba))
    except (OSError, EOFError, Image.DecompressionBombError) as error:
        raise AnimationImportError("GIF_DECODE_FAILED") from error
    if len(set(visible_hashes)) < 2:
        raise AnimationImportError("GIF_NOT_ANIMATED")
    report = {
        "schema": "manual_chatgpt_gif_intake_v1",
        "origin": "declared_manual_chatgpt",
        "raw_path": str(output / "raw.gif"),
        "raw_sha256": _digest(raw),
        "canvas": [width, height],
        "gif_loop": loop,
        "durations_ms": delays,
        "duration_ms": sum(delays),
        "frame_paths": paths,
        "frame_sha256": [_digest(payloads[Path(path).name]) for path in paths],
        "visible_frame_sha256": visible_hashes,
    }
    _write(output, payloads, "intake.json", report)
    return report


def _open_png(payload):
    with Image.open(io.BytesIO(payload)) as image:
        if image.format != "PNG" or image.width * image.height > codec.MAX_PIXELS:
            raise AnimationImportError("FRAME_PNG_INVALID")
        return image.convert("RGBA")


def _matte(frame):
    alpha = frame.getchannel("A")
    method = "existing_alpha"
    if alpha.getextrema() == (255, 255):
        width, height = frame.size
        corners = ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1))
        gray = (110, 110, 110)
        if any(math.dist(frame.getpixel(point)[:3], gray) > 24 for point in corners):
            raise AnimationImportError("COMMON_MATTE_UNAVAILABLE")
        try:
            frame = recover_alpha(frame, gray)
        except PipelineBlocked as error:
            raise AnimationImportError("MATTE_OR_CLIPPING_REQUIRES_REVIEW") from error
        alpha = frame.getchannel("A")
        method = "flat_gray"
    bounds = alpha.getbbox()
    if not bounds or bounds[0] == 0 or bounds[1] == 0 or bounds[2] == frame.width or bounds[3] == frame.height:
        raise AnimationImportError("MATTE_OR_CLIPPING_REQUIRES_REVIEW")
    return frame, method


def prepare(paths, output, *, count, durations=None, expected_hashes=None):
    """Select existing poses and apply the same alpha rule to either source."""
    if type(count) is not int or not 2 <= count <= 16 or len(paths) < count:
        raise AnimationImportError("INSUFFICIENT_DISTINCT_POSES")
    if expected_hashes is not None and len(expected_hashes) != len(paths):
        raise AnimationImportError("EVIDENCE_CHANGED")
    if durations is None:
        if len(paths) != count:
            raise AnimationImportError("EXPLICIT_VIDEO_SELECTION_REQUIRED")
        indices = list(range(count))
    else:
        if len(durations) != len(paths) or any(type(delay) is not int or delay <= 0 for delay in durations):
            raise AnimationImportError("GIF_DELAY_INVALID")
        ends = list(accumulate(durations))
        indices = (list(range(count)) if len(paths) == count else
                   [bisect_right(ends, index * ends[-1] // count) for index in range(count)])
        if len(set(indices)) != count:
            raise AnimationImportError("INSUFFICIENT_DISTINCT_POSES")
    output = Path(output).resolve()
    payloads, backgrounds, input_hashes = {}, [], []
    sizes, visible_hashes = set(), set()
    for ordinal, index in enumerate(indices, 1):
        raw = _capture(paths[index])
        digest = _digest(raw)
        if expected_hashes is not None and expected_hashes[index] != digest:
            raise AnimationImportError("EVIDENCE_CHANGED")
        frame, background = _matte(_open_png(raw))
        input_hashes.append(digest)
        sizes.add(frame.size)
        backgrounds.append(background)
        visible_hashes.add(_visible_digest(frame))
        payloads[f"pose-{ordinal:02d}.png"] = codec._png_bytes(frame)
    if len(sizes) != 1:
        raise AnimationImportError("MIXED_CANVAS")
    if len(visible_hashes) != count:
        raise AnimationImportError("INSUFFICIENT_DISTINCT_POSES")
    report = {
        "schema": "local_comparison_prepared_v1",
        "ordinals": [index + 1 for index in indices],
        "native_gif_duration_ms": None if durations is None else sum(durations),
        "background": backgrounds,
        "input_frame_sha256": input_hashes,
        "frame_paths": [str(output / name) for name in payloads],
        "frame_sha256": [_digest(payload) for payload in payloads.values()],
    }
    _write(output, payloads, "prepared.json", report)
    return report


def _point(value, image):
    if (not isinstance(value, list) or len(value) != 2
            or any(type(coord) not in (int, float) for coord in value)
            or not 0 <= value[0] < image.width or not 0 <= value[1] < image.height):
        raise AnimationImportError("ANCHOR_INVALID")
    return value


def _length(points, image):
    if not isinstance(points, list) or len(points) != 2:
        raise AnimationImportError("ANCHOR_INVALID")
    result = math.dist(*[_point(point, image) for point in points])
    if result < 1:
        raise AnimationImportError("ANCHOR_INVALID")
    return result


def render(source, prepared_manifest, settings, output):
    """Calibrate once against the original and apply body-X alignment."""
    original = _capture(source)
    prepared_bytes = _capture(prepared_manifest)
    if (_digest(original) != settings["source_sha256"]
            or _digest(prepared_bytes) != settings["prepared_sha256"]):
        raise AnimationImportError("EVIDENCE_CHANGED")
    prepared = json.loads(prepared_bytes)
    paths, hashes = prepared["frame_paths"], prepared["frame_sha256"]
    count = len(paths)
    canvas = settings["canvas"]
    delay, loop, pixel_art = (settings[key] for key in ("frame_ms", "loop", "pixel_art"))
    if (len(canvas) != 2 or any(type(n) is not int or not 16 <= n <= 4096 for n in canvas)
            or not 2 <= count <= 16 or math.prod(canvas) * count > codec.MAX_PIXELS
            or type(delay) is not int or not 20 <= delay <= 1000 or delay % 10
            or type(loop) is not bool or type(pixel_art) is not bool
            or any(not isinstance(settings[name], str) or not settings[name].strip()
                   for name in ("anchor_name", "scale_anchor_name"))):
        raise AnimationImportError("RENDER_SETTINGS_INVALID")
    duration = prepared["native_gif_duration_ms"]
    if duration is not None and count * delay > duration:
        raise AnimationImportError("WOULD_SLOW_NATIVE_GIF")
    if len(hashes) != count or len(settings["body_anchors"]) != count:
        raise AnimationImportError("ANCHOR_INVALID")
    frames = []
    for path, digest in zip(paths, hashes):
        payload = _capture(path)
        if _digest(payload) != digest:
            raise AnimationImportError("EVIDENCE_CHANGED")
        frames.append(_open_png(payload))
    factor = (_length(settings["source_scale_points"], _open_png(original))
              / _length(settings["frame_scale_points"], frames[0]))
    bounds = [frame.getchannel("A").getbbox() for frame in frames]
    anchors = [_point(point, frame) for point, frame in zip(settings["body_anchors"], frames)]
    crops = [frame.crop(box) for frame, box in zip(frames, bounds)]
    sizes = [(max(1, round(crop.width * factor)), max(1, round(crop.height * factor))) for crop in crops]
    y_offsets = [round(box[1] * factor) for box in bounds]
    vertical_span = max(y + size[1] for y, size in zip(y_offsets, sizes)) - min(y_offsets)
    if max(size[0] for size in sizes) + 2 > canvas[0] or vertical_span + 2 > canvas[1]:
        raise AnimationImportError("SHARED_CANVAS_TOO_SMALL")
    y_origin = (canvas[1] - vertical_span) // 2 - min(y_offsets)
    resample = Image.Resampling.NEAREST if pixel_art else Image.Resampling.LANCZOS
    staged, mapped = [], []
    for crop, size, box, point, y in zip(crops, sizes, bounds, anchors, y_offsets):
        frame = Image.new("RGBA", tuple(canvas))
        x = (canvas[0] - size[0]) // 2
        frame.paste(crop.resize(size, resample), (x, y_origin + y))
        staged.append(frame)
        mapped.append([x + (point[0] - box[0]) * factor, y_origin + y + (point[1] - box[1]) * factor])
    aligned, alignment = align_body_x(staged, mapped)
    for frame in aligned:
        left, top, right, bottom = frame.getchannel("A").getbbox()
        if frame.size != tuple(canvas) or left == 0 or top == 0 or right == canvas[0] or bottom == canvas[1]:
            raise AnimationImportError("SHARED_CANVAS_TOO_SMALL")
    codec._reject_duplicates(aligned)
    payloads, qa = _artifacts(aligned, settings, alignment)
    report = {
        **qa, "source_sha256": settings["source_sha256"], "prepared_sha256": settings["prepared_sha256"],
        "state": "COMPARISON_VISUAL_REVIEW_REQUIRED", "uniform_source_scale": factor,
        "settings": settings, "native_gif_duration_ms": duration, "game_duration_ms": count * delay,
    }
    _write(output, payloads, "comparison.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("ingest", "prepare", "sample-video", "render"):
        command = commands.add_parser(name)
        command.add_argument("input", type=Path)
        command.add_argument("output", type=Path)
        if name in ("prepare", "sample-video"):
            command.add_argument("--frames", type=int, required=True)
        if name == "sample-video":
            command.add_argument("--ffmpeg")
            command.add_argument("--loop", action="store_true")
            command.add_argument("--cycle-start-seconds", type=float)
            command.add_argument("--cycle-duration-seconds", type=float)
        if name == "render":
            command.add_argument("--source", type=Path, required=True)
            command.add_argument("--settings", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "ingest":
            report = ingest_gif(args.input, args.output)
        elif args.command == "sample-video":
            report = sample_video(args.input, args.output, ffmpeg_exe=args.ffmpeg,
                                  frame_count=args.frames, loop=args.loop,
                                  cycle_start_seconds=args.cycle_start_seconds,
                                  cycle_duration_seconds=args.cycle_duration_seconds)
            _write(args.output, {}, "video-poses.json", report)
        elif args.command == "prepare":
            intake = read_json(args.input)
            hashes = intake["frame_sha256"] if "durations_ms" in intake else intake["selection"]["frame_sha256"]
            report = prepare(intake["frame_paths"], args.output, count=args.frames,
                             durations=intake.get("durations_ms"), expected_hashes=hashes)
        else:
            report = render(args.source, args.input, read_json(args.settings), args.output)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
