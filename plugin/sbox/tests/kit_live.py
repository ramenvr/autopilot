"""The brain's kit (autopilot.kit through autopilot.engines.sbox) on the test course in the s&box editor. The project is
the Player Controller template with plugin/sbox/Editor in its Editor/Autopilot, tests/game in its Code, and this port in
its .sbox/autopilot_port. The editor needn't be in front.

    python plugin/sbox/tests/kit_live.py [port]
"""

import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from autopilot import bridge  # noqa: E402
from autopilot.kit import control  # noqa: E402
from autopilot.kit.game import Game  # noqa: E402
from autopilot.kit.geom import Vec  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  ({detail})", flush=True)


def drive(gen, timeout, game, hz=15.0):
    t0 = time.monotonic()
    try:
        while time.monotonic() - t0 < timeout:
            next(gen)
            game.renew()
            time.sleep(1.0 / hz)
    except StopIteration as s:
        return s.value
    return control.Result(False, "test timeout")


def run(game):
    check("engine from hello", game.engine.name == "sbox", game.link.hello.get("engine_version"))
    check("restart: play mode with a player", game.restart(), game.pawn)
    time.sleep(1.0)
    coin, wall, lever = game.actors("Coin"), game.named("Wall"), game.actors("IPressable")
    check("find by component, name, interface", len(coin) == len(wall) == 1 and "/Lever" in lever, f"{coin} {wall} {lever}")
    center, ext = game.bounds("/Wall")
    check("bounds in the kit frame", center.dist(Vec(279.4, 0, 152.4)) < 2 and abs(ext.y - 330.2) < 2, f"{center} {ext}")
    check("to_kit(native)", game.to_kit(game.get("/Lever", "WorldPosition")).dist(game.loc("/Lever")) < 1, game.loc("/Lever"))
    m = control.movement(game)
    check("movement, the body as wide as it is", m["walk_speed"] and m["peak"] and abs(m["radius"] - 20.3) < 1, {k: m[k] for k in ("walk_speed", "jump_z", "peak", "half_height", "radius", "step")})
    hit = game.trace(game.pose()["at"], Vec(2000, 0, 90))
    check("trace meets the wall", hit and hit["actor"] == "/Wall", hit)
    ways = {w["turn"]: (w["by"], w["clear"]) for w in control.sonar(game)}
    check("sonar feels the wall ahead", ways.get(0, ("",))[0] == "wall", ways)
    look = game.calibrate_look()
    check("calibrate_look", look["x"] and look["y"], look)
    r = drive(control.look_at(game, "/Lever"), 6, game)
    seen = game.sees(["/Lever", "/Coin"])
    check("look_at the lever; the coin behind the wall isn't seen", r and "/Lever" in seen and "/Coin" not in seen, f"{r.why} {seen}")
    r = drive(control.go_and_press(game, "/Lever", "E", within=130), 25, game)
    time.sleep(0.5)
    check("go_and_press the lever: the gate opens", not game.exists("/Gate") and game.get("/Lever", "Pulled"), r.why)
    r = drive(control.walk_to(game, "/Coin", within=25, timeout=30), 35, game)
    time.sleep(0.5)
    check("walk_to the coin, round the wall", not game.exists("/Coin"), f"{r.why} at {game.pose()['at']}")
    check("the HUD counts it", game.screen().get("Hud.Score") == "Coins 1", game.screen())
    game.ui_act(id="Hud.Ring", action="click")
    time.sleep(0.3)
    check("ui_act clicks a button", "Rang 1" in game.screen().values(), game.screen())
    z = game.pose()["at"].z
    game.press("/Jump")
    time.sleep(0.25)
    check("an input action by name (Jump)", game.pose()["at"].z > z + 30, f"rose {game.pose()['at'].z - z:.0f} cm")
    check("restart: a fresh level", game.restart() and len(game.actors("Coin")) == 1, "")


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8799
    link = bridge.serve_local(port=port, wait=75, role="service", announce_as=None)
    try:
        run(Game(link))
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
