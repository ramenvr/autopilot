"""What s&box has and other engines don't, live: scores held back and read, and a second player who joins and leaves
(s&box's own second copy of the game opens in a window: about a minute). The project is kit_live.py's.

    python plugin/sbox/tests/services_live.py <project folder> [port]

The test project isn't on the Workshop, so it is given a made-up Workshop number while it plays; that is done only once
the services are held, with the real sender taken out of reach, so nothing can be sent."""

import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from autopilot import bridge  # noqa: E402
from autopilot.kit.game import Game, GameError  # noqa: E402

RESULTS = []
EXTRAS = "/Hud|Extras"
HELD = """
var any = System.Reflection.BindingFlags.Static | System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic;
var backend = System.AppDomain.CurrentDomain.GetAssemblies().First( a => a.GetName().Name == "Sandbox.Services" ).GetType( "Sandbox.Backend" );
var stats = backend.GetProperty( "Stats", any ).GetValue( null );
var held = stats is System.Reflection.DispatchProxy;
"""
CACHE = """
var package = typeof( Sandbox.Application ).GetProperty( "GamePackage", any ).GetValue( null );
var cache = typeof( Sandbox.Package ).GetField( "metaCache", any );
"""
FAKE = HELD + CACHE + """
if ( !held ) return "not held";
var awards = backend.GetProperty( "Achievements", any ).GetValue( null );
foreach ( var service in new[] { stats, awards } ) service.GetType().GetField( "Real", any ).SetValue( service, null );
cache.SetValue( package, new System.Collections.Generic.Dictionary<string, object> { ["WorkshopId"] = 999999999999999UL } );
var unlock = backend.GetProperty( "Achievements", any ).PropertyType.GetMethod( "UnlockWithResult" );
unlock.Invoke( awards, new object[] { "999999999999999", "first-win" } );
return "id " + typeof( Sandbox.Application ).GetProperty( "GameId", any ).GetValue( null );
"""
UNFAKE = HELD + CACHE + """
if ( package is not null ) cache.SetValue( package, null );
return "held " + held;
"""


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  ({str(detail)[:500]})", flush=True)


def csharp(project, code):
    cli = os.path.join(os.environ["FACEPUNCH_ENGINE"], "bin", "managed", "sbox-cli.exe")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "call.cs")
        with open(path, "w") as f:
            f.write(code)
        out = subprocess.run([cli, "--call", "run_csharp", json.dumps({"path": path})], cwd=project, capture_output=True,
                             text=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=30)
    return (out.stdout + out.stderr).strip()


def scores(game, project):
    none = game.request("scores")
    check("a game that isn't on the Workshop says so", none["held"] and not none["scores"] and "Workshop" in none.get("why", ""), none)
    faked = csharp(project, FAKE)
    check("the services are held before anything is sent", "id 999999999999999" in faked, faked)
    if "id 999999999999999" not in faked:
        return
    check("an achievement is held and read", game.request("scores")["achievements"] == ["first-win"], game.request("scores"))
    game.call(EXTRAS, "Send", atOnce=False)
    got = {s["name"]: s for s in game.request("scores")["scores"]}
    check("a score set and one added to are read", got.get("best-time", {}).get("value") == 14 and got["best-time"]["how"] == "set"
          and got.get("coins", {}).get("value") == 5 and got["coins"]["calls"] == 2, got)
    game.call(EXTRAS, "Send", atOnce=True)
    time.sleep(1)
    got = {s["name"]: s for s in game.request("scores")["scores"]}
    check("... and those a game sends at once", got["best-time"]["value"] == 12.5 and got["coins"]["value"] == 10, got)
    game.restart()
    after = game.request("scores")
    check("a new play starts with none", after["held"] and not after["scores"], after)


def second_player(game):
    alone = game.request("players")
    check("alone, there is nobody to leave", not alone["players"], alone)
    try:
        game.request("players", {"action": "leave"})
        check("... which is said", False)
    except GameError as e:
        check("... which is said", "no second player" in str(e), e)
    t0 = time.monotonic()
    joined = game.request("players", {"action": "join"}, timeout=180)
    check("a second player joins", joined["ready"] and not joined["host"] and joined["opened_lobby"], (joined, round(time.monotonic() - t0)))
    check("... with the body the game gives it", joined["objects"] == ["/Guest"], joined["objects"])
    now = game.request("players")["players"]
    check("both are listed", len(now) == 2 and sum(p["here"] for p in now) == 1, now)
    check("the game says how it is networked", game.context()["net"] == {"mode": "listen_server", "clients": 1}, game.context()["net"])
    left = game.request("players", {"action": "leave"}, timeout=60)
    check("it leaves, and its body with it", left["left"] == joined["id"] and left["left_behind"] == [], left)
    check("one is left", len(game.request("players")["players"]) == 1)


def main():
    project, port = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8799
    link = bridge.serve_local(port=port, wait=75, role="service", announce_as=None)
    try:
        game = Game(link)
        game.restart()
        time.sleep(1)
        for part in (lambda g: scores(g, project), second_player):
            try:
                part(game)
            except Exception as e:
                check("ran to its end", False, repr(e))
    finally:
        csharp(project, UNFAKE)
        link.request("session", {"action": "stop"}, timeout=30)
        time.sleep(3)
        after = csharp(project, HELD + 'return "held " + held;')
        check("the services are given back once play has ended", "held False" in after, after)
        check("the code compiles", link.request("code") == {"building": False, "errors": []}, link.request("code"))
        link.server.shutdown()
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")
    return 0 if RESULTS and all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
