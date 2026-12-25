"""Offline tests only: every subprocess call is replaced with a fake ADB."""
import contextlib
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zlib

spec = importlib.util.spec_from_file_location("ba_daily", Path(__file__).with_name("ba_daily.py"))
ba = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ba)


def png(pixel=lambda x, y: (40, 80, 120), width=16, height=12):
    def chunk(kind, value):
        return struct.pack(">I", len(value)) + kind + value + struct.pack(">I", zlib.crc32(kind + value) & 0xffffffff)
    rows = b"".join(b"\0" + bytes(channel for x in range(width) for channel in pixel(x, y)) for y in range(height))
    return (ba.PNG_SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class FakeADB:
    def __init__(self):
        self.frames = []
        self.inputs = []
        self.calls = []
        self.runtime = None
        self.package = "com.RoamingStar.BlueArchive"
        self.failure_on_input = False

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        assert isinstance(argv, list) and not kwargs.get("shell"), "subprocess must use argv without a shell"
        output = b""
        if "info" in argv:
            output = json.dumps({"index": 0, "is_android_started": True,
                                 "adb_host_ip": "127.0.0.1", "adb_port": 16444}).encode()
        elif "connect" in argv:
            output = b"connected to 127.0.0.1:16444"
        elif "get-state" in argv:
            output = b"device\n"
        elif "dumpsys" in argv:
            output = ("mResumedActivity: ActivityRecord{fake u0 " + self.package + "/.MainActivity t1}\n").encode()
        elif "screencap" in argv:
            output = self.frames.pop(0) if self.frames else png()
        elif "input" in argv:
            # The pending checkpoint and pending log must already be flushed.
            ledger = ba.load_json(self.runtime.ledger_path)
            assert any(row["status"] == "pending" or row.get("pause")=="pending" for row in ledger["actions"].values())
            assert "input_pending" in self.runtime.events_path.read_text(encoding="utf-8")
            self.inputs.append(argv)
            if self.failure_on_input:
                raise subprocess.TimeoutExpired(argv, 20)
        else:
            raise AssertionError("Unexpected command in offline test: " + repr(argv))
        return subprocess.CompletedProcess(argv, 0, output, b"")


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.now = datetime(2026, 10, 22, 12, 0, 0, tzinfo=timezone(timedelta(hours=8)))
        self.config = {
            "profile_confirmed": True,
            "device": {"adb_path": "fake-adb", "manager_path": "fake-manager",
                       "instance_index": 0, "adb_serial": "", "package_name": "com.RoamingStar.BlueArchive",
                       "expected_screenshot_size": [16, 12]},
            "account": {"expected_player_name": "TEST ACCOUNT", "expected_uid": "TEST UID"},
            "budgets": {"premium": 0},
            "daily": {effect: {"enabled": True} for effect in ba.RESOURCE_EFFECTS},
            "storage": {"output_dir": "output"},
        }
        self.config_path = self.root / "config.json"
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        self.fake = FakeADB()
        self.patcher = patch.object(ba.subprocess, "run", self.fake)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.runtime = ba.Runtime(self.config_path, now=lambda: self.now)
        self.fake.runtime = self.runtime
        self.bind(self.runtime)
        self.fake.calls.clear()

    def bind(self, runtime):
        shot = runtime.capture("own_profile")
        return runtime.bind(shot["snapshot"], shot["sha256"], "TEST ACCOUNT", "TEST UID")

    def request(self, snapshot, action_id="one", effect="mail", **kwargs):
        values = dict(action_id=action_id, effect=effect, action="tap", point=[8, 8],
                      snapshot=snapshot["snapshot"], expected_screen_sha256=snapshot["sha256"],
                      guard=[0, 0, 4, 4])
        if effect in ("normal_credit_shop","lessons","bounty","scrimmage","arena"):
            values.update(guard=[6,6,11,11],context_guard=[0,0,4,4])
        values.update(kwargs)
        return self.runtime.act(**values)

    def raid_request(self, shot, effect="raid_mock", key="entry", **kw):
        vals=dict(boss="sample", difficulty="Insane", raid_kind="total", mode="mock",
                  tickets_before=2, guard=[6,6,11,11], context_guard=[0,0,5,5])
        vals.update(kw)
        return self.request(shot, key, effect, **vals)

    def test_free_entry_and_room_must_match(self):
        shot=self.runtime.capture()
        for values in [dict(mode="official"),dict(raid_kind="grand"),dict(approve_one_ticket=True)]:
            with self.assertRaises(ba.SafetyError):
                self.raid_request(shot,**values)
        self.assertEqual(len(self.fake.inputs),0)
        self.raid_request(shot,raid_kind="grand",armor="purple",tickets_before=0)
        self.now+=timedelta(seconds=1)
        proof=self.runtime.capture()
        with self.assertRaises(ba.SafetyError):
            self.runtime.resolve("entry","verified",proof["snapshot"],"room",tickets_after=1)
        self.runtime.resolve("entry","verified",proof["snapshot"],"room",tickets_after=0)
        self.assertEqual(len(self.fake.inputs),1)

    def test_not_paid_without_approval_and_two_guards(self):
        shot=self.runtime.capture()
        for values in [{},{"approve_one_ticket":True,"tickets_before":0},
                       {"approve_one_ticket":True,"context_guard":None},
                       {"approve_one_ticket":True,"context_guard":[6,6,11,11]}]:
            with self.assertRaises(ba.SafetyError):
                self.raid_request(shot,"raid_ticket",mode="official",**values)
        self.assertEqual(len(self.fake.inputs),0)

    def test_hidden_tickets_while_fighting_and_single_entry(self):
        shot=self.runtime.capture()
        self.raid_request(shot,"raid_ticket",mode="official",approve_one_ticket=True)
        self.now+=timedelta(seconds=1)
        screen=self.runtime.capture()
        self.runtime.resolve("entry","entered",screen["snapshot"],"visible active room")
        with self.assertRaises(ba.SafetyError):
            self.request(screen,"bonus","mail")
        cast=dict(action="swipe",end=[3,3],guard=[6,6,12,11],card="sample original",target="boss")
        with self.assertRaises(ba.SafetyError):
            self.request(screen,"wrong","raid_cast",room_action="other",**cast)
        self.request(screen,"cast1","raid_cast",room_action="entry",**cast)
        self.now+=timedelta(seconds=1)
        result=self.runtime.capture()
        self.runtime.resolve("cast1","verified",result["snapshot"],"animation observed")
        with self.assertRaises(ba.SafetyError):
            self.runtime.resolve("entry","failed",result["snapshot"],"defeat",tickets_after=2)
        self.runtime.resolve("entry","verified",result["snapshot"],"defeat. one consumed",tickets_after=1)
        with self.assertRaisesRegex(ba.SafetyError,"cap reached"):
            self.raid_request(result,"raid_ticket",key="duplicate",mode="official",approve_one_ticket=True,tickets_before=1)
        self.assertEqual(len(self.fake.inputs),2)

    def test_separate_assist_charge_is_guarded_and_limited(self):
        self.raid_request(self.runtime.capture(), "raid_ticket",mode="official",approve_one_ticket=True)
        self.now+=timedelta(seconds=1)
        after=self.runtime.capture()
        self.runtime.resolve("entry","verified",after["snapshot"],"ticket spent",tickets_after=1)
        args=dict(room_action="entry",assist_name="sample",assist_credits=40,assist_cap=40,
                  approve_one_assist=True,guard=[6,6,11,11])
        with self.assertRaisesRegex(ba.SafetyError,"context-guard"):
            self.request(after,"assist","raid_assist",**args)
        args["context_guard"]=[0,0,4,4]
        self.request(after,"assist","raid_assist",**args)
        self.now+=timedelta(seconds=1)
        result=self.runtime.capture()
        self.runtime.resolve("assist","verified",result["snapshot"],"checked credits and assistance")
        with self.assertRaisesRegex(ba.SafetyError,"already recorded"):
            self.request(result,"again","raid_assist",**args)
        self.assertEqual(len(self.fake.inputs),2)

    def test_resume_is_free_and_no_paying_option(self):
        shot=self.runtime.capture()
        with self.assertRaises(ba.SafetyError):
            self.raid_request(shot,"raid_resume",mode="official",approve_one_ticket=True)
        self.raid_request(shot,"raid_resume",mode="official",tickets_before=0)
        self.assertEqual(len(self.fake.inputs),1)

    def test_ticket_cost_uses_actual_quote(self):
        shot=self.runtime.capture()
        with self.assertRaises(ba.SafetyError):
            self.request(shot,"b","bounty",ap_cost=1)
        with self.assertRaises(ba.SafetyError):
            self.request(shot,"s","scrimmage")
        self.runtime.config["daily"]["scrimmage"]["allow_AP_cost"]=True
        self.request(shot,"s","scrimmage",ap_cost=30)
        self.assertEqual(self.runtime.read_ledger()["actions"]["s"]["ap_cost"],30)

    def test_sensitive_confirmations_need_button_and_cost(self):
        shot=self.runtime.capture()
        for params in (dict(context_guard=None),dict(context_guard=[6,6,11,11]),
                       dict(point=[0,0]),dict(action="back",point=None)):
            with self.assertRaises(ba.SafetyError):
                self.request(shot,"b","bounty",ap_cost=0,**params)
        self.assertEqual(self.fake.inputs,[])

    def test_guard_changed_on_second_region(self):
        shot=self.runtime.capture()
        self.fake.frames.append(png(lambda x,y:(0,0,0) if x<5 and y<5 else (40,80,120)))
        with self.assertRaisesRegex(ba.SafetyError,"guard region changed"):
            self.raid_request(shot,"raid_ticket",mode="official",approve_one_ticket=True)
        self.assertEqual(len(self.fake.inputs),0)

    def cast_with_pause(self, changed=False):
        self.runtime.device_config["expected_screenshot_size"]=[160,90]
        pic=png(width=160,height=90)
        self.fake.frames=[pic,pic,pic,pic]
        self.raid_request(self.runtime.capture())
        self.now+=timedelta(seconds=1)
        proof=self.runtime.capture()
        self.runtime.resolve("entry","verified",proof["snapshot"],"simulation",tickets_after=2)
        third=png(lambda x,y:(0,0,0) if x>=140 and y<15 else (40,80,120),160,90) if changed else pic
        self.fake.frames=[pic,pic,third,pic]
        return self.request(self.runtime.capture(),"play","raid_cast",action="swipe",room_action="entry",
                            point=[115,75],end=[67,28],card="test original",target="boss",
                            guard=[105,71,120,80],pause_guard=[143,2,156,14])

    def test_pause_suppressed_if_icon_disappears(self):
        result=self.cast_with_pause(changed=True)
        self.assertEqual(result["pause"],"skipped_unstable")
        self.assertEqual(len(self.fake.inputs),2)

    def test_pause_is_a_single_bounded_tap(self):
        result=self.cast_with_pause()
        self.assertEqual(result["pause"],"sent_unverified")
        self.assertTrue(result["pre_pause_snapshot"])
        self.assertEqual(len(self.fake.inputs),3)
        self.assertEqual(self.fake.inputs[-1][-3:],["tap","149","8"])

    def test_no_paid_options_on_daily(self):
        with self.assertRaises(ba.SafetyError):
            self.request(self.runtime.capture(),effect="navigation",approve_one_ticket=True)
        self.assertEqual(self.fake.inputs,[])

    def test_raid_cast_does_not_unlock_extra_entry(self):
        self.raid_request(self.runtime.capture())
        self.now+=timedelta(seconds=1)
        screen=self.runtime.capture()
        self.runtime.resolve("entry","entered",screen["snapshot"],"room seen")
        with self.assertRaises(ba.SafetyError):
            self.raid_request(screen,"raid_ticket",key="retry",mode="official",approve_one_ticket=True)
        self.assertEqual(len(self.fake.inputs),1)

    def test_cycle_midnight_and_four_am(self):
        zone = ba.get_timezone("Asia/Shanghai")
        for hour, minute, expected in ((0, 0, "2026-10-21"), (3, 59, "2026-10-21"), (4, 0, "2026-10-22")):
            moment = datetime(2026, 10, 22, hour, minute, tzinfo=zone)
            self.assertEqual(ba.cycle_date(moment, zone), expected)
        self.assertEqual(self.fake.calls, [])

    def test_pending_blocks_other_resource_input(self):
        before = self.runtime.capture()
        result = self.request(before)
        self.assertEqual(result["status"], "sent_pending_verification")
        with self.assertRaisesRegex(ba.SafetyError, "Resolve existing"):
            self.request(before, action_id="two", effect="lessons")
        self.assertEqual(len(self.fake.inputs), 1)

    def test_duplicate_id_never_sends_again_after_resolution(self):
        before = self.runtime.capture()
        self.request(before)
        self.now += timedelta(seconds=1)
        after = self.runtime.capture("manual_verification")
        self.runtime.resolve("one", "failed", after["snapshot"], "Offline test: result did not occur")
        with self.assertRaisesRegex(ba.SafetyError, "already recorded"):
            self.request(after)
        self.assertEqual(len(self.fake.inputs), 1)

    def test_hash_binding_mismatch_has_no_input(self):
        before = self.runtime.capture()
        with self.assertRaisesRegex(ba.SafetyError, "Expected hash differs"):
            self.request(before, expected_screen_sha256="0" * 64)
        self.assertEqual(self.fake.inputs, [])
        self.assertFalse(self.runtime.read_ledger()["actions"])

    def test_roi_mismatch_has_no_input(self):
        before = self.runtime.capture()
        self.fake.frames = [png(lambda x, y: (255, 255, 255))]
        with self.assertRaisesRegex(ba.SafetyError, "guard region changed"):
            self.request(before)
        self.assertEqual(self.fake.inputs, [])

    def test_different_full_image_same_roi_is_allowed(self):
        before = self.runtime.capture()
        changed = png(lambda x, y: (40, 80, 120) if x < 4 and y < 4 else (220, 10, 10))
        self.assertNotEqual(ba.digest(changed), before["sha256"])
        self.fake.frames = [changed, changed]
        self.request(before)
        self.assertEqual(len(self.fake.inputs), 1)
        entry = self.runtime.read_ledger()["actions"]["one"]
        self.assertEqual(entry["guard_error"], 0)

    def test_profile_unconfirmed_only_readonly(self):
        before = self.runtime.capture()
        self.runtime.config["profile_confirmed"] = False
        self.runtime.status()
        with self.assertRaisesRegex(ba.SafetyError, "profile_confirmed"):
            self.request(before)
        self.assertEqual(self.fake.inputs, [])

    def test_account_budget_and_task_flags_block_input(self):
        before = self.runtime.capture()
        self.runtime.config["account"]["expected_uid"] = ""
        with self.assertRaisesRegex(ba.SafetyError, "expected_uid"):
            self.request(before)
        self.runtime.config["account"]["expected_uid"] = "TEST UID"
        self.runtime.config["budgets"]["premium"] = 1
        with self.assertRaisesRegex(ba.SafetyError, "premium"):
            self.request(before)
        self.runtime.config["budgets"]["premium"] = 0
        self.runtime.config["daily"]["mail"]["enabled"] = False
        with self.assertRaisesRegex(ba.SafetyError, "not enabled"):
            self.request(before)
        self.assertEqual(self.fake.inputs, [])

    def test_foreground_changed_has_no_input(self):
        before = self.runtime.capture()
        self.fake.package = "com.example.other"
        with self.assertRaisesRegex(ba.SafetyError, "foreground"):
            self.request(before)
        self.assertEqual(self.fake.inputs, [])

    def test_ledger_survives_new_runtime_in_same_cycle(self):
        before = self.runtime.capture()
        self.request(before)
        other = ba.Runtime(self.config_path, now=lambda: self.now)
        self.assertEqual(other.folder, self.runtime.folder)
        self.assertEqual(other.read_ledger()["actions"]["one"]["status"], "sent_pending_verification")

    def test_pending_survives_reset_and_new_evidence_resolves_old_ledger(self):
        self.now = self.now.replace(hour=3, minute=59, second=59)
        old = ba.Runtime(self.config_path, now=lambda: self.now)
        self.runtime = old
        self.fake.runtime = old
        before = old.capture("before_reset")
        self.bind(old)
        self.request(before)
        self.assertEqual(old.cycle, "2026-10-21")
        self.now = self.now.replace(hour=4, minute=1, second=0)
        current = ba.Runtime(self.config_path, now=lambda: self.now)
        self.runtime = current
        self.fake.runtime = current
        status = current.status()
        self.assertEqual(len(status["historical_unresolved"]), 1)
        self.assertEqual(status["historical_unresolved"][0]["ledger_cycle"], "2026-10-21")
        fresh = current.capture("after_reset")
        self.bind(current)
        with self.assertRaisesRegex(ba.SafetyError, "Resolve existing"):
            self.request(fresh, action_id="new_resource")
        self.assertEqual(len(self.fake.inputs), 1)
        navigation = self.request(fresh, action_id="inspect_after_reset", effect="navigation")
        self.assertEqual(len(self.fake.inputs), 2)
        # Turning the resource task off cannot prevent accounting for its result.
        current.config["daily"]["mail"]["enabled"] = False
        result = current.resolve("one", "verified", navigation["after"]["snapshot"],
                                 "Current screenshot and inventory verify the previous-cycle claim",
                                 ledger_cycle="2026-10-21")
        self.assertEqual(result["ledger_cycle"], "2026-10-21")
        self.assertEqual(current.read_ledger("2026-10-21")["actions"]["one"]["status"], "verified")
        self.assertNotIn("one", current.read_ledger()["actions"])
        self.assertEqual(current.status()["historical_unresolved"], [])
        with self.assertRaisesRegex(ba.SafetyError, "Daily reset"):
            old.act("one", "mail", "tap", before["snapshot"], before["sha256"],
                    guard=[0, 0, 4, 4], point=[8, 8])
        self.assertEqual(len(self.fake.inputs), 2)
        # Historical IDs are not globally banned: a new cycle has its own ledger.
        current.config["daily"]["mail"]["enabled"] = True
        self.request(fresh, action_id="one")
        self.assertEqual(len(self.fake.inputs), 3)
        self.assertEqual(current.read_ledger("2026-10-21")["actions"]["one"]["status"], "verified")

    def test_future_invalid_and_traversal_ledger_cycles_are_rejected(self):
        for cycle in ("2026-10-23", "2026-02-30", "../2026-10-21", "2026-1-01", "/tmp"):
            with self.subTest(cycle=cycle), self.assertRaises(ba.SafetyError):
                self.runtime.resolve("one", "failed", "does-not-exist.json", "test", ledger_cycle=cycle)
        self.assertEqual(self.fake.calls, [])

    def test_original_cycle_post_action_evidence_can_resolve_after_reset(self):
        self.now = self.now.replace(hour=3, minute=59, second=50)
        old = ba.Runtime(self.config_path, now=lambda: self.now)
        self.runtime = old
        self.fake.runtime = old
        before = old.capture()
        self.bind(old)
        self.request(before)
        self.now += timedelta(seconds=1)
        original_proof = old.capture("original_cycle_result")
        self.now = self.now.replace(hour=4, minute=1, second=0)
        current = ba.Runtime(self.config_path, now=lambda: self.now)
        current.resolve("one", "failed", original_proof["snapshot"],
                        "Original-cycle post-action result verified manually", "2026-10-21")
        self.assertEqual(current.read_ledger("2026-10-21")["actions"]["one"]["status"], "failed")
        self.assertEqual(len(self.fake.inputs), 1)

    def test_stale_observation_has_no_input(self):
        before = self.runtime.capture()
        self.now += timedelta(seconds=46)
        with self.assertRaisesRegex(ba.SafetyError, "expired"):
            self.request(before)
        self.assertEqual(self.fake.inputs, [])

    def test_failed_input_stays_pending_and_is_never_resent(self):
        before = self.runtime.capture()
        self.fake.failure_on_input = True
        with self.assertRaisesRegex(ba.SafetyError, "uncertain"):
            self.request(before)
        self.assertEqual(self.runtime.read_ledger()["actions"]["one"]["status"], "result_unknown")
        with self.assertRaisesRegex(ba.SafetyError, "already recorded"):
            self.request(before)
        self.assertEqual(len(self.fake.inputs), 1)

    def test_evidence_must_be_after_action(self):
        before = self.runtime.capture()
        self.request(before)
        with self.assertRaisesRegex(ba.SafetyError, "captured after"):
            self.runtime.resolve("one", "verified", before["snapshot"], "Not valid proof")

    def test_manager_port_is_discovered(self):
        self.runtime.capture()
        self.assertEqual(self.runtime.device.serial, "127.0.0.1:16444")

    def test_other_uid_cannot_use_bound_screen_or_previous_ledger(self):
        shot = self.runtime.capture("reviewed")
        self.request(shot)
        self.config["account"]["expected_uid"] = "ANOTHER UID"
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")
        other = ba.Runtime(self.config_path, now=lambda: self.now)
        self.assertNotEqual(other.folder, self.runtime.folder)
        with self.assertRaises(ba.SafetyError):
            other.bind(shot["snapshot"], shot["sha256"], "TEST ACCOUNT", "ANOTHER UID")
        with self.assertRaisesRegex(ba.SafetyError, "bind"):
            other.act("new", "mail", "tap", shot["snapshot"], shot["sha256"], [0,0,4,4], point=[2,2])
        self.assertEqual(len(self.fake.inputs), 1)

    def test_shop_budget_counts_prior_verified_quote(self):
        self.runtime.config["daily"]["normal_credit_shop"]["max_credits_spend"] = 15
        shot = self.runtime.capture()
        self.request(shot, effect="normal_credit_shop", credits_cost=10)
        self.now += timedelta(seconds=1)
        after = self.runtime.capture()
        self.runtime.resolve("one", "verified", after["snapshot"], "Reviewed item and balance change 10")
        with self.assertRaisesRegex(ba.SafetyError, "credit budget"):
            self.request(after, action_id="two", effect="normal_credit_shop", credits_cost=6)
        self.assertEqual(len(self.fake.inputs), 1)

    def test_tactical_refresh_rejected_even_if_old_flag_enabled(self):
        shot = self.runtime.capture()
        self.runtime.config["daily"]["tactical_refresh"] = {"enabled": True}
        with self.assertRaisesRegex(ba.SafetyError, "Unknown resource"):
            self.request(shot, effect="tactical_refresh")
        self.assertEqual(self.fake.inputs, [])

    def test_pinch_validates_touch_layout(self):
        from mumu_pinch import touch_path
        details = ('add device 1: /dev/input/event3\n name: "Xiaomi Input"\n'
                   ' ABS_MT_SLOT: min 0, max 2\n ABS_MT_TRACKING_ID: min 0, max 200\n'
                   ' ABS_MT_POSITION_X: min 0, max 900\n ABS_MT_POSITION_Y: min 0, max 1600\n'
                   ' BTN_TOUCH INPUT_PROP_DIRECT')
        view = 'Viewport INTERNAL: isActive=[1] orientation=1 logicalFrame=[0, 0, 1600, 900]'
        self.assertEqual(touch_path(details, view), "/dev/input/event3")
        with self.assertRaises(ValueError):
            touch_path(details.replace('max 900','max 1599'), view)
        with self.assertRaises(ValueError):
            touch_path(details, view.replace('orientation=1', 'orientation=0'))

    def test_status_and_help_do_not_connect(self):
        self.runtime.status()
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            ba.main(["--help"])
        self.assertEqual(stopped.exception.code, 0)
        self.assertEqual(self.fake.calls, [])

    def test_timezone_fallback_is_shanghai_only(self):
        with patch.object(ba, "ZoneInfo", side_effect=ba.ZoneInfoNotFoundError()):
            self.assertEqual(ba.get_timezone("Asia/Shanghai").utcoffset(None), timedelta(hours=8))
            with self.assertRaisesRegex(ba.SafetyError, "install tzdata"):
                ba.get_timezone("Europe/Paris")


if __name__ == "__main__":
    unittest.main(verbosity=2)
