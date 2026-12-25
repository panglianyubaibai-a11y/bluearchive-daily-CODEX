import json
from pathlib import Path
import unittest

from raid_axis import analyze, clock_ms

EXAMPLE = Path(__file__).resolve().parents[1] / "presets" / "raid-axis.example.json"


class AxisTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.first = self.data["rooms"][0]["teams"][0]["events"]

    def test_clock(self):
        self.assertEqual(clock_ms("01:00.010") - clock_ms("00:59.980"), 30)
        for value in ["02:60.000", "00:02.5", 130]:
            with self.assertRaises(ValueError):
                clock_ms(value)

    def test_example(self):
        first, second = analyze(self.data)["rooms"]
        self.assertEqual(first["damage"], 800000)
        self.assertEqual(second["damage"], 150000)
        self.assertEqual([t["damage"] for t in first["teams"]], [600000, 200000])
        self.assertEqual([s["cast_delta_ms"] for s in first["steps"]], [200, None, -200, None])
        self.assertEqual([s["status"] for s in first["steps"]], ["cast","input_only","cast","unknown"])
        self.assertEqual(first["steps"][0]["cost_delta"], 0.2)
        self.assertEqual(second["steps"][1]["deviations"], ["target"])
        self.assertEqual(second["steps"][1]["status"], "cast")

    def test_skipped_duplicate_skill(self):
        del self.first[0]
        rows = analyze(self.data)["rooms"][0]["steps"]
        self.assertEqual(rows[0]["status"], "unrecorded")
        self.assertEqual(rows[2]["cast_delta_ms"], -200)

    def test_ambiguous(self):
        self.first[2]["step"] = "p1-01"
        with self.assertRaises(ValueError):
            analyze(self.data)

    def test_copy_is_distinct(self):
        self.first[0]["card"] = "copy"
        row = analyze(self.data)["rooms"][0]["steps"][0]
        self.assertEqual(row["deviations"], ["card"])
        self.assertIsNone(row["cast_delta_ms"])

    def test_no_receipt(self):
        self.first[0]["evidence"] = ""
        with self.assertRaises(ValueError):
            analyze(self.data)

    def test_room_reset(self):
        self.data["rooms"][0]["teams"][1]["remaining_hp"] = 1000000
        with self.assertRaises(ValueError):
            analyze(self.data)

    def test_branch_typo(self):
        self.data["rooms"][0]["branch"] = "C"
        with self.assertRaises(ValueError):
            analyze(self.data)

    def test_no_intermediate_hp(self):
        self.data["rooms"][0]["teams"][0]["remaining_hp"] = None
        first = analyze(self.data)["rooms"][0]
        self.assertEqual(first["damage"], 800000)
        self.assertEqual([t["damage"] for t in first["teams"]], [None, None])


if __name__ == "__main__":
    unittest.main()
