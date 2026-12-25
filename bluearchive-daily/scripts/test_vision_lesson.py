"""Synthetic images only. No ADB, remote calls or persistent user data."""
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from vision_lesson import Lesson


class VisionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.lesson = Lesson(self.base, "mock-1")
        self.samples = []
        self.files("A")

    def image(self, name, color):
        frame = Image.new("RGB", (48, 32), (5, 4, 1))
        frame.paste((color,) * 3, (8, 8, 40, 24))
        frame.save(self.base / name)

    def files(self, prefix):
        self.manifest = prefix + ".json"
        self.samples = []
        for i, color in enumerate([30, 220, 32, 27, 216, 225]):
            name = prefix + str(i)
            self.image(name + ".png", color)
            self.samples.append({"path": name + ".png", "run": name, "match": i in (0, 2, 3),
                                 "split": "calibrate" if i < 2 else "holdout"})

    def train(self):
        data = {"scene": "mock-1", "rect": [8, 8, 40, 24], "samples": self.samples}
        (self.base / self.manifest).write_text(json.dumps(data), encoding="utf8")
        return self.lesson.fit(self.manifest)

    def test_next_process_and_scope(self):
        self.assertTrue(self.train()["passed"])
        another = Lesson(self.base, "mock-1")
        self.image("live.png", 34)
        self.assertEqual(another.check(self.base / "live.png")["decision"], "review")
        self.assertEqual(another.check(self.base / "A4.png")["decision"], "hold")
        self.assertEqual(Lesson(self.base, "mock-2").check()["decision"], "hold")
        Image.new("RGB", (64, 32)).save(self.base / "live.png")
        with self.assertRaises(ValueError):
            another.check(self.base / "live.png")

    def test_rollback_and_idempotence(self):
        a = self.train()["active"]
        self.assertEqual(self.train()["active"], a)
        self.files("B")
        self.image("B0.png", 31)
        self.assertNotEqual(self.train()["active"], a)
        self.assertEqual(self.lesson.rollback()["active"], a)
        self.assertIsNone(self.lesson.rollback()["active"])

    def test_reject_reused_groups_and_frozen_png(self):
        self.samples[2]["run"] = " A0 "
        with self.assertRaises(ValueError):
            self.train()
        self.samples[2]["run"] = "A2"
        other = Image.new("RGB", (48, 32), (255, 0, 0))
        other.paste((30, 30, 30), (8, 8, 40, 24))
        other.save(self.base / "A2.png")
        with self.assertRaises(ValueError):
            self.train()

    def test_false_positive_cannot_replace_active(self):
        a = self.train()["active"]
        self.files("B")
        self.image("B4.png", 29)
        self.assertFalse(self.train()["passed"])
        self.assertEqual(self.lesson.check()["active"], a)
        self.samples.pop()
        with self.assertRaises(ValueError):
            self.train()

    def test_modified_evidence_or_model_stops(self):
        a = self.train()["active"]
        self.image("A1.png", 221)
        with self.assertRaises(ValueError):
            self.lesson.check()
        self.image("A1.png", 220)
        (self.lesson.directory / (a + ".json")).write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.lesson.check()

    def test_disallowed_evidence(self):
        self.samples[1]["path"] = "../foreign.png"
        with self.assertRaises(ValueError):
            self.train()


if __name__ == "__main__":
    unittest.main()
