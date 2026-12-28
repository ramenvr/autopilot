"""What the s&box plugin does beyond the kit's play (kit_live.py): watch, the pointer, levels, pictures, the game's log,
the detectors, and a player without s&box's PlayerController. The same project and port as kit_live.py.

    python plugin/sbox/tests/plugin_live.py [port] [folder for the pictures]
"""

import base64
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from autopilot import bridge  # noqa: E402
from autopilot.kit.game import Game, GameError  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  ({str(detail)[:260]})", flush=True)


def until(fn, seconds=4):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.1)
    return False


def picture(shot, path):
    data = base64.b64decode(shot["jpeg"])
    if path:
        with open(path, "wb") as f:
            f.write(data)
    return data[:2] == b"\xff\xd8" and len(data) > 2000


def run(game, link, folder):
    missing = link.missing_ops()
    check("every op the brain requires", not missing, missing)
    found = link.request("levels", {})
    check("levels: the project's scenes and the open one", found["open"] in found["levels"], found)
    other = next(x for x in found["levels"] if x != found["open"])
    link.request("session", {"action": "start", "map": other}, timeout=30)
    check("another scene plays", link.request("levels", {})["playing"] == other, other)
    link.request("session", {"action": "stop"}, timeout=30)
    time.sleep(0.5)
    now = link.request("levels", {})["open"]
    check("... and the open one is open again after", now == found["open"], now)
    check("restart", game.restart(), game.pawn)
    time.sleep(2.5)
    check("the level playing is the one open", link.request("levels", {})["playing"] == found["open"])
    check("a heartbeat with a frame rate", link.fps, link.fps)

    game.call("/Trouble", "Turn")
    seen = link.request("watch", {"objects": ["/Trouble"], "seconds": 0.8, "drawn": True}, timeout=10)
    what = {c["what"] for c in seen["changes"]}
    check("watch: turned, and a part hidden", {"turned", "part hidden"} <= what, seen)
    still = link.request("watch", {"objects": ["/Wall"], "seconds": 0.3}, timeout=10)
    check("watch: a still thing has no changes", still["changes"] == [], still)

    at = link.request("pointer", {"object": "/Wall"})
    check("pointer onto a thing", at["on_screen"], at)
    link.request("pointer", {"screen_x": 0.0, "screen_y": 0.8})
    time.sleep(0.2)
    game.press("LeftMouseButton")
    time.sleep(0.3)
    check("pointer and a mouse press click the HUD's button", "Rang 1" in game.screen().values(), game.screen())

    shot = link.request("capture", {"max_dim": 960, "quality": 85}, timeout=15)
    check("capture: a picture", picture(shot, folder and os.path.join(folder, "capture.jpg")), (shot["width"], shot["height"]))
    frames = []
    link.frame_listeners.append(frames.append)
    link.request("record", {"action": "start", "fps": 5, "max_dim": 640})
    time.sleep(2.2)
    said = link.request("record", {"action": "stop"})
    check("record: about 5 frames a second", 7 <= len(frames) <= 13 and all(picture(f, None) for f in frames), (len(frames), said))

    def told(detector):
        return [f for f in link.findings if f["detector"] == detector]

    check("no false alarms so far", not link.findings, [f["summary"] for f in link.findings])
    game.call("/Trouble", "Complain")
    check("the game's error: a log event and a finding", until(lambda: told("log_error") and link.logs), (link.logs[-1:], told("log_error")))
    game.call("/Trouble", "Overfill")
    check("clamp and over_max", until(lambda: told("clamp") and told("over_max")), [f["summary"] for f in told("clamp") + told("over_max")])
    game.call("/Trouble", "Fraction")
    check("hud_fraction", until(lambda: told("hud_fraction")), [f["summary"] for f in told("hud_fraction")])
    time.sleep(1.2)  # (the press above is long past: a teleport now is the game's)
    game.call("/Trouble", "Fling")
    check("teleport", until(lambda: told("teleport")), [(f["severity"], f["summary"]) for f in told("teleport")])
    link.request("detectors", {"mute": ["log_error"]})
    before = len(told("log_error"))
    game.restart()
    time.sleep(0.5)
    game.call("/Trouble", "Complain")
    time.sleep(0.6)
    check("a muted detector says nothing", len(told("log_error")) == before)

    try:
        game.call("/Trouble", "Complain", Loudly=True)
        refused = ""
    except GameError as e:
        refused = str(e)
    check("a call with an argument it doesn't take is refused", "unknown argument(s) Loudly; it takes no arguments" in refused, refused)

    pawn = game.pawn
    link.request("rc", {"verb": "property", "body": {"objectPath": pawn + "|PlayerController", "propertyName": "Enabled", "propertyValue": {"Enabled": False}}})
    pose = link.request("pose", {})
    check("a player with no PlayerController is found by its name", pose["player"] == pawn, pose)
    moves = link.request("movement", {})
    check("... with a body, and no speed made up", 60 < moves["half_height"] < 120 and moves["walk_speed"] is None, moves)


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8799
    link = bridge.serve_local(port=port, wait=20, role="service", announce_as=None)
    try:
        run(Game(link), link, sys.argv[2] if len(sys.argv) > 2 else None)
    except Exception:
        import traceback

        traceback.print_exc()
        RESULTS.append(False)
    finally:
        link.request("detectors", {"mute": []})
        link.request("session", {"action": "stop"}, timeout=30)
        link.server.shutdown()
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
