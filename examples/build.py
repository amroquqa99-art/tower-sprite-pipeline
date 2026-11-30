"""Verify reviewed sprites and rebuild their game-size GIFs and eight lossless PNGs."""
import argparse
import hashlib
import io
import json
from pathlib import Path

from PIL import GifImagePlugin, Image

GALLERY = Path(__file__).resolve().parent
COUNT = 8


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def visible(image):
    rgba = image.convert("RGBA")
    return Image.alpha_composite(Image.new("RGBA", rgba.size), rgba)


def indexed(image):
    # Preserve every visible GIF color, including rare eye and tooth highlights.
    palette = sorted(rgb[:3] for _, rgb in image.getcolors(257) if rgb[3] == 255)
    lookup = {rgb + (255,): i for i, rgb in enumerate(palette)}
    lookup[(0, 0, 0, 0)] = 255
    result = Image.frombytes("P", image.size, bytes(lookup[p] for p in image.get_flattened_data()))
    channels = [channel for rgb in palette for channel in rgb]
    result.putpalette(channels + [0] * (768 - len(channels)))
    return result


def pictures(gif, size, time, loop):
    if gif.n_frames != COUNT or gif.info.get("loop") != (0 if loop else None):
        raise ValueError("unexpected GIF frame count or loop setting")
    frames = []
    for index in range(COUNT):
        gif.seek(index)
        if gif.info.get("duration") != time:
            raise ValueError(f"unexpected timing at frame {index + 1}")
        frames.append(visible(gif.resize(size, Image.Resampling.NEAREST)))
    return frames


def verify_preview(file, expected, time, loop):
    with Image.open(file) as gif:
        if gif.size != expected[0].size:
            raise ValueError("unexpected game-preview dimensions")
        actual = pictures(gif, gif.size, time, loop)
        if any(a.tobytes() != b.tobytes() for a, b in zip(actual, expected)):
            raise ValueError("game preview differs from the reviewed animation")


def process(name, info, output):
    source = GALLERY / name
    for filename, expected_hash in info["sha256"].items():
        if sha256((source / filename).read_bytes()) != expected_hash:
            raise ValueError(f"{name}/{filename}: checksum mismatch")
    width, height = info["canvas"]
    time, loop = info["frame_ms"], info["loop"]
    small_height = info["preview_height"]
    small = (round(width * small_height / height), small_height)
    with Image.open(source / "approved.gif") as gif:
        if gif.size != (width, height):
            raise ValueError(f"{name}: unexpected master canvas")
        frames = pictures(gif, small, time, loop)
    if len({f.tobytes() for f in frames}) != COUNT:
        raise ValueError(f"{name}: repeated game-size pose")
    target = output / name if output else None
    with Image.open(source / "sprite-sheet.png") as sheet:
        if sheet.mode != "RGBA" or sheet.size != (COUNT * width, height):
            raise ValueError(f"{name}: unexpected native sheet layout")
        if target:
            target.mkdir(parents=True)
        for index in range(COUNT):
            frame = sheet.crop((index * width, 0, (index + 1) * width, height))
            if sha256(frame.tobytes()) != info["rgba_sha256"][index]:
                raise ValueError(f"{name}: frame {index + 1} differs from the reviewed PNG")
            if target:
                frame.save(target / f"frame-{index + 1:02d}.png")
    # Full frame descriptors keep each original local palette and transparent background.
    encoded = io.BytesIO()
    header_info = {"background": 255, "transparency": 255, **({"loop": 0} if loop else {})}
    for index, frame in enumerate(frames):
        paletted = indexed(frame)
        if index == 0:
            blocks, _ = GifImagePlugin.getheader(paletted.copy(), info=header_info)
            encoded.writelines(blocks)
        encoded.writelines(GifImagePlugin.getdata(
            paletted, duration=time, disposal=2, transparency=255, include_color_table=True,
        ))
    encoded.write(b";")
    encoded.seek(0)
    verify_preview(encoded, frames, time, loop)
    if target:
        (target / "game.gif").write_bytes(encoded.getvalue())
    else:
        verify_preview(source / "game.gif", frames, time, loop)
    print(f"{name}: {width} x {height}, {COUNT} x {time} ms, {'loop' if loop else 'one play'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="rebuild and verify all published examples")
    mode.add_argument("--output", type=Path, help="write frames and game GIFs to new example directories")
    args = parser.parse_args()
    clips = json.loads((GALLERY / "clips.json").read_text(encoding="utf-8"))
    if args.output and any((args.output / name).exists() for name in clips):
        parser.error("an example directory already exists at that destination")
    for name, info in clips.items():
        process(name, info, args.output)


if __name__ == "__main__":
    main()
