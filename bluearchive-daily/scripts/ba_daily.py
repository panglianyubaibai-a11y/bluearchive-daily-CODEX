#!/usr/bin/env python3
"""Supervised Blue Archive ADB observations, daily actions and raid controls.

Python 3.10+. Read-only commands use the standard library; act requires Pillow
for a bounded image-region guard. Import and --help never connect a device.
This adapter does not recognize screens, OCR, verify accounts, or play a daily
routine automatically. A supervising agent must inspect the saved images.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import uuid
import time
import raid_policy
import learning
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


RESOURCE_EFFECTS = (
    "mail", "cafe_profit", "lessons", "bounty", "scrimmage",
    "normal_credit_shop", "arena", "arena_rewards", "club", "task_rewards",
    *raid_policy.RAID,
)
PENDING_STATES = {"pending", "sent_pending_verification", "result_unknown"}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class SafetyError(RuntimeError):
    """A precondition is missing; no automatic input retry is appropriate."""


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def atomic_json(path, data):
    """Flush a complete new file before replacing the previous checkpoint."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def get_timezone(name):
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        if name == "Asia/Shanghai":
            # China has no clock changes in the supported present-day workflow.
            return timezone(timedelta(hours=8), name="Asia/Shanghai")
        raise SafetyError("Timezone data missing: install tzdata for " + name)


def cycle_date(now, tz, reset_hour=4):
    if not 0 <= reset_hour <= 23:
        raise SafetyError("daily_reset_hour must be between 0 and 23")
    return str((now.astimezone(tz) - timedelta(hours=reset_hour)).date())


def png_size(payload):
    if (len(payload) < 33 or payload[:8] != PNG_SIGNATURE
            or payload[12:16] != b"IHDR" or payload[8:12] != b"\0\0\0\r"):
        raise SafetyError("ADB did not return a PNG with an IHDR header")
    width, height = struct.unpack(">II", payload[16:24])
    if width <= 0 or height <= 0:
        raise SafetyError("Invalid screenshot dimensions")
    return [width, height]


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def image_guard_error(prior_path, current_path, box):
    """Mean absolute RGB difference (0-255); Pillow is only needed for act."""
    try:
        from PIL import Image, ImageChops, ImageStat
    except ImportError as error:
        raise SafetyError("act requires Pillow: run python -m pip install Pillow") from error
    with Image.open(prior_path) as prior, Image.open(current_path) as current:
        if prior.size != current.size:
            raise SafetyError("Guard images have different dimensions")
        difference = ImageChops.difference(prior.convert("RGB").crop(box), current.convert("RGB").crop(box))
        return sum(ImageStat.Stat(difference).mean) / 3


def local_serial(value):
    match = re.fullmatch(r"(?:127\.0\.0\.1|localhost):(\d{1,5})", str(value))
    if not match or not 1 <= int(match[1]) <= 65535:
        raise SafetyError("adb_serial must explicitly be 127.0.0.1:PORT or localhost:PORT")
    return str(value)


def run_argv(argv, timeout=20):
    """All processes use an argument list; no shell commands or substitutions."""
    result = subprocess.run(
        list(map(str, argv)), capture_output=True, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()[-500:]
        raise SafetyError("Command failed: " + (detail or str(result.returncode)))
    return result.stdout


class Device:
    def __init__(self, config):
        self.config = config
        if not config.get("adb_path"):
            raise SafetyError("Set device.adb_path to the authorized emulator's ADB executable")
        self.adb = str(config["adb_path"])
        self.package = str(config["package_name"])
        manager = config.get("manager_path")
        if manager:
            info = json.loads(run_argv([
                manager, "info", "-v", str(config["instance_index"]),
            ]).decode("utf-8-sig"))
            if (str(info.get("index")) != str(config["instance_index"])
                    or info.get("is_android_started") is not True
                    or info.get("adb_host_ip") not in ("127.0.0.1", "localhost")):
                raise SafetyError("The designated local MuMu instance is not running")
            self.serial = local_serial("127.0.0.1:" + str(int(info["adb_port"])))
        else:
            self.serial = local_serial(config.get("adb_serial", ""))
        answer = run_argv([self.adb, "connect", self.serial]).decode("utf-8", "replace")
        if "unable" in answer.lower() or "failed" in answer.lower():
            raise SafetyError("ADB connection did not succeed: " + answer.strip())
        state = run_argv([self.adb, "-s", self.serial, "get-state"]).decode("utf-8", "replace").strip()
        if state != "device":
            raise SafetyError("The specified ADB device is not ready")
        self.identity = {
            "adb_path": str(Path(self.adb).resolve()), "serial": self.serial,
            "instance_index": config["instance_index"], "package_name": self.package,
        }

    def foreground(self, require_target=True):
        text = run_argv([
            self.adb, "-s", self.serial, "shell", "dumpsys", "activity", "activities",
        ]).decode("utf-8", "replace")
        resumed = [line for line in text.splitlines()
                   if "ResumedActivity" in line or "topResumedActivity" in line]
        packages = []
        for line in resumed:
            packages.extend(re.findall(r"\b([A-Za-z][A-Za-z0-9_.]*)/[A-Za-z0-9_.$]+", line))
        unique = sorted(set(packages))
        if require_target and unique != [self.package]:
            raise SafetyError("Target package is not the sole resumed foreground app: " + repr(unique))
        return unique

    def screenshot(self):
        self.foreground()
        payload = run_argv([self.adb, "-s", self.serial, "exec-out", "screencap", "-p"])
        dimensions = png_size(payload)
        if dimensions != self.config["expected_screenshot_size"]:
            raise SafetyError("Actual screenshot size differs from expected_screenshot_size: " + repr(dimensions))
        self.foreground()
        return payload

    def input(self, action, point=None, end=None, duration_ms=350):
        self.foreground()
        prefix = [self.adb, "-s", self.serial, "shell", "input"]
        if action == "pinch-in":
            from mumu_pinch import pinch_in
            return pinch_in(self, run_argv)
        elif action == "back":
            argv = prefix + ["keyevent", "4"]
        elif action == "tap":
            argv = prefix + ["tap", *map(str, point)]
        elif action == "swipe":
            argv = prefix + ["swipe", *map(str, point), *map(str, end), str(duration_ms)]
        else:
            raise SafetyError("Unsupported action")
        return run_argv(argv)


class Runtime:
    def __init__(self, config_path, now=None):
        self.config_path = Path(config_path).resolve()
        self.config = load_json(self.config_path)
        self.tz = get_timezone(self.config.get("timezone", "Asia/Shanghai"))
        self.reset = self.config.get("daily_reset_hour", 4)
        if type(self.reset) is not int or not 0 <= self.reset <= 23:
            raise SafetyError("daily_reset_hour must be an integer between 0 and 23")
        self.max_age = self.config.get("capture_max_age_seconds", 45)
        if isinstance(self.max_age, bool) or not isinstance(self.max_age, (int, float)) or not 1 <= self.max_age <= 60:
            raise SafetyError("capture_max_age_seconds must be between 1 and 60")
        self._now = now
        self.cycle = cycle_date(self.now(), self.tz, self.reset)
        output = Path(self.config.get("storage", {}).get("output_dir", "runs"))
        if not output.is_absolute():
            output = self.config_path.parent / output
        profile = self.config.get("account", {})
        self.account_key = digest(json.dumps([
            self.config.get("server"), profile.get("expected_uid")
        ], ensure_ascii=False).encode("utf-8"))
        self.output_root = output.resolve() / self.account_key
        self.folder = self.output_root / self.cycle
        self.ledger_path = self.folder / "ledger.json"
        self.events_path = self.folder / "events.jsonl"
        self.device_config = self.config.get("device", {})
        required = ("adb_path", "instance_index", "package_name", "expected_screenshot_size")
        if any(key not in self.device_config for key in required):
            raise SafetyError("Missing device configuration: " + ", ".join(required))
        size = self.device_config["expected_screenshot_size"]
        if not isinstance(size, list) or len(size) != 2 or any(type(v) is not int or v < 1 for v in size):
            raise SafetyError("expected_screenshot_size must be [width, height]")
        if type(self.device_config["instance_index"]) is not int or self.device_config["instance_index"] < 0:
            raise SafetyError("instance_index must be a nonnegative integer")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+", str(self.device_config["package_name"])):
            raise SafetyError("Invalid package_name")
        self.device = None

    def now(self):
        return (self._now() if self._now else datetime.now(timezone.utc)).astimezone(self.tz)

    def timestamp(self):
        return self.now().isoformat(timespec="microseconds")

    def guard_cycle(self):
        if cycle_date(self.now(), self.tz, self.reset) != self.cycle:
            raise SafetyError("Daily reset occurred; start a fresh command and re-observe")

    def connect(self):
        if self.device is None:
            self.device = Device(self.device_config)
        return self.device

    def checked_cycle(self, value=None):
        value = self.cycle if value is None else value
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise SafetyError("ledger-cycle must be an ISO date YYYY-MM-DD")
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError("not canonical")
        except ValueError as error:
            raise SafetyError("ledger-cycle is not a valid ISO date") from error
        if value > self.cycle:
            raise SafetyError("A future ledger-cycle is not allowed")
        return value

    def cycle_folder(self, cycle=None):
        cycle = self.checked_cycle(cycle)
        folder = (self.output_root / cycle).resolve()
        if not folder.is_relative_to(self.output_root):
            raise SafetyError("Ledger directory escapes storage.output_dir")
        return folder

    def read_ledger(self, cycle=None):
        cycle = self.checked_cycle(cycle)
        path = self.cycle_folder(cycle) / "ledger.json"
        if not path.exists():
            return {"schema": 1, "cycle_date": cycle, "actions": {}}
        data = load_json(path)
        if data.get("cycle_date") != cycle or not isinstance(data.get("actions"), dict):
            raise SafetyError("Ledger cycle/schema mismatch")
        return data

    def write_ledger(self, data, cycle=None):
        cycle = self.checked_cycle(cycle)
        if data.get("cycle_date") != cycle:
            raise SafetyError("Refusing to write a ledger to a different cycle")
        data["updated_at"] = self.timestamp()
        atomic_json(self.cycle_folder(cycle) / "ledger.json", data)

    def historical_unresolved(self):
        pending = []
        if not self.output_root.exists():
            return pending
        for folder in sorted(self.output_root.iterdir()):
            if not folder.is_dir() or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", folder.name):
                continue
            try:
                cycle = date.fromisoformat(folder.name).isoformat()
            except ValueError:
                continue
            if cycle >= self.cycle:
                continue
            ledger = self.read_ledger(cycle)
            for action_id, row in ledger["actions"].items():
                if row.get("status") in PENDING_STATES:
                    pending.append(dict(row, action_id=action_id, ledger_cycle=cycle,
                                        ledger=str(self.cycle_folder(cycle) / "ledger.json")))
        return pending

    @contextmanager
    def lock(self, cycle=None):
        folder = self.cycle_folder(cycle)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "ledger.lock"
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            raise SafetyError("Another controller holds ledger.lock; inspect before removing a stale lock")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(json.dumps({"pid": os.getpid(), "at": self.timestamp()}))
                stream.flush(); os.fsync(stream.fileno())
            yield
        finally:
            path.unlink()

    def event(self, event, screenshot_sha256=None, **fields):
        self.folder.mkdir(parents=True, exist_ok=True)
        row = dict(event=event, at=self.timestamp(), cycle_date=self.cycle,
                   screenshot_sha256=screenshot_sha256, **fields)
        with self.events_path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush(); os.fsync(stream.fileno())

    def capture(self, label="observe"):
        self.guard_cycle()
        device = self.connect()
        payload = device.screenshot()
        self.guard_cycle()
        captured = self.timestamp()
        safe_label = re.sub(r"[^A-Za-z0-9_-]", "_", label)[:60] or "observe"
        stem = self.now().strftime("%H%M%S_%f") + "_" + uuid.uuid4().hex[:10] + "_" + safe_label
        self.folder.mkdir(parents=True, exist_ok=True)
        png_path = self.folder / (stem + ".png")
        with png_path.open("xb") as stream:
            stream.write(payload); stream.flush(); os.fsync(stream.fileno())
        snapshot = {
            "schema": 1, "captured_at": captured, "cycle_date": self.cycle,
            "device": device.identity, "foreground_package": device.package, "account_key": self.account_key,
            "path": str(png_path), "sha256": digest(payload), "size": png_size(payload),
        }
        snapshot_path = self.folder / (stem + ".json")
        atomic_json(snapshot_path, snapshot)
        self.event("observed", snapshot["sha256"], snapshot=str(snapshot_path), label=label)
        return dict(snapshot, snapshot=str(snapshot_path))

    def snapshot(self, path, fresh=False, connect=True, allowed_cycles=None):
        path = Path(path).resolve()
        allowed = {self.checked_cycle(value) for value in (allowed_cycles or (self.cycle,))}
        if (path.suffix != ".json"
                or not any(path.is_relative_to(self.cycle_folder(value)) for value in allowed)):
            raise SafetyError("Evidence must be a snapshot JSON inside an allowed cycle directory")
        data = load_json(path)
        evidence_cycle = data.get("cycle_date")
        if evidence_cycle not in allowed or not path.is_relative_to(self.cycle_folder(evidence_cycle)):
            raise SafetyError("Snapshot file and cycle metadata disagree")
        png_path = Path(data["path"]).resolve()
        if not png_path.is_relative_to(self.cycle_folder(evidence_cycle)):
            raise SafetyError("Snapshot image is outside its cycle directory")
        payload = png_path.read_bytes()
        if (data.get("account_key") != self.account_key or data.get("sha256") != digest(payload)
                or data.get("size") != png_size(payload)
                or data.get("size") != self.device_config["expected_screenshot_size"]
                or data.get("foreground_package") != self.device_config["package_name"]):
            raise SafetyError("Snapshot cycle/hash/size/foreground metadata mismatch")
        if connect and data.get("device") != self.connect().identity:
            raise SafetyError("Snapshot belongs to a different device")
        try:
            captured = datetime.fromisoformat(data["captured_at"])
            if captured.utcoffset() is None:
                raise ValueError("unaware time")
        except (KeyError, ValueError):
            raise SafetyError("Snapshot timestamp must include a timezone")
        age = (self.now() - captured).total_seconds()
        if age < 0:
            raise SafetyError("Snapshot timestamp is in the future")
        if fresh and not 0 <= age <= self.max_age:
            raise SafetyError("Snapshot expired; observe and inspect a new screen")
        if cycle_date(captured, self.tz, self.reset) != evidence_cycle:
            raise SafetyError("Snapshot timestamp belongs to another daily cycle")
        return data

    def authorize(self, effect=None):
        if self.config.get("profile_confirmed") is not True:
            raise SafetyError("profile_confirmed is false: only doctor, observe and status are allowed")
        account = self.config.get("account", {})
        if not all(isinstance(account.get(key), str) and account[key].strip()
                   for key in ("expected_player_name", "expected_uid")):
            raise SafetyError("Confirm both account.expected_player_name and account.expected_uid by inspecting the game")
        premium = self.config.get("budgets", {}).get("premium")
        if type(premium) is not int or premium != 0:
            raise SafetyError("Only an explicit budgets.premium of 0 is supported")
        if effect in raid_policy.RAID:
            return  # One-off checks are performed by raid_policy.validate before input
        if effect in RESOURCE_EFFECTS:
            setting = "arena" if effect == "arena_rewards" else effect
            if self.config.get("daily", {}).get(setting, {}).get("enabled") is not True:
                raise SafetyError("This resource effect is not enabled in daily." + effect)
        elif effect is not None and effect != "navigation":
            raise SafetyError("Unknown resource effect")

    def bind(self, snapshot, expected_screen_sha256, player_name, uid):
        """Record the supervisor's reading of their own profile page for this cycle."""
        self.authorize()
        with self.lock():
            proof = self.snapshot(snapshot, fresh=True)
            expected = self.config["account"]
            if (proof["sha256"] != expected_screen_sha256.lower()
                    or player_name != expected["expected_player_name"] or uid != expected["expected_uid"]):
                raise SafetyError("Account evidence or supplied name/UID differs from profile")
            binding = {"account_key": self.account_key, "player_name": player_name, "device": self.device.identity,
                       "cycle_date": self.cycle, "observed_profile": str(Path(snapshot).resolve()),
                       "sha256": proof["sha256"], "bound_at": self.timestamp()}
            self.guard_cycle()
            atomic_json(self.folder / "account-binding.json", binding)
            return binding

    def require_binding(self):
        path = self.folder / "account-binding.json"
        binding = load_json(path) if path.is_file() else {}
        if (binding.get("cycle_date") != self.cycle or binding.get("account_key") != self.account_key
                or binding.get("player_name") != self.config["account"]["expected_player_name"]
                or binding.get("device") != self.connect().identity):
            raise SafetyError("Inspect own profile and bind this account and device for the current cycle first")

    def validate_input(self, action, point, end, duration_ms):
        def valid(point):
            size = self.device_config["expected_screenshot_size"]
            return (isinstance(point, (list, tuple)) and len(point) == 2
                    and all(type(v) is int and 0 <= v < maximum for v, maximum in zip(point, size)))
        if action not in ("tap", "swipe", "back", "pinch-in"):
            raise SafetyError("Unsupported gesture")
        if action in ("back", "pinch-in"):
            if point is not None or end is not None:
                raise SafetyError(action + " does not accept coordinates")
        elif not valid(point) or (action == "swipe" and not valid(end)):
            raise SafetyError("Input coordinates are outside the observed screenshot")
        elif action == "tap" and end is not None:
            raise SafetyError("tap does not accept --end")
        if type(duration_ms) is not int or not 50 <= duration_ms <= 2000:
            raise SafetyError("duration-ms must be between 50 and 2000")

    def act(self, action_id, effect, action, snapshot, expected_screen_sha256,
            guard, guard_tolerance=8, point=None, end=None, duration_ms=350, credits_cost=None,
            ap_cost=None, context_guard=None, settle_ms=None, learn_scene=None, learn_kind=None,
            used_policy=None, probe_ready=False, **raid_options):
        self.authorize(effect)
        self.guard_cycle()
        self.validate_input(action, point, end, duration_ms)
        if action == "pinch-in" and (effect != "navigation" or self.config.get("daily", {}).get("cafe", {}).get("enabled") is not True):
            raise SafetyError("pinch-in requires an enabled cafe and navigation effect")
        if effect != "normal_credit_shop" and credits_cost is not None:
            raise SafetyError("--credits-cost only applies to normal_credit_shop")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}", action_id):
            raise SafetyError("action-id must be 1-120 simple identifier characters")
        if not re.fullmatch(r"[a-fA-F0-9]{64}", expected_screen_sha256):
            raise SafetyError("expected-screen-sha256 must contain 64 hexadecimal characters")
        width, height = self.device_config["expected_screenshot_size"]
        if (not isinstance(guard, (list, tuple)) or len(guard) != 4
                or any(type(value) is not int for value in guard)
                or not 0 <= guard[0] < guard[2] <= width
                or not 0 <= guard[1] < guard[3] <= height):
            raise SafetyError("guard must be a nonempty rectangle within the screenshot")
        if (isinstance(guard_tolerance, bool) or not isinstance(guard_tolerance, (int, float))
                or not 0 <= guard_tolerance <= 20):
            raise SafetyError("guard-tolerance must be between 0 and 20")
        if (learn_kind is not None or used_policy is not None) and not learn_scene:
            raise SafetyError("Specify the reviewed learning scene")
        applied = None
        if learn_scene is not None:
            learn_kind = learn_kind or "daily"
            learning.key(learn_kind, learn_scene)
            if effect != ("raid_cast" if learn_kind == "raid" else "navigation"):
                raise SafetyError("Calibration cannot alter resource actions")
            if learn_kind == "daily" and used_policy is not None:
                raise SafetyError("Daily timing is read automatically. Explicit waits override learning.")
        if settle_ms is not None and (type(settle_ms) is not int or not 0 <= settle_ms <= 8000):
            raise SafetyError("settle-ms out of range")
        if probe_ready and not (learn_kind=="daily" and learn_scene and effect=="navigation"
                                and type(settle_ms) is int and 200 <= settle_ms <= 3000):
            raise SafetyError("Sampling is limited to named navigation with an explicit 200..3000 ms baseline")
        if effect in ("bounty", "scrimmage"):
            if type(ap_cost) is not int or ap_cost < 0:
                raise SafetyError("Supply --ap-cost from the current confirmation (0 for free)")
            if ap_cost and self.config["daily"][effect].get("allow_AP_cost") is not True:
                raise SafetyError("AP cost not enabled in this profile")
        elif ap_cost is not None:
            raise SafetyError("--ap-cost is only for bounty/scrimmage")
        if context_guard is not None and not (len(context_guard)==4 and
                0<=context_guard[0]<context_guard[2]<=width and 0<=context_guard[1]<context_guard[3]<=height):
            raise SafetyError("Invalid --context-guard")
        if effect in ("raid_ticket","raid_assist","normal_credit_shop","lessons","bounty","scrimmage","arena"):
            if action!="tap" or not (guard[0]<=point[0]<guard[2] and guard[1]<=point[1]<guard[3]):
                raise SafetyError("This confirmation needs a tap inside the reviewed button guard")
            if not context_guard or list(context_guard)==list(guard):
                raise SafetyError("Use a separate --context-guard on the current stage, price or ticket count")
        expected_screen_sha256 = expected_screen_sha256.lower()
        with self.lock():
            ledger = self.read_ledger()
            self.require_binding()
            if action_id in ledger["actions"]:
                raise SafetyError("This action-id is already recorded and can never send another input")
            blockers = [key for key, row in ledger["actions"].items()
                        if row.get("effect") in RESOURCE_EFFECTS and row.get("status") in PENDING_STATES]
            blockers.extend(row["ledger_cycle"] + ":" + row["action_id"]
                            for row in self.historical_unresolved() if row.get("effect") in RESOURCE_EFFECTS)
            if effect=="raid_cast" and blockers==[raid_options.get("room_action")]:
                owner=ledger["actions"].get(blockers[0],{})
                if owner.get("room_evidence") and owner["effect"] in raid_policy.ENTRIES:
                    blockers=[]
            if effect in RESOURCE_EFFECTS and blockers:
                raise SafetyError("Resolve existing resource actions before a new resource input: " + ", ".join(blockers))
            raid=raid_policy.validate(SafetyError,raid_options,effect,action,list(ledger["actions"].values()),
                                      (width,height),guard,point)
            if effect == "arena" and any(row["effect"] == "arena" and row["status"] != "failed" for row in ledger["actions"].values()):
                raise SafetyError("Arena sortie already recorded for this cycle")
            if effect == "normal_credit_shop":
                setting = self.config["daily"][effect]
                if type(credits_cost) is not int or credits_cost <= 0:
                    raise SafetyError("Read the current total and supply positive --credits-cost")
                maximum = setting.get("max_credits_spend", 0)
                spent = sum(row["credits_cost"] for row in ledger["actions"].values()
                            if row["effect"] == effect and row["status"] != "failed")
                if maximum is None:
                    if setting.get("selection") != "all_current_credit_goods":
                        raise SafetyError("An uncapped quote requires authorized all_current_credit_goods")
                elif type(maximum) is not int or credits_cost + spent > maximum:
                    raise SafetyError("Today's current quote plus prior purchases exceeds the credit budget")
            if learn_scene and ((learn_kind == "daily" and settle_ms is None) or used_policy is not None):
                try:
                    loaded = learning.for_runtime(self).recall(learn_kind, learn_scene)
                except (OSError, KeyError, RuntimeError, ValueError, TypeError) as exc:
                    raise SafetyError("Policy unavailable. Inspect before continuing: " + str(exc)) from exc
                if learn_kind == "daily":
                    if loaded:
                        applied, settle_ms = loaded, loaded["ms"]
                elif not loaded or loaded["candidate"] != used_policy:
                    raise SafetyError("The advice version is not active for this scene")
                else:
                    applied = loaded
            if settle_ms is None:
                settle_ms = 0
            prior = self.snapshot(snapshot, fresh=True)
            if prior["sha256"] != expected_screen_sha256:
                raise SafetyError("Expected hash differs from the inspected snapshot; no input")
            current = self.capture("act_preflight")
            guard_error = image_guard_error(prior["path"], current["path"], tuple(guard))
            pause_guard=(raid or {}).get("pause_guard")
            for box in (context_guard, pause_guard):
                if box:
                    guard_error = max(guard_error, image_guard_error(prior["path"],current["path"],tuple(box)))
            if guard_error > guard_tolerance:
                self.event("act_rejected_guard_mismatch", current["sha256"], action_id=action_id,
                           inspected_snapshot=str(snapshot), preflight_snapshot=current["snapshot"],
                           guard=list(guard), guard_error=round(guard_error, 4))
                raise SafetyError("Observed guard region changed; no input. Re-observe and inspect the intended target")
            # Recheck the inspected observation age and cycle after device I/O.
            self.snapshot(snapshot, fresh=True)
            self.guard_cycle()
            row = {
                "action_id": action_id, "effect": effect, "action": action,
                "point": point, "end": end, "duration_ms": duration_ms,
                "created_at": self.timestamp(), "device": self.device.identity,
                "cycle_date": self.cycle, "status": "pending", "account_key": self.account_key,
                "credits_cost": credits_cost, "ap_cost": ap_cost, "raid": raid,
                "context_guard": context_guard, "settle_ms": settle_ms,
                "learn_scene": learn_scene, "learn_kind": learn_kind, "applied_policy": applied,
                "snapshot": str(Path(snapshot).resolve()),
                "preflight_snapshot": current["snapshot"],
                "guard": list(guard), "guard_tolerance": guard_tolerance,
                "guard_error": round(guard_error, 4),
                "screenshot_sha256": current["sha256"],
            }
            ledger["actions"][action_id] = row
            self.write_ledger(ledger)
            self.event("input_pending", current["sha256"], action_id=action_id, effect=effect)
            # Save a durable checkpoint before each input, including optional pause.
            try:
                self.device.input(action, point, end, duration_ms)
                row["status"] = "sent_pending_verification"
                start_probe = time.monotonic()
                row["input_returned_at"] = self.timestamp()
                self.write_ledger(ledger)
                if probe_ready:
                    # A bounded observation burst, never another input. Inspect the first usable frame.
                    row["ready_samples"] = []
                    for n in range(1, 6):
                        remaining = settle_ms*n/5000 - (time.monotonic() - start_probe)
                        if remaining > 0:
                            time.sleep(remaining)
                        elif n < 5:
                            continue
                        after = self.capture("nav_sample")
                        elapsed = round(1000*(time.monotonic() - start_probe))
                        row["ready_samples"].append(dict(snapshot=after["snapshot"], sha256=after["sha256"],
                                                       elapsed_ms=elapsed, path=after["path"]))
                        if elapsed >= settle_ms:
                            break
                else:
                    if settle_ms:
                        time.sleep(settle_ms / 1000)
                    after = self.capture("act_after")
                if pause_guard:
                    row["pre_pause_snapshot"]=after["snapshot"]
                    row["pause"]="skipped_unstable"
                    # The second gesture can only hit the still-visible pause icon.
                    if image_guard_error(prior["path"],after["path"],tuple(pause_guard)) <= min(guard_tolerance, 8):
                        self.guard_cycle()
                        x,y,u,v=pause_guard
                        row["pause"]="pending"
                        self.write_ledger(ledger)
                        self.device.input("tap",[(x+u)//2,(y+v)//2])
                        row["pause"]="sent_unverified"
                        time.sleep(.28)
                        after=self.capture("pause_after")
                row["after_snapshot"] = after["snapshot"]
                row["after_sha256"] = after["sha256"]
                self.write_ledger(ledger)
                self.event("input_sent_pending_verification", after["sha256"], action_id=action_id,
                           effect=effect, after_snapshot=after["snapshot"])
                return {"status": row["status"], "action_id": action_id, "after": after,
                        "pre_pause_snapshot": row.get("pre_pause_snapshot"), "pause": row.get("pause"),
                        "applied_policy": applied, "settle_ms": settle_ms,
                        "ready_samples": row.get("ready_samples"),
                        "warning": "Input delivery is not task success; inspect and resolve the result"}
            except Exception as error:
                row["status"] = "result_unknown"
                row["error"] = str(error)
                row["last_updated_at"] = self.timestamp()
                self.write_ledger(ledger)
                self.event("input_result_unknown", row.get("after_sha256", current["sha256"]),
                           action_id=action_id, error=str(error))
                raise SafetyError("Input/result uncertain; never resend this action-id. Inspect and resolve: " + str(error)) from error

    def resolve(self, action_id, outcome, evidence, note, ledger_cycle=None, tickets_after=None):
        self.authorize()
        self.guard_cycle()
        selected_cycle = self.checked_cycle(ledger_cycle)
        if outcome not in ("verified", "failed", "entered") or not note.strip():
            raise SafetyError("Resolution requires entered|verified|failed and a nonempty explanatory note")
        with self.lock(selected_cycle):
            ledger = self.read_ledger(selected_cycle)
            row = ledger["actions"].get(action_id)
            if row is None or row.get("status") not in PENDING_STATES:
                raise SafetyError("There is no unresolved action with this action-id")
            proof = self.snapshot(evidence, fresh=False, allowed_cycles=(self.cycle, selected_cycle))
            if proof["account_key"] != row.get("account_key") or proof["device"] != row["device"] or datetime.fromisoformat(proof["captured_at"]) <= datetime.fromisoformat(row["created_at"]):
                raise SafetyError("Resolution evidence must be from the same device and captured after the action")
            if outcome=="entered":
                if (row["effect"] not in raid_policy.ENTRIES or selected_cycle!=self.cycle
                        or tickets_after is not None or row.get("room_evidence")):
                    raise SafetyError("Use entered once for a current entry with visible room proof, before final ticket reconciliation")
                self.require_binding()
                self.snapshot(evidence, fresh=True)
                row.update(room_evidence=str(Path(evidence).resolve()),room_note=note)
                self.write_ledger(ledger,selected_cycle)
                self.event("room_seen_ticket_pending",proof["sha256"],action_id=action_id)
                return {"status":"entered_ticket_pending","action_id":action_id}
            if row.get("room_evidence") and outcome=="failed":
                raise SafetyError("Room was entered. Reconcile the ticket even after a defeat")
            if row["effect"] in raid_policy.ENTRIES:
                raid=row["raid"]
                expected=raid["tickets_before"] + (raid["expected_ticket_delta"] if outcome=="verified" else 0)
                if type(tickets_after) is not int or tickets_after!=expected:
                    raise SafetyError("Unverified ticket count: inspect receipt and room. Do not replay.")
                row["tickets_after"]=tickets_after
            elif tickets_after is not None:
                raise SafetyError("--tickets-after is for raid entries")
            row.update(status=outcome, resolved_at=self.timestamp(), note=note,
                       evidence=str(Path(evidence).resolve()), evidence_sha256=proof["sha256"])
            self.write_ledger(ledger, selected_cycle)
            self.event("action_resolved", proof["sha256"], action_id=action_id,
                       outcome=outcome, note=note, evidence=str(Path(evidence).resolve()), ledger_cycle=selected_cycle)
            return {"status": outcome, "action_id": action_id, "ledger_cycle": selected_cycle,
                    "same_id_retry_allowed": False}

    def status(self):
        ledger = self.read_ledger()
        pending = [row for row in ledger["actions"].values() if row.get("status") in PENDING_STATES]
        policies = {}
        if (self.folder / "account-binding.json").is_file() and (self.output_root / "learning").is_dir():
            try:
                policies = learning.for_runtime(self).status()
            except (OSError, KeyError, TypeError, ValueError, RuntimeError) as exc:
                policies = {"disabled": True, "reason": str(exc)}
        return {"cycle_date": self.cycle, "ledger": str(self.ledger_path), "learning": policies,
                "profile_confirmed": self.config.get("profile_confirmed") is True,
                "account_to_compare_manually": self.config.get("account", {}),
                "actions": ledger["actions"], "unresolved": pending,
                "historical_unresolved": self.historical_unresolved(),
                "at": self.timestamp(), "screenshot_sha256": None,
                "note": "status does not connect to ADB"}

    def doctor(self):
        device = self.connect()
        return {"at": self.timestamp(), "screenshot_sha256": None,
                "cycle_date": self.cycle, "device": device.identity,
                "foreground_packages": device.foreground(require_target=False),
                "expected_screenshot_size": self.device_config["expected_screenshot_size"],
                "account_to_compare_manually": self.config.get("account", {}),
                "profile_confirmed": self.config.get("profile_confirmed") is True,
                "note": "No input sent. Observe a screenshot to compare account and resolution."}


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--config", type=Path, default=Path.home()/".bluearchive-agent"/"config.json")
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="Read-only device/foreground check")
    observe = sub.add_parser("observe", help="Save a fresh PNG and snapshot JSON")
    observe.add_argument("--label", default="observe")
    sub.add_parser("status", help="Read the current cycle ledger without connecting ADB")
    bind = sub.add_parser("bind", help="Attest the name and UID read from the current player's profile screenshot")
    bind.add_argument("--snapshot", required=True, type=Path)
    bind.add_argument("--expected-screen-sha256", required=True)
    bind.add_argument("--player-name", required=True)
    bind.add_argument("--uid", required=True)
    act = sub.add_parser("act", help="Send a guarded input; raid_cast optionally checks and taps pause after the swipe")
    act.add_argument("--action-id", required=True)
    act.add_argument("--effect", required=True, choices=("navigation", *RESOURCE_EFFECTS))
    act.add_argument("--action", required=True, choices=("tap", "swipe", "back", "pinch-in"))
    act.add_argument("--credits-cost", type=int, help="Observed total in credits for a normal shop purchase")
    act.add_argument("--ap-cost",type=int,help="Actual displayed AP total for a bounty/scrimmage batch")
    act.add_argument("--context-guard",nargs=4,type=int,help="Additional stage/cost/label guard")
    act.add_argument("--probe-ready", action="store_true", help="Collect up to five post-navigation frames within the baseline")
    act.add_argument("--learn-scene", help="Stable versioned scene key for calibrated observations")
    act.add_argument("--learn-kind", choices=("daily", "cafe", "raid"))
    act.add_argument("--used-policy", help="Reviewed cafe or raid advisory ID actually used by the supervisor")
    act.add_argument("--settle-ms",type=int,default=None,help="Wait 0..8000ms before capturing the result")
    raid_policy.arguments(act)
    act.add_argument("--point", nargs=2, type=int)
    act.add_argument("--end", nargs=2, type=int)
    act.add_argument("--duration-ms", default=350, type=int)
    act.add_argument("--snapshot", required=True, type=Path)
    act.add_argument("--expected-screen-sha256", required=True)
    act.add_argument("--guard", required=True, nargs=4, type=int, metavar=("X1", "Y1", "X2", "Y2"))
    act.add_argument("--guard-tolerance", default=8, type=float)
    resolve = sub.add_parser("resolve", help="Record the supervising agent's result after inspecting evidence")
    resolve.add_argument("--action-id", required=True)
    resolve.add_argument("--outcome", choices=("entered", "verified", "failed"), required=True)
    resolve.add_argument("--evidence", required=True, type=Path)
    resolve.add_argument("--note", required=True)
    resolve.add_argument("--tickets-after",type=int,help="Reconciled ticket count for a raid entry")
    resolve.add_argument("--ledger-cycle", help="Resolve an action from this or an earlier YYYY-MM-DD daily cycle")
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        runtime = Runtime(args.config)
        if args.command == "doctor":
            result = runtime.doctor()
        elif args.command == "observe":
            result = runtime.capture(args.label)
        elif args.command == "status":
            result = runtime.status()
        elif args.command == "bind":
            result = runtime.bind(args.snapshot, args.expected_screen_sha256, args.player_name, args.uid)
        elif args.command == "act":
            values = vars(args).copy()
            for key in ("config", "command"):
                values.pop(key)
            result = runtime.act(**values)
        else:
            result = runtime.resolve(args.action_id, args.outcome, args.evidence, args.note, args.ledger_cycle, args.tickets_after)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (SafetyError, OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({"stopped": True, "error": str(error), "automatic_retry": False},
                         ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
