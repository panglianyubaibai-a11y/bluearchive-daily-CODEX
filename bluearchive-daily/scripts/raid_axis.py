"""Read one annotated raid JSON and compare confirmed casts offline. Python 3.10+."""
import argparse
import json
import math
from pathlib import Path
import re
import sys


def require(ok, message):
    if not ok:
        raise ValueError(message)


def clock_ms(value):
    if value is None:
        return None
    require(isinstance(value, str) and re.fullmatch(r"[0-9]{2}:[0-5][0-9]\.[0-9]{3}", value),
            f"Invalid countdown {value!r}, use MM:SS.mmm")
    return int(value[:2]) * 60000 + int(value[3:5]) * 1000 + int(value[6:])


def named(row, key):
    value = row[key]
    require(isinstance(value, str) and value.strip() == value and value, f"Invalid {key}")
    return value


def rows(row, key, allow_empty=False):
    group = row[key]
    require(isinstance(group, list) and (allow_empty or group)
            and all(isinstance(item, dict) for item in group), f"Invalid {key} array")
    return group


def unique(row, key, seen):
    item = named(row, key)
    require(item not in seen, f"Repeated {key}: {item}")
    seen.add(item)
    return item


def cost(row):
    value = row.get("cost")
    if value is not None:
        require(type(value) in (int, float) and 0 <= value <= 10 and math.isfinite(value),
                "Cost must be between 0 and 10")
    return value


def check_plan(plan):
    ids = set()
    for s in plan:
        step = unique(s, "id", ids)
        for key in ("phase", "skill", "target", "branch"):
            named(s, key)
        require(s["card"] in ("original", "copy"), f"Bad card for {step}")
        stamp, c = clock_ms(s.get("time")), cost(s)
        require(stamp is not None or c is not None, f"Need a time or cost for {step}")


def compare(s, event):
    result = {"id": s["id"], "phase": s["phase"], "status": "unrecorded",
              "deviations": [], "cast_delta_ms": None, "cost_delta": None}
    if event is None:
        return result
    state = event["status"]
    clock_ms(event.get("input_time"))
    require(state in ("cast", "input_only", "unknown"), f"Unknown status: {state}")
    result["status"] = state
    if state != "cast":
        require(event.get("cast_time") is None, "Do not assign cast_time to an unconfirmed cast")
        return result
    result["evidence"] = named(event, "evidence")
    require(event["card"] in ("original", "copy", "unknown"), "Invalid observed card")
    result["deviations"] = [key for key in ("phase", "skill", "card", "target")
                            if named(event, key) != s[key]]
    ref, actual = clock_ms(s.get("time")), clock_ms(event.get("cast_time"))
    observed_cost = cost(event)
    if not result["deviations"]:
        # The in-game clock counts DOWN. Positive is late.
        if ref is not None and actual is not None:
            result["cast_delta_ms"] = ref - actual
        if s.get("cost") is not None and observed_cost is not None:
            result["cost_delta"] = round(observed_cost - s["cost"], 3)
    return result


def analyze(data):
    plan = rows(data, "plan")
    check_plan(plan)
    branches = {s["branch"] for s in plan} - {"*"}
    rooms, ids = [], set()
    for room in rows(data, "rooms"):
        name = unique(room, "room", ids)
        branch = named(room, "branch")
        require(not branches or branch in branches, f"Unknown branch {branch}")
        selected = {s["id"]: s for s in plan if s["branch"] in ("*", branch)}
        require(selected, f"No steps for branch {branch}")
        # Consecutive room-HP readings only. Never add separate rooms or phase bars.
        start = previous = room.get("start_hp")
        latest_known = start
        require(start is None or type(start) is int and start > 0, "Bad room start_hp")
        teams, events, team_ids = [], {}, set()
        order = {key: i for i, key in enumerate(selected)}
        last_idx = -1
        for team in rows(room, "teams"):
            team_id = unique(team, "team", team_ids)
            hp = team.get("remaining_hp")
            require(hp is None or type(hp) is int and hp >= 0 and
                    (latest_known is None or hp <= latest_known), "Invalid room HP or reset. Split attempts.")
            if hp is not None:
                latest_known = hp
            dealt = previous - hp if previous is not None and hp is not None else None
            teams.append({"team": team_id, "remaining_hp": hp, "damage": dealt})
            previous = hp
            for event in rows(team, "events", allow_empty=True):
                step = named(event, "step")
                require(step in selected, f"Unexpected step {step} for {branch}")
                require(step not in events, f"Ambiguous repeated step {step}. Use unique IDs.")
                require(order[step] > last_idx, f"Step out of order: {step}. Check the branch.")
                last_idx = order[step]
                events[step] = dict(event, team=team_id)
        damage = start - previous if start is not None and previous is not None else None
        require(damage is None or damage >= 0, "Room HP exceeds initial HP")
        differences = []
        for key, s in selected.items():
            row = compare(s, events.get(key))
            row["team"] = events[key]["team"] if key in events else None
            differences.append(row)
        rooms.append({"room": name, "branch": branch, "teams": teams, "damage": damage,
                      "steps": differences})
    return {"demo": data.get("demo") is True, "rooms": rooms}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.source.read_text(encoding="utf-8-sig"))
        print(json.dumps(analyze(data), indent=2, ensure_ascii=False, allow_nan=False))
    except (OSError, TypeError, KeyError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
