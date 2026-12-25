"""Offline calibration, real adapter with a fake ADB, and policy consumption."""
import tempfile
import unittest
from pathlib import Path
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import cafe_motion
import learning as L
import test_ba_daily as fake
import test_raid_coach as raid_example


class Lessons(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.c = L.Coach(self.root, L.digest("device-a"))

    def record(self, i, value, kind="daily", base=1500, group=None):
        files = []
        for f in ["before", "end"]:
            p = self.root / (kind + str(i) + f)
            p.write_text(p.name, "utf8")
            files.append(self.c.evidence(p))
        return self.c.record(kind, "room-v1", group or "r"+str(i), "train" if i%6 < 3 else "test",
                             value, base, "test", files, f"{kind}-{i}")

    def fit(self, kind="daily", base=1500, value=550, start=0):
        for i in range(start, start + 6):
            self.record(i, value, kind, base)
        return self.c.fit(kind, "room-v1", base)

    def test_demo(self):
        report = L.demo()
        self.assertEqual(report["next_run"]["ms"], 675)
        self.assertFalse(report["input_sent"] or report["active_after"])

    def test_independent_sets(self):
        self.record(0, 500)
        with self.assertRaises(ValueError):
            self.record(3, 520, group="r0")
        self.assertEqual(self.c.fit("daily","room-v1",1500)["state"], "pending")
        with self.assertRaises(ValueError):
            self.record(4, -10)
        with self.assertRaises(ValueError):
            self.record(4, 3, "cafe", 300)
        with self.assertRaises(ValueError):
            self.c.get("reviews","../evil")

    def test_regression_rejected(self):
        for i in range(6):
            self.record(i, 400 if i<3 else 480)
        report = self.c.fit("daily", "room-v1", 1500)
        self.assertEqual(report["after"]["too_early"], 3)
        with self.assertRaises(ValueError):
            self.c.promote(report["candidate"])
        self.assertEqual(self.c.status(), {})

    def test_restore_prior_and_no_repromote(self):
        old = self.fit()["candidate"]
        self.c.promote(old)
        new = self.fit(base=625, value=250, start=6)["candidate"]
        self.c.promote(new)
        with self.assertRaises(ValueError):
            self.c.rollback("daily", "room-v1", old, "wrong version")
        self.c.rollback("daily", "room-v1", new, "regression")
        self.assertEqual(self.c.recall("daily", "room-v1")["candidate"], old)
        with self.assertRaises(ValueError):
            self.c.promote(new)

    def test_change_of_device_scene_code_evidence(self):
        cid = self.fit()["candidate"]
        self.c.promote(cid)
        self.assertIsNone(L.Coach(self.root, L.digest("other")).recall("daily", "room-v1"))
        self.assertIsNone(self.c.recall("daily", "room-v2"))
        with patch.object(L, "revision", return_value="new"):
            self.assertTrue(self.c.status()["daily/room-v1"]["disabled"])
        (self.root / "daily4end").write_text("changed", "utf8")
        self.assertTrue(self.c.status()["daily/room-v1"]["disabled"])
        self.c.rollback("daily", "room-v1", cid, "changed evidence")

    def test_actual_raid_advice(self):
        example = raid_example.CheckTests()
        example.setUp()
        del example.frame["latency_ms"]
        args = SimpleNamespace(kind="raid", scene="room-v1", axis=self.root/"plan", frame=self.root/"frame")
        L.atomic(args.axis,example.data)
        L.atomic(args.frame,example.frame)
        self.assertEqual(L.advise(self.c, args)["recommendation"]["decision"], "hold")
        self.c.promote(self.fit("raid", 0, 200)["candidate"])
        result = L.advise(self.c, args)
        self.assertEqual(result["recommendation"]["decision"],"ready")
        self.assertEqual(result["recommendation"]["predicted_cast_delta_ms"],0)
        self.assertFalse(result["input_sent"])

    def test_actual_motion_advice(self):
        args = SimpleNamespace(kind="cafe", scene="room-v1", axis=None, frame=self.root/"frame")
        L.atomic(args.frame,cafe_motion.example())
        self.c.promote(self.fit("cafe", 0, 50)["candidate"])
        original = cafe_motion.predict
        with patch.object(cafe_motion, "predict", side_effect=lambda data, **kw: original(data, now_ms=1380, **kw)):
            result = L.advise(self.c,args)
        self.assertEqual(result["recommendation"]["point"],[804,452])
        self.assertFalse(result["input_sent"])


class Ledger(unittest.TestCase):
    def setUp(self):
        self.case = f= fake.AdapterTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.coach=L.for_runtime(f.runtime)
        self.patcher=patch.object(fake.ba.time,"sleep")
        self.sleep=self.patcher.start()
        self.sleep.side_effect=lambda sec: setattr(f, "now", f.now+timedelta(seconds=sec))
        self.addCleanup(self.patcher.stop)

    def step(self,i,known=True,**kwargs):
        f=self.case
        source=fake.png(lambda x,y:(i,50,80))
        f.fake.frames.extend([source,source,fake.png(lambda x,y:(i,60,90))])
        shot=f.runtime.capture()
        result=f.request(shot,"nav-"+str(i),"navigation",learn_scene="cafe-open-v1",**kwargs)
        if known:
            f.now+=timedelta(seconds=1)
            f.runtime.resolve(result["action_id"],"verified" if i<6 else "failed",result["after"]["snapshot"],"checked")
        return result

    def review(self,i,fault=False):
        return L.collect(self.case.runtime,self.coach, SimpleNamespace(
            kind="daily",scene="cafe-open-v1",split="feedback" if fault else "train" if i<3 else "test",
            cycle=None,action="nav-"+str(i),run=str(i),observed_ms=700 if fault else 500,
            baseline_ms=575 if fault else 1500,note="synthetic test",fault=fault))

    def test_bound_input_and_attributed_failure(self):
        for i in range(6):
            self.step(i,settle_ms=1500)
            self.review(i)
        cid=self.coach.fit("daily","cafe-open-v1",1500)["candidate"]
        self.coach.promote(cid)
        f=self.case
        f.fake.runtime=f.runtime=fake.ba.Runtime(f.config_path,now=lambda:f.now)
        self.assertEqual(f.runtime.status()["learning"]["daily/cafe-open-v1"]["candidate"],cid)
        action=self.step(6)
        self.sleep.assert_called_with(.575)
        self.assertEqual(action["applied_policy"]["candidate"],cid)
        self.assertEqual(L.diagnose(f.runtime)["review_queue"][0]["action"],"nav-6")
        self.assertIsNone(self.review(6,True)["rollback"]["active"])
        self.assertEqual(self.step(7,known=False)["settle_ms"],0)
        self.assertEqual(len(f.fake.inputs),8)

    def test_real_sampling_path(self):
        f=self.case
        with patch.object(fake.ba.time, "monotonic", side_effect=[10,10,10.33,10.34,10.66,10.67,10.95,10.96,11.27,11.3,11.54]):
            act=self.step(0,known=False,settle_ms=1500,probe_ready=True)
        self.assertEqual(len(act["ready_samples"]),5)
        f.runtime.resolve("nav-0","verified",act["ready_samples"][0]["snapshot"],"first loaded frame")
        r=L.collect(f.runtime,self.coach,SimpleNamespace(kind="daily",scene="cafe-open-v1",split="train",
          cycle=None,action="nav-0",run="r1",observed_ms=None,baseline_ms=1500,note="loaded",fault=False))
        self.assertEqual(r["measured_ms"],330)
        self.assertEqual(r["evaluation"]["state"],"pending")
        self.assertEqual(len(f.fake.inputs),1)

    def test_pending_excluded_and_resource_unchanged(self):
        self.step(0,known=False,settle_ms=1500)
        with self.assertRaises(ValueError):
            self.review(0)
        f=self.case
        self.assertEqual(L.diagnose(f.runtime)["review_queue"][0]["issue"],"unresolved_no_retry")
        with self.assertRaises(fake.ba.SafetyError):
            f.request(f.runtime.capture(),effect="mail",learn_scene="mail-read-v1")
        self.assertEqual(len(f.fake.inputs),1)


if __name__=="__main__":
    unittest.main()
