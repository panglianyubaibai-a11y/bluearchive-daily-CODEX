"""One zoom-out gesture for the validated MuMu landscape touchscreen layout."""
import re
import subprocess


def touch_path(events, viewports):
    matches = []
    for block in re.split(r"(?=add device \d+: /dev/input/event\d+)", events):
        header = re.match(r"add device \d+: (/dev/input/event\d+)\s", block)
        if header and re.search(r'name:\s*"Xiaomi Input"', block):
            matches.append((header[1], block))
    if len(matches) != 1:
        raise ValueError("The supported MuMu touchscreen was not uniquely identified")
    path, block = matches[0]

    def bounds(axis):
        line = next((line for line in block.splitlines() if axis in line), "")
        m = re.search(r"min\s+(-?\d+)\s*,\s*max\s+(-?\d+)", line)
        return tuple(map(int, m.groups())) if m else (-1, -1)

    slots, ids = bounds("ABS_MT_SLOT"), bounds("ABS_MT_TRACKING_ID")
    active = [row for row in viewports.splitlines() if "Viewport INTERNAL:" in row and "isActive=[1]" in row]
    if (slots[0] != 0 or slots[1] < 1 or ids[0] != 0 or ids[1] < 102
            or bounds("ABS_MT_POSITION_X") != (0, 900) or bounds("ABS_MT_POSITION_Y") != (0, 1600)
            or "BTN_TOUCH" not in block or "INPUT_PROP_DIRECT" not in block or not active
            or any(not re.search(r"\borientation=1\b", row) or
                   not re.search(r"logicalFrame=\[0,\s*0,\s*1600,\s*900\]", row) for row in active)):
        raise ValueError("Touch capabilities or display orientation differs; gesture unavailable")
    return path


def pinch_in(device, run_argv):
    if device.config["expected_screenshot_size"] != [1600, 900]:
        raise ValueError("The supported MuMu pinch requires an observed 1600x900 display")
    prefix = [device.adb, "-s", device.serial, "shell"]
    events = run_argv(prefix + ["getevent", "-lp"]).decode("utf-8", "replace")
    viewport = run_argv(prefix + ["dumpsys", "input"]).decode("utf-8", "replace")
    path = touch_path(events, viewport)
    device.foreground()

    def event(kind, code, value):
        return f"sendevent {path} {kind} {code} {value}"

    def send(commands):
        # Script arguments come only from the validated device path and fixed gesture.
        payload = ("set -e\n" + "\n".join(commands) + "\n").encode()
        output = subprocess.run(prefix + ["sh"], input=payload, capture_output=True, timeout=12,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if output.returncode:
            raise ValueError("Touch injection unavailable: " + output.stderr.decode("utf-8", "replace")[-250:])

    down = []
    for slot, y in ((0, 400), (1, 1200)):
        down.extend([event(3,47,slot), event(3,57,101+slot), event(3,53,450), event(3,54,y)])
    down.extend([event(1,330,1), event(0,0,0)])
    for y in range(440, 721, 40):
        down.extend([event(3,47,0), event(3,54,y), event(3,47,1), event(3,54,1600-y),
                     event(0,0,0), "sleep 0.04"])
    release = [event(3,47,0), event(3,57,-1), event(3,47,1), event(3,57,-1), event(1,330,0), event(0,0,0)]
    try:
        send(down)
    finally:
        send(release)
