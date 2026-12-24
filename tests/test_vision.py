"""Looking at the game's picture (autopilot/vision.py): the recording's latest frames kept, an episode's frames sent
with the agent's questions (never the request) to a vision model of the agent's provider, the description back as
text, and a claim about how something looks settled only on one; the user alerted when the picture can't be looked
at."""

import base64
import http.server
import json
import os
import threading

import pytest

from autopilot import cli, media, telemetry, vision
from autopilot.agents import session


@pytest.fixture
def game():
    from test_autopilot import FakeLink

    from autopilot.kit.game import Game

    return Game(FakeLink())


class Upstream:
    """A vision model's API on this machine: Anthropic's Messages (/v1/messages), OpenAI's chat completions
    (/chat/completions) and Gemini's generateContent (/models/<model>:generateContent). refuse: models answered 400 as
    Aura's relay answers an unpriced one."""

    def __init__(self, refuse=()):
        self.seen = []  # (path, headers, body)
        up = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                up.seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                model = body.get("model") or self.path.rpartition("/models/")[2].partition(":")[0]
                if model in refuse:
                    self.answer(400, {"type": "error", "error": {"type": "invalid_request_error",
                                                                 "message": f"Model not available through Aura: "
                                                                            f"{model}"}})
                elif self.path.endswith(":generateContent"):
                    self.answer(200, {"candidates": [{"content": {"role": "model", "parts": [
                        {"text": "weighing the frames", "thought": True}, {"text": "1. A flag waves."}]},
                        "finishReason": "STOP"}], "modelVersion": model,
                        "usageMetadata": {"promptTokenCount": 700, "candidatesTokenCount": 20,
                                          "thoughtsTokenCount": 5, "cachedContentTokenCount": 100}})
                elif self.path.endswith("/v1/messages"):
                    self.answer(200, {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"],
                                      "content": [{"type": "text", "text": "1. The arm swings down."}],
                                      "stop_reason": "end_turn", "stop_sequence": None,
                                      "usage": {"input_tokens": 900, "output_tokens": 40}})
                else:
                    self.answer(200, {"id": "c1", "model": body["model"],
                                      "choices": [{"message": {"role": "assistant", "content": "1. A door opens."}}],
                                      "usage": {"prompt_tokens": 800, "completion_tokens": 30}})

            def answer(self, status, data):
                raw = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()


@pytest.fixture
def upstream():
    u = Upstream()
    yield u
    u.close()


class FakeRecorder:
    """A media.Recorder's face to the describer: its frames, whether the plugin captures, its fps."""

    def __init__(self, features=("media",), received=True):
        self.link = type("L", (), {"hello": {"features": list(features)}})()
        self.frames = vision.Frames()
        self.started = bool(received)
        self.received = 10 if received else 0
        self.problem = None if received else "recording couldn't start: no picture: the game's window is minimized"
        self.fps = media.FPS
        self.asked = []

    def set_fps(self, fps):
        self.asked.append(fps)
        self.fps = fps

    def missing(self):
        return self.problem


def frames(rec, n=20, wall0=100.0, t0=5.0, step=0.2):
    for i in range(n):
        rec.frames.add(f"jpeg{i}".encode(), t0 + i * step, wall0 + i * step, 960, 540)


def keys(monkeypatch, **env):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "OPENAI_API_KEY", "CODEX_API_KEY",
                 "OPENAI_BASE_URL", "OPENROUTER_API_KEY", "OPENROUTER_BASE_URL", "AUTOPILOT_VISION_MODEL",
                 "GEMINI_API_KEY", "GOOGLE_BASE_URL", "GOOGLE_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)


# -- the frames ----------------------------------------------------------------------------------------------------

def test_the_latest_frames_are_kept_up_to_their_limit():
    kept = vision.Frames(limit=30)
    for i in range(5):
        kept.add(b"0123456789", t=float(i), wall=100.0 + i)
    assert [f["t"] for f in kept.items] == [2.0, 3.0, 4.0] and kept.bytes == 30
    assert kept.dropped_before == 101.0
    assert [f["t"] for f in kept.between(102.5, 104.0)] == [3.0, 4.0]


def test_the_frames_described_are_spread_from_first_to_last():
    assert vision.pick(list(range(10)), 4) == [0, 3, 6, 9]
    assert vision.pick(list(range(3)), 8) == [0, 1, 2]
    assert vision.pick(list(range(9)), 1) == [4]


def test_the_recorder_keeps_its_frames_and_films_closer_when_asked(tmp_path):
    from test_telemetry import SendLink, jpeg

    link = SendLink({"project": "fake", "features": ["media"]})
    with media.Recorder(link, str(tmp_path)) as rec:
        for n in range(3):
            link.frame_listeners[0]({"n": n, "t": 1.0 + n, "wall": 50.0 + n, "width": 64, "height": 48,
                                     "jpeg": base64.b64encode(jpeg()).decode()})
        d = vision.Describer(rec, "anthropic")
        with d.filming(40) as changed:  # (more than the most: the most)
            assert changed and rec.fps == vision.FILM_FPS[1]
        assert rec.fps == media.FPS
    starts = [a["fps"] for op, a in link.requests if op == "record" and a["action"] == "start"]
    assert starts == [media.FPS, vision.FILM_FPS[1], media.FPS]  # (a start while recording: the new settings)
    assert [f["t"] for f in rec.frames.items] == [1.0, 2.0, 3.0] and rec.frames.items[0]["width"] == 64


def test_an_episode_filmed_closely_is_a_video(tmp_path):
    # run_harness frames_fps: the episode is filmed at that rate, a float once the describer has bounded it (8.0); the
    # episode's video was made at it, and PyAV refused every frame of a float rate: the run had no recording
    import av
    from test_telemetry import SendLink, jpeg

    link = SendLink({"project": "fake", "features": ["media"]})
    with media.Recorder(link, str(tmp_path)) as rec:
        d = vision.Describer(rec, "anthropic")
        with d.filming(8) as changed:
            assert changed and rec.fps == 8.0 and isinstance(rec.fps, float)
            rec.begin(1)
            for n in range(6):
                link.frame_listeners[0]({"n": n, "t": 1.0 + n * 0.125, "wall": 50.0 + n * 0.125, "width": 64,
                                         "height": 48, "jpeg": base64.b64encode(jpeg(shade=30 * n)).decode()})
            rec.end(1)
    assert rec.kept == 6 and rec.missing() is None
    shown = rec.shown()
    assert shown["episode"] == 1 and shown["seconds"] > 0
    with av.open(shown["video"]) as video:
        assert len(list(video.decode(video=0))) == 7  # (its 6 frames and the end held)


# -- which model looks ------------------------------------------------------------------------------------------------

def test_each_provider_has_its_vision_model_or_says_why_not(monkeypatch):
    keys(monkeypatch, ANTHROPIC_API_KEY="sk-a", OPENAI_API_KEY="sk-o", OPENROUTER_API_KEY="sk-r")
    (wire, root, key, model, _), why = vision.route("anthropic", "claude-opus-5-5")
    assert (wire, root, key, model, why) == ("anthropic", "https://api.anthropic.com", "sk-a", vision.MODEL, None)
    route, _ = vision.route("openai", "gpt-6.1-sol")
    assert route[0] == "openai" and route[3] == "gpt-6.1-sol"  # (the agent's own model looks)
    assert vision.route("openrouter")[0][3] == vision.OPENROUTER_MODEL
    assert vision.route("deepseek") == (None, vision.NO_VISION["deepseek"])
    assert vision.route("google")[0] is None and "no google key" in vision.route("google")[1]
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9/anthropic/")  # (the run's proxy, Aura's relay)
    monkeypatch.setenv("AUTOPILOT_VISION_MODEL", "claude-other")
    route, _ = vision.route("anthropic")
    assert route[1] == "http://127.0.0.1:9/anthropic" and route[3] == "claude-other"


def test_a_gateway_of_the_openai_wire_looks_through_its_own_root(monkeypatch):
    """A provider this file has no entry for — a self-hosted gateway, a company proxy — serves the OpenAI wire: with
    OPENAI_BASE_URL and OPENAI_API_KEY set, its own pictures-capable model describes the frames. Without them, no."""
    keys(monkeypatch, OPENAI_API_KEY="sk-g")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:9/gw/v1")
    route, why = vision.route("gateway")
    assert why is None and route[0] == "openai" and route[1] == "http://127.0.0.1:9/gw/v1"
    assert route[2] == "sk-g"
    monkeypatch.delenv("OPENAI_BASE_URL")
    assert vision.route("gateway") == (None, "no model of gateway is known to look at pictures")


def test_what_cant_look_is_known_as_the_run_starts(monkeypatch):
    keys(monkeypatch, ANTHROPIC_API_KEY="sk-a")
    assert vision.Describer(FakeRecorder(), "anthropic").cannot() is None
    headless = vision.Describer(FakeRecorder(features=()), "anthropic")
    assert "headless" in headless.cannot() and "window shown" in headless.alert(headless.cannot())
    blind = vision.Describer(FakeRecorder(), "deepseek")
    assert "DeepSeek" in blind.cannot() and "choose an LLM provider" in blind.alert(blind.cannot())
    hidden = vision.Describer(FakeRecorder(received=False), "anthropic")
    assert hidden.cannot() is None and "minimized" in hidden.unavailable()


# -- describing ---------------------------------------------------------------------------------------------------

def test_frames_are_described_with_the_questions_only(upstream, monkeypatch, tmp_path):
    keys(monkeypatch, ANTHROPIC_API_KEY="sk-a", ANTHROPIC_BASE_URL=upstream.url)
    rec = FakeRecorder()
    frames(rec)
    usage = telemetry.Usage()
    d = vision.Describer(rec, "anthropic", "claude-opus-5-5", usage=usage, log=str(tmp_path))
    text, ok = d.describe(100.0, 104.0, ["What does the left arm do?"], count=4, t0=6.0, t1=8.0, label="episode 2")
    assert ok and "The arm swings down" in text and "episode 2" in text
    path, headers, body = upstream.seen[0]
    assert path == "/v1/messages" and headers["x-api-key"] == "sk-a" and body["model"] == vision.MODEL
    assert body["output_config"] == {"effort": vision.EFFORT} and body["system"] == vision.SYSTEM
    parts = body["messages"][0]["content"]
    images = [p for p in parts if p["type"] == "image"]
    assert len(images) == 4 and base64.b64decode(images[0]["source"]["data"]) == b"jpeg5"  # (t 6.0: frame 5)
    assert base64.b64decode(images[-1]["source"]["data"]) == b"jpeg15"  # (t 8.0)
    asked = parts[-1]["text"]
    assert "1. What does the left arm do?" in asked and vision.SWEEP in asked
    assert "Frame 2: time 6.60 s (0.60 s after the one before)" in [p.get("text") for p in parts]
    assert usage.totals()["llm"]["input"] == 900  # (not through the run's proxy: counted here)
    line = json.loads((tmp_path / vision.LOG).read_text(encoding="utf-8"))
    assert line["questions"] == ["What does the left arm do?"] and [f["t"] for f in line["frames"]][0] == 6.0
    assert "jpeg" not in json.dumps(line["frames"])


def test_a_model_auras_relay_refuses_falls_back_to_the_agents(monkeypatch):
    up = Upstream(refuse=("claude-unpriced",))
    try:
        keys(monkeypatch, ANTHROPIC_API_KEY="run-token", ANTHROPIC_BASE_URL=up.url,
             AUTOPILOT_VISION_MODEL="claude-unpriced")
        rec = FakeRecorder()
        frames(rec)
        d = vision.Describer(rec, "anthropic", "claude-opus-5-5")
        assert d.describe(100.0, 104.0, ["What moves?"])[1]
        assert d.describe(100.0, 104.0, ["What moves?"])[1]
        assert [b["model"] for _, _, b in up.seen] == ["claude-unpriced", vision.FALLBACK, vision.FALLBACK]
        refused = Upstream(refuse=(vision.FALLBACK,))  # (the fallback itself refused: the agent is told)
        try:
            monkeypatch.setenv("ANTHROPIC_BASE_URL", refused.url)
            monkeypatch.delenv("AUTOPILOT_VISION_MODEL")
            text, ok = vision.Describer(rec, "anthropic").describe(100.0, 104.0, ["?"])
            assert not ok and "couldn't be described" in text and len(refused.seen) == 1
        finally:
            refused.close()
    finally:
        up.close()


def test_openai_compatible_providers_get_data_urls(upstream, monkeypatch):
    keys(monkeypatch, OPENAI_API_KEY="sk-o", OPENAI_BASE_URL=upstream.url, GEMINI_API_KEY="g",
         GOOGLE_BASE_URL=upstream.url)
    rec = FakeRecorder()
    frames(rec, n=3)
    text, ok = vision.Describer(rec, "openai", "gpt-6.1-sol").describe(0, 1e12, ["What opens?"])
    assert ok and "A door opens" in text
    path, headers, body = upstream.seen[0]
    assert path == "/chat/completions" and headers["authorization"] == "Bearer sk-o"
    assert body["model"] == "gpt-6.1-sol" and body["max_completion_tokens"] == vision.MAX_TOKENS
    pictures = [p for p in body["messages"][1]["content"] if p["type"] == "image_url"]
    assert len(pictures) == 3 and pictures[0]["image_url"]["url"] == "data:image/jpeg;base64," + base64.b64encode(
        b"jpeg0").decode()
    keys(monkeypatch, OPENROUTER_API_KEY="sk-r", OPENROUTER_BASE_URL=upstream.url)
    assert vision.Describer(rec, "openrouter").describe(0, 1e12, ["?"])[1]
    assert upstream.seen[1][0] == "/chat/completions" and "max_tokens" in upstream.seen[1][2]


def test_google_is_asked_on_geminis_own_api(upstream, monkeypatch):
    """Google's models describe through generateContent (Aura's relay for Google takes nothing else): the system text,
    the frames as inline_data after their labels, the key in x-goog-api-key; the answer's text without its thinking,
    its usage counted (thinking as output, cached tokens apart)."""
    keys(monkeypatch, GEMINI_API_KEY="run-token", GOOGLE_BASE_URL=upstream.url + "/v1beta/")
    rec = FakeRecorder()
    frames(rec, n=3)
    usage = telemetry.Usage()
    d = vision.Describer(rec, "google", "gemini-4-argon", usage=usage, model="gemini-3.1-flash-lite")
    text, ok = d.describe(0, 1e12, ["What waves?"])
    assert ok and text.endswith("\n1. A flag waves.") and "weighing" not in text
    path, headers, body = upstream.seen[0]
    assert path == "/v1beta/models/gemini-3.1-flash-lite:generateContent" and headers["x-goog-api-key"] == "run-token"
    assert "authorization" not in headers
    assert body["systemInstruction"] == {"parts": [{"text": vision.SYSTEM}]}
    assert body["generationConfig"] == {"maxOutputTokens": vision.MAX_TOKENS}
    (content,) = body["contents"]
    assert content["role"] == "user" and content["parts"][1] == {"text": "Frame 1: time 5.00 s"}
    pictures = [p["inline_data"] for p in content["parts"] if "inline_data" in p]
    assert len(pictures) == 3
    assert pictures[0] == {"mime_type": "image/jpeg", "data": base64.b64encode(b"jpeg0").decode()}
    assert "1. What waves?" in content["parts"][-1]["text"]
    assert usage.snapshot() == [{"kind": "llm", "model": "gemini-3.1-flash-lite", "calls": 1, "input": 600,
                                 "output": 25, "cache_read": 100, "cache_write": 0}]
    # (a model named "models/..." is asked by its name; a user's own Google key goes the same way)
    keys(monkeypatch, GOOGLE_API_KEY="the-users-own", GOOGLE_BASE_URL=upstream.url)
    assert vision.Describer(rec, "google", "models/gemini-4-argon").describe(0, 1e12, ["?"])[1]
    assert upstream.seen[1][0] == "/models/gemini-4-argon:generateContent"
    assert upstream.seen[1][1]["x-goog-api-key"] == "the-users-own"


def test_geminis_usage_and_pictures_are_read_as_the_others_are():
    body = {"modelVersion": "gemini-3.1-flash-lite", "usageMetadata": {
        "promptTokenCount": 50, "candidatesTokenCount": 7, "thoughtsTokenCount": 3, "cachedContentTokenCount": 20}}
    assert telemetry.llm_usage(body) == ("gemini-3.1-flash-lite", {"input": 30, "output": 10, "cache_read": 20,
                                                                    "cache_write": 0})
    assert telemetry.llm_usage({"usageMetadata": {"promptTokenCount": 4}})[1]["input"] == 4
    sse = telemetry.SSE()  # (a streamed generateContent: its last chunk has the whole usage)
    for chunk in ({"candidates": [], "modelVersion": "gemini-x", "usageMetadata": {"promptTokenCount": 1}},
                  {"candidates": [], "modelVersion": "gemini-x", "usageMetadata": {"promptTokenCount": 9,
                                                                                   "candidatesTokenCount": 2}}):
        sse.feed(b"data: " + json.dumps(chunk).encode() + b"\r\n\r\n")
    assert telemetry.llm_usage(sse.result()) == ("gemini-x", {"input": 9, "output": 2, "cache_read": 0,
                                                              "cache_write": 0})
    kept = telemetry.without_pictures({"contents": [{"parts": [{"inline_data": {"mime_type": "image/jpeg",
                                                                                "data": "QUJD" * 10}}]}]})
    assert kept["contents"][0]["parts"][0]["inline_data"]["data"] == "<image/jpeg: 30 bytes>"


def test_a_gemini_call_through_the_runs_proxy_is_counted_there_once(upstream, monkeypatch):
    usage = telemetry.Usage()
    proxy = telemetry.LLMProxy(usage)
    try:
        proxy.route("google", upstream.url + "/v1beta")
        keys(monkeypatch, GEMINI_API_KEY="run-token", GOOGLE_BASE_URL=proxy.url("google"))
        rec = FakeRecorder()
        frames(rec, n=2)
        d = vision.Describer(rec, "google", usage=usage, proxied=proxy.url(""), model="gemini-3.1-flash-lite")
        assert d.describe(0, 1e12, ["?"])[1]
        assert upstream.seen[0][0] == "/v1beta/models/gemini-3.1-flash-lite:generateContent"
        assert upstream.seen[0][1]["x-goog-api-key"] == "run-token"
        assert usage.totals()["llm"]["calls"] == 1 and usage.totals()["llm"]["output"] == 25
    finally:
        proxy.close()


def test_the_model_aura_names_wins_and_is_never_swapped_for_opus(monkeypatch):
    """Aura's relay refuses every model but the one it named for the run: it beats AUTOPILOT_VISION_MODEL and the
    provider's default, and when it fails the agent is told (no FALLBACK)."""
    keys(monkeypatch, ANTHROPIC_API_KEY="run-token", AUTOPILOT_VISION_MODEL="claude-other", OPENAI_API_KEY="run-token",
         GEMINI_API_KEY="run-token")
    assert vision.route("anthropic", "claude-opus-5-5", " claude-sonnet-5-5 ")[0][3] == "claude-sonnet-5-5"
    assert vision.route("anthropic", "claude-opus-5-5", None)[0][3] == "claude-other"
    assert vision.route("openai", "gpt-6.1-sol", "gpt-6-mini")[0][3] == "gpt-6-mini"
    route, _ = vision.route("google", None, "gemini-3.1-flash-lite")
    assert route[0] == "gemini" and route[3] == "gemini-3.1-flash-lite"
    up = Upstream(refuse=("claude-sonnet-5-5",))
    try:
        keys(monkeypatch, ANTHROPIC_API_KEY="run-token", ANTHROPIC_BASE_URL=up.url)
        rec = FakeRecorder()
        frames(rec)
        d = vision.Describer(rec, "anthropic", "claude-opus-5-5", model="claude-sonnet-5-5")
        text, ok = d.describe(100.0, 104.0, ["What moves?"])
        assert not ok and "couldn't be described" in text and "claude-sonnet-5-5" in text
        assert [b["model"] for _, _, b in up.seen] == ["claude-sonnet-5-5"] and d.route[3] == "claude-sonnet-5-5"
    finally:
        up.close()


def test_what_isnt_there_is_said_not_described(monkeypatch):
    keys(monkeypatch, ANTHROPIC_API_KEY="sk-a", ANTHROPIC_BASE_URL="http://127.0.0.1:9")
    rec = FakeRecorder()
    frames(rec)
    d = vision.Describer(rec, "anthropic")
    text, ok = d.describe(100.0, 104.0, ["?"], t0=50, t1=60, label="episode 1")
    assert not ok and "show t=5.00 to 8.80 s" in text
    text, ok = d.describe(500.0, 600.0, ["?"], label="episode 9")
    assert not ok and "No frames of episode 9" in text
    rec.frames.dropped_before = 700.0
    assert "aren't kept any more" in d.describe(500.0, 600.0, ["?"])[0]
    assert "Can't look" in vision.Describer(FakeRecorder(features=()), "anthropic").describe(0, 1, ["?"])[0]


def test_the_call_log_keeps_no_pictures():
    request = {"messages": [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD" * 10}},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + "QUJD" * 10}},
        {"type": "text", "text": "go"}]}]}
    kept = telemetry.without_pictures(request)["messages"][0]["content"]
    assert kept[0]["source"]["data"] == kept[1]["image_url"]["url"] == "<image/jpeg: 30 bytes>"
    assert kept[2] == {"type": "text", "text": "go"}
    assert request["messages"][0]["content"][0]["source"]["data"] == "QUJD" * 10  # (the request sent is unchanged)


# -- the agent's tool, the report and the user's alert ----------------------------------------------------------------

def trace(run_dir, n, wall0, wall1, t0=5.0):
    """Episode n's trace, from wall0 to wall1: its first game time t0 is its summary's t=0."""
    with open(os.path.join(run_dir, f"trace{n}.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"kind": "start", "wall": wall0}) + "\n")  # (no game time yet, as the runtime's)
        f.write(json.dumps({"kind": "obs", "wall": wall0, "t": t0}) + "\n")
        f.write(json.dumps({"kind": "end", "wall": wall1, "t": t0 + wall1 - wall0, "reason": "time"}) + "\n")


def played(game, tmp_path, monkeypatch, describer):
    from autopilot import codex

    monkeypatch.setattr(codex, "MEMORY", str(tmp_path))
    s = session.Session(game, "fake", "Verify that the guard waves", "r1")
    s.describer = describer
    s.episodes, s.played, s.most_decisions = 2, 2, 5
    trace(s.run_dir, 1, 10.0, 20.0)
    trace(s.run_dir, 2, 100.0, 104.0)
    return s


def test_describe_frames_looks_at_the_episode_asked_for(game, tmp_path, monkeypatch, upstream):
    keys(monkeypatch, ANTHROPIC_API_KEY="sk-a", ANTHROPIC_BASE_URL=upstream.url)
    rec = FakeRecorder()
    frames(rec)  # (episode 2's frames)
    s = played(game, tmp_path, monkeypatch, vision.Describer(rec, "anthropic"))
    assert "Not reported" in s.do_report({"outcome": "CONFIRMED", "summary": "x", "evidence": [], "visual": True})
    # Times are seconds from the episode's start, as its summary's t= (its first game time, 5.0, is t=0)
    text = s.describe_frames(["How does the guard's hand move?"], start=1.0, end=2.0)
    assert "frames of 6 (episode 2), at t= 1.00, " in text and s.described == 1
    told = [p.get("text") for p in upstream.seen[-1][2]["messages"][0]["content"]]
    assert "Frame 1: time 1.00 s" in told  # (the vision model is told the same times)
    # Times or episodes the agent got wrong are the agent's to fix: no alert
    wrong_times = s.describe_frames(["?"], start=50, end=60)
    assert wrong_times == ("No frames of episode 2 show t=50 to 60 s (seconds from the episode's start) (its frames "
                           "show t=0.00 to 3.80 s).")
    assert "No episode 5" in s.describe_frames(["?"], episode=5)
    assert not s.alerts
    assert "No frames of episode 1" in s.describe_frames(["?"], episode=1)
    assert "Reported" in s.do_report({"outcome": "CONFIRMED", "summary": "x", "evidence": [], "visual": True})
    # Episode 1 had no picture at all (its window minimized or hidden while it played): the user is told
    assert len(s.alerts) == 1 and "minimized or hidden" in s.alerts[0] and "window shown" in s.alerts[0]


def test_describe_frames_looks_at_another_players_frames_when_asked(game, tmp_path, monkeypatch, upstream):
    keys(monkeypatch, ANTHROPIC_API_KEY="sk-a", ANTHROPIC_BASE_URL=upstream.url)
    rec = FakeRecorder()
    frames(rec)  # (episode 2's, player 1's)
    rec.others = {2: FakeRecorder()}
    for i in range(20):  # (player 2's: its own game clock, 2 s behind player 1's at the same moment)
        rec.others[2].frames.add(f"p2-{i}".encode(), 3.0 + i * 0.2, 100.0 + i * 0.2, 960, 540)
    s = played(game, tmp_path, monkeypatch, vision.Describer(rec, "anthropic"))
    text = s.describe_frames(["How does the guard's hand move?"], start=1.0, end=2.0, player=2)
    assert "frames of 6 (episode 2, player 2), at t= 1.00, " in text and s.described == 1
    sent = upstream.seen[-1][2]["messages"][0]["content"]
    images = [base64.b64decode(p["source"]["data"]) for p in sent if p.get("type") == "image"]
    assert images and all(i.startswith(b"p2-") for i in images) and images[0] == b"p2-5"
    assert "Frame 1: time 1.00 s" in [p.get("text") for p in sent]  # (player 1's clock, as the agent asked)
    assert s.events[-1]["text"] == "Looked at player 2's frames of episode 2"
    # A player not filmed: said, no model called
    calls = len(upstream.seen)
    assert s.describe_frames(["?"], player=3) == "No frames of player 3: only players 1 and 2 are filmed in this run."
    assert len(upstream.seen) == calls
    # Player 1's, as before
    text = s.describe_frames(["?"], start=1.0, end=2.0, player=1)
    assert "frames of 6 (episode 2), at t= 1.00, " in text
    images = [base64.b64decode(p["source"]["data"]) for p in upstream.seen[-1][2]["messages"][0]["content"]
              if p.get("type") == "image"]
    assert images[0] == b"jpeg5"


def test_frames_after_the_run_read_what_it_kept_and_say_nothing(game, tmp_path, monkeypatch):
    rec = FakeRecorder()
    frames(rec)  # (episode 2's)
    s = played(game, tmp_path, monkeypatch, vision.Describer(rec, "deepseek"))
    s.looks_itself = True
    events = len(s.events)
    text, jpegs = s.frames(2, start=0.0, end=1.0, count=3, live=False)
    assert len(jpegs) == 3 and jpegs[0] == b"jpeg0" and "at t= 0.00, 0.40, 1.00 s" in text
    # Episode 1 had no picture: after the run nobody is alerted, no feed line is written
    assert "No frames of episode 1" in s.frames(1, live=False)[0]
    assert len(s.events) == events and not s.alerts
    # Frames no longer in memory can't be played again once the run is over: its video has them
    rec.frames.items.clear()
    rec.frames.dropped_before = 200.0
    assert "its video in the run's media folder" in s.frames(2, live=False)[0]
    assert "play it again" in s.frames(2)[0]


def test_the_report_names_the_episode_whose_recording_is_the_runs(game, tmp_path, monkeypatch):
    s = played(game, tmp_path, monkeypatch, None)  # (2 episodes played)
    report = {"outcome": "CONFIRMED", "summary": "x", "evidence": []}
    for wrong in (0, 3, -1, "two", 1.5, True, [1]):
        refused = s.do_report({**report, "episode": wrong})
        assert refused.startswith("Not reported: episode must be") and "1 to 2" in refused and s.report is None
    assert s.do_report({**report, "episode": "1"}) == "Reported. You can stop now."
    assert s.report["episode"] == 1  # (as a number)
    with open(os.path.join(s.run_dir, "report.json"), encoding="utf-8") as f:
        assert json.load(f)["episode"] == 1
    assert session.finish(s, s.started, None, "")["episode"] == 1
    # None named: as before (the last episode's recording); no episode played: none can be named
    s.report = None
    assert s.do_report({**report, "episode": None}).startswith("Reported") and "episode" not in s.report
    s.report, s.episodes = None, 0
    refused = s.do_report({"outcome": "INCONCLUSIVE", "summary": "x", "evidence": [], "episode": 1})
    assert refused.startswith("Not reported") and "none has been played" in refused


def test_a_run_that_cant_look_alerts_the_user_and_stays_inconclusive(game, tmp_path, monkeypatch):
    keys(monkeypatch, ANTHROPIC_API_KEY="sk-a")
    s = played(game, tmp_path, monkeypatch, vision.Describer(FakeRecorder(features=()), "anthropic"))
    assert "headless" in s.looking_note() and "INCONCLUSIVE" in s.looking_note()
    assert "Can't look" in s.describe_frames(["What moves?"])
    refused = s.do_report({"outcome": "DENIED", "summary": "x", "evidence": [], "visual": True})
    assert "Not reported" in refused and "Report INCONCLUSIVE" in refused
    assert "Reported" in s.do_report({"outcome": "INCONCLUSIVE", "summary": "x", "evidence": [], "visual": True})
    assert len(s.alerts) == 1 and s.alerts[0].startswith("The recording could not be analyzed: ")
    report = session.finish(s, s.started, None, "")
    assert report["alerts"] == s.alerts
    frame = cli.result_frame(report, "Verify that the guard waves")
    assert frame["verdict"] == "INCONCLUSIVE" and frame["alerts"] == s.alerts
    assert "alerts" not in cli.result_frame({"outcome": "CONFIRMED", "summary": "x"}, "Verify that x")


def test_a_provider_without_vision_alerts_too(game, tmp_path, monkeypatch):
    keys(monkeypatch)
    s = played(game, tmp_path, monkeypatch, vision.Describer(FakeRecorder(), "deepseek"))
    assert "Reported" in s.do_report({"outcome": "INCONCLUSIVE", "summary": "x", "evidence": [], "visual": True})
    assert "DeepSeek" in s.alerts[0] and "choose an LLM provider" in s.alerts[0]


def test_an_episode_is_filmed_closer_when_asked(game, tmp_path, monkeypatch):
    rec = FakeRecorder()
    s = played(game, tmp_path, monkeypatch, vision.Describer(rec, "anthropic"))
    monkeypatch.setattr(session.Session, "_run_harness", lambda self, *a: f"played at {rec.fps}")
    assert s.run_harness(10, frames_fps=15) == "played at 15.0" and rec.fps == media.FPS
    assert s.run_harness(10) == f"played at {media.FPS}" and rec.asked == [15.0, media.FPS]


def test_every_agent_has_the_tool():
    from autopilot.agents import toolserver

    names = [n for n, _, _ in session.TOOL_SPECS]
    assert "describe_frames" in names and set(toolserver.TOOLS) == set(names)
    report = dict((n, s) for n, _, s in session.TOOL_SPECS)["report"]
    assert "visual" in report["properties"] and set(session.REPORT_FIELDS) == set(report["properties"])
    assert "describe_frames" in session.SYSTEM
