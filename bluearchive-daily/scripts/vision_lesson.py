"""Local, supervised recognition of one fixed UI patch. No game input."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile

from PIL import Image


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def observe(path, rect):
    with Image.open(path, formats=["PNG"]) as image:
        require(not image.is_animated and image.width * image.height <= 16_000_000, "Expected a single screen")
        x, y, r, b = rect
        require(0 <= x < r <= image.width and 0 <= y < b <= image.height, "Area outside screen")
        image = image.convert("RGB")
        patch = image.crop(rect)
        return (list(image.size), sha(image.tobytes()), sha(patch.tobytes()),
                patch.resize((32, 16), Image.Resampling.BOX).tobytes())


def distance(a, b):
    require(len(a) == len(b) == 1536, "Invalid template feature")
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


class Lesson:
    def __init__(self, store, scene):
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", scene), "Use a short, versioned scene name")
        self.root = Path(store).resolve()
        require(not self.root.is_relative_to(Path(__file__).resolve().parents[1]), "Use a separate private store")
        self.scene = scene
        self.directory = self.root / "vision" / sha(scene.encode())
        require(self.directory.resolve().is_relative_to(self.root), "Invalid store")
        self.head = self.directory / "active"

    def evidence(self, name):
        path = (self.root / name).resolve()
        require(path.is_relative_to(self.root), "Evidence outside private store")
        return path

    def current(self):
        if not self.head.exists():
            return None
        key = self.head.read_text(encoding="ascii")
        require(re.fullmatch("[0-9a-f]{64}", key), "Invalid version ID")
        return key

    def load(self, key, verify=True):
        require(re.fullmatch("[0-9a-f]{64}", key), "Invalid version ID")
        raw = (self.directory / (key + ".json")).read_bytes()
        require(sha(raw) == key, "Model changed")
        model = json.loads(raw)
        require(model["scene"] == self.scene and model["schema"] == 1, "Wrong scene or model version")
        if verify:
            require(model["engine"] == sha(Path(__file__).read_bytes()), "Engine changed, refit")
            for name, digest in model["evidence"].items():
                require(sha(self.evidence(name).read_bytes()) == digest, "Evidence changed, refit")
        return model

    def fit(self, manifest):
        source = self.evidence(manifest)
        data = source.read_bytes()
        case = json.loads(data.decode("utf-8-sig"))
        rect = case["rect"]
        require(case["scene"] == self.scene, "Wrong training scene")
        require(len(rect) == 4 and all(type(x) is int for x in rect), "Invalid area")
        labels, tests, groups, screens, crops = {}, [], set(), set(), set()
        evidence = {source.relative_to(self.root).as_posix(): sha(data)}
        size = None
        for sample in case["samples"]:
            run, match = sample["run"], sample["match"]
            require(type(match) is bool and isinstance(run, str) and run.strip(), "Need verified labels and run IDs")
            run = run.strip().casefold()
            require(run not in groups, "Repeated run")
            groups.add(run)
            path = self.evidence(sample["path"])
            data = path.read_bytes()
            evidence[path.relative_to(self.root).as_posix()] = sha(data)
            shape, screen, crop, feature = observe(io.BytesIO(data), rect)
            size = size or shape
            require(shape == size, "Mixed resolutions")
            require(screen not in screens and crop not in crops, "Duplicate screen or crop")
            screens.add(screen)
            crops.add(crop)
            if sample["split"] == "calibrate":
                require(match not in labels, "Use one calibration sample per class")
                labels[match] = feature
            else:
                require(sample["split"] == "holdout", "Unknown sample split")
                tests.append((run, match, feature))
        require(len(labels) == 2, "Need positive and negative calibration")
        require(all(sum(label == expected for _, label, _ in tests) >= 2 for expected in [False, True]),
                "Need at least two independent holdouts per class")
        gap = distance(labels[True], labels[False])
        require(gap >= 12, "Calibration patches too similar")
        limit = min(15, gap / 3)
        rows = [{"run": run, "match": match, "distance": distance(labels[True], feature)}
                for run, match, feature in tests]
        # Freeze the threshold before looking at any holdout. Keep a rejection margin.
        passed = all(row["distance"] <= limit if row["match"] else row["distance"] > limit + 3 for row in rows)
        previous = self.current()
        result = {"passed": passed, "holdouts": rows, "limit": limit, "active": previous}
        if not passed:
            return result
        model = dict(schema=1, scene=self.scene, engine=sha(Path(__file__).read_bytes()),
                     rect=rect, size=size, feature=labels[True].hex(), evidence=evidence,
                     limit=limit, holdouts=rows, previous=previous)
        if previous:
            old = self.load(previous, verify=False)
            if old["evidence"] == evidence and old["engine"] == model["engine"]:
                return result
        raw = json.dumps(model, sort_keys=True).encode()
        version = sha(raw)
        write(self.directory / (version + ".json"), raw)
        self.load(version)
        write(self.head, version.encode())
        return dict(result, active=version)

    def check(self, path=None):
        key = self.current()
        if not key:
            return {"active": None, "decision": "hold"}
        model = self.load(key)
        if path is None:
            return {"active": key, "scene": self.scene, "holdouts": model["holdouts"], "size": model["size"]}
        size, screen, _, feature = observe(path, model["rect"])
        require(size == model["size"], "Screen size changed")
        score = distance(bytes.fromhex(model["feature"]), feature)
        return {"active": key, "screen": screen, "distance": score, "limit": model["limit"],
                "decision": "review" if score <= model["limit"] else "hold"}

    def rollback(self):
        key = self.current()
        require(key, "Nothing active")
        previous = self.load(key, verify=False)["previous"]
        if previous:
            self.load(previous)
            write(self.head, previous.encode())
        else:
            self.head.unlink()
        return {"rolled_back": key, "active": previous}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True)
    parser.add_argument("--scene", required=True)
    cmd = parser.add_subparsers(dest="command", required=True)
    cmd.add_parser("fit").add_argument("manifest")
    cmd.add_parser("check").add_argument("screen")
    cmd.add_parser("status")
    cmd.add_parser("rollback")
    args = parser.parse_args()
    try:
        lesson = Lesson(args.store, args.scene)
        if args.command == "fit":
            result = lesson.fit(args.manifest)
        elif args.command == "rollback":
            result = lesson.rollback()
        else:
            result = lesson.check(getattr(args, "screen", None))
        print(json.dumps(dict(result, input_sent=False), ensure_ascii=True))
    except (ValueError, OSError, KeyError, TypeError, Image.DecompressionBombError) as exc:
        parser.exit(2, json.dumps({"decision": "hold", "input_sent": False, "error": str(exc)}) + "\n")


if __name__ == "__main__":
    main()
