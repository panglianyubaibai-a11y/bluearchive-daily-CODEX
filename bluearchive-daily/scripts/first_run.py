"""Private onboarding. Only reads the selected game's screen. Never sends gestures."""
import argparse
import json
import subprocess
from pathlib import Path

from ba_daily import (Device, Runtime, SafetyError, atomic_json, load_json, local_serial,
                      png_size, run_argv, digest)
from init_profile import merge
from setup_skill import SOURCE, candidates

DEFAULT = Path.home() / ".bluearchive-agent" / "config.json"


def pick_pair(adb=None, manager=None, serial=None):
    if serial:
        if manager or not adb:
            raise SafetyError("Specify --adb and --serial without --manager for a local serial")
        local_serial(serial)
        pair=[Path(adb)]
    elif manager or adb:
        if not (manager and adb):
            raise SafetyError("Provide both --manager and --adb for this installation")
        pair=[Path(adb), Path(manager)]
    else:
        hints=list(candidates())
        if len(hints)!=1:
            raise SafetyError("Need one verified MuMu installation. Pass --manager and --adb. Candidates: "+str(hints))
        pair=[Path(hints[0][k]) for k in ("adb_path","manager_path")]
    if not all(p.is_absolute() and p.is_file() for p in pair):
        raise SafetyError("Use absolute paths to the emulator's own executables")
    return [str(p.resolve()) for p in pair]


def running(manager):
    try:
        result=json.loads(run_argv([manager, "info", "-v", "all"]).decode("utf-8-sig"))
    except (SafetyError, UnicodeError, ValueError, subprocess.SubprocessError) as exc:
        raise SafetyError("Manager cannot enumerate. Verify the instance and provide --instance N.") from exc
    if isinstance(result, dict):
        result=[result] if "index" in result else list(result.values())
    if not isinstance(result, list):
        raise SafetyError("Unrecognized manager output. Verify --instance N")
    ids=[str(d.get("index")) for d in result if isinstance(d,dict)
         and d.get("is_android_started") is True and d.get("adb_host_ip") in ("localhost","127.0.0.1")]
    return ids


def choose_instance(manager, requested):
    if requested is not None:
        if requested < 0:
            raise SafetyError("Invalid instance")
        return requested
    ids=running(manager)
    if len(ids)!=1 or not ids[0].isdigit():
        raise SafetyError("Verify which running instance to use with --instance N. Running: "+str(ids))
    return int(ids[0])


def prepare(opts):
    path=opts.config.expanduser().resolve()
    if path.is_relative_to(SOURCE) or opts.config.is_symlink():
        raise SafetyError("Use a private file outside the skill")
    if path.exists():
        if any((opts.adb,opts.serial,opts.manager,opts.profile,opts.instance is not None)):
            raise SafetyError("Config exists. Review it and rerun with --config only. No overwrite.")
        rt=Runtime(path)
        return {"existing":True, "config":str(path), "status":rt.status()}
    if not opts.profile:
        raise SafetyError("Choose --profile shared, basic or raid. Creating a profile never starts gameplay.")
    config=load_json(SOURCE/"config.example.json")
    if opts.profile=="shared":
        preset=load_json(SOURCE/"presets"/"shared-routine.example.json")
        merge(config,{k:preset[k] for k in ("daily","budgets","finish")})
    elif opts.profile=="raid":
        for task in config["daily"].values():
            task["enabled"]=False
    if not (opts.adb or opts.manager or opts.serial) and len(hints:=list(candidates()))>1:
        active=[]
        for hint in hints:
            ids=running(hint["manager_path"])
            active.extend((hint["adb_path"],hint["manager_path"],int(i)) for i in ids
                          if i.isdigit() and (opts.instance is None or opts.instance==int(i)))
        if len(active)!=1:
            raise SafetyError("Choose one authorized --adb, --manager, --instance. Running: "+str(active))
        adb,manager,idx=active[0]
        pair=pick_pair(adb,manager)
    else:
        pair=pick_pair(opts.adb,opts.manager,opts.serial)
        idx=0 if opts.serial else choose_instance(pair[1],opts.instance)
    if opts.serial and opts.instance is not None:
        raise SafetyError("Choose either --instance or --serial")
    device=config["device"]
    device.update(adb_path=pair[0],manager_path=None if opts.serial else pair[1],
                  adb_serial=opts.serial, instance_index=idx)
    dev=Device(device)
    dev.foreground()
    raw=run_argv([dev.adb,"-s",dev.serial,"exec-out","screencap","-p"])
    dev.foreground()
    size=png_size(raw)
    if size[0]<=size[1]:
        raise SafetyError("Expected landscape screenshot. Check the emulator and client.")
    device["expected_screenshot_size"]=size
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("x",encoding="utf8") as f:
        json.dump(config,f,ensure_ascii=False,indent=2)
    rt=Runtime(path)
    rt.device=dev
    return {"config":str(path),"profile":opts.profile,"profile_confirmed":False,
            "size":size,"observed":rt.capture("check-own-profile"),"input_sent":False}


def identify(options):
    path=options.config.expanduser().resolve()
    if path.is_relative_to(SOURCE) or options.config.is_symlink():
        raise SafetyError("Private configuration required")
    if any((options.adb,options.serial,options.manager,options.profile,options.instance is not None)):
        raise SafetyError("Do not change the selected device or plan during binding")
    r=Runtime(path)
    old=r.config
    if old.get("profile_confirmed") is not False or any(old["account"].values()):
        raise SafetyError("Existing account settings. Check and use ba_daily.py bind, never replace them.")
    if not all((options.snapshot,options.sha256,options.player_name,options.uid)):
        raise SafetyError("Read the name and UID from your own profile screenshot first")
    name=options.player_name.strip()
    uid=options.uid.strip()
    if not name or not uid or not uid.isascii() or not uid.isdigit():
        raise SafetyError("Use the actual player name and the numeric UID without grouping spaces")
    original=r.snapshot(options.snapshot,fresh=True)
    if original["sha256"]!=options.sha256.lower():
        raise SafetyError("Supplied hash differs from inspected image")
    # Keep evidence from the reviewed frame when changing from provisional storage
    # to an account directory. Never assume that a second screenshot was reviewed.
    import copy, uuid
    cfg=copy.deepcopy(old)
    cfg["account"].update(expected_player_name=name,expected_uid=uid)
    cfg["profile_confirmed"]=True
    temporary=path.with_name(".bind-"+uuid.uuid4().hex+".json")
    try:
        atomic_json(temporary,cfg)
        bound=Runtime(temporary)
        bound.guard_cycle()
        if bound.cycle!=r.cycle:
            raise SafetyError("Daily reset during binding")
        data=Path(original["path"]).read_bytes()
        if digest(data)!=original["sha256"]:
            raise SafetyError("Profile screenshot changed")
        bound.folder.mkdir(parents=True,exist_ok=True)
        proof=bound.folder/("initial-"+uuid.uuid4().hex+".png")
        with proof.open("xb") as f:
            f.write(data)
        original.update(account_key=bound.account_key,path=str(proof))
        sidecar=proof.with_suffix(".json")
        atomic_json(sidecar,original)
        if load_json(path)!=old:
            raise SafetyError("Config changed during binding")
        binding=bound.bind(sidecar,options.sha256,name,uid)
        if load_json(path)!=old:
            raise SafetyError("Config changed during binding")
        atomic_json(path,cfg)
        return {"bound":True,"cycle":binding["cycle_date"],"config":str(path),"input_sent":False}
    finally:
        temporary.unlink(missing_ok=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config",type=Path,default=DEFAULT)
    p.add_argument("--profile",choices=["basic","shared","raid"])
    p.add_argument("--instance",type=int)
    for key in ("adb","manager","serial","snapshot","sha256","player-name","uid"):
        p.add_argument("--"+key)
    p.add_argument("--bind-own-profile",action="store_true",help="Only after reviewing your own profile and approved settings")
    opts=p.parse_args()
    try:
        if not opts.bind_own_profile and any((opts.snapshot,opts.sha256,opts.player_name,opts.uid)):
            raise SafetyError("Binding requires --bind-own-profile")
        result=identify(opts) if opts.bind_own_profile else prepare(opts)
        print(json.dumps(result,ensure_ascii=True,indent=2))
    except (SafetyError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        p.exit(2,json.dumps({"stopped":True,"error":str(exc)},ensure_ascii=True)+"\n")

if __name__=="__main__":
    main()
