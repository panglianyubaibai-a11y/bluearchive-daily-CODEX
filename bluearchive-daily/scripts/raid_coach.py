"""Offline raid review and single-frame checks. Never issues inputs or approves entry."""
import argparse
import json
import sys
from pathlib import Path

if __package__:
    from . import raid_axis as axis
else:
    import raid_axis as axis

MODES = ("mock", "official")
ADVICE = {
    "unrecorded": "补齐这一手前后的连续画面，缺记录不能推断漏放。",
    "unknown": "先查画面遮挡、暂停或转场，再判断是否放出。",
    "input_only": "查费用扣减、换牌或技能特效，未确认前不要补放。",
    "phase": "先对齐转场和分队起点，重新读取本段倒计时。",
    "skill": "核对当前三张手牌和已出牌前缀，按角色重新定位牌位。",
    "card": "核对原牌和复制牌来源，不要根据同一头像替换。",
    "target": "复核本帧目标、柱子或部位与复制对象，保持参考轴不变。",
    "cost_unknown": "补录放出前的费用和本张实际牌价。",
    "cost_low": "检查上一手实际扣费和减费效果，先复核费用再调时间。",
    "cost_high": "检查是否空等、牌未就绪或费用溢出，不要直接提前下一手。",
    "time_unknown": "补录技能真正放出时的游戏倒计时。",
    "late": "复测截图到放出的总延迟，先排查旧帧与等待，再在模拟战验证。",
    "early": "检查是否重复计算提前量，保持攻略轴不变并在模拟战复测。",
}


def known(value):
    return (isinstance(value, str) and bool(value) and value == value.strip()
            and value.casefold() not in {"?", "-", "*", "unknown", "none", "n/a", "未知", "不确定"})


def issues(step, diff, tolerance):
    if diff["status"] != "cast":
        return [diff["status"]]
    mismatches = list(diff["deviations"])
    for key in ("phase", "skill", "target"):
        if not known(step[key]) and key not in mismatches:
            mismatches.append(key)
    if mismatches:
        return mismatches
    result = []
    c, t = diff["cost_delta"], diff["cast_delta_ms"]
    if step.get("cost") is not None:
        if c is None:
            result.append("cost_unknown")
        elif abs(c) > .25:
            result.append("cost_low" if c < 0 else "cost_high")
    if step.get("time") is not None:
        if t is None:
            result.append("time_unknown")
        elif abs(t) > tolerance:
            result.append("late" if t > 0 else "early")
    return result


def review(data, tolerance_ms=150):
    """One report per unique room. Never infer a victory from the plan, damage or a tap."""
    axis.require(type(tolerance_ms) is int and 0 <= tolerance_ms <= 1000, "Bad tolerance_ms")
    axis.require(type(data.get("demo", False)) is bool, "Bad demo")
    report = axis.analyze(data)
    plan = {s["id"]: s for s in data["plan"]}
    for src, out in zip(data["rooms"], report["rooms"]):
        mode = src.get("mode", "unknown")
        axis.require(mode in (*MODES, "unknown"), "Missing or invalid room mode")
        result = src.get("result", "unverified")
        axis.require(result in ("clear", "not_clear", "unverified"), "Invalid room result")
        hp = out["teams"][-1]["remaining_hp"]
        axis.require(not (result == "clear" and hp or result == "not_clear" and hp == 0),
                     "Room result and remaining_hp conflict")
        evidence = src.get("result_evidence")
        if report["demo"] or mode == "unknown" or not known(evidence):
            result = "unverified"
        observed = {e["step"]: e for team in src["teams"] for e in team["events"]}
        first = None
        for diff in out["steps"]:
            sid = diff["id"]
            step = plan[sid]
            problems = issues(step, diff, tolerance_ms)
            diff["issues"] = problems
            if problems and first is None:
                reason = problems[0]
                first = dict(step=sid, team=diff["team"], reason=reason,
                             cast_delta_ms=diff["cast_delta_ms"], cost_delta=diff["cost_delta"])
                if reason in diff["deviations"]:
                    first.update(expected=step[reason], observed=observed[sid][reason])
        if first:
            action = ADVICE[first["reason"]]
        elif result == "clear":
            action = "保留这间房的阵容和记录。同条件下再做模拟验证。"
        elif result == "not_clear":
            action = "轴内未见已标注偏差。核对分队剩余血量、存活与机制命中。"
        else:
            action = "补充模式和结算证据，不推定胜负。"
        out.update(mode=mode, remaining_hp=hp, outcome=result, first_issue=first,
                   next_action=action, result_evidence=evidence if result != "unverified" else None)
    return report


def _hold(reason):
    return {"decision": "hold", "reason": reason, "slot": None}


def _bounded(value, lo, hi):
    return type(value) in (float, int) and lo <= value <= hi


def _gate(data, frame, latency_ms):
    if data.get("demo", False) is not False or frame.get("demo", False) is not False:
        return _hold("demo")
    plan = axis.rows(data, "plan")
    axis.check_plan(plan)
    if frame.get("mode") not in MODES or any(not known(frame.get(k)) for k in
            ("room", "team", "branch", "step", "phase", "target", "evidence")):
        return _hold("context_unknown")
    if any(frame.get(k) is not True for k in ("verified", "active", "target_verified")):
        return _hold("unverified_frame")
    if frame.get("already_released") is not False:
        return _hold("release_unknown_or_duplicate")
    age = frame.get("frame_age_ms")
    if not _bounded(age, 0, 600):
        return _hold("stale_frame")
    for k in ("boss", "difficulty", "raid_kind", "mode"):
        if k in data and (not known(data[k]) or data[k] != frame.get(k)):
            return _hold("scope_mismatch")
    branch = frame["branch"]
    branches = {s["branch"] for s in plan} - {"*"}
    if branches and branch not in branches:
        return _hold("branch_mismatch")
    selected = [s for s in plan if s["branch"] in ("*", branch)]
    done = frame.get("confirmed_steps")
    ids = [s["id"] for s in selected]
    if frame["step"] not in ids or done != ids[:ids.index(frame["step"])]:
        return _hold("order_mismatch")
    if data.get("rooms") != [] and "rooms" in data:
        for room in axis.analyze(data)["rooms"]:
            if room["room"] != frame["room"]:
                continue
            src = next(r for r in data["rooms"] if r["room"] == room["room"])
            if (src.get("mode") != frame["mode"] or room["branch"] != branch
                    or src.get("result", "unverified") != "unverified"):
                return _hold("room_mismatch_or_closed")
            if [s["id"] for s in room["steps"] if s["status"] != "unrecorded"] != done:
                return _hold("room_history_mismatch")
            if any(s["id"] in done and (s["status"] != "cast" or s["deviations"]) for s in room["steps"]):
                return _hold("prior_cast_uncertain")
    step = selected[len(done)]
    if step["phase"] != frame["phase"] or step.get("team", frame["team"]) != frame["team"]:
        return _hold("phase_or_team_mismatch")
    if step["target"] != frame["target"]:
        return _hold("target_mismatch")
    hand = axis.rows(frame, "hand")
    if len(hand) != 3 or any(not known(c.get("skill")) or c.get("card") not in ("original", "copy")
                             or not _bounded(c.get("confidence"), .85, 1) for c in hand):
        return _hold("hand_unknown")
    matches = [(i, c) for i, c in enumerate(hand, 1)
               if (c["skill"], c["card"]) == (step["skill"], step["card"])]
    if len(matches) != 1:
        return _hold("absent_or_ambiguous")
    slot, card = matches[0]
    if card["card"] == "copy" and card.get("source_verified") is not True:
        return _hold("copy_unverified")
    price = card.get("price")
    if (not _bounded(price, 0, 10) or not _bounded(frame.get("cost_confidence"), .75, 1)
            or not _bounded(frame.get("cost"), 0, 10)):
        return _hold("cost_unknown")
    required = max(price, step.get("cost") or 0)
    ref = axis.clock_ms(step.get("time"))
    now = axis.clock_ms(frame.get("time"))
    if not now or not _bounded(frame.get("clock_confidence"), .9, 1):
        return _hold("clock_unknown")
    details = dict(slot=slot, step=step["id"], required_cost=required)
    if ref is not None:
        latency = frame.get("latency_ms") if latency_ms is None else latency_ms
        if (frame.get("latency_verified") is not True or type(latency) is not int
                or not 0 <= latency <= 2000
                or ("latency_ms" in frame and (type(frame["latency_ms"]) is not int
                                              or frame["latency_ms"] != latency))):
            return _hold("latency_unknown_or_conflicting")
        predicted = now - latency
        if predicted <= 0 or ref == 0 or predicted < ref - 150:
            return _hold("late")
        details["predicted_cast_delta_ms"] = ref - predicted
        if predicted > ref + 150:
            return dict(decision="wait", reason="early", **details)
    if frame["cost"] < required:
        return dict(decision="wait", reason="insufficient_cost", **details)
    return dict(decision="ready", reason="matched", **details)


def check(data, frame, latency_ms=None):
    """Return a conservative suggestion only. Malformed observations never authorize action."""
    try:
        return _gate(data, frame, latency_ms)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        return _hold("invalid_data")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    r = commands.add_parser("review")
    r.add_argument("axis", type=Path)
    r.add_argument("--tolerance-ms", type=int, default=150)
    c = commands.add_parser("check")
    c.add_argument("axis", type=Path)
    c.add_argument("frame", type=Path)
    c.add_argument("--latency-ms", type=int)
    args = parser.parse_args()
    try:
        data = json.loads(args.axis.read_text(encoding="utf-8-sig"))
        if args.cmd == "review":
            result = review(data, args.tolerance_ms)
        else:
            frame = json.loads(args.frame.read_text(encoding="utf-8-sig"))
            result = check(data, frame, args.latency_ms)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
