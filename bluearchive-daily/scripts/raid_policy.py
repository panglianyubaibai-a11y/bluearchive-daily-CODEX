"""Manual attestations plus bounded, local checks for supervised Blue Archive runs.
Nothing here recognizes a screenshot, authorizes a run or contacts ADB.
"""
from __future__ import annotations
import unicodedata

ENTRIES = ("raid_mock", "raid_ticket", "raid_resume")
RAID = (*ENTRIES, "raid_cast", "raid_assist")
ASSIST_OPTIONS = {"assist_name", "assist_credits", "assist_cap", "approve_one_assist"}
DIFFICULTY = {
    alias: name
    for name, short in (
        ("Normal", "n"), ("Hard", "h"), ("VeryHard", "vh"), ("Hardcore", "hc"),
        ("Extreme", "ex"), ("Insane", "ins"), ("Torment", "tm"), ("Lunatic", "lun"),
    )
    for alias in (name.casefold(), short)
}


def _fold(value):
    if not isinstance(value, str):
        return ""
    return "".join(unicodedata.normalize("NFKC", value).casefold().split())


def _difficulty(value):
    return DIFFICULTY.get(_fold(value).replace("-", "").replace("_", ""))


def _scope(raid):
    return tuple(_fold(raid.get(k)) for k in ("boss", "raid_kind", "armor"))


def _same_target(error, raid, target):
    if _scope(raid) != _scope(target):
        return False
    # Normalize old rows on read too. An ambiguous prior label must not reopen a cap.
    level = _difficulty(raid.get("difficulty"))
    if not level or not _difficulty(target.get("difficulty")):
        raise error("Ambiguous raid difficulty in the ledger. Reconcile it before spending.")
    return level == _difficulty(target.get("difficulty"))


def _assist(error, opts, action, rows, guard, point):
    if (action != "tap" or not point
            or not (guard[0] <= point[0] < guard[2] and guard[1] <= point[1] < guard[3])):
        raise error("Use a guarded tap on the separate assistant credit confirmation")
    if set(opts) != ASSIST_OPTIONS | {"room_action"} or opts.get("approve_one_assist") is not True:
        raise error("Need explicit approval for one assistant only. Combined ticket and assistant payments are unsupported.")
    quote, cap = opts["assist_credits"], opts["assist_cap"]
    if not _fold(opts["assist_name"]) or not _fold(opts["room_action"]):
        raise error("Name the observed assistant and the verified entry")
    if type(quote) is not int or type(cap) is not int or not 0 < quote <= cap:
        raise error("Assistant credit price must be positive and within the authorized credit limit")
    entries = [r for r in rows if r["effect"] in ENTRIES and r["status"] != "failed"]
    if not entries:
        raise error("Verify the official room and its ticket count before hiring")
    latest = entries[-1]
    room = latest["raid"]
    if (latest["effect"] not in ("raid_ticket", "raid_resume") or room.get("mode") != "official"
            or latest["status"] != "verified" or latest["action_id"] != opts["room_action"]):
        raise error("Assistant payment requires the latest verified official entry with reconciled tickets")
    # A free continuation is not a new assistant allowance. When taking over a
    # pre-existing room, the first verified resume is its local anchor.
    same = [r for r in entries if r["raid"].get("mode") == "official"
            and _same_target(error, r["raid"], room)]
    anchor = next((r for r in reversed(same) if r["effect"] == "raid_ticket"), same[0])
    if any(r["effect"] == "raid_assist" and r["status"] != "failed"
           and r["raid"]["assist_entry"] == anchor["action_id"] for r in rows):
        raise error("Assistant already recorded for this official room")
    return {**opts, "assist_entry": anchor["action_id"], "room": room}


def arguments(p):
    p.add_argument("--boss")
    p.add_argument("--difficulty")
    p.add_argument("--raid-kind", choices=("total", "grand"))
    p.add_argument("--armor", help="Armor/color in a Grand Assault")
    p.add_argument("--tickets-before", type=int)
    p.add_argument("--room-action", help="Verified entry id in the current cycle")
    p.add_argument("--mode", choices=("mock", "official"))
    p.add_argument("--approve-one-ticket", action="store_true",
                   help="Only when this user explicitly requested this official run")
    p.add_argument("--ticket-cap", type=int, help="Explicit total authorized for this boss/difficulty/armor this cycle")
    p.add_argument("--assist-name", help="Exact authorized assistant name including version")
    p.add_argument("--assist-credits", type=int, help="Observed credit price for this assistant only")
    p.add_argument("--assist-cap", type=int, help="User-authorized credit limit for one assistant")
    p.add_argument("--approve-one-assist", action="store_true",
                   help="Only for a separately authorized assistant in a verified official room")
    p.add_argument("--card", help="Current visible skill and version")
    p.add_argument("--target", help="Observed target for the drag")
    p.add_argument("--pause-guard", nargs=4, type=int, help="Optional second check for the pause button, cast only")


def validate(error, opts, effect, action, rows, size, guard, point):
    opts = {k: v for k,v in opts.items() if v is not None and v is not False}
    if effect not in RAID:
        if opts:
            raise error("Raid options require a raid effect")
        return None
    if effect == "raid_assist":
        return _assist(error, opts, action, rows, guard, point)
    if ASSIST_OPTIONS.intersection(opts):
        raise error("Assistant options require a separate raid_assist confirmation")
    if effect == "raid_cast":
        if action != "swipe" or set(opts) - {"room_action","card","target","pause_guard"}:
            raise error("A cast is one observed swipe in a verified room")
        recent = [r for r in rows if r["effect"] in ENTRIES and r["status"] != "failed"]
        if (not recent or (recent[-1]["status"] != "verified" and not recent[-1].get("room_evidence"))
                or recent[-1]["action_id"] != opts.get("room_action")):
            raise error("Use the most recent verified room entry in this cycle")
        if not all(str(opts.get(k,"")).strip() for k in ("card","target")):
            raise error("Check actual hand, card type and target first")
        if not (guard[0]<=point[0]<guard[2] and guard[1]<=point[1]<guard[3]):
            raise error("The guard must contain the current card")
        pause=opts.get("pause_guard")
        w,h=size
        if pause is not None and not (len(pause)==4 and w*.85<=pause[0]<pause[2]<=w
                                     and 0<=pause[1]<pause[3]<=h*.18
                                     and 8<=pause[2]-pause[0]<=w*.1 and 8<=pause[3]-pause[1]<=h*.14):
            raise error("Expected a tight guard on the top-right pause icon")
        return {**opts,"room":recent[-1]["raid"]}
    if action != "tap" or not (guard[0]<=point[0]<guard[2] and guard[1]<=point[1]<guard[3]):
        raise error("Check the exact entry button and include it inside --guard")
    if (not _fold(opts.get("boss")) or opts.get("mode") not in ("mock", "official")
            or opts.get("raid_kind") not in ("total", "grand")):
        raise error("Supply the observed --boss --difficulty --mode and --raid-kind")
    opts["difficulty"] = _difficulty(opts.get("difficulty"))
    if not opts["difficulty"]:
        raise error("Unknown or ambiguous raid difficulty. Read the full in-game difficulty label.")
    if opts["raid_kind"]=="grand" and not str(opts.get("armor","")).strip():
        raise error("Grand Assault requires --armor")
    if opts["raid_kind"]=="total" and opts.get("armor"):
        raise error("Use --armor only for Grand Assault")
    if type(opts.get("tickets_before")) is not int or opts["tickets_before"] < 0:
        raise error("Read the current ticket count before entry")
    if any(k in opts for k in ("room_action","card","target","pause_guard")):
        raise error("Combat options are not accepted on entry")
    if effect=="raid_mock" and opts["mode"]!="mock":
        raise error("Simulation entry requires --mode mock")
    if effect=="raid_ticket":
        if (opts["mode"]!="official" or opts.get("approve_one_ticket") is not True
                or opts["tickets_before"]<1):
            raise error("Need a held ticket and explicit authorization for one official entry")
        cap=opts.get("ticket_cap",1)
        previous=sum(1 for r in rows if r["effect"]=="raid_ticket" and r["status"]!="failed"
                     and _same_target(error, r["raid"], opts))
        if type(cap) is not int or cap < 1 or previous >= cap:
            raise error("Current official ticket cap reached")
        opts["ticket_cap"]=cap
    elif "approve_one_ticket" in opts or "ticket_cap" in opts:
        raise error("Simulation and in-room continuation never pay for a ticket")
    return {**opts,"expected_ticket_delta":-1 if effect=="raid_ticket" else 0}
