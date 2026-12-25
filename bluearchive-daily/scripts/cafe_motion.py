"""Screen-space prediction for one reviewed cafe visitor. No device input."""
import argparse
import json
import math
import sys
import time
from pathlib import Path

SIZE = (1600, 900)
MAX_AGE_MS = 550
MAX_HORIZON_MS = 720


def check(ok, message):
    if not ok:
        raise ValueError(message)


def number(x):
    check(type(x) in (int, float) and -1e16 <= x <= 1e16, "invalid numeric value")
    return float(x)


def point(p):
    check(isinstance(p, (list, tuple)) and len(p) == 2, "expected x and y")
    x, y = map(number, p)
    check(0 <= x < SIZE[0] and 0 <= y < SIZE[1], "outside frame")
    return x, y


def pair(p):
    check(isinstance(p, (list, tuple)) and len(p) == 2, "expected two points")
    return point(p[0]), point(p[1])


def predict(data, *, extra_delay_ms=0.0, now_ms=None):
    """Return an expiring, non-executing hint. Timestamps use monotonic milliseconds."""
    check(isinstance(data, dict) and data.get("screen_px") == list(SIZE), "uncalibrated frame")
    frames = data.get("frames")
    check(isinstance(frames, list) and 2 <= len(frames) <= 12, "expected 2..12 observations")
    target, view = data.get("target"), data.get("view")
    check(all(isinstance(s, str) and s.strip() for s in (target, view)), "missing target or view")
    check(view != "demo" or now_ms is not None, "demo is offline only")
    box = data.get("safe_box")
    check(isinstance(box, (list, tuple)) and len(box) == 4, "missing safe box")
    l, t, r, b = map(number, box)
    check(200 <= l < r <= 1480 and 185 <= t < b <= 680, "safe box overlaps controls or edge")
    start, end = pair(data.get("straight"))
    length = math.dist(start, end)
    check(length >= 90, "straight segment too short")
    ux, uy = (end[0] - start[0]) / length, (end[1] - start[1]) / length

    def validate(p, radius):
        x, y = p
        check(l + radius <= x <= r - radius and t + radius <= y <= b - radius,
              "outside clear area")
        dx, dy = x - start[0], y - start[1]
        along = dx * ux + dy * uy
        check(radius < along < length - radius, "too close to a turn")
        check(abs(dx * uy - dy * ux) <= 8, "off straight segment")
        return along

    delay = number(data.get("delay_ms"))
    jitter = number(data.get("jitter_ms"))
    extra = number(extra_delay_ms)
    check(0 <= delay <= 500 and abs(extra) <= 250 and 0 <= delay + extra <= 500,
          "uncalibrated latency")
    check(0 < jitter <= 60, "missing or excessive jitter")
    times, centers, distances = [], [], []
    reference = None
    for f in frames:
        check(isinstance(f, dict) and f.get("target") == target and f.get("view") == view,
              "target or view changed")
        check(f.get("clear") is True, "occluded or ambiguous visitor")
        anchors = pair(f.get("anchors"))
        if reference is None:
            check(math.dist(*anchors) >= 150, "choose widely separated background anchors")
            reference = anchors
        check(all(math.dist(a, s) <= 3 for a, s in zip(anchors, reference)), "camera moved")
        stamp = number(f.get("at_ms"))
        check(stamp >= 0 and (not times or 40 <= stamp - times[-1] <= 480),
              "duplicate, reversed or poorly spaced frames")
        center = point(f.get("center"))
        others = f.get("neighbors")
        check(isinstance(others, list), "review adjacent visitors")
        check(all(math.dist(center, point(p)) >= 65 for p in others), "crowded target")
        times.append(stamp)
        centers.append(center)
        distances.append(validate(center, 5))

    span = times[-1] - times[0]
    check(90 <= span <= 1000, "observation window too short or too long")
    speed = (distances[-1] - distances[0]) / span
    check(0.06 <= speed <= 1.2, "stopped, reversed or implausible speed")
    deviation = 0.0
    for i in range(1, len(times)):
        step = distances[i] - distances[i - 1]
        delta = times[i] - times[i - 1]
        check(step >= 4 and math.dist(centers[i], centers[i - 1]) <= step * 1.04,
              "reversal, turn or changed visitor")
        deviation = max(deviation, abs(step / delta - speed))
    check(deviation <= speed * .18, "inconsistent speed")

    now = time.monotonic_ns() / 1e6 if now_ms is None else number(now_ms)
    age = now - times[-1]
    horizon = age + delay + extra
    check(0 <= age <= MAX_AGE_MS and horizon <= MAX_HORIZON_MS, "stale or future frame")
    check(horizon <= span * (1.25 if len(frames) == 2 else 2), "insufficient motion history")
    # Heuristic rejection budget in pixels, not a statistical confidence interval.
    error = 3 + speed * jitter + horizon * max(deviation, 3 / span)
    check(error <= 18, "uncertain timing or position")
    x, y = centers[-1]
    landing = [round(x + ux * speed * horizon), round(y + uy * speed * horizon)]
    validate(landing, error + 2)
    # Recalculate immediately if a subsequent guard takes longer than budgeted.
    ttl = min(MAX_AGE_MS - age, MAX_HORIZON_MS - horizon, (18 - error) / speed,
              span * (1.25 if len(frames) == 2 else 2) - horizon, 35)
    check(ttl >= 1, "no remaining timing margin")
    validate([landing[0] + ux * ttl * speed, landing[1] + uy * ttl * speed], error + 2)
    for other in frames[-1]["neighbors"]:
        dx, dy = other[0] - x, other[1] - y
        ahead = max(0, min(dx * ux + dy * uy, (horizon + ttl) * speed))
        check(math.hypot(dx - ux * ahead, dy - uy * ahead) >= 65 + error, "crowded path")
    return {"decision": "review", "target": target, "view": view, "point": landing,
            "frame_age_ms": round(age, 3), "lead_ms": round(horizon, 3),
            "speed_px_s": round(1000 * speed, 2), "estimated_error_px": round(error, 2),
            "expires_at_ms": math.floor(now + ttl), "input_sent": False,
            "offline": now_ms is not None}


def example():
    """Synthetic data in a fictional monotonic clock, never live target coordinates."""
    return {"screen_px": list(SIZE), "target": "rear", "view": "demo",
            "safe_box": [400, 220, 1210, 650], "straight": [[500, 300], [1100, 600]],
            "delay_ms": 80, "jitter_ms": 10,
            "frames": [{"at_ms": 1000 + i * 150, "target": "rear", "view": "demo",
                        "center": [600 + i * 60, 350 + i * 30], "clear": True,
                        "anchors": [[320, 200], [1240, 290]], "neighbors": []}
                       for i in range(3)]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, nargs="?", help="observations JSON")
    parser.add_argument("--demo", action="store_true", help="print synthetic input and offline result")
    parser.add_argument("--replay-at-ms", type=float, help="offline only, override monotonic clock")
    parser.add_argument("--extra-delay-ms", type=float, default=0.0,
                        help="validated signed correction for this device and view")
    args = parser.parse_args(argv)
    if args.demo == bool(args.file) or (args.demo and args.replay_at_ms is not None):
        parser.error("supply either --demo or observations JSON")
    try:
        data = example() if args.demo else json.loads(args.file.read_text(encoding="utf-8-sig"))
        result = predict(data, extra_delay_ms=args.extra_delay_ms,
                         now_ms=1380 if args.demo else args.replay_at_ms)
        result["offline"] = args.demo or args.replay_at_ms is not None
        if args.demo:
            result["example_input"] = data
        print(json.dumps(result, allow_nan=False))
        return 0
    except (OSError, ValueError) as error:
        print(json.dumps({"decision": "stop", "input_sent": False, "error": str(error)}),
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
