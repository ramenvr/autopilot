"""What games do in other ways than the test course, on tests/game/Extras.cs in the s&box editor (kit_live.py says how the
project is made): menus of clickable panels and s&box's own controls, a gamepad, a chosen player that a script moves, a
world built under one manager, and what the view says of looks, words and held things.

    python plugin/sbox/tests/features_live.py [port]
"""

import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from autopilot import bridge  # noqa: E402
from autopilot.kit.game import Game, GameError  # noqa: E402

RESULTS = []
EXTRAS = "/Hud|Extras"


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  ({str(detail)[:600]})", flush=True)


def said(game):
    time.sleep(0.4)
    return game.get(EXTRAS, "Said")


def refused(act):
    try:
        act()
    except GameError as e:
        return str(e)
    return ""


def menu(game):
    ui = {e["id"]: e for e in game.ui()}
    check("clickable panels and every control are listed, plain words aren't",
          {"Menu.Play", "Menu.-", "Menu.+", "Menu.Locked", "Menu.Subtitles", "Menu.Vsync", "Menu.Brightness", "Menu.Quality",
           "Menu.Name", "Hud.Ring"} <= set(ui) and not any("Just words" in i for i in ui), list(ui))
    check("... in the other plugins' words", all({"kind", "label", "enabled", "name", "owner"} <= set(e) for e in ui.values())
          and [ui[f"Menu.{i}"]["kind"] for i in ("Play", "Subtitles", "Vsync", "Brightness", "Quality", "Name")]
          == ["button", "toggle", "toggle", "slider", "dropdown", "text"], ui.get("Menu.Quality"))
    check("a bare + says what it is beside", "Volume" in ui.get("Menu.+", {}).get("near", ""), ui.get("Menu.+"))
    game.ui_act(id="Menu.+")
    check("a clickable panel is clicked", said(game) == "louder", said(game))
    check("a disabled one is refused", "disabled" in refused(lambda: game.ui_act(id="Menu.Locked")), said(game))
    game.ui_act(id="Menu.Subtitles", action="set", value=True)
    check("a checkbox is set", said(game) == "subtitles True", said(game))
    game.ui_act(id="Menu.Vsync", action="set", value=True)
    check("a switch is set", said(game) == "vsync True", said(game))
    game.ui_act(id="Menu.Brightness", action="set", value=7)
    check("a slider is set", said(game) == "brightness 7", said(game))
    game.ui_act(id="Menu.Quality", action="set", option="High")
    check("a dropdown is set", said(game) == "quality high", said(game))
    check("... and an option it hasn't is refused", "Low" in refused(lambda: game.ui_act(id="Menu.Quality", action="set", option="Ultra")))
    game.ui_act(id="Menu.Name", action="set", text="Pat")
    check("a text field is filled in", said(game) == "name Pat", said(game))
    check("what can be dragged, and where to, are listed", ui.get("Menu.Sword", {}).get("kind") == "draggable"
          and ui.get("Menu.Bag", {}).get("kind") == "drop_target", (ui.get("Menu.Sword"), ui.get("Menu.Bag")))
    game.ui_act(id="Menu.Sword", action="drag", to="Menu.Bag")
    check("one is dragged onto the other", said(game) == "in the bag", said(game))
    check("... and onto one that isn't there is refused", "Nowhere" in refused(lambda: game.ui_act(id="Menu.Sword", action="drag", to="Menu.Nowhere")))
    now = {e["id"]: e for e in game.ui()}
    check("the controls say how they are now", now["Menu.Subtitles"]["checked"] and now["Menu.Brightness"]["value"] == 7
          and now["Menu.Quality"]["selected"] == "High" and now["Menu.Name"]["text"] == "Pat", "")


def gamepad(game):
    names = {c.get("name"): c.get("keys") for c in game.context(fresh=True)["controls"]}
    check("actions are named, with their gamepad buttons", "Gamepad_FaceButton_Bottom" in (names.get("Jump") or []), names.get("Jump"))
    start = game.pose()["at"]
    game.hold("Gamepad_LeftY", 1)
    for _ in range(10):  # (as the runtime does each tick: a hold nobody renews is let go)
        game.renew()
        time.sleep(0.1)
    stick, at = game.get(EXTRAS, "StickY"), game.pose()["at"]
    game.release("Gamepad_LeftY")
    check("the left stick walks", at.dist(start) > 60 and stick < -0.9, f"{start} -> {at}, stick {stick}")
    time.sleep(0.5)
    check("... and stops when let go", abs(game.get(EXTRAS, "StickY")) < 0.05, game.get(EXTRAS, "StickY"))
    game.hold("Gamepad_LeftX", 0.5)
    time.sleep(0.3)
    check("half a stick is half", 0.4 < game.get(EXTRAS, "StickX") < 0.6, game.get(EXTRAS, "StickX"))
    game.release("Gamepad_LeftX")
    game.press("Gamepad_FaceButton_Bottom")
    time.sleep(0.4)
    check("a face button jumps", game.get(EXTRAS, "PadJump"))


def sight(game):
    view = game.request("view")
    held = {h["name"]: h for h in view.get("held", [])}
    check("the thing in the hand is held, and the body isn't", list(held) == ["Wrench"], held)
    check("the player's own body isn't among what it sees", not any(v["path"].startswith("/Player Controller") for v in view["visible"]),
          [v["name"] for v in view["visible"]])
    check("the network says standalone", game.context(fresh=True)["net"] == {"mode": "standalone"})
    game.set(EXTRAS, "Overlook", True, why="the test's camera")
    time.sleep(0.5)
    view = game.request("view", {"max_count": 200})
    names = [v["name"].split("@")[0] for v in view["visible"]]
    check("a level under a manager is seen as its things", names.count("Tree") > 30 and "Manager" not in names, len(names))
    sign = next((v for v in view["visible"] if v["name"] == "Sign"), {})
    check("a sign's words are read", sign.get("label") == "Beware of trees", sign)


def chosen(game):
    check("a player that isn't there is refused", "No object" in refused(lambda: game.request("context", {"player": "/Nobody"})))
    game.request("context", {"player": "/Manager/Sled"})
    time.sleep(0.5)
    pose = game.request("pose")
    check("the player is the one named", pose["player"].endswith("/Sled"), pose["player"])
    check("... and its speed is known, though a script moves it", 100 < pose["velocity"]["X"] < 155, pose["velocity"])
    mine = [v["path"] for v in game.request("view", {"max_count": 200})["visible"] if "/Sled" in v["path"]]
    check("... and it isn't among what it sees", not mine, mine)
    game.request("context", {"player": ""})
    check('"" goes back to finding it', "Sled" not in game.request("pose")["player"], game.request("pose")["player"])


def move(game):
    for via, way in (("auto", (0, 1)), ("stick", (0.6, 0.8)), ("auto", (-1, 0))):
        time.sleep(0.5)  # (it coasts a little)
        a = game.request("pose")["at"]
        out = game.request("move", {"direction": {"X": way[0], "Y": way[1], "Z": 0}, "seconds": 0.6, "via": via})
        b = game.request("pose")["at"]
        went = (b["X"] - a["X"], b["Y"] - a["Y"])
        far = (went[0] ** 2 + went[1] ** 2) ** 0.5
        along = (went[0] * way[0] + went[1] * way[1]) / max(far, 0.01)
        check(f"move goes the way asked ({via}, {way})", far > 60 and along > 0.97 and abs(out["moved"] - far) < 40, (went, out))
    time.sleep(0.4)
    a = game.request("pose")["at"]
    time.sleep(0.4)
    check("... and stops", abs(game.request("pose")["at"]["X"] - a["X"]) < 1, a)


def timestep(game):
    def frames(seconds=2.0):
        game.call(EXTRAS, "Mark")
        t0, w0 = game.request("ping")["game_time"], time.monotonic()
        time.sleep(seconds)
        t1, w1 = game.request("ping")["game_time"], time.monotonic()
        return [game.get(EXTRAS, k) for k in ("Shortest", "Longest", "Frames")] + [(t1 - t0) / (w1 - w0)]

    free = frames(1.0)
    for fps in (30, 20):
        game.request("timestep", {"fixed": True, "fps": fps})
        time.sleep(0.3)
        low, high, n, pace = frames()
        check(f"a fixed step: every frame is 1/{fps} s of the game", n > 10 and abs(low - 1 / fps) < 1e-5 and abs(high - 1 / fps) < 1e-5, (low, high, n))
        check("... and it plays about as fast as real time", 0.8 < pace < 1.05, pace)
    game.request("timestep", {"fixed": False})
    time.sleep(0.3)
    low, high, n, pace = frames(1.0)
    check("off again, frames are as long as they take", high - low > 1e-5 and abs(low - 0.05) > 1e-3 and 0.9 < pace < 1.1, (free, low, high, n, pace))
    game.request("timestep", {"fixed": True, "fps": 30})
    game.restart()
    time.sleep(1)
    game.call(EXTRAS, "Build")
    time.sleep(0.5)
    low, high, *_ = frames(1.0)
    check("a new session starts without it", high - low > 1e-5, (low, high))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8799
    link = bridge.serve_local(port=port, wait=75, role="service", announce_as=None)
    try:
        game = Game(link)
        game.restart()
        time.sleep(1)
        game.call(EXTRAS, "Build")
        time.sleep(1)
        for part in (menu, move, gamepad, sight, chosen, timestep):
            try:
                part(game)
            except Exception as e:
                check(f"{part.__name__} ran to its end", False, repr(e))
    finally:
        link.request("session", {"action": "stop"}, timeout=30)
        link.server.shutdown()
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")
    return 0 if RESULTS and all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
