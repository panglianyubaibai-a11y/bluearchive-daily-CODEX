"""Find candidate yellow interaction markers in an observed 1600x900 Blue Archive cafe PNG.

Usage: python scripts/cafe_markers.py <fresh cafe PNG>
The JSON is a hint for a supervising agent. Check the room HUD, person and furniture,
then locate the person again in a fresh frame immediately before any input. Heart
feedback or a bond change and the current roster are needed for completion.
This helper reads one image, without ADB, OCR, network access or device input.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re

from PIL import Image, ImageChops


FRAME_SIZE = (1600, 900)
SCAN_TOP = 170
SCAN_BOTTOM = 755


def mask_for(r, g, b):
    """Yellow fills and bright white outlines, calibrated in the native CN UI."""
    def intersect(a, b, c):
        return ImageChops.darker(ImageChops.darker(a, b), c)

    yellow = intersect(r.point(lambda v: 255 * (v > 235)),
                       g.point(lambda v: 255 * (130 < v < 230)),
                       b.point(lambda v: 255 * (v < 100)))
    white = intersect(*(channel.point(lambda v: 255 * (v > 240)) for channel in (r, g, b)))
    return yellow, white


def components(mask):
    """Yield four-connected blobs and bounding boxes, using linear offsets."""
    width, height = mask.size
    # A one-pixel border keeps horizontal neighbors from wrapping between rows.
    bordered = Image.new("L", (width + 2, height + 2))
    bordered.paste(mask, (1, 1))
    stride = bordered.width
    pending = {m.start() for m in re.finditer(b"\xff", bordered.tobytes())}
    while pending:
        pixel = pending.pop()
        queue = [pixel]
        xmin = width
        xmax = ymin = ymax = None
        area = 0
        while queue:
            p = queue.pop()
            y, x = divmod(p, stride)
            xmin = min(xmin, x)
            xmax = x if xmax is None else max(xmax, x)
            ymin = y if ymin is None else min(ymin, y)
            ymax = y if ymax is None else max(ymax, y)
            area += 1
            for q in (p-1, p+1, p-stride, p+stride):
                if q in pending:
                    pending.remove(q)
                    queue.append(q)
        if area >= 35:
            yield xmin-1, ymin-1 + SCAN_TOP, xmax, ymax + SCAN_TOP, area


def candidates(frame):
    if frame.size != FRAME_SIZE:
        raise ValueError("Expected an uncropped native 1600x900 screenshot. Inspect or calibrate other layouts separately.")
    yellow, white = mask_for(*frame.convert("RGB").split())
    strip = yellow.crop((0, SCAN_TOP, frame.width, SCAN_BOTTOM))
    bars = []
    for x1, y1, x2, y2, area in components(strip):
        if not (7 <= x2-x1 <= 65 and 7 <= y2-y1 <= 50 and area <= 1300):
            continue
        around = white.crop((max(0, x1-4), y1-4, min(frame.width, x2+4), y2+4))
        if around.histogram()[255] >= area * .09:
            bars.append(((x1+x2)/2, (y1+y2)/2))

    centers = []
    for x, y in sorted(bars, key=lambda p: (p[1], p[0])):
        nearby = [(bx, by) for bx, by in bars if abs(bx-x) < 25 and abs(by-y) < 55]
        if len(nearby) != 3 or max(by for bx, by in nearby) - min(by for bx, by in nearby) < 25:
            continue
        cx = round(sum(bx for bx, by in nearby) / 3)
        cy = round(sum(by for bx, by in nearby) / 3)
        if not any(abs(cx-px) < 50 and abs(cy-py) < 50 for px, py in centers):
            centers.append((cx, cy))
    hints = []
    for x, y in centers:
        edge = not (40 < x < 1490 and 180 < y < 680)
        hints.append({"marker_center": [x, y], "pan_before_interaction": edge,
                      "inspect_person_near": None if edge else [x+55, y+20]})
    return hints


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("png", type=Path, help="fresh uncropped cafe screenshot")
    args = parser.parse_args()
    try:
        payload = args.png.read_bytes()
        with Image.open(io.BytesIO(payload)) as frame:
            if frame.format != "PNG":
                raise ValueError("Expected a PNG screenshot.")
            hints = candidates(frame)
    except (OSError, ValueError) as error:
        parser.exit(2, json.dumps({"error": str(error)}) + "\n")
    print(json.dumps({"frame_sha256": hashlib.sha256(payload).hexdigest(),
                      "screen_px": list(FRAME_SIZE), "candidates": hints,
                      "review": "Inspect the cafe HUD, furniture and edges in a fresh frame. Candidate locations and empty results are not proof of interaction."}))


if __name__ == "__main__":
    main()
