"""The agent and model a run plays with, picked in the plugin's run box (autopilot/run_choice.py): offered on the
account frame (never to Aura's bundled plugin), remembered for the machine with save_preferences, and used by the runs
the tab starts. No key, no network, no model: fake agents and a simulated plugin."""

import json
import queue
import re
import threading
import time
import types

import pytest

from autopilot import account, aura, cli, run_choice

OPUS, GPT = "claude-opus-5-5", "gpt-6.1-sol"


class Link:
    """A plugin's link as account.handle and run_prompt see it: what it was sent, its connection's mode."""

    def __init__(self, mode=None, loopback=True):
        self.mode, self.loopback = mode, loopback
        self.hello = {"project": "Farm", "share": False}
        self.auth_token = None
        self.sent = []

    def send(self, frame):
        self.sent.append(frame)

    def status(self, text):
        self.sent.append({"type": "status", "text": text})

    def frames(self, kind):
        return [f for f in self.sent if f.get("type") == kind]


@pytest.fixture
def machine(monkeypatch, own_preferences):
    """This machine as the first-run setup left it (own keys, nothing remembered), with every agent able to play here;
    write(**values) sets autopilot.env, ready(**agents) says which agents can play."""
    monkeypatch.delenv("AUTOPILOT_AURA_URL", raising=False)
    monkeypatch.setattr(aura, "client_session", lambda *a, **k: (None, None))
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "TYPESAFE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    own_preferences.write_text(json.dumps({"version": 1, "onboarded": True, "access": "own_keys"}))
    can = {"opencode": True, "claude": True, "codex": True}
    monkeypatch.setattr(aura, "bun_ready", lambda: can["opencode"])
    monkeypatch.setattr(aura, "codex_ready", lambda: can["codex"])
    monkeypatch.setattr(run_choice, "claude_ready", lambda: can["claude"])
    monkeypatch.setattr(run_choice, "_cli_model", None)

    def write(**values):
        with open(account._user_env_path(), "w", encoding="utf-8") as f:
            f.writelines(f"{k}={v}\n" for k, v in values.items())

    write(AUTOPILOT_AGENT="claude", TYPESAFE_API_KEY="dummy-decision-0001", ANTHROPIC_API_KEY="dummy-anthropic-0001")
    return types.SimpleNamespace(write=write, ready=can.update, prefs=own_preferences)


def ids(frame):
    return [a["id"] for a in frame["run_choices"]["agents"]]


def test_the_frame_offers_the_agents_the_saved_key_can_play(machine, monkeypatch):
    frame = account.state(Link())
    assert ids(frame) == ["opencode", "claude"]  # (an Anthropic key: no Codex)
    assert frame["run_choices"]["agents"][1] == {"id": "claude", "label": "Claude Code",
                                                 "models": [{"id": OPUS, "label": "Claude Opus 5.5"}]}
    assert frame["run_choices"]["chosen"] == {"agent": "claude", "model": OPUS}  # (the setup's agent first)
    machine.ready(claude=False)  # (no claude extra)
    assert ids(account.state(Link())) == ["opencode"]
    assert account.state(Link())["run_choices"]["chosen"] == {"agent": "opencode", "model": OPUS}
    machine.write(AUTOPILOT_AGENT="codex", OPENAI_API_KEY="dummy-openai-0001")
    assert ids(account.state(Link())) == ["codex"]  # (OpenCode's provider is still Anthropic: not the key's)
    machine.write(AUTOPILOT_AGENT="opencode", AUTOPILOT_OPENCODE_PROVIDER="openai", OPENAI_API_KEY="dummy-openai-0001")
    frame = account.state(Link())
    assert ids(frame) == ["opencode", "codex"]
    assert frame["run_choices"]["agents"][1]["models"] == [{"id": GPT, "label": "GPT-6.1 Sol"}]
    machine.ready(codex=False, opencode=False)
    assert account.state(Link())["run_choices"] == {"agents": [], "chosen": None}
    # AUTOPILOT_MODEL (or serve's --model) is the model the picker starts on, listed first
    machine.ready(codex=True)
    monkeypatch.setenv("AUTOPILOT_MODEL", "gpt-6.2-test")
    frame = account.state(Link())
    assert frame["run_choices"]["agents"][0]["models"] == [{"id": "gpt-6.2-test", "label": "gpt-6.2-test"},
                                                           {"id": GPT, "label": "GPT-6.1 Sol"}]
    assert frame["run_choices"]["chosen"] == {"agent": "codex", "model": "gpt-6.2-test"}


def test_a_saved_choice_is_remembered_for_the_machine_and_every_link_sees_it(machine):
    env_before = open(account._user_env_path(), encoding="utf-8").read()
    link = Link()
    pick = {"agent": "opencode", "model": OPUS}
    assert account.handle(link, {"type": "save_preferences", "run_choice": pick}, None)
    assert link.frames("preferences_saved") == [{"type": "preferences_saved", "ok": True}]
    assert link.frames("account")[-1]["run_choices"]["chosen"] == pick
    prefs = json.loads(machine.prefs.read_text())
    assert prefs["run_choice"] == {"own_keys": pick} and prefs["access"] == "own_keys"
    assert "share_data" not in prefs  # (sharing isn't touched by a run choice)
    # Another editor's link, another project: the same choice
    other = Link()
    other.hello = {"project": "Castle"}
    account.send_state(other)
    assert other.frames("account")[-1]["run_choices"]["chosen"] == pick
    # The setup's agent in autopilot.env is left alone (the setup stays the terminal's default)
    assert open(account._user_env_path(), encoding="utf-8").read() == env_before
    # Sharing and the run choice in one frame: both saved
    assert account.handle(link, {"type": "save_preferences", "share": False,
                                 "run_choice": {"agent": "claude", "model": OPUS}}, None)
    prefs = json.loads(machine.prefs.read_text())
    assert prefs["share_data"] is False and prefs["run_choice"]["own_keys"] == {"agent": "claude", "model": OPUS}


def test_a_choice_that_isnt_offered_is_refused_and_nothing_is_saved(machine):
    before = machine.prefs.read_text()
    for pick, why in (({"agent": "gpt", "model": OPUS}, "gpt"), ({"agent": "codex", "model": GPT}, "codex"),
                      ({"agent": "claude", "model": "claude-nope"}, "claude-nope"), ("claude", "agent"),
                      ({"agent": "claude"}, "model")):
        link = Link()
        account.handle(link, {"type": "save_preferences", "run_choice": pick}, None)
        saved = link.frames("preferences_saved")
        assert saved[0]["ok"] is False and why in saved[0]["message"], (pick, saved)
        assert machine.prefs.read_text() == before
    link = Link(loopback=False)  # (only from this machine, as every setup frame)
    account.handle(link, {"type": "save_preferences", "run_choice": {"agent": "claude", "model": OPUS}}, None)
    assert link.frames("preferences_saved")[0]["ok"] is False and machine.prefs.read_text() == before
    link = Link()  # (a bad share with a good choice: nothing saved)
    account.handle(link, {"type": "save_preferences", "share": "no", "run_choice": {"agent": "claude", "model": OPUS}},
                   None)
    assert link.frames("preferences_saved")[0]["ok"] is False and machine.prefs.read_text() == before


def test_aura_s_bundled_plugin_is_offered_no_choice_and_cant_save_one(machine):
    link = Link(mode=aura.AURA_VERIFICATION)
    account.send_state(link)
    assert "run_choices" not in link.frames("account")[-1]
    before = machine.prefs.read_text()
    account.handle(link, {"type": "save_preferences", "run_choice": {"agent": "claude", "model": OPUS}}, None)
    assert link.frames("preferences_saved")[0]["ok"] is False and machine.prefs.read_text() == before
    # ... while a standalone plugin on the Aura app's agent service ("Use with Aura": no mode) is offered one
    assert "run_choices" in account.state(Link(mode=None))


@pytest.fixture
def played(machine, monkeypatch, tmp_path):
    """run_prompt with fake agents: what agents.select was asked for and the model implement was given."""
    monkeypatch.setattr(cli.codexmod, "MEMORY", str(tmp_path / "memory"))
    monkeypatch.setattr(cli, "prepare", lambda link, *a, **k: ("Farm", object()))
    monkeypatch.setattr(cli.runtime, "jev_client", lambda: None)
    seen = []

    def select(name=None):
        def implement(*a, model=None, **k):
            seen[-1]["model"] = model
            return {"outcome": "achieved", "summary": "", "evidence": []}

        seen.append({"agent": name})
        return types.SimpleNamespace(implement=implement)

    monkeypatch.setattr(cli.agents, "select", select)
    return seen


def test_a_start_frames_agent_and_model_play_the_run(machine, played):
    machine.write(AUTOPILOT_AGENT="opencode", AUTOPILOT_OPENCODE_PROVIDER="openai", OPENAI_API_KEY="dummy-openai-0001",
                  TYPESAFE_API_KEY="dummy-decision-0001")
    assert cli.run_prompt(Link(), "Sell three crops", choice={"agent": "codex", "model": GPT}) == 0
    assert played == [{"agent": "codex", "model": GPT}]
    # The agent alone: its first model
    cli.run_prompt(Link(), "Sell three crops", choice={"agent": "codex"})
    assert played[-1] == {"agent": "codex", "model": GPT}


def test_the_order_is_the_run_box_s_pick_then_the_model_flag_then_the_remembered_pair(machine, played, monkeypatch):
    machine.prefs.write_text(json.dumps({"access": "own_keys", "run_choice": {"own_keys": {"agent": "opencode",
                                                                                           "model": OPUS}}}))
    cli.run_prompt(Link(), "Sell three crops", choice={})  # (no --model: the remembered pair)
    assert played[-1] == {"agent": "opencode", "model": OPUS}
    cli.run_prompt(Link(), "Sell three crops", model="from-the-command-line", choice={})  # (--model, no pair)
    assert played[-1] == {"agent": None, "model": "from-the-command-line"}
    cli.run_prompt(Link(), "Sell three crops", model="from-the-command-line",
                   choice={"agent": "claude", "model": OPUS})  # (the run box's pick wins over both)
    assert played[-1] == {"agent": "claude", "model": OPUS}
    # AUTOPILOT_MODEL (the environment's or autopilot.env's) is a default, not a model asked for by hand: the
    # remembered pair still plays; with nothing remembered it plays as before (the agent reads it)
    monkeypatch.setenv("AUTOPILOT_MODEL", "from-the-environment")
    cli.run_prompt(Link(), "Sell three crops", choice={})
    assert played[-1] == {"agent": "opencode", "model": OPUS}
    cli.run_prompt(Link(), "Sell three crops", model="from-the-command-line", choice={})  # (--model still wins)
    assert played[-1] == {"agent": None, "model": "from-the-command-line"}
    machine.prefs.write_text(json.dumps({"access": "own_keys"}))
    cli.run_prompt(Link(), "Sell three crops", choice={})
    assert played[-1] == {"agent": None, "model": None}


def test_the_run_box_starts_on_the_model_flag_before_the_remembered_pair(machine, monkeypatch):
    machine.prefs.write_text(json.dumps({"access": "own_keys", "run_choice": {"own_keys": {"agent": "opencode",
                                                                                           "model": OPUS}}}))
    assert account.state(Link())["run_choices"]["chosen"] == {"agent": "opencode", "model": OPUS}
    run_choice.started_with("from-the-command-line")
    assert account.state(Link())["run_choices"]["chosen"] == {"agent": "claude", "model": "from-the-command-line"}
    run_choice.started_with(None)
    # AUTOPILOT_MODEL in autopilot.env: a pick saved right after it is what the run box starts on (no snap back)
    machine.write(AUTOPILOT_AGENT="claude", TYPESAFE_API_KEY="dummy-decision-0001",
                  ANTHROPIC_API_KEY="dummy-anthropic-0001", AUTOPILOT_MODEL="from-the-environment")
    link = Link()
    account.handle(link, {"type": "save_preferences", "run_choice": {"agent": "opencode", "model": OPUS}}, None)
    assert link.frames("account")[-1]["run_choices"]["chosen"] == {"agent": "opencode", "model": OPUS}
    machine.prefs.write_text(json.dumps({"access": "own_keys"}))  # (nothing remembered: it starts on that model)
    assert account.state(Link())["run_choices"]["chosen"] == {"agent": "claude", "model": "from-the-environment"}


def test_a_pair_that_cant_play_here_falls_back_to_today_s_rule_and_says_why(machine, played):
    machine.prefs.write_text(json.dumps({"access": "own_keys", "run_choice": {"own_keys": {"agent": "claude",
                                                                                           "model": OPUS}}}))
    machine.ready(claude=False)  # (the claude extra went since it was picked)
    link = Link()
    cli.run_prompt(link, "Sell three crops", choice={})
    assert played == [{"agent": None, "model": None}]
    assert any("can't play" in f["text"] for f in link.frames("status")), link.sent
    link = Link()
    cli.run_prompt(link, "Sell three crops", model="from-the-command-line",
                   choice={"agent": "opencode", "model": "claude-nope"})
    assert played[-1] == {"agent": None, "model": "from-the-command-line"}
    assert any("claude-nope" in f["text"] for f in link.frames("status")), link.sent


def test_through_aura_the_start_frames_agent_changes_nothing(machine, monkeypatch, played):
    monkeypatch.setenv("AUTOPILOT_AURA_URL", "https://aura.test/")
    for k in aura.RUN_ENV:
        monkeypatch.delenv(k, raising=False)
    calls = []

    class FakeAura:
        def post(self, url, json=None, headers=None, timeout=None):
            calls.append((url, json))
            body = ({"run_id": "r_1", "token": "grt1.run-token", "expires_at": "", "finish": "https://aura.test/f",
                     "relay": {"anthropic": "https://aura.test/a", "typesafe": "https://aura.test/t"}}
                    if url.endswith("/api/autopilot/runs") else {"billed": True, "usd": 0.5})
            return types.SimpleNamespace(status_code=200, json=lambda: body, text="")

    monkeypatch.setattr(cli.aura.requests, "Session", FakeAura)
    link = Link()
    link.auth_token = "aura-session"
    machine.prefs.write_text(json.dumps({"access": "own_keys", "run_choice": {"aura": {"agent": "codex",
                                                                                       "model": GPT}}}))
    cli.run_prompt(link, "Sell three crops", choice={"agent": "codex", "model": GPT})
    cli.run_prompt(link, "Sell three crops")
    assert played[0] == played[1] and played[0]["agent"] != "codex"
    starts = [body for url, body in calls if url.endswith("/api/autopilot/runs")]
    assert starts[0] == starts[1] and "model" not in starts[0] and "agent" not in starts[0]


class ServedPlugin(Link):
    """Enough of a plugin for the serve loop: the frames it says, one at a time."""

    def __init__(self):
        super().__init__()
        self.hello = {"project": "Farm", "host": "editor", "features": []}
        self.current = self
        self.messages = queue.Queue()
        self.done = threading.Event()

    def request(self, op, args=None, timeout=None):
        return {"running": True}

    def next_message(self, timeout=None):
        if self.done.is_set():
            raise KeyboardInterrupt
        try:
            return self.messages.get(timeout=0.05)
        except queue.Empty:
            return None


def test_the_serve_loop_passes_the_start_frames_pair_and_its_model_flag(machine, monkeypatch):
    asked = []
    monkeypatch.setattr(cli, "run_prompt", lambda link, prompt, *a, **k: asked.append(k.get("choice")) or 0)
    monkeypatch.setattr(cli, "send_memory_state", lambda *a, **k: None)
    monkeypatch.setattr(cli, "decision_key_missing", lambda: None)
    link = ServedPlugin()
    args = types.SimpleNamespace(path=None, model="from-the-command-line", control=None)
    thread = threading.Thread(target=lambda: pytest.raises(KeyboardInterrupt, cli.cmd_serve, link, args), daemon=True)
    thread.start()
    for n, run in enumerate(({"kind": "goal", "goal": "Sell three crops", "agent": "codex", "model": GPT},
                             {"kind": "goal", "goal": "Sell three crops"}), 1):  # (an older plugin's: no pair)
        deadline = time.time() + 5
        while len(asked) < n and time.time() < deadline:
            link.messages.put({"type": "start", "run": run})  # (again while the last run is still ending)
            time.sleep(0.2)
    link.done.set()
    thread.join(5)
    assert asked == [{"agent": "codex", "model": GPT}, {}]
    # serve's --model is the model the picker starts on
    assert link.frames("account")[0]["run_choices"]["chosen"] == {"agent": "claude", "model": "from-the-command-line"}


def test_the_run_on_the_game_s_command_line_plays_as_before(machine, monkeypatch):
    """A game started with a run on its command line (CI, headless): no run box, so nothing it remembers."""
    asked = []
    monkeypatch.setattr(cli, "run_prompt", lambda link, prompt, *a, **k: asked.append(k.get("choice")) or 0)
    monkeypatch.setattr(cli, "send_memory_state", lambda *a, **k: None)
    monkeypatch.setattr(cli, "decision_key_missing", lambda: None)
    link = ServedPlugin()
    link.hello["run"] = {"kind": "goal", "goal": "Sell three crops", "agent": "codex", "model": GPT}
    thread = threading.Thread(target=lambda: pytest.raises(KeyboardInterrupt, cli.cmd_serve, link,
                                                           types.SimpleNamespace(path=None, model=None, control=None)),
                              daemon=True)
    thread.start()
    deadline = time.time() + 5
    while not asked and time.time() < deadline:
        time.sleep(0.02)
    link.done.set()
    thread.join(5)
    assert asked == [None]


def test_through_aura_the_list_is_the_one_model_that_plays(machine, monkeypatch):
    """Through Aura what plays is fixed (serve's --model, else AUTOPILOT_MODEL, else Autopilot's own): one item."""
    machine.prefs.write_text(json.dumps({"access": "aura"}))
    monkeypatch.setenv("AUTOPILOT_MODEL", "gpt-6.2-test")
    run_choice.started_with("deepseek-v4-pro")
    rc = account.state(Link())["run_choices"]
    assert rc == {"agents": [{"id": "claude", "label": "Claude Code",
                              "models": [{"id": "deepseek-v4-pro", "label": "DeepSeek V4 Pro"}]}],
                  "chosen": {"agent": "claude", "model": "deepseek-v4-pro"}, "command_line": True}
    run_choice.started_with(None)
    assert account.state(Link())["run_choices"]["agents"][0]["models"] == [{"id": "gpt-6.2-test",
                                                                            "label": "gpt-6.2-test"}]


def test_with_no_key_only_claude_code_on_its_own_sign_in_is_offered(machine, monkeypatch):
    """With no Anthropic key Claude Code plays on the user's own Claude Code sign-in, as a run does today: offered
    when Claude Code can run here (claude_ready); every other agent needs a key."""
    machine.write(AUTOPILOT_AGENT="claude", TYPESAFE_API_KEY="dummy-decision-0001")  # (no Anthropic key)
    frame = account.state(Link())
    assert frame["mode"] == "own_keys" and frame["run_choices"] == {
        "agents": [{"id": "claude", "label": "Claude Code", "models": [{"id": OPUS, "label": "Claude Opus 5.5"}]}],
        "chosen": {"agent": "claude", "model": OPUS}}
    machine.ready(claude=False)
    assert account.state(Link())["run_choices"] == {"agents": [], "chosen": None}
    link = Link()
    account.handle(link, {"type": "save_preferences", "run_choice": {"agent": "claude", "model": OPUS}}, None)
    assert link.frames("preferences_saved")[0]["ok"] is False
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-anthropic-0002")  # (the environment's key counts too)
    machine.ready(claude=True)
    assert ids(account.state(Link())) == ["opencode", "claude"]


def test_a_key_removed_after_a_pick_falls_back_with_one_status_line(machine, played):
    link = Link()
    account.handle(link, {"type": "save_preferences", "run_choice": {"agent": "opencode", "model": OPUS}}, None)
    assert link.frames("preferences_saved")[0]["ok"] is True
    machine.write(AUTOPILOT_AGENT="claude", TYPESAFE_API_KEY="dummy-decision-0001")  # (the Anthropic key went)
    link = Link()
    cli.run_prompt(link, "Sell three crops", choice={})
    assert played == [{"agent": None, "model": None}]
    said = [f["text"] for f in link.frames("status") if "can't play" in f["text"]]
    assert len(said) == 1, link.sent


def test_a_start_frames_agent_is_read_as_the_save_reads_it(machine, played):
    """Spaces around the agent are dropped, as save_preferences drops them, and a refusal names no save field."""
    cli.run_prompt(Link(), "Sell three crops", choice={"agent": " claude "})
    assert played == [{"agent": "claude", "model": OPUS}]
    link = Link()
    cli.run_prompt(link, "Sell three crops", choice={"agent": "claude", "model": 7})
    said = [f["text"] for f in link.frames("status") if "can't play" in f["text"]]
    assert said and "run_choice" not in said[0]


def test_a_refusal_never_echoes_a_long_value_whole(machine):
    link = Link()
    account.handle(link, {"type": "save_preferences", "run_choice": {"agent": "x" * 200_000, "model": OPUS}}, None)
    assert len(link.frames("preferences_saved")[0]["message"]) < 300
    link = Link()
    account.handle(link, {"type": "save_preferences", "run_choice": {"agent": "claude", "model": "y" * 200_000}}, None)
    assert len(link.frames("preferences_saved")[0]["message"]) < 300


def test_every_default_model_has_a_label():
    from autopilot.agents.session import MODELS

    assert [m for m in MODELS.values() if m not in run_choice.MODEL_LABELS] == []


def test_through_aura_a_run_box_s_pair_never_reaches_aura_as_the_chat_s_model(machine, monkeypatch, tmp_path):
    """The serve loop, through a fake Aura: a start frame with the run box's pair (it names an agent) asks Aura for no
    model; a start frame with a model and no agent (Aura's own relay) asks for it, as before."""
    monkeypatch.setenv("AUTOPILOT_AURA_URL", "https://aura.test/")
    for k in aura.RUN_ENV:
        monkeypatch.delenv(k, raising=False)
    calls = []

    class FakeAura:
        def post(self, url, json=None, headers=None, timeout=None):
            calls.append((url, json))
            body = ({"run_id": "r_1", "token": "grt1.run-token", "expires_at": "", "finish": "https://aura.test/f",
                     "relay": {"anthropic": "https://aura.test/a", "typesafe": "https://aura.test/t"}}
                    if url.endswith("/api/autopilot/runs") else {"billed": True, "usd": 0.5})
            return types.SimpleNamespace(status_code=200, json=lambda: body, text="")

    monkeypatch.setattr(cli.aura.requests, "Session", FakeAura)
    monkeypatch.setattr(cli.codexmod, "MEMORY", str(tmp_path / "memory"))
    monkeypatch.setattr(cli, "prepare", lambda link, *a, **k: ("Farm", object()))
    monkeypatch.setattr(cli.runtime, "jev_client", lambda: None)
    monkeypatch.setattr(cli.agents, "select", lambda name=None: types.SimpleNamespace(
        implement=lambda *a, **k: {"outcome": "achieved", "summary": "", "evidence": []}))
    ended = []
    monkeypatch.setattr(cli, "send_memory_state", lambda *a, **k: ended.append(1))
    link = ServedPlugin()
    link.auth_token = "aura-session"
    thread = threading.Thread(target=lambda: pytest.raises(KeyboardInterrupt, cli.cmd_serve, link,
                                                           types.SimpleNamespace(path=None, model=None, control=None)),
                              daemon=True)
    thread.start()
    offered = account.state(link)["run_choices"]["chosen"]
    assert offered == {"agent": "claude", "model": OPUS}
    for run in ({"kind": "goal", "goal": "Sell three crops", **offered},  # (a run box's)
                {"kind": "goal", "goal": "Sell three crops", "model": "deepseek-v4-pro"},  # (Aura's relay's)
                {"kind": "goal", "goal": "Sell three crops", "agent": "", "model": "opus-5.5"}):  # (no agent named)
        before = len(ended)
        link.messages.put({"type": "start", "run": run})
        deadline = time.time() + 10
        while len(ended) == before and time.time() < deadline:
            time.sleep(0.02)
        time.sleep(0.2)  # (the run's thread ends after it)
    link.done.set()
    thread.join(5)
    starts = [body for url, body in calls if url.endswith("/api/autopilot/runs")]
    assert starts == [{"kind": "goal", "mode": "playtest", "project": "Farm", "project_key": "Farm"},
                      {"kind": "goal", "mode": "playtest", "project": "Farm", "project_key": "Farm",
                       "model": "deepseek-v4-pro"},
                      {"kind": "goal", "mode": "playtest", "project": "Farm", "project_key": "Farm",
                       "model": "opus-5.5"}]


def test_codex_s_own_key_counts_for_codex(machine):
    """Codex takes CODEX_API_KEY as well as OPENAI_API_KEY (agents/codex.py api_key)."""
    machine.write(AUTOPILOT_AGENT="codex", TYPESAFE_API_KEY="dummy-decision-0001", CODEX_API_KEY="dummy-codex-0001")
    frame = account.state(Link())
    assert ids(frame) == ["codex"] and frame["run_choices"]["chosen"] == {"agent": "codex", "model": GPT}


def test_a_refused_save_names_the_field(machine):
    link = Link()
    account.handle(link, {"type": "save_preferences", "run_choice": "claude"}, None)
    assert link.frames("preferences_saved")[0]["message"].startswith("run_choice: ")


def test_an_agent_without_a_label_is_shown_by_its_name(machine, monkeypatch):
    monkeypatch.setattr(run_choice, "AGENT_LABELS", {k: v for k, v in run_choice.AGENT_LABELS.items() if k != "claude"})
    agents = account.state(Link())["run_choices"]["agents"]
    assert [(a["id"], a["label"]) for a in agents] == [("opencode", "OpenCode"), ("claude", "claude")]


# -- signed in to Aura: Aura's chat models (GET /api/autopilot/models) -------------------------------------------------

AURA_LIST = {"models": [  # (the route's answer, in its order: Auto first)
    {"key": "auto", "displayName": "Auto", "agents": ["opencode", "claude"], "playable": True},
    {"key": "opus-5.5", "displayName": "Claude Opus 5.5", "costMultiplier": 3, "agents": ["claude"],
     "playable": True},
    {"key": "gpt-6.1-sol", "displayName": "GPT-6.1 Sol", "costMultiplier": 1.5, "agents": ["codex", "opencode"],
     "playable": True},
    {"key": "deepseek-v4-pro", "displayName": "DeepSeek V4 Pro", "costMultiplier": 0.5, "agents": ["opencode"],
     "playable": True},
    {"key": "grok-9", "displayName": "Grok 9", "costMultiplier": 1, "agents": ["opencode"], "playable": False}]}
SERVER = "https://aura.test"


@pytest.fixture
def signed_in(machine, monkeypatch, no_aura_bill):
    """Signed in to Aura (runs through Aura's server at aura.test), every agent able to run here; Aura's model list is
    what `answer` says (fetch_models' answer), and `asked` counts the fetches."""
    from autopilot import aura_login

    monkeypatch.setenv("AUTOPILOT_AURA_URL", SERVER + "/")
    for k in aura.RUN_ENV:
        monkeypatch.delenv(k, raising=False)
    machine.prefs.write_text(json.dumps({"version": 1, "onboarded": True, "access": "aura"}))
    aura_login.save(SERVER, {"access_token": "a", "refresh_token": "r", "expires_at": time.time() + 3600})
    state = types.SimpleNamespace(answer=("ok", run_choice.aura_list(AURA_LIST)), asked=[], now=[1000.0],
                                  machine=machine)

    def fetch(link=None, http=None):
        state.asked.append(link)
        return state.answer

    monkeypatch.setattr(account, "fetch_models", fetch)
    monkeypatch.setattr(account, "_clock", lambda: state.now[0])
    # (the bill was asked a moment ago: only the model list's frames come here)
    monkeypatch.setattr(account, "_bill", {**account._bill, "credits": None, "at": time.time() + 3600,
                                           "server": SERVER})
    return state


def accounts_after(link, n, seconds=5):
    """The account frames sent to `link`, once there are n (the list is fetched in the background)."""
    deadline = time.time() + seconds
    while len(link.frames("account")) < n and time.time() < deadline:
        time.sleep(0.02)
    time.sleep(0.1)  # (and nothing more comes)
    return link.frames("account")


OWN_LABEL = "Autopilot's own (Claude Opus 5.5)"  # (with Aura's list: told apart from Aura's own Claude models)
OWN_ENTRY = {"id": OPUS, "label": OWN_LABEL, "agents": ["claude"], "playable": True, "own": True}
ONE_ITEM = {"agents": [{"id": "claude", "label": "Claude Code", "models": [{"id": OPUS, "label": "Claude Opus 5.5"}]}],
            "chosen": {"agent": "claude", "model": OPUS}}


def test_signed_in_the_run_box_lists_aura_s_models_once_aura_says_them(signed_in):
    link = Link()
    account.send_state(link)
    first, again = accounts_after(link, 2)
    assert first["run_choices"] == ONE_ITEM  # (the frame never waits on Aura)
    assert len(signed_in.asked) == 1 and len(link.frames("account")) == 2  # (resent once)
    rc = again["run_choices"]
    assert rc["models"] == [  # (Autopilot's own model first, then Aura's chat models)
        OWN_ENTRY,
        {"id": "auto", "label": "Auto", "agents": ["opencode", "claude"], "playable": True},
        {"id": "opus-5.5", "label": "Claude Opus 5.5", "agents": ["claude"], "playable": True, "cost_multiplier": 3},
        {"id": "gpt-6.1-sol", "label": "GPT-6.1 Sol", "agents": ["codex"], "playable": True,
         "cost_multiplier": 1.5},  # (Codex installed: Codex plays it, as Aura's answer does)
        {"id": "deepseek-v4-pro", "label": "DeepSeek V4 Pro", "agents": ["opencode"], "playable": True,
         "cost_multiplier": 0.5},
        {"id": "grok-9", "label": "Grok 9", "agents": [], "playable": False, "cost_multiplier": 1,
         "reason": "not available for Autopilot runs yet"}]
    assert rc["agents"] == [
        {"id": "claude", "label": "Claude Code", "models": [{"id": OPUS, "label": OWN_LABEL, "own": True},
                                                            {"id": "auto", "label": "Auto"},
                                                            {"id": "opus-5.5", "label": "Claude Opus 5.5",
                                                             "cost_multiplier": 3}]},
        {"id": "opencode", "label": "OpenCode", "models": [{"id": "auto", "label": "Auto"},
                                                           {"id": "deepseek-v4-pro", "label": "DeepSeek V4 Pro",
                                                            "cost_multiplier": 0.5}]},
        {"id": "codex", "label": "Codex", "models": [{"id": "gpt-6.1-sol", "label": "GPT-6.1 Sol",
                                                      "cost_multiplier": 1.5}]}]
    assert rc["chosen"] == {"agent": "claude", "model": OPUS, "own": True}  # (nothing remembered: Autopilot's own)
    link.sent.clear()
    account.send_state(link)  # (asked a moment ago: not asked again)
    assert len(accounts_after(link, 1)) == 1 and len(signed_in.asked) == 1
    signed_in.now[0] += account.MODELS_SECONDS + 1  # (after a while it is asked again, in case it changed)
    account.send_state(link)
    accounts_after(link, 2, seconds=1)
    assert len(signed_in.asked) == 2


def test_only_the_agents_that_run_here_are_offered_and_a_model_left_without_one_is_greyed(signed_in):
    aura_with_list(signed_in)
    signed_in.machine.ready(codex=False)  # (no codex extra: OpenCode plays an OpenAI model, as aura.playable says)
    models = {m["id"]: m for m in account.state(Link())["run_choices"]["models"]}
    assert models["gpt-6.1-sol"]["agents"] == ["opencode"] and models["opus-5.5"]["agents"] == ["claude"]
    signed_in.machine.ready(opencode=False)  # (and no Bun)
    rc = account.state(Link())["run_choices"]
    models = {m["id"]: m for m in rc["models"]}
    assert models["auto"] == {"id": "auto", "label": "Auto", "agents": ["claude"], "playable": True}
    for key in ("gpt-6.1-sol", "deepseek-v4-pro"):
        assert models[key]["playable"] is False and models[key]["agents"] == [], models[key]
        assert "Bun" in models[key]["reason"]
    assert [a["id"] for a in rc["agents"]] == ["claude"]
    assert rc["chosen"] == {"agent": "claude", "model": OPUS, "own": True}


@pytest.mark.parametrize("answer, again", [(("missing", "HTTP 404"), None), (("later", "HTTP 503"), 300),
                                           (("later", "timed out"), 300), (("later", "an answer it couldn't read"),
                                                                           300),
                                           (("later", "HTTP 401"), 300)])
def test_with_no_list_the_run_box_stays_on_today_s_one_item(signed_in, capsys, answer, again):
    signed_in.answer = answer
    link = Link()
    link.auth_token = "aura-session"
    account.send_state(link)
    frames = accounts_after(link, 2, seconds=1)
    assert [f["run_choices"] for f in frames] == [ONE_ITEM]  # (no list: not resent, today's one item)
    said = [line for line in capsys.readouterr().out.splitlines() if "model list" in line]
    assert len(said) == 1 and answer[1] in said[0], said
    signed_in.now[0] += 299  # (asked again only later: never in a loop)
    account.send_state(link)
    accounts_after(link, 2, seconds=0.3)
    assert len(signed_in.asked) == 1
    signed_in.now[0] += 3600 if again is None else 2
    account.send_state(link)
    accounts_after(link, 3, seconds=0.5)
    assert len(signed_in.asked) == (1 if again is None else 2)  # (a 404: not asked again for hours)
    # The run box still works: its one item is saved and played as today
    account.handle(link, {"type": "save_preferences", "run_choice": ONE_ITEM["chosen"]}, None)
    assert link.frames("preferences_saved")[-1]["ok"] is True
    assert run_choice.for_aura(ONE_ITEM["chosen"], link) is None and not link.frames("status")


def test_aura_s_bundled_plugin_triggers_no_fetch(signed_in):
    link = Link(mode=aura.AURA_VERIFICATION)
    account.send_state(link)
    frames = accounts_after(link, 2, seconds=0.5)
    assert len(frames) == 1 and "run_choices" not in frames[0] and signed_in.asked == []


def aura_with_list(signed_in, link=None):
    """Aura's list asked for the account `link` is on (its own session, or the machine's)."""
    link = link or Link()
    account.send_state(link)
    deadline = time.time() + 5
    while account.aura_models(link) is None and time.time() < deadline:
        time.sleep(0.02)
    assert account.aura_models(link) is not None


def test_a_listed_pick_is_saved_and_one_aura_can_t_play_here_is_refused_with_why(signed_in):
    aura_with_list(signed_in)
    link = Link()
    account.handle(link, {"type": "save_preferences", "run_choice": {"agent": "codex", "model": "gpt-6.1-sol"}}, None)
    assert link.frames("preferences_saved") == [{"type": "preferences_saved", "ok": True}]
    assert json.loads(signed_in.machine.prefs.read_text())["run_choice"] == {
        "aura": {"agent": "codex", "model": "gpt-6.1-sol"}}
    assert link.frames("account")[-1]["run_choices"]["chosen"] == {"agent": "codex", "model": "gpt-6.1-sol",
                                                                   "own": False}
    before = signed_in.machine.prefs.read_text()
    for pick, why in (({"agent": "opencode", "model": "grok-9"}, "not available for Autopilot runs yet"),
                      ({"agent": "claude", "model": "gemini-9"}, "gemini-9"),
                      ({"agent": "opencode", "model": "opus-5.5"}, "Claude Code"),
                      ({"agent": "codex", "model": "deepseek-v4-pro"}, "OpenCode")):
        link = Link()
        account.handle(link, {"type": "save_preferences", "run_choice": pick}, None)
        saved = link.frames("preferences_saved")[0]
        assert saved["ok"] is False and why in saved["message"], (pick, saved)
        assert signed_in.machine.prefs.read_text() == before
    signed_in.machine.ready(opencode=False)
    link = Link()
    account.handle(link, {"type": "save_preferences", "run_choice": {"agent": "opencode",
                                                                     "model": "deepseek-v4-pro"}}, None)
    saved = link.frames("preferences_saved")[0]
    assert saved["ok"] is False and "Bun" in saved["message"]


def test_a_saved_pick_aura_no_longer_lists_falls_back_to_autopilot_s_own_model(signed_in):
    signed_in.machine.prefs.write_text(json.dumps({"access": "aura", "run_choice": {
        "aura": {"agent": "claude", "model": "opus-4.1"}}}))
    aura_with_list(signed_in)
    assert account.state(Link())["run_choices"]["chosen"] == {"agent": "claude", "model": OPUS, "own": True}


def started_aura(agent=None):
    """A fake Aura's requests.Session: what each run start posted, answered with `agent` (Aura's answer's)."""
    calls = []

    class FakeAura:
        def post(self, url, json=None, headers=None, timeout=None):
            calls.append((url, json))
            body = ({"run_id": "r_1", "token": "grt1.run-token", "expires_at": "", "finish": f"{SERVER}/f",
                     "relay": {"anthropic": f"{SERVER}/a", "typesafe": f"{SERVER}/t", "openai": f"{SERVER}/o",
                               "openrouter": f"{SERVER}/r"}, **({"agent": agent[0]} if agent[0] else {})}
                    if url.endswith("/api/autopilot/runs") else {"billed": True, "usd": 0.5})
            return types.SimpleNamespace(status_code=200, json=lambda: body, text="")

    agent = [agent]
    FakeAura.calls, FakeAura.agent = calls, agent
    return FakeAura


def test_a_listed_pick_is_asked_of_aura_and_aura_s_answer_is_what_plays(signed_in, monkeypatch, played):
    fake = started_aura({"name": "codex", "provider": "openai", "model": "gpt-6.1-sol"})
    monkeypatch.setattr(cli.aura.requests, "Session", fake)
    link = Link()
    link.auth_token = "aura-session"
    aura_with_list(signed_in, link)
    cli.run_prompt(link, "Sell three crops", choice={"agent": "codex", "model": "gpt-6.1-sol"})
    assert fake.calls[0][1]["model"] == "gpt-6.1-sol" and played[-1]["agent"] == "codex"
    assert not [f for f in link.frames("status") if "Aura plays" in f["text"]]  # (what was picked plays)
    # On the free allowance Aura names another agent and model: that plays, and the user is told in one line
    fake.agent[0] = {"name": "opencode", "provider": "openrouter", "model": "deepseek/deepseek-v4-flash",
                     "required": True}
    link = Link()
    link.auth_token = "aura-session"
    cli.run_prompt(link, "Sell three crops", choice={"agent": "codex", "model": "gpt-6.1-sol"})
    assert fake.calls[-2][1]["model"] == "gpt-6.1-sol" and played[-1]["agent"] == "opencode"
    said = [f["text"] for f in link.frames("status") if "Aura plays" in f["text"]]
    assert len(said) == 1 and "OpenCode" in said[0] and "deepseek/deepseek-v4-flash" in said[0], said
    # Auto: Aura names what plays (the list's first agent is not started): said in one line
    fake.agent[0] = {"name": "claude", "provider": "anthropic", "model": "claude-sonnet-5"}
    link = Link()
    link.auth_token = "aura-session"
    cli.run_prompt(link, "Sell three crops", choice={"agent": "opencode", "model": "auto"})
    assert fake.calls[-2][1]["model"] == "auto" and played[-1]["agent"] == "claude"
    said = [f["text"] for f in link.frames("status") if "Aura plays" in f["text"]]
    assert len(said) == 1 and "Claude Code" in said[0], said


@pytest.mark.parametrize("pick, why", [({"agent": "opencode", "model": "grok-9"}, "not available"),
                                       ({"agent": "claude", "model": "gemini-9"}, "gemini-9"),
                                       ({"agent": "codex", "model": "deepseek-v4-pro"}, "OpenCode")])
def test_a_pick_aura_can_t_play_here_asks_aura_for_no_model_and_says_why(signed_in, monkeypatch, played, pick, why):
    fake = started_aura()
    monkeypatch.setattr(cli.aura.requests, "Session", fake)
    link = Link()
    link.auth_token = "aura-session"
    aura_with_list(signed_in, link)
    cli.run_prompt(link, "Sell three crops", choice=pick)
    assert "model" not in fake.calls[0][1]  # (as the base: Autopilot's own model)
    said = [f["text"] for f in link.frames("status") if "can't play" in f["text"]]
    assert len(said) == 1 and why in said[0], link.sent


def test_through_the_serve_loop_a_pick_posts_its_key_and_aura_s_relay_posts_as_before(signed_in, monkeypatch,
                                                                                       tmp_path):
    """The serve loop and a fake Aura: a run box's pick of a listed model asks Aura for that key; Aura's own relay
    (a model, no agent) and a frame with neither post exactly what they posted before the list."""
    fake = started_aura()
    monkeypatch.setattr(cli.aura.requests, "Session", fake)
    monkeypatch.setattr(cli.codexmod, "MEMORY", str(tmp_path / "memory"))
    monkeypatch.setattr(cli, "prepare", lambda link, *a, **k: ("Farm", object()))
    monkeypatch.setattr(cli.runtime, "jev_client", lambda: None)
    monkeypatch.setattr(cli.agents, "select", lambda name=None: types.SimpleNamespace(
        implement=lambda *a, **k: {"outcome": "achieved", "summary": "", "evidence": []}))
    ended = []
    monkeypatch.setattr(cli, "send_memory_state", lambda *a, **k: ended.append(1))
    link = ServedPlugin()
    link.auth_token = "aura-session"
    thread = threading.Thread(target=lambda: pytest.raises(KeyboardInterrupt, cli.cmd_serve, link,
                                                           types.SimpleNamespace(path=None, model=None, control=None)),
                              daemon=True)
    thread.start()
    deadline = time.time() + 5
    while account.aura_models() is None and time.time() < deadline:  # (serve's first account frame fetches it)
        time.sleep(0.02)
    assert link.frames("account")[-1]["run_choices"]["chosen"] == {"agent": "claude", "model": OPUS, "own": True}
    for run in ({"kind": "goal", "goal": "Sell three crops", "agent": "claude", "model": "opus-5.5"},  # (a pick)
                {"kind": "goal", "goal": "Sell three crops", "model": "deepseek-v4-pro"},  # (Aura's relay's)
                {"kind": "goal", "goal": "Sell three crops"}):  # (neither)
        before = len(ended)
        link.messages.put({"type": "start", "run": run})
        deadline = time.time() + 10
        while len(ended) == before and time.time() < deadline:
            time.sleep(0.02)
        time.sleep(0.2)
    link.done.set()
    thread.join(5)
    starts = [body for url, body in fake.calls if url.endswith("/api/autopilot/runs")]
    assert starts == [{"kind": "goal", "mode": "playtest", "project": "Farm", "project_key": "Farm",
                       "model": "opus-5.5"},
                      {"kind": "goal", "mode": "playtest", "project": "Farm", "project_key": "Farm",
                       "model": "deepseek-v4-pro"},
                      {"kind": "goal", "mode": "playtest", "project": "Farm", "project_key": "Farm"}]


def test_signing_in_or_out_forgets_the_list(signed_in, monkeypatch):
    aura_with_list(signed_in)
    monkeypatch.setattr(account.aura_login, "_end", lambda *a: None)  # (Aura isn't told)
    account.SignIn(Link()).sign_out()
    assert account.aura_models() is None and len(signed_in.asked) == 1  # (signed out: not asked)
    account.forget_models()  # (what a sign-in does: the next frame asks again, maybe for another user)
    from autopilot import aura_login

    aura_login.save(SERVER, {"access_token": "b", "refresh_token": "r", "expires_at": time.time() + 3600})
    aura_with_list(signed_in)
    assert len(signed_in.asked) == 2


def test_the_route_s_answer_is_read_with_care():
    assert run_choice.aura_list(None) is None and run_choice.aura_list({"models": "x"}) is None
    assert run_choice.aura_list({"models": []}) is None  # (an empty list is no list)
    kept = run_choice.aura_list({"models": [
        {"key": " opus-5.5 ", "displayName": "Opus", "agents": ["claude", "aider", 7], "playable": True,
         "costMultiplier": "3"},
        {"key": "opus-5.5", "agents": ["claude"], "playable": True},  # (a key twice: the first kept)
        {"key": "", "agents": ["claude"]}, {"key": "x" * 500}, "auto", {"displayName": "no key"},
        {"key": "gemini-9", "agents": "opencode", "playable": "yes"}]})
    assert kept == [{"key": "opus-5.5", "label": "Opus", "agents": ["claude"], "playable": True},
                    {"key": "gemini-9", "label": "gemini-9", "agents": [], "playable": False}]


# -- one account's list is never shown to another (and the other fix-round cases) --------------------------------------

USER2_LIST = {"models": [{"key": "team-two-model", "displayName": "Team Two Only", "agents": ["claude"],
                          "playable": True}]}


def keys_shown(link=None):
    """Aura's models the run box shows (after Autopilot's own, which is always first with a list)."""
    return [m["id"] for m in account.state(link or Link())["run_choices"].get("models", [])[1:]]


def sign_in_as(token, email=None):
    from autopilot import aura_login

    aura_login.save(SERVER, {"access_token": token, "refresh_token": f"r-{token}", "expires_at": time.time() + 3600,
                             **({"email": email} if email else {})})


def wait_until(check, seconds=5):
    deadline = time.time() + seconds
    while not check() and time.time() < deadline:
        time.sleep(0.02)
    return check()


def test_a_list_asked_for_one_account_is_never_shown_to_the_next(signed_in, monkeypatch):
    """User 1's fetch is in flight; user 1 signs out and user 2 signs in before it answers: user 1's answer is
    dropped when it lands, and user 2 is asked for theirs."""
    from autopilot import aura_login

    gate, started, answered = threading.Event(), threading.Event(), []

    def fetch(link=None, http=None):
        token = aura_login.access_token(SERVER)
        answered.append(token)
        started.set()
        if token == "user1":
            gate.wait(5)
            return "ok", run_choice.aura_list(AURA_LIST)
        return "ok", run_choice.aura_list(USER2_LIST)

    monkeypatch.setattr(account, "fetch_models", fetch)
    monkeypatch.setattr(account.aura_login, "_end", lambda *a: None)
    sign_in_as("user1", "one@x")
    link = Link()
    account.send_state(link)  # (user 1's fetch starts and waits)
    assert started.wait(2)
    account.SignIn(link).sign_out()
    sign_in_as("user2", "two@x")
    account.forget_models()  # (what a sign-in does)
    account.send_state(link)  # (user 2's frame, while user 1's fetch is still out)
    assert "opus-5.5" not in keys_shown(link)
    gate.set()
    assert wait_until(lambda: keys_shown(link) == ["team-two-model"]), keys_shown(link)
    assert answered == ["user1", "user2"]
    assert account.state(link)["email"] == "two@x"


def test_a_sign_out_while_asking_shows_no_list(signed_in, monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(account, "fetch_models",
                        lambda link=None, http=None: gate.wait(5) and ("ok", run_choice.aura_list(AURA_LIST)))
    monkeypatch.setattr(account.aura_login, "_end", lambda *a: None)
    link = Link()
    account.send_state(link)
    account.SignIn(link).sign_out()
    gate.set()
    time.sleep(0.3)
    assert account.aura_models(link) is None and "models" not in account.state(link)["run_choices"]


@pytest.mark.parametrize("change", ["plugin_sign_in", "sign_out", "aura_app", "autopilot_login", "run_sign_in",
                                    "connection", "server"])
def test_every_account_change_hides_the_last_account_s_list(signed_in, monkeypatch, tmp_path, change):
    """Each way the session can change: the plugin's sign-in and sign-out (account.SignIn), the Aura app switching
    account (its session comes first), `autopilot login` in a terminal (the kept session changes on disk), the run
    start's own sign-in (cli.start_aura_run), another connection's own session, another Aura server."""
    from autopilot import aura_login

    sign_in_as("user1", "one@x")
    aura_with_list(signed_in)
    signed_in.answer = ("ok", run_choice.aura_list(USER2_LIST))
    link = Link()
    assert "opus-5.5" in keys_shown(link)
    if change == "plugin_sign_in":
        monkeypatch.setattr(aura_login, "sign_in", lambda *a, **k: sign_in_as("user2", "two@x") or {"email": "two@x"})
        signer = account.SignIn(link)
        signer.start()
        signer.thread.join(5)
    elif change == "sign_out":
        monkeypatch.setattr(account.aura_login, "_end", lambda *a: None)
        account.SignIn(link).sign_out()
    elif change == "aura_app":
        monkeypatch.setattr(aura, "client_session", lambda *a, **k: ("http://127.0.0.1:41200", "app-user2"))
        signed_in.now[0] += account.APP_CHECK_SECONDS + 0.1  # (the app's last answer is reused that long at most)
    elif change == "autopilot_login":
        sign_in_as("user2", "two@x")  # (another process wrote the kept session)
    elif change == "run_sign_in":
        refused = types.SimpleNamespace(status_code=401, json=lambda: {"error": "no"}, text="")

        class FakeAura:
            def post(self, url, json=None, headers=None, timeout=None):
                if headers["Authorization"] != "Bearer user2":
                    return refused
                body = {"run_id": "r_1", "token": "grt1.t", "expires_at": "", "finish": f"{SERVER}/f",
                        "relay": {"anthropic": f"{SERVER}/a", "typesafe": f"{SERVER}/t"}}
                return types.SimpleNamespace(status_code=200, json=lambda: body, text="")

        monkeypatch.setattr(cli.aura.requests, "Session", FakeAura)
        monkeypatch.setattr(aura_login, "sign_in", lambda *a, **k: sign_in_as("user2", "two@x") or {
            "access_token": "user2", "email": "two@x"})
        monkeypatch.setattr(cli, "remember_project", lambda *a, **k: None)
        monkeypatch.setattr(cli.codexmod, "MEMORY", str(tmp_path / "memory"))
        run = cli.start_aura_run(link, "goal", "Farm")
        run.finish()
        assert account._models["value"] is None  # (forgotten by the run's sign-in itself)
    elif change == "connection":
        link = Link()
        link.auth_token = "another-session"
    elif change == "server":
        monkeypatch.setenv("AUTOPILOT_AURA_URL", "https://other.aura.test/")
        aura_login.save("https://other.aura.test", {"access_token": "o", "refresh_token": "r", "expires_at":
                                                    time.time() + 3600})
    # (no list, or the new account's own once it is asked for: never the last account's)
    assert [m["key"] for m in account.aura_models(link) or []] in ([], ["team-two-model"])
    assert "opus-5.5" not in keys_shown(link)


def test_a_kept_list_ends_after_a_while_and_with_a_refusal(signed_in, capsys):
    aura_with_list(signed_in)
    link = Link()
    signed_in.answer = ("later", "HTTP 503")
    signed_in.now[0] += account.MODELS_SECONDS + 1
    account.send_state(link)
    accounts_after(link, 2, seconds=0.5)
    assert "opus-5.5" in keys_shown(link)  # (a busy moment keeps the last list)
    signed_in.now[0] += account.MODELS_KEEP_SECONDS  # (but not for ever)
    assert "models" not in account.state(link)["run_choices"]
    signed_in.now[0] = 1000.0  # (a fresh list, then Aura refuses the session: it goes at once)
    signed_in.answer = ("ok", run_choice.aura_list(AURA_LIST))
    account.forget_models()
    aura_with_list(signed_in)
    signed_in.answer = ("refused", "Aura took no session (HTTP 401)")
    signed_in.now[0] += account.MODELS_SECONDS + 1
    account.send_state(link)
    assert wait_until(lambda: account.aura_models(link) is None)


def test_an_unexpected_error_in_the_fetch_is_one_line_and_waits_like_a_503(signed_in, monkeypatch, capsys):
    def fetch(link=None, http=None):
        signed_in.asked.append(link)
        raise OSError("boom")

    monkeypatch.setattr(account, "fetch_models", fetch)
    link = Link()
    for _ in range(5):
        account.send_state(link)
        time.sleep(0.1)
    assert len(signed_in.asked) == 1
    said = [line for line in capsys.readouterr().out.splitlines() if "model list" in line]
    assert len(said) == 1 and "OSError" in said[0], said


def test_a_server_without_the_route_stays_off_after_a_sign_in(signed_in):
    signed_in.answer = ("missing", "HTTP 404")
    account.send_state(Link())
    assert wait_until(lambda: len(signed_in.asked) == 1)
    time.sleep(0.2)
    account.forget_models()
    account.send_state(Link())
    time.sleep(0.3)
    assert len(signed_in.asked) == 1


def test_aura_s_list_is_cut_to_its_first_200_models():
    listed = run_choice.aura_list({"models": [{"key": f"m{i}", "agents": ["claude"], "playable": True}
                                              for i in range(250)]})
    assert len(listed) == run_choice.MAX_LISTED == 200 and listed[-1]["key"] == "m199"


def test_the_free_allowance_is_said_also_when_it_plays_the_picked_agent(signed_in, monkeypatch, played):
    fake = started_aura({"name": "claude", "provider": "anthropic", "model": "claude-haiku-5", "required": True})
    monkeypatch.setattr(cli.aura.requests, "Session", fake)
    link = Link()
    link.auth_token = "aura-session"
    aura_with_list(signed_in, link)
    signed_in.answer = ("ok", run_choice.aura_list(AURA_LIST))
    cli.run_prompt(link, "Sell three crops", choice={"agent": "claude", "model": "opus-5.5"})
    said = [f["text"] for f in link.frames("status") if "Aura plays" in f["text"]]
    assert len(said) == 1 and "free allowance" in said[0], link.sent


def ran_through_aura(signed_in, monkeypatch, played, choice, agent=None, with_list=True, **run):
    """A run through a fake Aura from a link with its own session, Aura's list asked for that session first (unless
    with_list is false): what it posted to start the run, and its status lines."""
    fake = started_aura(agent)
    monkeypatch.setattr(cli.aura.requests, "Session", fake)
    link = Link()
    link.auth_token = "aura-session"
    if with_list:
        aura_with_list(signed_in, link)
    cli.run_prompt(link, "Sell three crops", choice=choice, **run)
    return fake.calls[0][1], [f["text"] for f in link.frames("status")]


def test_a_pick_asks_aura_for_its_key_and_nothing_else(signed_in, monkeypatch, played):
    """The chat's thinking level and Disable Premium Models are sent with the chat's model, not with a pick."""
    aura_with_list(signed_in)
    signed_in.answer = ("ok", run_choice.aura_list(AURA_LIST))
    body, _ = ran_through_aura(signed_in, monkeypatch, played, {"agent": "claude", "model": "opus-5.5"},
                               thinking_level="max", disable_premium_models=True)
    assert body == {"kind": "goal", "mode": "playtest", "project": "Farm", "project_key": "Farm", "model": "opus-5.5"}


def test_an_agent_with_no_model_asks_aura_for_none_as_before(signed_in, monkeypatch, played):
    aura_with_list(signed_in)
    body, said = ran_through_aura(signed_in, monkeypatch, played, {"agent": "claude"})
    assert "model" not in body and not [s for s in said if "can't" in s or "Aura plays" in s]


def test_the_one_item_pair_plays_silently_whether_the_list_is_there_or_not(signed_in, monkeypatch, played):
    aura_with_list(signed_in)
    body, said = ran_through_aura(signed_in, monkeypatch, played, ONE_ITEM["chosen"])
    assert "model" not in body and not [s for s in said if "can't" in s or "Aura plays" in s], said


def test_a_listed_pick_with_no_list_here_says_autopilot_s_own_model_plays(signed_in, monkeypatch, played):
    signed_in.answer = ("later", "HTTP 503")
    body, said = ran_through_aura(signed_in, monkeypatch, played, {"agent": "opencode", "model": "deepseek-v4-pro"},
                                  with_list=False)
    assert "model" not in body
    told = [s for s in said if "Autopilot's own model" in s]
    assert len(told) == 1, said


def test_a_refused_pick_says_what_plays_instead(signed_in, monkeypatch, played):
    aura_with_list(signed_in)
    _, said = ran_through_aura(signed_in, monkeypatch, played, {"agent": "opencode", "model": "grok-9"})
    told = [s for s in said if "can't play" in s]
    assert len(told) == 1 and "Autopilot's own model" in told[0], said


def test_aura_s_own_plugin_never_asks_aura_for_a_pick(signed_in):
    aura_with_list(signed_in)
    link = Link(mode=aura.AURA_VERIFICATION)
    assert run_choice.for_aura({"agent": "claude", "model": "opus-5.5"}, link) is None


def test_without_bun_one_line_says_what_plays(signed_in, monkeypatch, played):
    """Aura names OpenCode for Auto, and there is no Bun: aura.playable says Claude plays instead; no second line."""
    aura_with_list(signed_in)
    signed_in.machine.ready(opencode=False)
    _, said = ran_through_aura(signed_in, monkeypatch, played, {"agent": "claude", "model": "auto"},
                               agent={"name": "opencode", "provider": "openrouter", "model": "deepseek/deepseek-v4"})
    assert len([s for s in said if "instead" in s or "Aura plays" in s]) == 1, said



@pytest.mark.parametrize("how", ["plugin_sign_in", "sign_out_and_in"])
def test_signing_in_again_asks_aura_at_once_even_for_the_same_account(signed_in, monkeypatch, how):
    """A sign-in or sign-out here forgets the list (forget_models), so the next account frame asks at once rather
    than in 10 minutes, also when the same account comes back (its plan may have changed with it)."""
    from autopilot import aura_login

    sign_in_as("user1", "one@x")
    link = Link()
    aura_with_list(signed_in, link)
    assert len(signed_in.asked) == 1
    if how == "plugin_sign_in":
        monkeypatch.setattr(aura_login, "sign_in", lambda *a, **k: sign_in_as("user1", "one@x") or {"email": "one@x"})
        signer = account.SignIn(link)
        signer.start()
        signer.thread.join(5)
    else:
        monkeypatch.setattr(account.aura_login, "_end", lambda *a: None)
        account.SignIn(link).sign_out()
        sign_in_as("user1", "one@x")  # (signed in again in a terminal: autopilot login)
        account.send_state(link)
    assert wait_until(lambda: len(signed_in.asked) == 2), signed_in.asked


def test_an_answer_landing_after_the_aura_app_switched_account_is_dropped(signed_in, monkeypatch):
    """The Aura app's session comes first: its account changes while the fetch is out (no forget_models here)."""
    gate, started, asked_as = threading.Event(), threading.Event(), []
    app = ["app-user1"]
    monkeypatch.setattr(aura, "client_session", lambda *a, **k: ("http://127.0.0.1:41200", app[0]))

    def fetch(link=None, http=None):
        asked_as.append(app[0])
        started.set()
        if app[0] == "app-user1":
            gate.wait(5)
            return "ok", run_choice.aura_list(AURA_LIST)
        return "ok", run_choice.aura_list(USER2_LIST)

    monkeypatch.setattr(account, "fetch_models", fetch)
    link = Link()
    account.send_state(link)
    assert started.wait(2)
    app[0] = "app-user2"
    gate.set()
    assert wait_until(lambda: keys_shown(link) == ["team-two-model"]), keys_shown(link)
    assert asked_as == ["app-user1", "app-user2"]


def test_an_answer_landing_after_a_sign_out_and_in_here_is_dropped_even_for_the_same_account(signed_in, monkeypatch):
    """Signed out and in again here while the fetch is out (same account, maybe another plan): its answer is dropped
    and the list is asked for again."""
    gate, started, answers = threading.Event(), threading.Event(), []

    def fetch(link=None, http=None):
        started.set()
        if not answers:
            answers.append("first")
            gate.wait(5)
            return "ok", run_choice.aura_list(AURA_LIST)
        answers.append("again")
        return "ok", run_choice.aura_list(USER2_LIST)

    monkeypatch.setattr(account, "fetch_models", fetch)
    monkeypatch.setattr(account.aura_login, "_end", lambda *a: None)
    sign_in_as("user1", "one@x")
    link = Link()
    account.send_state(link)
    assert started.wait(2)
    account.SignIn(link).sign_out()
    sign_in_as("user1", "one@x")
    account.forget_models()  # (what the sign-in does)
    gate.set()
    assert wait_until(lambda: keys_shown(link) == ["team-two-model"]), keys_shown(link)
    assert answers == ["first", "again"]


# -- with Aura's list, Autopilot's own model stays first and is the default --------------------------------------------


def test_a_user_who_never_picks_plays_as_before_through_the_serve_loop(signed_in, monkeypatch, tmp_path):
    """Signed in, Aura's list here, nothing remembered: the run box starts on Autopilot's own model, and the start
    frame a plugin sends with it posts exactly what the base branch posts (no model): played and billed as before."""
    fake = started_aura()
    monkeypatch.setattr(cli.aura.requests, "Session", fake)
    monkeypatch.setattr(cli.codexmod, "MEMORY", str(tmp_path / "memory"))
    monkeypatch.setattr(cli, "prepare", lambda link, *a, **k: ("Farm", object()))
    monkeypatch.setattr(cli.runtime, "jev_client", lambda: None)
    monkeypatch.setattr(cli.agents, "select", lambda name=None: types.SimpleNamespace(
        implement=lambda *a, **k: {"outcome": "achieved", "summary": "", "evidence": []}))
    ended = []
    monkeypatch.setattr(cli, "send_memory_state", lambda *a, **k: ended.append(1))
    link = ServedPlugin()
    link.auth_token = "aura-session"
    thread = threading.Thread(target=lambda: pytest.raises(KeyboardInterrupt, cli.cmd_serve, link,
                                                           types.SimpleNamespace(path=None, model=None, control=None)),
                              daemon=True)
    thread.start()
    assert wait_until(lambda: any("models" in f["run_choices"] for f in link.frames("account")))
    rc = link.frames("account")[-1]["run_choices"]
    assert rc["models"][0] == OWN_ENTRY and rc["chosen"] == {"agent": "claude", "model": OPUS, "own": True}
    before = len(ended)
    link.messages.put({"type": "start", "run": {"kind": "goal", "goal": "Sell three crops", **rc["chosen"]}})
    assert wait_until(lambda: len(ended) > before, seconds=10)
    time.sleep(0.2)
    link.done.set()
    thread.join(5)
    starts = [body for url, body in fake.calls if url.endswith("/api/autopilot/runs")]
    assert starts == [{"kind": "goal", "mode": "playtest", "project": "Farm", "project_key": "Farm"}]
    assert not [f for f in link.frames("status") if "can't" in f["text"] or "Aura plays" in f["text"]]


def test_a_pair_saved_before_the_list_stays_valid_and_autopilot_s_own_can_be_picked_back(signed_in):
    signed_in.machine.prefs.write_text(json.dumps({"access": "aura", "run_choice": {
        "aura": {"agent": "claude", "model": OPUS}}}))  # (saved with the one item, before Aura's list)
    aura_with_list(signed_in)
    assert account.state(Link())["run_choices"]["chosen"] == {"agent": "claude", "model": OPUS, "own": True}
    link = Link()
    account.handle(link, {"type": "save_preferences", "run_choice": {"agent": "opencode", "model": "auto"}}, None)
    assert link.frames("account")[-1]["run_choices"]["chosen"] == {"agent": "opencode", "model": "auto", "own": False}
    link = Link()
    account.handle(link, {"type": "save_preferences", "run_choice": {"agent": "claude", "model": OPUS}}, None)
    assert link.frames("preferences_saved") == [{"type": "preferences_saved", "ok": True}]
    assert link.frames("account")[-1]["run_choices"]["chosen"] == {"agent": "claude", "model": OPUS, "own": True}


def test_serve_s_model_flag_still_sets_what_the_run_box_starts_on_through_aura(signed_in):
    signed_in.machine.prefs.write_text(json.dumps({"access": "aura", "run_choice": {
        "aura": {"agent": "opencode", "model": "auto"}}}))
    aura_with_list(signed_in)
    assert account.state(Link())["run_choices"]["chosen"] == {"agent": "opencode", "model": "auto", "own": False}
    run_choice.started_with("claude-sonnet-5")  # (as on the base: --model before the remembered pair)
    rc = account.state(Link())["run_choices"]
    assert rc["chosen"] == {"agent": "claude", "model": "claude-sonnet-5", "own": True}
    assert rc["models"][0] == {"id": "claude-sonnet-5", "label": "Autopilot's own (claude-sonnet-5)",
                               "agents": ["claude"], "playable": True, "own": True}
    run_choice.started_with(None)


# -- an idle while, the fetch thread's guard, the own pair, the Aura app check ----------------------------------------


def test_a_saved_pick_still_plays_after_a_long_idle_when_aura_is_healthy(signed_in, monkeypatch, played):
    """No account frame for longer than a kept list is shown: the run start asks Aura for the list again (one fetch)
    and posts the pick when Aura still lists it, never a key from a list too old to trust."""
    link = Link()
    link.auth_token = "aura-session"
    aura_with_list(signed_in, link)
    signed_in.now[0] += account.MODELS_KEEP_SECONDS + 1  # (an idle editor: no account frame since)
    assert account.aura_models(link) is None
    fake = started_aura()
    monkeypatch.setattr(cli.aura.requests, "Session", fake)
    cli.run_prompt(link, "Sell three crops", choice={"agent": "opencode", "model": "deepseek-v4-pro"})
    assert fake.calls[0][1]["model"] == "deepseek-v4-pro"
    assert len(signed_in.asked) == 2  # (asked once more, by the run start)
    assert not [f for f in link.frames("status") if "can't" in f["text"] or "isn't here" in f["text"]]


def test_after_a_long_idle_with_aura_down_the_run_plays_autopilot_s_own_and_says_so(signed_in, monkeypatch, played):
    link = Link()
    link.auth_token = "aura-session"
    aura_with_list(signed_in, link)
    signed_in.now[0] += account.MODELS_KEEP_SECONDS + 1
    signed_in.answer = ("later", "HTTP 503")
    fake = started_aura()
    monkeypatch.setattr(cli.aura.requests, "Session", fake)
    cli.run_prompt(link, "Sell three crops", choice={"agent": "opencode", "model": "deepseek-v4-pro"})
    assert "model" not in fake.calls[0][1] and len(signed_in.asked) == 2
    said = [f["text"] for f in link.frames("status") if "Autopilot's own model" in f["text"]]
    assert len(said) == 1, link.sent


def test_a_read_that_fails_once_in_the_fetch_thread_leaves_the_list_asked_for_later(signed_in, monkeypatch, capsys):
    """Not a dead thread: one log line, and the next account frame asks Aura."""
    real, failed, died = account.aura_models, [], []
    monkeypatch.setattr(threading, "excepthook", lambda args: died.append(args.exc_type.__name__))

    def aura_models(link=None):
        if threading.current_thread().name == "aura-models" and not failed:
            failed.append(1)
            raise OSError("the account couldn't be read")
        return real(link)

    monkeypatch.setattr(account, "aura_models", aura_models)
    link = Link()
    account.send_state(link)
    assert wait_until(lambda: failed and not account._models["asking"])
    account.send_state(link)
    assert wait_until(lambda: len(signed_in.asked) == 1), signed_in.asked
    assert died == []
    said = [line for line in capsys.readouterr().out.splitlines() if "model list" in line]
    assert len(said) == 1 and "OSError" in said[0], said


def test_a_connection_s_own_session_changing_hides_the_list(signed_in):
    link = Link()
    link.auth_token = "session-of-one-account"
    aura_with_list(signed_in, link)
    assert "opus-5.5" in keys_shown(link)
    link.auth_token = "session-of-another"
    assert account.aura_models(link) is None and "opus-5.5" not in keys_shown(link)


def test_an_own_model_with_an_aura_key_is_listed_beside_aura_s_entry_and_each_posts_its_own(signed_in, monkeypatch,
                                                                                             played):
    """AUTOPILOT_MODEL is one of Aura's keys: Autopilot's own entry stays first (told apart by its "own" flag, not its
    id) and Aura's entry stays too. Picking Autopilot's own asks Aura for no model; picking Aura's asks for its key."""
    signed_in.machine.write(AUTOPILOT_AGENT="claude", TYPESAFE_API_KEY="dummy-decision-0001",
                            ANTHROPIC_API_KEY="dummy-anthropic-0001", AUTOPILOT_MODEL="opus-5.5")
    link = Link()
    link.auth_token = "aura-session"
    aura_with_list(signed_in, link)
    rc = account.state(link)["run_choices"]
    assert rc["models"][0] == {"id": "opus-5.5", "label": "Autopilot's own (opus-5.5)", "agents": ["claude"],
                               "playable": True, "own": True}
    assert [m for m in rc["models"][1:] if m["id"] == "opus-5.5"][0]["label"] == "Claude Opus 5.5"  # (Aura's)
    assert rc["chosen"] == {"agent": "claude", "model": "opus-5.5", "own": True}
    fake = started_aura()
    monkeypatch.setattr(cli.aura.requests, "Session", fake)
    cli.run_prompt(link, "Sell three crops", choice={"agent": "claude", "model": "opus-5.5", "own": True})
    cli.run_prompt(link, "Sell three crops", choice={"agent": "claude", "model": "opus-5.5"})  # (no flag: own)
    cli.run_prompt(link, "Sell three crops", choice={"agent": "claude", "model": "opus-5.5", "own": False})
    starts = [body for url, body in fake.calls if url.endswith("/api/autopilot/runs")]
    assert ["model" in b for b in starts] == [False, False, True] and starts[2]["model"] == "opus-5.5"
    assert not [f for f in link.frames("status") if "can't" in f["text"]]
    # Saved: Aura's entry is remembered as Aura's, and the run box starts on it
    saver = Link()
    saver.auth_token = "aura-session"
    account.handle(saver, {"type": "save_preferences",
                           "run_choice": {"agent": "claude", "model": "opus-5.5", "own": False}}, None)
    assert saver.frames("preferences_saved") == [{"type": "preferences_saved", "ok": True}]
    assert saver.frames("account")[-1]["run_choices"]["chosen"] == {"agent": "claude", "model": "opus-5.5",
                                                                    "own": False}


@pytest.mark.parametrize("setup", ["nothing", "aura_key_in_autopilot_env", "serve_model_auto",
                                   "model_aura_lists_for_another_agent", "model_aura_does_not_list"])
def test_a_user_who_never_picks_posts_what_the_base_posts_in_every_setup(signed_in, monkeypatch, tmp_path, setup):
    """Through the serve loop, Aura's list loaded: whatever Autopilot's own model is, the run box starts on it, it is
    an entry the frame offers, and a plugin sending the frame's pair posts no model and says nothing more."""
    model_flag = None
    env = {"nothing": None, "aura_key_in_autopilot_env": "opus-5.5", "serve_model_auto": None,
           "model_aura_lists_for_another_agent": "deepseek-v4-pro", "model_aura_does_not_list": "claude-sonnet-5"}
    if env[setup]:
        signed_in.machine.write(AUTOPILOT_AGENT="claude", TYPESAFE_API_KEY="dummy-decision-0001",
                                ANTHROPIC_API_KEY="dummy-anthropic-0001", AUTOPILOT_MODEL=env[setup])
    if setup == "serve_model_auto":
        model_flag = "auto"
    fake = started_aura()
    monkeypatch.setattr(cli.aura.requests, "Session", fake)
    monkeypatch.setattr(cli.codexmod, "MEMORY", str(tmp_path / "memory"))
    monkeypatch.setattr(cli, "prepare", lambda link, *a, **k: ("Farm", object()))
    monkeypatch.setattr(cli.runtime, "jev_client", lambda: None)
    given = []

    def select(name=None):
        def implement(*a, model=None, **k):
            given.append((name, model))
            return {"outcome": "achieved", "summary": "", "evidence": []}
        return types.SimpleNamespace(implement=implement)

    monkeypatch.setattr(cli.agents, "select", select)
    ended = []
    monkeypatch.setattr(cli, "send_memory_state", lambda *a, **k: ended.append(1))
    link = ServedPlugin()
    link.auth_token = "aura-session"
    thread = threading.Thread(target=lambda: pytest.raises(KeyboardInterrupt, cli.cmd_serve, link,
                                                           types.SimpleNamespace(path=None, model=model_flag,
                                                                                 control=None)), daemon=True)
    thread.start()
    assert wait_until(lambda: any("models" in f["run_choices"] for f in link.frames("account")))
    rc = next(f for f in reversed(link.frames("account")) if "models" in f["run_choices"])["run_choices"]
    own = model_flag or env[setup] or OPUS
    assert rc["models"][0]["id"] == own and rc["models"][0]["own"] is True
    assert rc["chosen"] == {"agent": "claude", "model": own, "own": True}
    before = len(ended)  # (serve sends the memory state once at its start)
    link.messages.put({"type": "start", "run": {"kind": "goal", "goal": "Sell three crops", **rc["chosen"]}})
    assert wait_until(lambda: len(ended) > before, seconds=10)
    time.sleep(0.2)
    link.done.set()
    thread.join(5)
    run_choice.started_with(None)
    starts = [body for url, body in fake.calls if url.endswith("/api/autopilot/runs")]
    assert starts == [{"kind": "goal", "mode": "playtest", "project": "Farm", "project_key": "Farm"}]
    assert given == [("claude", model_flag)]  # (Claude Code, on the model as before: serve's --model or none)
    assert not [f for f in link.frames("status") if "can't" in f["text"] or "Aura plays" in f["text"]
                or "isn't here" in f["text"]]


def test_the_own_pair_is_read_one_way_whatever_the_environment_says(signed_in, monkeypatch, played):
    """autopilot.env's AUTOPILOT_MODEL (the run box's first entry) and the environment's may differ: the pair the run
    box offered as Autopilot's own still asks Aura for no model."""
    signed_in.machine.write(AUTOPILOT_AGENT="claude", TYPESAFE_API_KEY="dummy-decision-0001",
                            ANTHROPIC_API_KEY="dummy-anthropic-0001", AUTOPILOT_MODEL="from-the-file")
    link = Link()
    link.auth_token = "aura-session"
    aura_with_list(signed_in, link)
    own = account.state(link)["run_choices"]["chosen"]
    assert own == {"agent": "claude", "model": "from-the-file", "own": True}
    fake = started_aura()
    monkeypatch.setattr(cli.aura.requests, "Session", fake)
    cli.run_prompt(link, "Sell three crops", choice=own)
    assert "model" not in fake.calls[0][1]


def test_the_aura_app_is_asked_briefly_and_once_for_a_burst_of_frames(signed_in, monkeypatch):
    """While a list is kept, the account frame asks the Aura app on this machine who is signed in: with a short
    timeout, and once for frames close together (a save sends two)."""
    asked = []
    monkeypatch.setattr(aura, "client_session", lambda *a, **k: asked.append(k.get("timeout")) or (None, None))
    link = Link()
    aura_with_list(signed_in, link)
    asked.clear()
    signed_in.now[0] += account.APP_CHECK_SECONDS + 1  # (the background fetch's own answer has gone stale)
    for _ in range(3):
        account.state(link)
    assert asked == [account.APP_CHECK_TIMEOUT]
    signed_in.now[0] += account.APP_CHECK_SECONDS + 1
    account.state(link)
    assert len(asked) == 2


@pytest.mark.parametrize("app", ["slow", "quit"])
def test_an_aura_app_slower_than_the_quick_check_keeps_the_list_one_that_quit_hides_it(signed_in, monkeypatch, app):
    """B-2: the account frame's quick ask of the Aura app (APP_CHECK_TIMEOUT) times out when the app answers slowly (it
    asks Supabase each time): the app's last answer stands for that frame, so the run box keeps Aura's list and its
    pick. An app that is gone (nothing listens: refused at once) is no answer to keep: the list is hidden."""
    import requests

    def client_session(project_path=None, http=requests, timeout=None):
        try:
            http.get("http://127.0.0.1:41200/api/validateSessionToken", timeout=timeout)
        except requests.RequestException:
            return None, None
        return "http://127.0.0.1:41200", "app-user1"

    def get(url, timeout=None):
        if answers[0] == "slow":
            raise requests.ReadTimeout("slow")
        if answers[0] == "quit":
            raise requests.ConnectionError("refused")
        return types.SimpleNamespace(status_code=200)

    answers = ["on"]
    monkeypatch.setattr(aura, "client_session", client_session)
    monkeypatch.setattr(requests, "get", get)
    link = Link()
    aura_with_list(signed_in, link)
    assert "opus-5.5" in keys_shown(link)
    answers[0] = app
    signed_in.now[0] += account.APP_CHECK_SECONDS + 1  # (the last answer is no longer reused as it is)
    if app == "slow":
        assert account.aura_models(link) is not None and "opus-5.5" in keys_shown(link)
    else:
        assert account.aura_models(link) is None


def test_the_list_a_run_start_brings_is_sent_to_the_run_box_at_once(signed_in):
    link = Link()
    link.auth_token = "aura-session"
    aura_with_list(signed_in, link)
    signed_in.now[0] += account.MODELS_KEEP_SECONDS + 1
    link.sent.clear()
    assert account.models_for_run(link) is not None
    assert [f for f in link.frames("account") if "models" in f["run_choices"]], link.sent


# -- the frame says when serve's --model set where the run box starts (a plugin that keeps a pick per project) ---------


def test_the_frame_says_when_the_model_flag_sets_where_the_run_box_starts(machine):
    """A plugin that remembers a pick of its own (per project) starts on `chosen` when the frame says the command line
    set it: --model wins over a remembered choice. Absent otherwise: an older frame is unchanged."""
    machine.prefs.write_text(json.dumps({"access": "own_keys", "run_choice": {"own_keys": {"agent": "opencode",
                                                                                           "model": OPUS}}}))
    rc = account.state(Link())["run_choices"]
    assert "command_line" not in rc and set(rc) == {"agents", "chosen"}
    run_choice.started_with("from-the-command-line")
    try:
        rc = account.state(Link())["run_choices"]
        assert rc["command_line"] is True
        assert rc["chosen"] == {"agent": "claude", "model": "from-the-command-line"}
        machine.prefs.write_text(json.dumps({"access": "aura"}))  # (through Aura, no list: the one item)
        rc = account.state(Link())["run_choices"]
        assert rc["command_line"] is True and rc["chosen"] == {"agent": "claude", "model": "from-the-command-line"}
    finally:
        run_choice.started_with(None)
    assert "command_line" not in account.state(Link())["run_choices"]
    # AUTOPILOT_MODEL is no command line: it stays below a remembered pick
    machine.write(AUTOPILOT_AGENT="claude", ANTHROPIC_API_KEY="dummy-anthropic-0001",
                  AUTOPILOT_MODEL="from-the-environment")
    assert "command_line" not in account.state(Link())["run_choices"]


def test_with_aura_s_list_the_frame_says_when_the_model_flag_sets_where_the_run_box_starts(signed_in):
    aura_with_list(signed_in)
    rc = account.state(Link())["run_choices"]
    assert "command_line" not in rc and set(rc) == {"agents", "models", "chosen"}
    run_choice.started_with("claude-sonnet-5")
    try:
        rc = account.state(Link())["run_choices"]
        assert rc["command_line"] is True
        assert rc["chosen"] == {"agent": "claude", "model": "claude-sonnet-5", "own": True}
    finally:
        run_choice.started_with(None)


def _keys(value):
    """Every key in a frame, at any depth."""
    if isinstance(value, dict):
        return set(value) | set().union(*map(_keys, value.values()))
    if isinstance(value, list):
        return set().union(set(), *map(_keys, value))
    return set()


def test_the_unreal_plugin_reads_the_run_choices_fields_the_frame_has(signed_in):
    """The names the Unreal plugin's parser reads (PlaytestAccount.cpp ParseRunChoices) are the frame's, through Aura
    with the list and with own keys, --model set or not; cost_multiplier is carried for a plugin to show, not read."""
    import pathlib

    source = (pathlib.Path(__file__).resolve().parent.parent / "plugin" / "unreal" / "Autopilot" / "Source" /
              "AutopilotPlaytest" / "Private" / "PlaytestAccount.cpp").read_text(encoding="utf-8")
    parser = source[source.index("bool ParseRunChoices("):]
    parser = parser[:parser.index("\n\t}\n")]
    read = set(re.findall(r'TEXT\("([a-z_]+)"\)', parser))
    aura_with_list(signed_in)
    run_choice.started_with("claude-sonnet-5")
    try:
        frames = [account.state(Link())["run_choices"]]
    finally:
        run_choice.started_with(None)
    frames.append(account.state(Link())["run_choices"])
    signed_in.machine.prefs.write_text(json.dumps({"access": "own_keys"}))
    frames.append(account.state(Link())["run_choices"])
    sent = set().union(*map(_keys, frames)) - {"cost_multiplier"}
    assert sent <= read, sent - read


def test_a_server_without_the_route_is_asked_again_hours_later(signed_in):
    """A 404 (an older Aura) is not asked again for MODELS_MISSING_SECONDS, then once more: the route may have shipped
    while this agent service kept running."""
    signed_in.answer = ("missing", "HTTP 404")
    account.send_state(Link())
    assert wait_until(lambda: len(signed_in.asked) == 1)
    signed_in.answer = ("ok", run_choice.aura_list(AURA_LIST))
    signed_in.now[0] += account.MODELS_MISSING_SECONDS - 1
    account.send_state(Link())
    time.sleep(0.3)
    assert len(signed_in.asked) == 1
    signed_in.now[0] += 2
    link = Link()
    account.send_state(link)
    assert wait_until(lambda: len(signed_in.asked) == 2)
    assert wait_until(lambda: account.aura_models(link) is not None)


def test_a_remembered_aura_entry_with_the_own_model_s_id_is_not_kept_once_aura_drops_it(signed_in):
    """A pair remembered for one of Aura's entries ("own": false) whose key is also Autopilot's own model's id, and
    which Aura's list no longer offers: the run box starts on Autopilot's own entry, as a run would play it."""
    signed_in.machine.write(AUTOPILOT_AGENT="claude", TYPESAFE_API_KEY="dummy-decision-0001",
                            ANTHROPIC_API_KEY="dummy-anthropic-0001", AUTOPILOT_MODEL="claude-sonnet-5")
    signed_in.machine.prefs.write_text(json.dumps({"access": "aura", "run_choice": {
        "aura": {"agent": "claude", "model": "claude-sonnet-5", "own": False}}}))
    link = Link()
    link.auth_token = "aura-session"
    aura_with_list(signed_in, link)
    rc = account.state(link)["run_choices"]
    assert "claude-sonnet-5" not in [m["id"] for m in rc["models"][1:]]  # (Aura doesn't list it)
    assert rc["chosen"] == {"agent": "claude", "model": "claude-sonnet-5", "own": True}
