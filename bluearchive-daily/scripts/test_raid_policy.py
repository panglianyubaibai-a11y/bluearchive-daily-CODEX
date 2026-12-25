"""Offline policy tests with in-memory entries and no device or account."""
import argparse
import unittest

import raid_policy


class RaidPolicyTests(unittest.TestCase):
    def setUp(self):
        self.ticket = dict(raid_kind="total", boss="示例", difficulty="Torment",
                           tickets_before=3, mode="official", approve_one_ticket=True)
        self.resume = dict(raid_kind="total", boss="示例", difficulty="TM",
                           tickets_before=2, mode="official")
        self.assist = dict(room_action="ticket", assist_name="示例成员（泳装）",
                           assist_credits=40000, assist_cap=40000, approve_one_assist=True)

    def check(self, options, rows=(), effect="raid_ticket", action="tap", point=(4, 4)):
        return raid_policy.validate(ValueError, options, effect, action, rows,
                                    (16, 12), (2, 2, 8, 8), point)

    @staticmethod
    def row(entry, effect, data, status="verified"):
        return dict(action_id=entry, effect=effect, status=status, raid=data)

    def entry(self):
        return self.row("ticket", "raid_ticket", self.check(self.ticket))

    def reentry(self, name):
        return self.row(name, "raid_resume", self.check(self.resume, effect="raid_resume"))

    def hire(self, rows, **updates):
        return self.check(dict(self.assist, **updates), rows, "raid_assist")

    def test_ticket_cap_uses_canonical_difficulty_both_directions(self):
        for name, alias in [("Normal", "N"), ("Hard", "H"), ("VeryHard", "V H"),
                            ("Hardcore", "HC"), ("Extreme", "EX"), ("Insane", "INS"),
                            ("Torment", "ＴＭ"), ("Lunatic", "LUN"), ("VeryHard", "very-hard")]:
            with self.subTest(alias=alias):
                self.assertEqual(self.check(dict(self.ticket, difficulty=alias))["difficulty"], name)
                for prior, current in ((name, alias), (alias, name)):
                    old = self.row("ticket", "raid_ticket", dict(self.ticket, difficulty=prior))
                    with self.assertRaises(ValueError):
                        self.check(dict(self.ticket, difficulty=current), [old])
                    self.check(dict(self.ticket, difficulty=current, ticket_cap=2), [old])

    def test_ambiguous_difficulty_does_not_assume_a_fresh_cap(self):
        ambiguous = dict(self.ticket, difficulty="HD")
        with self.assertRaises(ValueError):
            self.check(ambiguous)
        with self.assertRaises(ValueError):
            self.check(self.ticket, [self.row("ticket", "raid_ticket", ambiguous)])
        self.check(dict(self.ticket, difficulty="Insane"), [self.entry()])

    def test_cli_assist_options(self):
        parser = argparse.ArgumentParser()
        raid_policy.arguments(parser)
        args = parser.parse_args(["--approve-one-assist", "--room-action", "ticket",
                                  "--assist-name", "示例成员", "--assist-credits", "35000",
                                  "--assist-cap", "40000"])
        result = self.check(vars(args), [self.entry()], "raid_assist")
        self.assertEqual(result["assist_entry"], "ticket")
        self.assertEqual(result["assist_credits"], 35000)
        self.assertEqual(result["room"]["difficulty"], "Torment")

    def test_payment_must_be_separate_named_approved_and_capped(self):
        for opts in (dict(assist_cap=39999), dict(assist_credits=-1), dict(assist_credits=0),
                     dict(assist_credits=True), dict(assist_cap=None), dict(assist_name="  "),
                     dict(approve_one_assist=False), dict(tickets_before=2), dict(approve_one_ticket=True)):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                self.hire([self.entry()], **opts)
        for action, point in [("swipe", (4, 4)), ("tap", (10, 10))]:
            with self.assertRaises(ValueError):
                self.check(self.assist, [self.entry()], "raid_assist", action, point)
        with self.assertRaises(ValueError):
            self.check(dict(self.ticket, assist_name="示例成员"))
        with self.assertRaises(ValueError):
            self.check(self.assist, effect="navigation")

    def test_latest_verified_official_room_is_required(self):
        for rows in [[], [dict(self.entry(), room_evidence="seen", status="sent_pending_verification")],
                     [self.entry(), self.reentry("resume")], [dict(self.entry(), status="failed")],
                     [self.row("ticket", "raid_mock", dict(self.resume, mode="mock"))],
                     [self.row("ticket", "raid_resume", dict(self.resume, mode="mock"))]]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.hire(rows)

    def test_resuming_never_renews_the_same_allowance(self):
        for first in [self.entry(), self.reentry("ticket")]:
            rows = [first, self.reentry("back")]
            hire = self.hire(rows, room_action="back")
            self.assertEqual(hire["assist_entry"], "ticket")
            rows.append(self.row("paid", "raid_assist", hire))
            rows.append(self.reentry("again"))
            with self.assertRaises(ValueError):
                self.hire(rows, room_action="again", assist_name="另一成员")
            rows.append(self.row("second", "raid_ticket",
                                 self.check(dict(self.ticket, ticket_cap=2), rows)))
            self.assertEqual(self.hire(rows, room_action="second")["assist_entry"], "second")


if __name__ == "__main__":
    unittest.main()
