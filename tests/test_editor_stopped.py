"""An editor that stops in the middle of a run (bridge.EDITOR_STOPPED_CLOSE) ends the run with no result, never with a
verdict on the game. A connection that ends in any other way goes as before."""

import importlib
import json
import os
import sys
import threading
import time
import types

import pytest
import requests
from websockets.exceptions import ConnectionClosedError, ConnectionClosedOK
from websockets.frames import Close
from websockets.sync.client import connect as ws_connect

from autopilot import bridge, cli
from autopilot.agents import session as sessionmod

HELLO = {"type": "hello", "protocol": 1, "project": "fakegame", "host": "editor", "share": False}


def until(what, seconds=5.0):
    deadline = time.time() + seconds
    while not what() and time.time() < deadline:
        time.sleep(0.02)
    return what()


class Service:
    """serve_local with a plugin on it (connect() for one more), over real WebSockets."""

    def __init__(self, http_port=None):
        self.sockets, first = [], {}
        listening = threading.Event()

        def plugin():
            listening.wait(5)
            first["ws"] = self.connect(seconds=10)

        # (port 0: any free one. The plugin needs its number before serve_local returns: read off the server it makes)
        import websockets.sync.server as ws_server

        real = ws_server.serve

        def serve(*args, **kwargs):
            made = real(*args, **kwargs)
            self.port = made.socket.getsockname()[1]
            listening.set()
            return made

        ws_server.serve = serve
        try:
            thread = threading.Thread(target=plugin, daemon=True)
            thread.start()
            self.served = bridge.serve_local(port=0, wait=10, http_port=http_port)
        finally:
            ws_server.serve = real
        thread.join(10)
        self.ws, self.link = first["ws"], cli.LiveLink(self.served)

    def connect(self, seconds=5, **hello):
        ws = ws_connect(f"ws://127.0.0.1:{self.port}/v1/bridge", open_timeout=seconds).__enter__()
        self.sockets.append(ws)
        ws.send(json.dumps({**HELLO, **hello}))
        assert json.loads(ws.recv(timeout=seconds))["type"] == "welcome"
        return ws

    def close(self):
        for ws in self.sockets:
            ws.close()
        self.served.server.shutdown()


@pytest.fixture
def service(tmp_path, monkeypatch):
    for name in [n for n in os.environ if n.startswith("AUTOPILOT_") and n != "AUTOPILOT_RESEARCHER"]:
        monkeypatch.delenv(name)  # (a run here goes as with none of this machine's settings)
    monkeypatch.setattr(cli.codexmod, "MEMORY", str(tmp_path))
    made = Service()
    yield made
    made.close()


# -- the link -----------------------------------------------------------------------------------------------------

def test_the_close_that_says_the_editor_stopped_carries_its_reason(service):
    service.ws.close(bridge.EDITOR_STOPPED_CLOSE, "out of graphics\nmemory")
    assert until(lambda: service.served.closed)
    assert service.served.editor_stopped == service.served.closed == "the editor stopped: out of graphics memory"
    with pytest.raises(requests.ConnectionError, match="the editor stopped: out of graphics memory"):
        service.served.request("ping")


def test_the_reason_may_be_left_out(service):
    service.ws.close(bridge.EDITOR_STOPPED_CLOSE)
    assert until(lambda: service.served.closed)
    assert service.served.editor_stopped == "the editor stopped"


@pytest.mark.parametrize("close", [(), (1000, "bye"), (1001, "going away"), (1011, "the editor stopped")])
def test_any_other_close_is_a_plugin_that_disconnected(service, close):
    stop = cli.RunStop(service.link)
    service.ws.close(*close)
    assert until(lambda: service.served.closed)
    assert service.served.editor_stopped is None and stop.editor_stopped() is None and not stop()


def test_a_plugin_over_http_says_it_the_same_way(request):
    service = Service(http_port=18781)
    request.addfinalizer(service.close)
    base = f"http://127.0.0.1:18781{bridge.HTTP_PATH}"

    def plugin(close):
        before = service.link.current
        peer = requests.post(base + "open?path=/v1/bridge", timeout=5).json()["peer"]
        requests.post(base + f"send?peer={peer}", json=[HELLO], timeout=5)
        assert until(lambda: service.link.current is not before)
        requests.post(base + f"close?peer={peer}{close}", timeout=5)
        assert until(lambda: service.link.closed)
        return service.link.current

    link = plugin(f"&code={bridge.EDITOR_STOPPED_CLOSE}&reason=it%20hung")
    assert link.editor_stopped == link.closed == "the editor stopped: it hung"
    link = plugin("&code=1000")
    assert link.editor_stopped is None and link.closed == "the plugin disconnected"


# -- which run it ends --------------------------------------------------------------------------------------------

def test_it_ends_the_run_that_was_going_and_no_later_one(service):
    going = cli.RunStop(service.link)
    assert not going()
    service.ws.close(bridge.EDITOR_STOPPED_CLOSE, "it crashed")
    assert until(going)
    assert going.editor_stopped() == "the editor stopped: it crashed"
    late = cli.RunStop(service.link)  # (its start came in just before the editor stopped)
    assert late.editor_stopped() == "the editor stopped: it crashed"
    service.connect()  # (another editor: a new game, so the run that was going doesn't go on in it)
    assert until(lambda: not service.link.closed)
    assert going() and going.editor_stopped()
    assert not cli.RunStop(service.link)()


def test_the_end_of_a_connection_another_has_replaced_ends_no_run(service):
    service.connect()
    assert until(lambda: service.link.current is not service.served)
    stop = cli.RunStop(service.link)
    service.ws.close(bridge.EDITOR_STOPPED_CLOSE, "it crashed")
    assert until(lambda: service.served.closed)
    assert not stop() and not service.link.closed


def test_a_run_that_starts_as_the_editor_stops_isnt_told_of_an_earlier_one():
    # (the link says so a moment before the list does: bridge.serve_local's handler)
    link = types.SimpleNamespace(editor_stopped="the editor stopped: now")
    stops = ["the editor stopped: long ago"]
    stop = cli.RunStop(types.SimpleNamespace(_state={"current": link, "editor_stops": stops}))
    assert stop.editor_stopped() is None
    stops.append(link.editor_stopped)
    assert stop.editor_stopped() == "the editor stopped: now"


def test_an_editor_that_stops_while_a_run_is_starting_ends_it():
    class Stops(list):
        def __len__(self):  # (the editor stops right after the new run has first counted them)
            n = super().__len__()
            if "the editor stopped: now" not in self:
                self.append("the editor stopped: now")
            return n

    for earlier in ([], ["the editor stopped: long ago"]):
        state = {"current": types.SimpleNamespace(editor_stopped=None), "editor_stops": Stops(earlier)}
        assert cli.RunStop(types.SimpleNamespace(_state=state)).editor_stopped() == "the editor stopped: now"


def test_a_run_of_a_lane_sees_it(service):
    stop = cli.RunStop(bridge.Lane(service.link, 2, 2))
    service.ws.close(bridge.EDITOR_STOPPED_CLOSE)
    assert until(stop)


# -- a connection that closes while the brain sends ----------------------------------------------------------------

def closed_under(link, error):
    """The link as it is for a moment after its connection has closed: nothing has told it yet, and a send fails.
    .tried: what was sent."""
    link.tried = []

    def send(frame):
        link.tried.append(frame)
        raise error
    link._send = send
    return link


@pytest.mark.parametrize("error", [ConnectionClosedError(Close(4001, "it hung"), None), ConnectionClosedOK(None, None),
                                   ConnectionError("the plugin's HTTP connection has ended")])
def test_a_send_on_a_connection_that_just_closed_is_a_lost_game_whatever_the_transport_says(error):
    link = closed_under(bridge.Link(lambda frame: None), error)
    link.status("Stopping")  # (a progress line is nothing to fail on)
    with pytest.raises(requests.ConnectionError, match="the game is disconnected"):
        link.request("ping")
    with pytest.raises(requests.ConnectionError, match="the game is disconnected"):
        link.post("ping")


@pytest.mark.parametrize("frame", [{"type": "stop"}, {"type": "start", "run": {"kind": "goal", "goal": "win"}}])
def test_the_service_outlives_a_plugin_that_sends_and_closes_at_once(service, monkeypatch, frame):
    """The plugin's last frame is read after its connection has closed: what is answered to it reaches nobody."""
    playing, stopped = threading.Event(), threading.Event()

    def run(link, prompt, *args, stop=None, **kwargs):
        playing.set()
        if until(cli.RunStop(link, stop), 10):
            stopped.set()

    monkeypatch.setattr(cli, "run_prompt", run)
    ended = []

    def serve():
        try:
            cli.cmd_serve(service.link, types.SimpleNamespace(path=None, model=None))
        except BaseException as e:  # noqa: BLE001 (what ended it is what is asked)
            ended.append(e)

    threading.Thread(target=serve, daemon=True).start()
    service.ws.send(json.dumps({"type": "start", "run": {"kind": "goal", "goal": "win"}}))
    assert playing.wait(10)
    link = closed_under(service.served, ConnectionClosedError(Close(4001, "it hung"), None))
    service.ws.send(json.dumps(frame))
    assert until(lambda: link.tried, 10)
    service.ws.close(bridge.EDITOR_STOPPED_CLOSE, "it hung")
    assert stopped.wait(10)  # (the run ended)
    again = service.connect()  # (and the service takes the next editor)
    again.send(json.dumps({"type": "instructions"}))
    while json.loads(again.recv(timeout=10))["type"] != "instructions":
        pass
    assert ended == []


# -- the run's result ---------------------------------------------------------------------------------------------

def play(service, monkeypatch, tmp_path, kind, close, before=None, after=None):
    """A run whose agent plays an episode, reports `before` (when given), loses the plugin by `close` and then reports
    `after`: (its exit code, its result frame, its report.json)."""
    monkeypatch.setattr(cli.runtime, "jev_client", lambda: None)
    game = types.SimpleNamespace(link=service.link, writes=[], pause=lambda on: None)
    monkeypatch.setattr(cli, "prepare", lambda link, *a, **k: ("fakegame", game))

    def implement(game, project, prompt, run_id=None, say=None, stop=None, **kwargs):
        s = sessionmod.open_session(game, project, prompt, run_id, say=say, stop=stop)
        s.episodes, s.most_decisions = 1, 10
        if before:
            assert s.do_report(before).startswith("Reported")
        service.ws.close(*close)
        assert until(lambda: service.link.closed)
        ended = s.stop()
        if after:
            s.do_report(after)
        return sessionmod.finish(s, time.time(), "stopped" if ended else None, "")

    monkeypatch.setattr(cli.agents, "select", lambda name=None: types.SimpleNamespace(implement=implement))
    sent = []
    code = cli.run_prompt(service.link, "The door opens", kind=kind, sent=sent)
    run = os.path.join(str(tmp_path), "fakegame", "runs", cli.LAST_REPORT["run"])
    with open(os.path.join(run, "report.json"), encoding="utf-8") as f:
        return code, sent[0]["result"], json.load(f)


BLAMES = {"verify": {"outcome": "DENIED", "summary": "The door never opened.", "evidence": []},
          "goal": {"outcome": "not_achieved", "summary": "The door never opened.", "evidence": []}}
STOPPED = (4001, "out of memory")
NO_RESULT = "the editor stopped: out of memory"


@pytest.mark.parametrize("kind", ["verify", "goal"])
@pytest.mark.parametrize("reports", [True, False])
def test_a_run_whose_editor_stopped_has_no_result(service, monkeypatch, tmp_path, kind, reports):
    code, result, report = play(service, monkeypatch, tmp_path, kind, STOPPED, after=BLAMES[kind] if reports else None)
    assert code == result["exit_code"] == 3
    assert result["no_result"] == report["no_result"] == NO_RESULT
    assert report["outcome"] == "INCONCLUSIVE" and report["stopped"] == NO_RESULT
    said = result["reason"] if kind == "verify" else result["notes"][0]
    assert said == f"No result: {NO_RESULT}. This run can't say whether the game works."
    assert "never opened" not in json.dumps([result, report])
    if kind == "verify":
        assert result["verdict"] == "INCONCLUSIVE"
    else:
        assert result["kind"] == "goal" and result["reached"] is False


@pytest.mark.parametrize("kind", ["verify", "goal"])
@pytest.mark.parametrize("close", [(), (1000, ""), (1011, "the editor stopped")])
def test_a_plugin_that_disconnects_without_saying_so_ends_as_before(service, monkeypatch, tmp_path, kind, close):
    code, result, report = play(service, monkeypatch, tmp_path, kind, close, after=BLAMES[kind])
    assert "no_result" not in result and "no_result" not in report
    assert code == cli.EXIT[BLAMES[kind]["outcome"]] and report["outcome"] == BLAMES[kind]["outcome"]
    assert (result["verdict"] == "DENIED") if kind == "verify" else (result["reached"] is False)


@pytest.mark.parametrize("kind,outcome", [("verify", "CONFIRMED"), ("goal", "achieved")])
def test_a_result_reported_before_the_editor_stopped_stands(service, monkeypatch, tmp_path, kind, outcome):
    monkeypatch.setattr("autopilot.regress.save_from_session", lambda *a: None)
    code, result, _ = play(service, monkeypatch, tmp_path, kind, STOPPED,
                           before={"outcome": outcome, "summary": "It opened.", "evidence": []})
    assert code == 0 and "no_result" not in result


def test_a_result_stands_when_what_comes_after_it_fails_without_the_editor(service, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("autopilot.regress.save_from_session", lambda *a: None)

    def fails(*args):
        raise requests.ConnectionError("the game is disconnected")

    monkeypatch.setattr(cli, "keep_in_report", fails)
    code, result, report = play(service, monkeypatch, tmp_path, "verify", STOPPED,
                                before={"outcome": "CONFIRMED", "summary": "It opened.", "evidence": []})
    assert code == 0 and result["verdict"] == report["outcome"] == "CONFIRMED" and "no_result" not in result
    assert "ConnectionError: the game is disconnected" in capsys.readouterr().out


def test_an_exploration_whose_editor_stopped_has_no_result_either(service, monkeypatch, tmp_path):
    code, result, _ = play(service, monkeypatch, tmp_path, "explore", STOPPED)
    assert code == 3 and result["no_result"] == NO_RESULT


@pytest.mark.parametrize("name", ["claude_code", "codex", "opencode", "external"])
def test_every_agent_hands_the_runs_stop_to_its_session(monkeypatch, name):
    class Opened(Exception):
        pass

    def open_session(*args, stop=None, **kwargs):
        raise Opened(stop)

    agent = importlib.import_module(f"autopilot.agents.{name}")
    if name == "codex":  # (its SDK is an extra, and it asks for a key before it opens the session)
        sdk = types.SimpleNamespace(**dict.fromkeys(["ApprovalMode", "Codex", "CodexConfig", "Sandbox"]))
        monkeypatch.setitem(sys.modules, "openai_codex", sdk)
        monkeypatch.setitem(sys.modules, "openai_codex.types", types.SimpleNamespace(ReasoningEffort=None))
        monkeypatch.setattr(agent, "api_key", lambda: "none")
    if name == "opencode":  # (it finds Bun and installs its packages before it opens the session: stand-ins for both)
        monkeypatch.setenv("AUTOPILOT_BUN", "stand-in-bun")
        monkeypatch.setattr(agent, "ensure_installed", lambda exe: None)
    target = agent if hasattr(agent, "open_session") else agent.sessionmod
    monkeypatch.setattr(target, "open_session", open_session)
    stop = cli.RunStop(types.SimpleNamespace())
    desk = {"desk": types.SimpleNamespace(end=lambda why: None)} if name == "external" else {}
    with pytest.raises(Opened) as e:
        agent.implement(types.SimpleNamespace(), "fakegame", "The door opens", run_id="r", stop=stop, **desk)
    assert e.value.args[0] is stop  # (its .editor_stopped is how the session knows)


@pytest.mark.parametrize("kind", ["verify", "goal"])
def test_an_editor_that_stops_while_the_run_is_set_up_leaves_no_result(service, monkeypatch, kind):

    def prepare(link, *args, **kwargs):
        threading.Timer(0.2, service.ws.close, args=STOPPED).start()
        link.request("session", {"action": "start"}, timeout=10)

    monkeypatch.setattr(cli, "prepare", prepare)
    sent = []
    assert cli.run_prompt(service.link, "The door opens", kind=kind, sent=sent) == 3
    assert sent[0]["result"]["no_result"] == NO_RESULT


def test_a_plugin_that_disconnects_while_the_run_is_set_up_fails_it_as_before(service, monkeypatch):

    def prepare(link, *args, **kwargs):
        threading.Timer(0.2, service.ws.close).start()
        link.request("session", {"action": "start"}, timeout=10)

    monkeypatch.setattr(cli, "prepare", prepare)
    with pytest.raises(requests.ConnectionError):
        cli.run_prompt(service.link, "The door opens", kind="goal")


def test_a_run_its_user_stopped_ends_as_before():
    pressed = threading.Event()
    stop = cli.RunStop(types.SimpleNamespace(), pressed.is_set)
    assert not stop()
    pressed.set()
    assert stop() and stop.editor_stopped() is None
