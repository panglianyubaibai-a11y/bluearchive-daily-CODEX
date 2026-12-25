"""Create a private starting config from the bundled examples. No device connection."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def merge(base, values):
    for key, value in values.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value)
        else:
            base[key] = value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("custom", "shared"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    target = args.output.resolve()
    if target.is_relative_to(ROOT):
        parser.error("Choose a private config path outside the shareable skill folder.")
    config = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8-sig"))
    if args.profile == "shared":
        preset = json.loads((ROOT / "presets/shared-routine.example.json").read_text(encoding="utf-8-sig"))
        merge(config, {key: preset[key] for key in ("daily", "budgets", "finish")})
    config["profile_confirmed"] = False
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("x", encoding="utf-8") as stream:
            json.dump(config, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except FileExistsError:
        parser.error("Config already exists. Review the existing account profile.")
    print(json.dumps({"config": str(target), "profile": args.profile,
                      "profile_confirmed": False}, ensure_ascii=True))


if __name__ == "__main__":
    main()
