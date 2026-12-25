"""Read a 1600x900 battle countdown from a saved frame. No emulator access."""
import argparse
from functools import lru_cache
import json
from pathlib import Path

from PIL import Image

BOX = (1370, 29, 1496, 62)
ASSET = Path(__file__).resolve().parents[1] / "assets" / "clock-digits.json"


@lru_cache(maxsize=1)
def templates():
    raw = json.loads(ASSET.read_text(encoding="ascii"))
    rows = []
    for key in "0123456789":
        if not raw[key] or any(len(mask) != 144 for mask in raw[key]):
            raise ValueError("invalid digit masks")
        rows.append(tuple(int(mask, 16) for mask in raw[key]))
    return rows


def glyphs(im):
    crop = im.crop(BOX).convert("RGB")
    pixels = crop.get_flattened_data() if hasattr(crop, "get_flattened_data") else list(crop.getdata())
    width = crop.width
    # Relative brightness retains digits under the pause overlay.
    peak = sorted(sum(p) for p in pixels)[-1 - len(pixels) // 100]
    if peak < 210:
        return []
    ink = {(i % width, i // width) for i, p in enumerate(pixels)
           if sum(p) * 4 > peak * 3 and max(p) - min(p) < 55}
    parts = []
    while ink:
        stack = [ink.pop()]
        group = []
        while stack:
            x, y = stack.pop()
            group.append((x, y))
            for xx in range(x - 1, x + 2):
                for yy in range(y - 1, y + 2):
                    if (xx, yy) in ink:
                        ink.remove((xx, yy))
                        stack.append((xx, yy))
        xs, ys = zip(*group)
        left, top = min(xs), min(ys)
        w, h = max(xs) - left + 1, max(ys) - top + 1
        if h < 19:
            continue
        if not 5 <= w <= 22 or h > 25 or not 1 <= top <= 7:
            return []
        glyph = Image.new("L", (w, h))
        for x, y in group:
            glyph.putpixel((x - left, y - top), 255)
        scaled = min(24, round(w * 24 / h))
        canvas = Image.new("1", (24, 24))
        canvas.paste(glyph.resize((scaled, 24), Image.Resampling.NEAREST),
                     ((24 - scaled) // 2, 0))
        parts.append((left + w / 2, int.from_bytes(canvas.tobytes(), "big")))
    parts.sort()
    centers = (9, 23, 46, 61, 83, 100, 116)
    if len(parts) != 7 or any(abs(pair[0] - expected) > 6 for pair, expected in zip(parts, centers)):
        return []
    return [mask for _, mask in parts]


def unknown(reason):
    return dict(status="unknown", valid=False, clock=None, remaining_ms=None, reason=reason)


def read_clock(image, max_ms=300000):
    if image.size != (1600, 900):
        return unknown("resolution")
    parts = glyphs(image)
    if not parts:
        return unknown("digit_layout")
    try:
        masks = templates()
    except (OSError, KeyError, TypeError, ValueError):
        return unknown("template_data")
    result = ""
    lowest = gap = 1.0
    for g in parts:
        scores = [max((m & g).bit_count() / (m | g).bit_count() for m in row) for row in masks]
        order = sorted(range(10), key=scores.__getitem__, reverse=True)
        best, second = order[:2]
        lowest = min(lowest, scores[best])
        gap = min(gap, scores[best] - scores[second])
        result += str(best)
    if lowest < 0.83 or gap < 0.10:
        return unknown("ambiguous_digit")
    minutes, seconds, ms = int(result[:2]), int(result[2:4]), int(result[4:])
    total = minutes * 60000 + seconds * 1000 + ms
    if seconds >= 60 or total > max_ms:
        return unknown("range")
    return dict(status="ok", valid=True, clock=f"{minutes:02}:{seconds:02}.{ms:03}",
                remaining_ms=total, min_iou=round(lowest, 4), min_margin=round(gap, 4))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--max-ms", type=int, default=300000)
    args = parser.parse_args()
    try:
        with Image.open(args.image) as frame:
            data = read_clock(frame, args.max_ms)
    except (OSError, ValueError, Image.DecompressionBombError):
        data = unknown("input_image")
    print(json.dumps(data))


if __name__ == "__main__":
    main()
