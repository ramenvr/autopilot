"""The Autopilot panel's side of a run in the s&box editor, against a stand-in brain (no model, nothing spent): what Run,
Steer, Stop, the setup and the Bug detectors switch send, what it keeps of the frames that come back, and that the
person's own mouse doesn't reach the game while a run plays. The project and port are
kit_live.py's; the buttons' code is called through sbox-cli (its folder's sbox-cli.exe, FACEPUNCH_ENGINE).

    python plugin/sbox/tests/panel_live.py <project folder> [port]
"""

import json
import os
import queue
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from autopilot import bridge  # noqa: E402
from autopilot.cli import result_frame  # noqa: E402
from autopilot.kit.game import Game  # noqa: E402

RESULTS = []
# (the running code's type: assemblies from before a code reload stay loaded)
RUN = 'var run = Sandbox.Internal.GlobalToolsNamespace.EditorTypeLibrary.GetType( "AutopilotSbox.Run" ).TargetType;\n'


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  ({str(detail)[:300]})", flush=True)


def csharp(project, code):
    cli = os.path.join(os.environ["FACEPUNCH_ENGINE"], "bin", "managed", "sbox-cli.exe")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "call.cs")
        with open(path, "w") as f:
            f.write(RUN + code)
        out = subprocess.run([cli, "--call", "run_csharp", json.dumps({"path": path})], cwd=project, capture_output=True,
                             text=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=30)
    if out.returncode:
        raise RuntimeError(out.stdout + out.stderr)
    return out.stdout.strip()


def turn_wheel(pid):
    """A turn of the mouse wheel, sent to every window of the editor as Windows sends a real one (Windows only)."""
    import ctypes
    from ctypes import wintypes

    user = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    found = []

    def child(hwnd, _):
        found.append(hwnd)
        return True

    def top(hwnd, _):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            found.append(hwnd)
            user.EnumChildWindows(hwnd, proc(child), 0)
        return True

    user.EnumWindows(proc(top), 0)
    for hwnd in found:
        user.PostMessageW(wintypes.HWND(hwnd), 0x020A, wintypes.WPARAM(120 << 16), wintypes.LPARAM(0))


ACCOUNT = {"type": "account", "mode": "own_keys", "signed_in": False, "keys": {"decision": "••••1234", "llm": None},
           "coding_agent": "claude", "llm_provider": "anthropic", "run_choices": {
               "agents": [{"id": "claude", "label": "Claude Code", "models": [{"id": "big", "label": "Big"},
                                                                              {"id": "small", "label": "Small"}]}],
               "chosen": {"agent": "claude", "model": "small"}}}


def video(path, seconds=4):
    """A recording as the agent service makes them (autopilot/media.py): its shade goes from black to white."""
    from fractions import Fraction

    import av

    from autopilot.media import Encoder

    encoder = Encoder(path)
    for n in range(seconds * 10 + 1):
        frame = av.VideoFrame(640, 360, "yuvj420p")
        for plane, shade in zip(frame.planes, (n * 6, 128, 128)):
            plane.update(bytes([shade]) * plane.buffer_size)
        jpeg = av.CodecContext.create("mjpeg", "w")
        jpeg.width, jpeg.height, jpeg.pix_fmt, jpeg.time_base = 640, 360, "yuvj420p", Fraction(1, 10)
        encoder.add(b"".join(bytes(p) for p in jpeg.encode(frame) + jpeg.encode(None)), 1000 + n / 10)
    encoder.close()


# The panel in a window of its own, whether or not the person has it docked
PANEL = ('var lib = Sandbox.Internal.GlobalToolsNamespace.EditorTypeLibrary; var type = lib.GetType( "AutopilotSbox.RecordingPlayer" ).TargetType; '
         'var shown = type.GetField( "Shown" ); ')


def recording(project):
    def player(code):
        return csharp(project, PANEL + "var p = shown.GetValue( null ); " + code).strip('"')

    def now():
        return [float(x) for x in player('return FormattableString.Invariant( $"{type.GetProperty( "At" ).GetValue( p )} {type.GetProperty( "Length" ).GetValue( p )} '
                                         '{(type.GetProperty( "Playing" ).GetValue( p ) is true ? 1 : 0)} {(type.GetProperty( "HasPicture" ).GetValue( p ) is true ? 1 : 0)}" );').split()]

    csharp(project, PANEL + 'var w = (Editor.Widget)Activator.CreateInstance( lib.GetType( "AutopilotSbox.AutopilotPanel" ).TargetType, new object[] { null } ); '
           'w.WindowTitle = "Autopilot recording check"; w.Size = new Vector2( 380, 640 ); w.Show(); return "ok";')
    try:
        time.sleep(0.6)
        check("nothing plays by itself", now() == [0, 0, 0, 0], now())
        player('type.GetMethod( "Toggle" ).Invoke( p, null ); return "ok";')
        time.sleep(1.5)
        at, length, playing, picture = now()
        check("Play plays the recording, with a picture", at > 0.2 and 3.5 < length < 4.5 and playing and picture, (at, length, playing, picture))
        player('type.GetMethod( "Toggle" ).Invoke( p, null ); return "ok";')
        time.sleep(0.3)
        a = now()
        time.sleep(0.6)
        b = now()
        check("pressed again it waits", not b[2] and abs(a[0] - b[0]) < 0.05, (a, b))
        player('type.GetMethod( "To" ).Invoke( p, new object[] { 1f } ); return "ok";')
        time.sleep(0.5)
        check("moved along the line it is there", abs(now()[0] - 1) < 0.3, now())
        player('type.GetMethod( "To" ).Invoke( p, new object[] { 3.5f } ); type.GetMethod( "Toggle" ).Invoke( p, null ); return "ok";')
        time.sleep(1.6)
        ended = now()
        player('type.GetMethod( "Toggle" ).Invoke( p, null ); return "ok";')
        time.sleep(0.8)
        check("at its end it stops, and plays from the start again", not ended[2] and ended[0] == ended[1] and now()[2] and now()[0] < 3.5, (ended, now()))
    finally:
        csharp(project, PANEL + '((Editor.Widget)shown.GetValue( null )).GetWindow().Destroy(); return "ok";')


def jev(n, action, chosen, chances, **situation):
    """A decision as the runtime sends it (autopilot/runtime.py, Runtime.inspect)."""
    return {"type": "jev", "call": n, "kind": "play", "step": n, "t": 10.0 + n, "wall": time.time(), "goal": "Pull the lever",
            "seconds": {"jev": 0.25, "decide": 0.25}, "input": {"state": {"goal": "Pull the lever", "situation": situation, "now_doing": {"option": "wait"}}},
            "output": {"answers": {"pick": chances}}, "decided": {"summary": f"{action}: {chosen}", "chosen": [chosen]}}


def steps(project):
    """The Steps page, with the four decisions main() sent."""
    code = PANEL + 'var v = lib.GetType( "AutopilotSbox.StepsView" ).TargetType; var s = v.GetField( "Shown" ).GetValue( null ); '

    def view(does=""):
        if does:
            csharp(project, code + does + ' return "ok";')
            time.sleep(0.5)
        rows, _, detail = csharp(project, code + 'return v.GetProperty( "Rows" ).GetValue( s ) + "|" + v.GetProperty( "Detail" ).GetValue( s );').strip('"').partition("|")
        return int(rows), detail

    csharp(project, PANEL + 'var pt = lib.GetType( "AutopilotSbox.AutopilotPanel" ).TargetType; var w = (Editor.Widget)Activator.CreateInstance( pt, new object[] { null } ); '
           'w.WindowTitle = "Autopilot steps check"; w.Size = new Vector2( 380, 640 ); w.Show(); '
           'var go = pt.GetMethod( "Go", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic ); go.Invoke( w, new object[] { Enum.ToObject( go.GetParameters()[0].ParameterType, 1 ) } ); return "ok";')
    try:
        time.sleep(0.8)
        n, detail = view()
        check("every decision is a step, the last one shown", n == 4 and "episode 2" in detail and "walk_to_gate" in detail, (n, detail))
        n, detail = view('v.GetMethod( "Go" ).Invoke( s, new object[] { -2 } );')
        check("a step tells its choices, how sure it was and what it saw", all(w in detail for w in ("Switched to: pull_lever", "80%  pull_lever", "15%  wait", "lever pulled: no", "near: lever, gate")), detail)
        n, _ = view('v.GetMethod( "Only" ).Invoke( s, new object[] { true } );')
        check("only the changes can be listed", n == 3, n)
        n, _ = view('v.GetMethod( "Find" ).Invoke( s, new object[] { "GATE" } );')
        check("an action is found by its name", n == 1, n)
    finally:
        csharp(project, code + '((Editor.Widget)s).GetWindow().Destroy(); return "ok";')


def main():
    project, port = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8799
    link = bridge.serve_local(port=port, wait=20, role="service", announce_as=None)

    def call(name, *args):
        given = ", ".join(json.dumps(a) for a in args)
        csharp(project, f'run.GetMethod( "{name}" ).Invoke( null, new object[] {{ {given} }} ); return "ok";')

    def value(name):
        return csharp(project, f'return "" + run.GetField( "{name}" ).GetValue( null );').strip('"')

    def points():
        return csharp(project, 'return string.Join( "|", (List<string>)run.GetField( "Points" ).GetValue( null ) );').strip('"').split("|")

    def sent(kind):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            try:
                m = link.messages.get(timeout=0.5)
            except queue.Empty:
                continue
            if m.get("type") == kind:
                return m
        return None

    try:
        check("connected", value("Welcomed") == "True", value("Problem"))
        check("it asks for the decisions, and the project's instructions", link.hello.get("inspect") is True and sent("instructions") is not None, link.hello.get("inspect"))
        link.send({"type": "instructions", "ok": True, "text": "Mind the gap", "path": "all.md", "limit": 8000})
        time.sleep(0.4)
        check("the instructions are read", value("Instructions") == "Mind the gap", value("Instructions"))
        call("Instruct", "Mind the step", "Mind the gap")
        m = sent("instructions")
        check("... and saved over the ones that were read", m and (m["text"], m["base"]) == ("Mind the step", "Mind the gap"), m)
        link.send({"type": "account", "mode": "none", "signed_in": False, "keys": {}})
        time.sleep(0.4)
        check("no way to pay for runs yet: the setup is asked for", value("NeedsSetup") == "True", value("Account"))
        call("SaveSetup", False, "claude", "anthropic", " key-one ", "", False)
        m = sent("save_setup")
        check("the setup sends the choice, and only the keys given", m and {k: m[k] for k in m if k != "type"} == {
            "access": "own_keys", "share": False, "coding_agent": "claude", "llm_provider": "anthropic",
            "keys": {"decision": "key-one"}}, m and {**m, "keys": sorted(m["keys"])})
        link.send(ACCOUNT)
        time.sleep(0.4)
        check("own keys need no sign-in", value("NeedsSignIn") == value("NeedsSetup") == "False", value("Account"))
        game = Game(link)
        link.request("session", {"action": "start"}, timeout=30)
        time.sleep(1.5)
        pid = int(csharp(project, "return System.Environment.ProcessId;"))
        turns = lambda: game.get("/Hud", "Turns")
        # (Windows gives the wheel to the program in front only: with the screen locked, or another in front, it can't tell)
        front = csharp(project, "return Sandbox.Application.IsFocused;").strip().lower() == "true"
        if not front:
            print("SKIP  the person's mouse wheel, with no run: the editor isn't the program in front", flush=True)
        turn_wheel(pid)
        time.sleep(0.5)
        before = turns()
        check("with no run, the person's mouse wheel reaches the game", before > 0 or not front, before)
        brief = csharp(project, 'return run.GetProperty( "Brief" ).GetValue( null );').strip('"')
        csharp(project, 'run.GetProperty( "Brief" ).SetValue( null, "Gems are worth 5" ); return "ok";')
        call("Test", "The gate opens when the lever is pulled", 5)
        csharp(project, f'run.GetProperty( "Brief" ).SetValue( null, {json.dumps(brief)} ); return "ok";')
        m = sent("start")
        check("Run sends the prompt, the time limit and how the game is meant to work", m and m["run"] == {
            "kind": "auto", "prompt": "The gate opens when the lever is pulled", "time_limit_minutes": 5, "design_brief": "Gems are worth 5",
            "agent": "claude", "model": "small"}, m)
        time.sleep(0.3)
        turn_wheel(pid)
        time.sleep(0.5)
        check("while a run plays it doesn't", turns() == before, turns())
        link.request("key", {"key": "W", "mode": "hold", "seconds": 0.5})
        time.sleep(0.8)
        check("... and Autopilot's own keys do", link.request("pose", {})["at"]["X"] > 30, link.request("pose", {})["at"])
        call("Steer", "try the lever first", False)
        m = sent("steer")
        check("a hint sends the words", m and (m["text"], m["mode"]) == ("try the lever first", "hint"), m)
        call("Steer", "forget the lever", True)
        m = sent("steer")
        check("... and Redirect says that it ends the attempt", m and (m["text"], m["mode"]) == ("forget the lever", "redirect"), m)
        link.send({"type": "activity", "id": 1, "kind": "step", "stage": "play", "text": "Walking to the lever"})
        link.send({"type": "finding", "finding": {"summary": "A frame took 2 s", "signature": "hitch", "count": 1}})
        link.send({"type": "finding", "finding": {"summary": "A frame took 2 s", "signature": "hitch", "count": 10}})
        time.sleep(0.5)
        feed = csharp(project, 'return string.Join( " | ", ((System.Collections.IEnumerable)run.GetField( "Feed" ).GetValue( null )).Cast<object>() );')
        found = lambda: csharp(project, 'return string.Join( "|", ((System.Collections.IEnumerable)run.GetField( "Findings" ).GetValue( null )).Cast<object>().Select( '
                                        'f => string.Join( " ", new[] { "Signature", "Count", "NotABug" }.Select( k => f.GetType().GetField( k ).GetValue( f ) ) ) ) );').strip('"')
        f = found()
        check("a finding seen again is counted, not listed twice", f == "hitch 10 False" and feed.count("A frame took") == 1, f)
        call("NotABug", "hitch")
        m = sent("feedback")
        check("Not a bug tells the agent service which", m and (m["signature"], m["verdict"]) == ("hitch", "not_a_bug") and found() == "hitch 10 True", m)
        call("Forget")
        check("the memory can't be reset while a run plays", value("Forgetting") == "False", value("Forgetting"))
        csharp(project, 'var link = Sandbox.Internal.GlobalToolsNamespace.EditorTypeLibrary.GetType( "AutopilotSbox.AutopilotLink" ).TargetType; '
                        'link.GetMethod( "Reloaded" ).Invoke( null, null ); return "ok";')
        time.sleep(3.5)
        check("the connection dropped and back: the run goes on", value("Active") == value("Welcomed") == "True" and link.request("ping", {}), value("Problem"))
        check("the feed has what the run says", "Walking to the lever" in feed and "A frame took 2 s" in feed, feed)
        for frame in (jev(1, "started", "wait", {"wait": 0.9, "pull_lever": 0.1}, lever_pulled=False),
                      jev(2, "switched", "pull_lever", {"wait": 0.15, "pull_lever": 0.8, "jump": 0.05}, lever_pulled=False, near=["lever", "gate"]),
                      jev(3, "kept", "pull_lever", {"wait": 0.1, "pull_lever": 0.9}, lever_pulled=True),
                      jev(1, "started", "walk_to_gate", {"walk_to_gate": 1.0}, lever_pulled=True)):
            link.send(frame)
        call("Stop")
        check("Stop", sent("stop"))
        link.send({"type": "usage", "final": True, "models": [{"kind": "llm", "model": "small", "input": 1200, "output": 34}]})
        link.send({"type": "bill", "usd": 0.5, "billed": True})
        made = os.path.join(tempfile.mkdtemp(), "recording-1.mp4")
        video(made)
        link.send({"type": "result", "result": dict(result_frame(
                       {"outcome": "CONFIRMED", "summary": "The gate opened.", "evidence": ["It was gone at t=3.2."], "findings": []},
                       "The gate opens when the lever is pulled", "verify"), recording={"video": made, "seconds": 4, "episode": 1}),
                   "files": {"report.md": "# It opened", "../../escape.md": "x"}})
        time.sleep(0.7)
        check("the result is shown and the run over", value("Active") == "False" and "CONFIRMED\nThe gate opened." in value("Summary").replace("\r", ""), value("Summary"))
        check("... with its evidence", points() == ["It was gone at t=3.2."], points())
        folder = value("ReportDir").replace("\\\\", "\\")
        check("the report's files are in its folder and nowhere else", sorted(os.listdir(folder)) == ["decisions.jsonl", "escape.md", "recording.mp4", "report.md", "result.json", "run.json"], folder)
        with open(os.path.join(folder, "run.json"), encoding="utf-8") as f:
            kept = json.load(f)
        check("the run is kept: what was asked, its tokens and its bill", kept["prompt"] == "The gate opens when the lever is pulled"
              and "1,200" in kept["used"].replace(".", ",") and kept["billed_usd"] == 0.5 and "Walking to the lever" in kept["feed"], kept)
        past = csharp(project, 'var h = (System.Collections.IList)run.GetMethod( "History" ).Invoke( null, new object[] { 20 } ); return h.Count + " " + h[0];')
        check("... and is first in the history", "The gate opens when the lever is pulled" in past and "CONFIRMED" in past, past)
        os.remove(made)
        recording(project)
        call("Show", "", "")
        check("cleared, nothing of it is left", value("UsedBy") == "", value("UsedBy"))
        call("Show", "CONFIRMED", folder)
        words = csharp(project, 'return run.GetMethod( "UsedInWords" ).Invoke( null, null );')
        check("from the history: each model's tokens", "small" in words and "34 out" in words, words)
        steps(project)
        turn_wheel(pid)
        time.sleep(0.5)
        check("the run over, the person's mouse wheel reaches the game again", turns() > before or not front, turns())
        call("Explore", 5)
        sent("start")
        link.send({"type": "result", "result": dict(result_frame(
            {"outcome": "explored", "summary": "It played for 5 minutes.\n- **Everywhere**", "evidence": ["Seen at t=9."],
             "findings": ["[HIGH] The bell throws."]}, "Explore the game for bugs (5 minutes of play)", "explore"), no_recording="it ended too soon"), "files": {}})
        time.sleep(1.2)
        check("an exploration's notes are shown", "EXPLORED" in value("Summary") and "It played for 5 minutes." in value("Summary"), value("Summary"))
        check("... its findings first, then what backs them", points() == ["[HIGH] The bell throws.", "Seen at t=9."], points())
        check("... and why it has no recording", value("Recording") == "" and "too soon" in value("NoRecording"), value("NoRecording"))
        call("SetDetectors", False)
        m = sent("detectors")
        check("the Bug detectors switch", m and m["enabled"] is False, m)
        link.send({"type": "memory_state", "runs": 3, "notes": True, "lib": False, "detectors": True})
        time.sleep(0.4)
        check("what it remembers of the game", value("Memory") == "3 runs", value("Memory"))
        call("Forget")
        m = sent("clear_memory")
        check("Reset memory asks for it, once", m and value("Forgetting") == "True", m)
        link.send({"type": "memory_cleared", "ok": True, "files": 4})
        link.send({"type": "memory_state", "runs": 0, "notes": False, "lib": False, "detectors": True})
        time.sleep(0.4)
        check("... and says how it went", (value("Forgetting"), value("Forgot"), value("Memory")) == ("False", "Memory reset", "empty"), value("Forgot"))
    finally:
        link.request("session", {"action": "stop"}, timeout=30)
        link.server.shutdown()
    print(f"\n{sum(RESULTS)}/{len(RESULTS)} passed")
    return 0 if all(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
