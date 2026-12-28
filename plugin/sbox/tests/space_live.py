"""What the s&box plugin tells of the room round the player: a ramp, stairs, a doorway, and none where there are none;
then the kit's walk_to climbing by them. The same project and port as kit_live.py.

    python plugin/sbox/tests/space_live.py [port]
"""

import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from kit_live import drive  # noqa: E402

from autopilot import bridge  # noqa: E402
from autopilot.kit import control  # noqa: E402
from autopilot.kit.game import Game  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  ({str(detail)[:420]})", flush=True)


def put(game, link, x, y, yaw):
    """The player to a place on the floor, looking a way: s&box's own inches and yaw (left is more)."""
    for where, name, value in ((game.pawn, "WorldPosition", {"x": x, "y": y, "z": 2}),
                               (game.pawn + "|PlayerController", "EyeAngles", {"pitch": 0, "yaw": yaw, "roll": 0})):
        link.request("rc", {"verb": "property", "body": {"objectPath": where, "propertyName": name,
                                                         "propertyValue": {name: value}}})
    time.sleep(0.6)


def look(link, **ask):
    t = time.monotonic()
    body = link.request("view", ask)["body"]
    return body, round((time.monotonic() - t) * 1000)


def run(game, link):
    game.restart()
    time.sleep(1.5)
    top = 84.5 * 2.54  # (the deck's height, cm)

    put(game, link, -150, 700, 0)
    body, ms = look(link, ways_up=True)
    ways = body["ways_up"]
    ramp = next((w for w in ways if abs(w["foot"]["Y"] + 700 * 2.54) < 60), None)
    check("the ramp ahead is a way up", ramp and abs(ramp["rises_by"] - top) < 40 and abs(ramp["foot"]["X"]) < 80, (ms, ways))
    check("... with its lane: two metres wide, a drop on both sides", ramp and "lane" in ramp and 150 < ramp["lane"]["width"] < 260
          and ramp["lane"]["left"]["by"] == ramp["lane"]["right"]["by"] == "drop", ramp and ramp.get("lane"))
    stairs = next((w for w in ways if w["foot"]["Y"] < -800 * 2.54), None)
    check("the stairs beside it too, seen at a slant", stairs and abs(stairs["rises_by"] - top) < 40, stairs)
    put(game, link, -150, 880, 0)
    ways = look(link, ways_up=True)[0]["ways_up"]
    stairs = next((w for w in ways if abs(w["foot"]["Y"] + 880 * 2.54) < 60), None)
    check("the stairs straight ahead, with their lane", stairs and abs(stairs["rises_by"] - top) < 40 and "lane" in stairs
          and 150 < stairs["lane"]["width"] < 260, ways)

    put(game, link, -250, 740, 180)
    body, ms = look(link, openings=True)
    door = next((o for o in body["openings"] if o["passable"]), None)
    check("the doorway is an opening to walk through", door and abs(door["width"] - 60 * 2.54) < 25
          and abs(door["at"]["X"] + 480 * 2.54) < 40 and abs(door["at"]["Y"] + 700 * 2.54) < 40, (ms, body["openings"]))
    check("... between the two walls it is in", door and sorted(door["sides"]) == ["DoorwayLeft", "DoorwayRight"], door)
    check("... and how far is clear each way", len(body["free"]) >= 5 and min(f["knee"] for f in body["free"]) < 700, body["free"])

    put(game, link, -60, 0, 0)
    body, ms = look(link, openings=True, ways_up=True)
    check("a plain wall ahead: no way through it and no way up", not body["ways_up"] and not any(
        abs(o["turn"]) < 20 for o in body["openings"]), (ms, body["ways_up"], body["openings"]))

    put(game, link, 70, 0, 0)
    seen = link.request("view", {"sonar": True})
    ahead = seen["body"]["sonar"]["point_blank"]
    check("right in front of a wall: how near, and which", ahead.get("thing") == "Wall" and 0 <= ahead["knee"] < ahead["within"]
          and abs(ahead["knee"] - ahead["chest"]) < 5 and ahead["normal"]["X"] == -1, ahead)
    put(game, link, -150, 700, 0)
    seen = {t["name"]: t for t in link.request("view", {})["visible"]}
    check("a tipped thing says its tilt, and what blocks the way", abs(abs(seen["Ramp"].get("tilt", {}).get("pitch", 0)) - 25) <= 1
          and seen["Ramp"]["blocks_player"] is True, seen.get("Ramp"))

    put(game, link, -250, 740, 180)
    drive(control.walk_to(game, (-600 * 2.54, -700 * 2.54, 0), timeout=12), 14, game)
    at = link.request("pose", {})["at"]
    check("walk_to goes through the doorway", at["X"] < -520 * 2.54, at)
    put(game, link, -150, 790, 0)
    drive(control.walk_to(game, (300 * 2.54, -780 * 2.54, top + 90), timeout=20), 22, game)
    feet = link.request("pose", {})["feet"]
    check("walk_to climbs to the deck", abs(feet["Z"] - top) < 25, feet)


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8799
    link = bridge.serve_local(port=port, wait=20, role="service", announce_as=None)
    try:
        run(Game(link), link)
    except Exception:
        import traceback

        traceback.print_exc()
        RESULTS.append(False)
    finally:
        link.request("session", {"action": "stop"}, timeout=30)
        link.server.shutdown()
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
