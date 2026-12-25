"""Offline, evidence-backed calibration for one local profile. Never connects to ADB."""
from __future__ import annotations
import argparse
import json
import re
import statistics
import tempfile
from datetime import datetime
from pathlib import Path

from learning_core import Loop, atomic, digest, file_hash, now, read

# Only a post-navigation observation delay and two advisory time offsets can change.
BOUNDS = {"daily": (0, 8000), "cafe": (-250, 250), "raid": (0, 1500)}
ROOT = Path(__file__).resolve().parent


def require(test, msg):
    if not test:
        raise ValueError(msg)


def key(kind, scene):
    require(kind in BOUNDS and isinstance(scene, str) and re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{1,95}", scene), "Use a stable scene name incl. version and layout")
    return kind + "/" + scene


def bounded(kind, value):
    lo, hi = BOUNDS[kind]
    require(type(value) is int and lo <= value <= hi, f"{kind} expects integer {lo}..{hi} ms")
    return value


def revision(kind):
    names = ["learning_core", "learning", "ba_daily"]
    if kind != "daily":
        names += ["cafe_motion"] if kind == "cafe" else ["raid_coach", "raid_axis"]
    return digest({n: file_hash(ROOT / (n + ".py")) for n in names})


def device_scope(rt, device):
    return digest([rt.account_key, device, rt.device_config["expected_screenshot_size"],
                   rt.config.get("learning_revision", "v5")])


def for_runtime(rt):
    rt.authorize()
    binding = read(rt.folder / "account-binding.json")
    require(binding["account_key"] == rt.account_key, "Check current profile binding")
    return Coach(rt.output_root, device_scope(rt, binding["device"]))


def score(kind, ms, values):
    errors = [abs(ms - v) for v in values]
    return {"mae_ms": round(statistics.mean(errors), 3), "worst_ms": max(errors),
            "too_early": sum(ms < v for v in values) if kind == "daily" else None}


class Coach(Loop):
    def __init__(self, root, scope):
        super().__init__(root)
        require(bool(re.fullmatch(r"[0-9a-f]{64}", scope)), "Invalid device scope")
        self.scope = scope
        self.home = self.home / scope
        self.home.mkdir(parents=True, exist_ok=True)

    def record(self, kind, scene, group, subset, measured, base, note, evidence, uid, used=None):
        component = key(kind, scene)
        require(subset in {"train", "test", "feedback"}, "Unknown split")
        require(re.fullmatch(r"[\w.-]{1,96}", group) and note.strip() and uid, "Missing review details")
        bounded(kind, measured)
        bounded(kind, base)
        require(len(evidence) >= 2, "Need before and result evidence")
        self.verify(evidence)
        row = dict(scope=self.scope, component=component, group=group, split=subset, ms=measured,
                   base=base, note=note, evidence=evidence, identity=uid, used=used, code=revision(kind))
        with self.lock():
            for existing, past in self.rows(component):
                if past == dict(schema=1, **row):
                    return existing
                require(past["identity"] != uid and past["group"] != group and
                        past["evidence"][-1]["sha256"] != evidence[-1]["sha256"],
                        "Duplicate action, run or result frame. Keep one observation per independent run.")
                require(not {e["sha256"] for e in evidence}.intersection(
                    e["sha256"] for e in past["evidence"]), "Shared frame across runs")
            rid, _body = self.save("reviews", row)
            self.event("reviewed", component=component, review=rid, split=subset)
            return rid

    def rows(self, component):
        for path in sorted((self.home / "reviews").glob("*.json")):
            record = self.get("reviews", path.stem)
            if record["scope"] == self.scope and record["component"] == component:
                yield path.stem, record

    def fit(self, kind, scene, base):
        component = key(kind, scene)
        bounded(kind, base)
        with self.lock():
            active = self.registry()["active"].get(component)
            if active:
                require(self.load(component, active)["ms"] == base, "Compare against the active baseline")
            train, test = [], []
            for rid, row in self.rows(component):
                if row["code"] != revision(kind) or row["base"] != base or row["split"] == "feedback":
                    continue
                (train if row["split"] == "train" else test).append(rid)
            if min(len(train), len(test)) < 3:
                return dict(state="pending", train=len(train), test=len(test), minimum_each=3)
            spec = dict(component=component, scope=self.scope, code=revision(kind), train=train, test=test,
                        base=base, prior=active)
            report = self.evaluate(spec)
            cid, _body = self.save("candidates", dict(spec=spec, report=report))
            self.event("evaluated", component=component, candidate=cid, passed=report["passed"])
            return dict(state="eligible" if report["passed"] else "rejected", candidate=cid, **report)

    def evaluate(self, spec):
        component = spec["component"]
        kind, scene = component.split("/")
        require(key(kind, scene) == component and spec["scope"] == self.scope and
                spec["code"] == revision(kind), "Different device or code. Recalibrate under a new scene.")
        base = bounded(kind, spec["base"])
        seen, frames, sources = set(), set(), set()
        splits = {"train": [], "test": []}
        for split, values in splits.items():
            for rid in spec[split]:
                row = self.get("reviews", rid)
                require(all(row[k] == spec[k] for k in ("component", "scope", "code", "base"))
                        and row["split"] == split and row["group"] not in seen and row["identity"] not in sources,
                        "Mismatched samples or overlapping runs")
                hashes = {e["sha256"] for e in row["evidence"]}
                require(len(hashes) >= 2 and not frames.intersection(hashes), "Reused or unchanged evidence")
                self.verify(row["evidence"])
                frames.update(hashes)
                seen.add(row["group"])
                sources.add(row["identity"])
                values.append(bounded(kind, row["ms"]))
            require(len(values) >= 3, "Need three or more independent runs per split")
        train, test = splits["train"], splits["test"]
        # Ready time is an upper bound, never target a faster than observed transition.
        value = min(8000, max(train) + 75) if kind == "daily" else round(statistics.median(train))
        before, after = score(kind, base, test), score(kind, value, test)
        passed = (before["mae_ms"] - after["mae_ms"] >= 10 and after["worst_ms"] <= before["worst_ms"]
                  and (kind != "daily" or after["too_early"] == 0))
        return dict(passed=passed, ms=value, baseline_ms=base, before=before, after=after,
                    train=len(train), test=len(test), metric="offline timing error only")

    def load(self, component, cid):
        candidate = self.get("candidates", cid)
        spec = candidate["spec"]
        require(spec["component"] == component, "Different scene")
        report = self.evaluate(spec)
        require(report == candidate["report"] and report["passed"], "No passing evaluation")
        return dict(candidate=cid, ms=report["ms"], component=component)

    def recall(self, kind, scene):
        component = key(kind, scene)
        cid = self.registry()["active"].get(component)
        if not cid:
            return None
        return self.load(component, cid)

    def change(self, registry, component, previous, target, reason):
        if target:
            registry["active"][component] = target
        else:
            registry["active"].pop(component, None)
        entry = dict(component=component, previous=previous, active=target, reason=reason, at=now())
        registry["history"].append(entry)
        atomic(self.home / "registry.json", registry)
        return entry

    def promote(self, cid):
        with self.lock():
            reg = self.registry()
            spec = self.get("candidates", cid)["spec"]
            component = spec["component"]
            require(reg["active"].get(component) == spec["prior"], "Baseline changed")
            require(not any(r["active"] == cid for r in reg["history"]), "Retired or already used version")
            self.load(component, cid)
            return self.change(reg, component, spec["prior"], cid, "reviewed timing validation")

    def rollback(self, kind, scene, cid, reason):
        component = key(kind, scene)
        with self.lock():
            reg = self.registry()
            require(reason.strip() and cid and reg["active"].get(component) == cid, "Check current active ID and reason")
            # The prior target comes from the candidate, even after a previous rollback.
            try:
                prev = self.get("candidates", cid)["spec"]["prior"]
                if prev:
                    self.load(component, prev)
            except (KeyError, TypeError, ValueError, OSError, RuntimeError):
                prev = None
            return self.change(reg, component, cid, prev, reason)

    def status(self):
        results = {}
        for comp, cid in self.registry()["active"].items():
            try:
                results[comp] = self.load(comp, cid)
            except (KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
                results[comp] = dict(disabled=True, reason=str(exc), candidate=cid)
        return results

    def fault(self, rid):
        row = self.get("reviews", rid)
        require(row["scope"] == self.scope and row["split"] == "feedback" and row["used"],
                "Need attributed, previously applied policy")
        self.verify(row["evidence"])
        return self.rollback(*row["component"].split("/"), row["used"], "verified fault " + rid)


def collect(rt, coach, args):
    cycle = rt.checked_cycle(args.cycle)
    row = rt.read_ledger(cycle)["actions"][args.action]
    require(row["status"] in ("verified", "failed") and row["account_key"] == rt.account_key
            and device_scope(rt, row["device"]) == coach.scope, "Pending or foreign action")
    effect = "raid_cast" if args.kind == "raid" else "navigation"
    require(row["effect"] == effect and row.get("learn_kind") == args.kind and row.get("learn_scene") == args.scene, "Different effect or scene")
    if args.kind == "raid":
        require(row["raid"]["room"]["mode"] == "mock", "Only use practice evidence for calibration")
    if args.split != "feedback":
        require(row["status"] == "verified", "Do not fit to an unsuccessful action")
    if args.kind == "daily":
        require(row["settle_ms"] == args.baseline_ms, "Use the actual observation wait as baseline")
    evidence = []
    for field, sha in (("preflight_snapshot", "screenshot_sha256"), ("evidence", "evidence_sha256")):
        snap = rt.snapshot(row[field], connect=False, allowed_cycles=(cycle, rt.cycle))
        require(snap["device"] == row["device"] and snap["sha256"] == row[sha], "Mismatched proof")
        evidence.append(coach.evidence(snap["path"]))
    applied = row.get("applied_policy") or {}
    if args.fault:
        require(args.split == "feedback" and row["status"] == "failed" and
                applied.get("component") == key(args.kind, args.scene)
                and applied.get("candidate"), "Fault requires a reviewed failed use of the same policy")
    observed = args.observed_ms
    if observed is None and args.kind == "daily":
        matches = [s for s in row.get("ready_samples", []) if s["snapshot"] == row["evidence"]
                   and s["sha256"] == row["evidence_sha256"]]
        require(len(matches) == 1 and row["status"] == "verified",
                "Resolve with the first reviewed ready sample or supply an independently measured --observed-ms")
        observed = matches[0]["elapsed_ms"]
    require(observed is not None, "Missing reviewed timing measurement")
    rid = coach.record(args.kind, args.scene, args.run, args.split, observed, args.baseline_ms,
                       args.note, evidence, cycle + ":" + args.action, applied.get("candidate"))
    result = dict(review=rid, measured_ms=observed, rollback=coach.fault(rid) if args.fault else None)
    if args.split != "feedback":
        result["evaluation"] = coach.fit(args.kind, args.scene, args.baseline_ms)
    return result


def diagnose(rt, cycle=None):
    rows = rt.read_ledger(cycle)["actions"].values()
    queue, stages = [], {}
    for row in rows:
        state = row["status"]
        if state != "verified":
            queue.append(dict(action=row["action_id"], issue="review_failure" if state == "failed"
                              else "unresolved_no_retry", scene=row.get("learn_scene")))
            continue
        stage = stages.setdefault(row.get("learn_scene") or row["effect"],
                                  dict(verified=0, wait_ms=0, input_ms=0, follow_ups=0))
        stage["verified"] += 1
        stage["wait_ms"] += row.get("settle_ms", 0)
        if row.get("input_returned_at"):
            diff = datetime.fromisoformat(row["input_returned_at"]) - datetime.fromisoformat(row["created_at"])
            stage["input_ms"] += round(diff.total_seconds() * 1000)
        if row.get("after_sha256") != row.get("evidence_sha256"):
            stage["follow_ups"] += 1
    return dict(stages=stages, review_queue=queue, hint="A later proof is not automatically a failure.")


def demo():
    with tempfile.TemporaryDirectory(prefix="ba-learning-") as td:
        root, scope = Path(td), digest("synthetic-demo")
        coach = Coach(root, scope)
        def add(i, ms, used=None):
            files = []
            for j in [0, 1]:
                path = root / f"fixture-{i}-{j}.json"
                atomic(path, dict(demo=True, episode=i, frame=j))
                files.append(coach.evidence(path))
            return coach.record("daily", "demo-v1", str(i), "feedback" if used else "train" if i < 3 else "test",
                                ms, 1500 if not used else 675, "synthetic", files, str(i), used)
        for i, ms in enumerate([540, 550, 600, 605, 585, 570]):
            add(i, ms)
        report = coach.fit("daily", "demo-v1", 1500)
        promotion = coach.promote(report["candidate"])
        loaded = Coach(root, scope).recall("daily", "demo-v1")
        rollback = coach.fault(add(6, 850, loaded["candidate"]))
        return dict(demo=True, input_sent=False, evaluation=report, promoted=promotion["active"],
                    next_run=loaded, rollback=rollback, active_after=coach.status())


def advise(coach, args):
    record = coach.recall(args.kind, args.scene)
    if args.kind == "cafe":
        import cafe_motion
        require(not args.axis, "Do not pass a raid axis to cafe")
        decision = cafe_motion.predict(read(args.frame), extra_delay_ms=record["ms"] if record else 0)
    else:
        import raid_coach
        require(args.axis, "Missing --axis file")
        decision = raid_coach.check(read(args.axis), read(args.frame), latency_ms=record["ms"] if record else None)
    return dict(policy=record, recommendation=decision, input_sent=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", type=Path, default=Path.home()/".bluearchive-agent"/"config.json")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("demo", "status", "record", "fit", "promote", "rollback", "advise", "diagnose"):
        s = sub.add_parser(name)
        if name in ("record", "fit", "rollback", "advise"):
            s.add_argument("kind", choices=["cafe", "raid"] if name == "advise" else list(BOUNDS))
            s.add_argument("scene")
        if name in ("record", "diagnose"):
            s.add_argument("--cycle")
        if name in ("record", "fit"):
            s.add_argument("--baseline-ms", type=int, required=True)
        if name == "record":
            s.add_argument("--action", required=True)
            s.add_argument("--run", required=True)
            s.add_argument("--split", required=True, choices=["train", "test", "feedback"])
            s.add_argument("--observed-ms", type=int)
            s.add_argument("--note", required=True)
            s.add_argument("--fault", action="store_true")
        if name in ("promote", "rollback"):
            s.add_argument("candidate")
        if name == "rollback":
            s.add_argument("--reason", required=True)
        if name == "advise":
            s.add_argument("frame", type=Path)
            s.add_argument("--axis", type=Path)
    args = p.parse_args()
    try:
        if args.cmd == "demo":
            result = demo()
        else:
            from ba_daily import Runtime
            rt = Runtime(args.config)
            if args.cmd == "diagnose":
                result = diagnose(rt, args.cycle)
            else:
                coach = for_runtime(rt)
                if args.cmd == "status":
                    result = coach.status()
                elif args.cmd == "record":
                    result = collect(rt, coach, args)
                elif args.cmd == "fit":
                    result = coach.fit(args.kind, args.scene, args.baseline_ms)
                elif args.cmd == "promote":
                    result = coach.promote(args.candidate)
                elif args.cmd == "rollback":
                    result = coach.rollback(args.kind, args.scene, args.candidate, args.reason)
                else:
                    result = advise(coach, args)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (KeyError, OSError, ValueError, TypeError, RuntimeError, AttributeError) as exc:
        p.exit(2, f"Calibration stopped, no input: {exc}\n")


if __name__ == "__main__":
    main()
