"""Check files, discover likely local paths or install this reviewed skill. Never runs ADB or pip."""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from importlib import metadata

SOURCE=Path(__file__).resolve().parents[1]
NAME="bluearchive-daily"
FILES="""SKILL.md agents/openai.yaml config.example.json requirements.txt
assets/clock-digits.json references/yesod-tm.md references/yesod-live.md presets/yesod-live.csv
presets/raid-axis.example.json presets/shared-routine.example.json presets/yesod-tm.csv
references/adapter.md references/axis.md references/bluearchive.md references/clock.md
references/game-daily-method.md references/raid.md
scripts/ba_daily.py scripts/cafe_markers.py scripts/mumu_pinch.py scripts/init_profile.py
scripts/setup_skill.py scripts/raid_axis.py scripts/raid_clock.py scripts/raid_policy.py
scripts/test_ba_daily.py scripts/test_raid_axis.py scripts/test_raid_policy.py
scripts/first_run.py scripts/test_first_run.py scripts/yesod_check.py
scripts/learning.py scripts/learning_core.py scripts/test_learning.py references/learning.md
scripts/cafe_motion.py scripts/test_cafe_motion.py references/cafe-motion.md
scripts/raid_coach.py scripts/test_raid_coach.py references/raid-coach.md
scripts/vision_lesson.py scripts/test_vision_lesson.py references/vision-lesson.md""".split()

def candidates():
    seen=set()
    roots={Path(os.environ[k]) for k in ("ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA") if os.environ.get(k)}
    for base in sorted(roots):
        for pattern in ("YXBlueArchive*/shell","Netease/MuMu*/shell","MuMu*/shell","Netease/MuMu*/nx_main","MuMu*/nx_main","Programs/MuMu*/shell","Programs/MuMu*/nx_main"):
            for folder in base.glob(pattern):
                manager=folder/"MuMuManager.exe"
                for adb in (folder/"adb.exe",folder/"adb"/"adb.exe"):
                    if manager.is_file() and adb.is_file() and (manager.resolve(),adb.resolve()) not in seen:
                        seen.add((manager.resolve(),adb.resolve()))
                        yield {"manager_path":str(manager),"adb_path":str(adb)}

def check():
    if sys.version_info<(3,10):
        raise ValueError("Python 3.10+ required")
    for f in FILES:
        p=SOURCE/f
        if p.is_symlink() or not p.resolve().is_relative_to(SOURCE) or not p.is_file():
            raise ValueError("Missing or invalid skill file: "+f)
        if p.suffix==".json":
            data=json.loads(p.read_text(encoding="utf-8-sig"))
            if f=="config.example.json" and (data.get("profile_confirmed") is not False
                    or any(data["account"].values()) or data["device"].get("adb_path")):
                raise ValueError("Expected blank identity and device settings")
        if p.suffix==".py":
            compile(p.read_bytes(),str(p),"exec")
    try:
        version=metadata.version("Pillow")
        ready=int(version.split(".")[0])>=10
    except metadata.PackageNotFoundError:
        version=None
        ready=False
    return {"files":len(FILES),"python":sys.version.split()[0],"pillow":version,"pillow_ready":ready,
            "local_path_hints":list(candidates()),"device_accessed":False}

def install(base):
    base=base.expanduser().resolve()
    dest=base/NAME
    if dest.exists() or dest.is_symlink() or base.is_relative_to(SOURCE):
        raise ValueError("Target exists or is nested. No overwrite: "+str(dest))
    base.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base,prefix=".ba-stage-") as temp:
        target=Path(temp)/NAME
        for f in FILES:
            (target/f).parent.mkdir(parents=True,exist_ok=True)
            (target/f).write_bytes((SOURCE/f).read_bytes())
        if dest.exists() or dest.is_symlink():
            raise ValueError("Destination changed during installation")
        target.rename(dest)
    return str(dest)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install",action="store_true",help="Copy only packaged files to a new user skill folder")
    parser.add_argument("--skills-dir",type=Path,default=Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")/"skills")
    args=parser.parse_args()
    try:
        result=check()
        if args.install:
            for root in (Path.home()/".agents"/"skills",Path.home()/".codex"/"skills"):
                if (root/NAME).exists() and args.skills_dir.resolve()!=root.resolve():
                    raise ValueError("Existing skill in alternate root. Use this package in place, do not duplicate: "+str(root/NAME))
            result["installed_to"]=install(args.skills_dir)
        print(json.dumps(result,ensure_ascii=True,indent=2))
    except (ValueError,OSError,KeyError,SyntaxError) as e:
        parser.exit(2,str(e)+"\n")

if __name__=="__main__":
    main()
