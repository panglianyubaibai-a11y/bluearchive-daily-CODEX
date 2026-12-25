"""Offline tests. No device required."""
import contextlib
import io
import json
import unittest
from unittest.mock import patch

if __package__:
    from . import cafe_motion as cm
else:
    import cafe_motion as cm


class CafeMotion(unittest.TestCase):
    def setUp(self):
        self.data = cm.example()
        self.frames = self.data["frames"]

    def predicted(self, at=1380, extra=0):
        return cm.predict(self.data, now_ms=at, extra_delay_ms=extra)

    def test_projection_and_delay(self):
        result = self.predicted()
        self.assertEqual(result["point"], [784, 442])
        self.assertEqual(result["decision"], "review")
        self.assertEqual(result["lead_ms"], 160)
        self.assertLessEqual(1381, result["expires_at_ms"])
        self.assertLessEqual(result["expires_at_ms"], 1415)
        self.assertFalse(result["input_sent"])
        self.assertTrue(result["offline"])
        self.assertEqual(self.predicted(extra=50)["point"], [804, 452])
        self.assertEqual(self.predicted(extra=-50)["point"], [764, 432])

    def test_two_frames(self):
        self.frames.pop(0)
        self.assertEqual(self.predicted()["point"], [784, 442])
        with self.assertRaises(ValueError):
            self.predicted(extra=30)

    def test_clock_and_demo_guard(self):
        with patch.object(cm.time, "monotonic_ns", return_value=1380_000_000):
            with self.assertRaises(ValueError):
                cm.predict(self.data)
            for obj in [self.data] + self.frames:
                obj["view"] = "fixed"
            result = cm.predict(self.data)
            self.assertFalse(result["offline"])
            self.assertEqual(result["point"], [784, 442])

    def test_identification_and_view(self):
        for key, value in (("view", "new"), ("target", "front"), ("clear", False),
                           ("anchors", [[330, 200], [1240, 290]]), ("neighbors", None),
                           ("neighbors", [[723, 411]]), ("neighbors", [[810, 455]])):
            with self.subTest(key=key, value=value), patch.dict(self.frames[-1], {key: value}):
                with self.assertRaises(ValueError):
                    self.predicted()

    def test_clock_and_input_rejection(self):
        for at in (1200, 1900, float("nan"), True):
            with self.subTest(at=at), self.assertRaises(ValueError):
                self.predicted(at)
        for extra in (-90, 251, float("inf"), "50"):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.predicted(extra=extra)

    def test_unsafe_geometry_and_jitter(self):
        for key, value in (("screen_px", [800, 450]), ("safe_box", [400, 220, 790, 650]),
                           ("safe_box", [0, 0, 1599, 899]), ("jitter_ms", 45),
                           ("straight", [[500, 300], [790, 445]]), ("delay_ms", 501)):
            with self.subTest(key=key, value=value), patch.dict(self.data, {key: value}):
                with self.assertRaises(ValueError):
                    self.predicted()

    def test_reversed_turning_or_inconsistent(self):
        for center in ([660, 399], [580, 340], [687, 393], [720, 410], [600, 350]):
            with self.subTest(center=center), patch.dict(self.frames[1], center=center):
                with self.assertRaises(ValueError):
                    self.predicted()
        self.frames.reverse()
        with self.assertRaises(ValueError):
            self.predicted()

    def test_cli(self):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(cm.Path, "read_text", return_value=json.dumps(self.data)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(cm.main(["sample.json", "--replay-at-ms", "1380",
                                      "--extra-delay-ms", "50"]), 0)
            self.assertEqual(cm.main(["sample.json", "--replay-at-ms", "2010"]), 2)
        self.assertEqual(json.loads(out.getvalue())["point"], [804, 452])
        self.assertEqual(json.loads(err.getvalue())["decision"], "stop")


if __name__ == "__main__":
    unittest.main()
