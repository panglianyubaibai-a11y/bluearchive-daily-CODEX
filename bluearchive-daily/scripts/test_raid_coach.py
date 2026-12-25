import json
import unittest
from pathlib import Path

if __package__:
    from .raid_coach import review, check
else:
    from raid_coach import review, check


EXAMPLE = Path(__file__).resolve().parents[1] / "presets" / "raid-axis.example.json"


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.room = self.data["rooms"][0]
        self.cast = self.room["teams"][0]["events"][0]

    def test_old_axis_keeps_rooms_and_teams_separate(self):
        first, second = review(self.data)["rooms"]
        self.assertEqual([t["damage"] for t in first["teams"]], [600000, 200000])
        self.assertEqual((first["damage"], second["damage"]), (800000, 150000))
        self.assertEqual(first["first_issue"]["reason"], "late")
        self.assertEqual(first["first_issue"]["cast_delta_ms"], 200)
        self.assertEqual(second["first_issue"]["reason"], "unrecorded")
        self.assertEqual(second["steps"][1]["issues"], ["target"])
        self.assertEqual(first["outcome"], "unverified")
        self.assertEqual(first["mode"], "unknown")

    def test_unknown_taps_are_not_casts(self):
        report = review(self.data, 200)["rooms"][0]
        self.assertEqual(report["first_issue"]["reason"], "input_only")
        self.assertEqual(report["steps"][3]["issues"], ["unknown"])
        self.assertIsNone(report["steps"][1]["cast_delta_ms"])

    def test_mismatch_explained_before_timing(self):
        self.cast.update(skill="乙", card="copy", target="乙")
        r = review(self.data)["rooms"][0]
        self.assertEqual(r["steps"][0]["issues"], ["skill", "card", "target"])
        self.assertEqual(r["first_issue"]["observed"], "乙")
        self.assertIsNone(r["first_issue"]["cast_delta_ms"])

    def test_cost_and_time(self):
        self.cast.update(cost=3, cast_time="03:41.500")
        self.assertEqual(review(self.data)["rooms"][0]["steps"][0]["issues"],
                         ["cost_low", "early"])
        self.cast.update(cost=None, cast_time=None)
        self.assertEqual(review(self.data)["rooms"][0]["steps"][0]["issues"],
                         ["cost_unknown", "time_unknown"])

    def test_result_needs_evidence_and_mode(self):
        self.room.update(result="clear", result_evidence="finish-1")
        with self.assertRaises(ValueError):
            review(self.data)
        self.room["teams"][-1]["remaining_hp"] = 0
        self.room["mode"] = "mock"
        self.assertEqual(review(self.data)["rooms"][0]["outcome"], "unverified")
        self.data["demo"] = False
        second = self.data["rooms"][1]
        second.update(mode="official", result="not_clear")
        first, other = review(self.data)["rooms"]
        self.assertEqual((first["mode"], first["outcome"]), ("mock", "clear"))
        self.assertEqual((other["mode"], other["outcome"]), ("official", "unverified"))
        second["result_evidence"] = "finish-2"
        self.assertEqual(review(self.data)["rooms"][1]["outcome"], "not_clear")
        self.room.pop("mode")
        self.assertEqual(review(self.data)["rooms"][0]["outcome"], "unverified")


class CheckTests(unittest.TestCase):
    def setUp(self):
        source = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.data = {"plan": source["plan"]}
        self.frame = dict(mode="mock", room="r1", team="t1", branch="A", step="p1-01",
                          phase="P1", target="本体", evidence="battle-01", verified=True,
                          active=True, already_released=False, target_verified=True, frame_age_ms=45,
                          confirmed_steps=[], time="03:41.300", latency_verified=True, latency_ms=200,
                          cost=4, cost_confidence=.91, clock_confidence=.95,
                          hand=[dict(skill="输出甲", card="copy", confidence=.95, price=3),
                                dict(skill="输出甲", card="original", confidence=.96, price=4),
                                dict(skill="控制丙", card="original", confidence=.98, price=3)])

    def evaluate(self, **kwargs):
        return check(self.data, {**self.frame, **kwargs})

    def test_slot_and_prediction(self):
        r = self.evaluate()
        self.assertEqual((r["decision"], r["slot"], r["predicted_cast_delta_ms"]), ("ready", 2, 0))
        self.assertEqual(self.evaluate(time="03:41.451")["decision"], "wait")
        self.assertEqual(self.evaluate(time="03:41.149")["decision"], "hold")
        self.assertEqual(self.evaluate(cost=3.9)["decision"], "wait")
        self.frame["hand"][1]["price"] = 5
        self.assertEqual(self.evaluate()["decision"], "wait")

    def test_verified_latency_only(self):
        self.assertEqual(check(self.data, self.frame, 0)["decision"], "hold")
        self.frame.pop("latency_ms")
        self.assertEqual(self.evaluate()["decision"], "hold")
        self.assertEqual(check(self.data, self.frame, 200)["decision"], "ready")
        self.frame["latency_verified"] = False
        self.assertEqual(check(self.data, self.frame, 200)["decision"], "hold")

    def test_copy_and_uniqueness(self):
        self.frame.update(step="p1-02", confirmed_steps=["p1-01"], time="03:37.800")
        self.assertEqual(self.evaluate()["reason"], "copy_unverified")
        self.frame["hand"][0]["source_verified"] = True
        self.assertEqual(self.evaluate()["slot"], 1)
        self.frame["hand"][1]["card"] = "copy"
        self.assertEqual(self.evaluate()["decision"], "hold")

    def test_reject_uncertain_or_mismatched(self):
        for key, value in dict(demo=True, mode="unknown", phase="P2", step="p1-03",
                               branch="X", hand=[], target="右柱", target_verified=False,
                               verified=1, active=False, already_released=True, frame_age_ms=601,
                               evidence="", cost=True, cost_confidence=.25, time="bad",
                               clock_confidence=float("nan"), latency_ms=-1).items():
            with self.subTest(field=key):
                self.assertEqual(self.evaluate(**{key:value})["decision"], "hold")
        self.frame["hand"][0]["confidence"] = .45
        self.assertEqual(self.evaluate()["decision"], "hold")

    def test_room_history_no_duplicate_or_cross_mode(self):
        self.data["rooms"] = [dict(room="r1", branch="A", mode="official",
                                  teams=[dict(team="t1", events=[])])]
        self.assertEqual(self.evaluate()["reason"], "room_mismatch_or_closed")
        self.data["rooms"][0]["mode"] = "mock"
        self.assertEqual(self.evaluate()["decision"], "ready")
        self.data["rooms"][0]["teams"][0]["events"].append(dict(step="p1-01",status="input_only"))
        self.assertEqual(self.evaluate()["decision"], "hold")
        self.assertEqual(self.evaluate(step="p1-02",confirmed_steps=["p1-01"])["reason"],
                         "prior_cast_uncertain")

    def test_cost_only_still_needs_a_valid_clock(self):
        self.frame.update(branch="B", step="p1-alt", confirmed_steps=["p1-01"], target="输出甲")
        self.frame["hand"][2].update(skill="治疗乙", price=2)
        self.frame.pop("latency_ms")
        self.assertEqual(self.evaluate()["decision"], "ready")
        self.assertEqual(self.evaluate(time=None)["decision"], "hold")


if __name__ == "__main__":
    unittest.main()
