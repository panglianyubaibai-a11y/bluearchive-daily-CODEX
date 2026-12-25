"""Test onboarding and replay without a device, account, or network."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from argparse import Namespace
import first_run as start, ba_daily as ba, yesod_check as yc
from test_ba_daily import FakeADB

class FirstContact(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        base=Path(t.name)/'私有 配置'
        base.mkdir()
        adb=base/'fake adb.exe'
        manager=base/'fake-manager.exe'
        for path in (adb,manager):
            path.touch()
        self.opts=Namespace(config=base/'config.json',adb=str(adb),manager=str(manager),
                  profile='shared',instance=None,serial=None)
        self.fake=FakeADB()
        self.mock=patch.object(ba.subprocess,'run',self.fake)
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def test_unique_profile_and_readonly_onboarding(self):
        opts=self.opts
        result=start.prepare(opts)
        self.assertEqual(result["size"],[16,12])
        self.assertFalse(result["profile_confirmed"])
        cfg=ba.load_json(opts.config)
        self.assertFalse(cfg["daily"]["tactical_drinks"]["enabled"])
        self.assertEqual(cfg["daily"]["bounty"]["stage_number"],7)
        with self.assertRaises(ba.SafetyError):
            start.prepare(opts)
        p=result["observed"]
        args=Namespace(config=opts.config,adb=None,manager=None,instance=None,profile=None,serial=None,
                       snapshot=p["snapshot"],sha256="0"*64,player_name="测试",uid="123")
        with self.assertRaises(ba.SafetyError):
            start.identify(args)
        self.assertEqual(ba.load_json(opts.config),cfg)
        args.sha256=p["sha256"]
        self.assertTrue(start.identify(args)["bound"])
        ba.Runtime(opts.config).require_binding()
        with self.assertRaises(ba.SafetyError):
            start.identify(args)
        self.assertEqual(self.fake.inputs,[])

    def test_ambiguous_instances(self):
        entries=[dict(index=i,is_android_started=True,adb_host_ip="127.0.0.1") for i in (0,1)]
        with patch.object(start,"run_argv",return_value=json.dumps(entries).encode()):
            with self.assertRaises(ba.SafetyError):
                start.prepare(self.opts)
        self.assertFalse(self.opts.config.exists())
        self.assertEqual(self.fake.inputs,[])

    def test_two_installations_one_running(self):
        options=self.opts
        hints=[dict(adb_path=options.adb,manager_path=options.manager),
               dict(adb_path=options.adb,manager_path="inactive")]
        options.adb=options.manager=None
        with patch.object(start,"candidates",return_value=hints),patch.object(start,"running",side_effect=[["0"],[]]):
            result=start.prepare(options)
        self.assertEqual(result["observed"]["device"]["instance_index"],0)
        self.assertEqual(self.fake.inputs,[])

    def test_wrong_foreground_or_remote(self):
        self.fake.package="other.game"
        with self.assertRaises(ba.SafetyError):
            start.prepare(self.opts)
        with self.assertRaises(ba.SafetyError):
            start.pick_pair(self.opts.adb,None,"10.1.2.3:5555")
        self.assertFalse(self.opts.config.exists())

    def test_raid_only(self):
        self.opts.profile="raid"
        start.prepare(self.opts)
        self.assertFalse(any(t["enabled"] for t in ba.load_json(self.opts.config)["daily"].values()))
        self.assertEqual(self.fake.inputs,[])

    def test_yesod(self):
        self.assertEqual([len(yc.table(t)) for t in range(1,5)],[91,37,32,30])
        self.assertEqual(yc.review(1,"02:02.600",4.42)["nearest_input"],51)
        self.assertFalse(yc.review(1,"02:02.600",4.42)["warnings"])
        self.assertTrue(yc.review(1,"02:02.833",3.66)["warnings"])
        self.assertTrue(yc.review(1,"02:00.066",card_still=True)["warnings"])
        self.assertTrue(yc.review(1,"01:43.400",red=True)["warnings"])
        self.assertFalse(yc.review(3,"02:00.066",card_still=True)["warnings"])
        self.assertEqual(self.fake.calls,[])

if __name__=="__main__":
    unittest.main()
