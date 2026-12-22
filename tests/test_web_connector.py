"""The web connector (engines/web_connector.py) without a browser: the frame, the key names, the page server and the
protocol it speaks to the brain. Its browser side is tested on three fixture pages in tests/test_web_browser.py (needs
Playwright and a Chromium)."""

import json
import os
import queue
import threading
import urllib.error
import urllib.request

import pytest

from autopilot.engines import web_connector as wc
from autopilot.kit.geom import Vec

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "web")


def test_the_connector_turns_three_positions_and_directions_into_the_kit_frame():
    k = Vec(300.0, 100.0, 200.0)
    assert wc.kit_of({"x": 1.0, "y": 2.0, "z": -3.0}) == k
    assert wc.native_of(k) == {"x": 1.0, "y": 2.0, "z": -3.0}
    yaw, pitch = wc.yaw_pitch(wc.kit_dir({"x": 1.0, "y": 0.0, "z": 0.0}))  # looking along three's +x: the kit's right
    assert round(yaw) == 90 and round(pitch) == 0
    yaw, pitch = wc.yaw_pitch(wc.kit_dir({"x": 0.0, "y": 1.0, "z": 0.0}))  # straight up
    assert round(pitch) == 90
    assert wc.kit_extent({"x": 2.0, "y": 4.0, "z": 6.0}) == Vec(300.0, 100.0, 200.0)


def test_key_names():
    assert wc.key_name("W") == "KeyW"
    assert wc.key_name("w") == "KeyW"
    assert wc.key_name("SpaceBar") == "Space"
    assert wc.key_name("One") == "Digit1"
    assert wc.key_name("7") == "Digit7"
    assert wc.key_name("Up") == "ArrowUp"
    assert wc.key_name("LeftShift") == "ShiftLeft"
    assert wc.key_name("ArrowLeft") == "ArrowLeft"  # (a DOM code passes as it is)


def test_webgl_is_drawn_in_software_on_linux_unless_asked(monkeypatch):
    monkeypatch.delenv("AUTOPILOT_WEB_GL", raising=False)
    monkeypatch.setattr(wc.sys, "platform", "linux")
    assert "--use-angle=swiftshader" in wc.gl_flags()
    monkeypatch.setattr(wc.sys, "platform", "darwin")
    assert wc.gl_flags() == []
    monkeypatch.setenv("AUTOPILOT_WEB_GL", "swiftshader")
    assert "--enable-unsafe-swiftshader" in wc.gl_flags()
    monkeypatch.setattr(wc.sys, "platform", "linux")
    monkeypatch.setenv("AUTOPILOT_WEB_GL", "gpu")
    assert wc.gl_flags() == []


def test_import_map_goes_after_the_doctype():
    out = wc.inject("<!DOCTYPE html>\n<html><head></head></html>", "<script>X</script>")
    assert out.startswith("<!DOCTYPE html><script>X</script>")
    assert wc.inject("<html></html>", "<b>") == "<b><html></html>"
    m = wc.import_map("http://h/__three/", "http://h/__kit/")["imports"]
    assert m["three"] == "http://h/__three/build/three.module.js" and m["three/addons/"] == "http://h/__three/examples/jsm/"
    assert m["aura-kit"] == "http://h/__kit/kit.js"
    assert "aura-kit" not in wc.import_map("http://h/__three/")["imports"]


# -- the page server ---------------------------------------------------------------------------------------------------

def _get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status, r.headers.get("Content-Type"), r.read().decode("utf-8")


def test_the_page_server_injects_the_import_map_and_serves_three_and_the_kit(tmp_path):
    page = tmp_path / "page"
    page.mkdir()
    (page / "index.html").write_text("<!doctype html><script type=module src=./src/main.js></script>")
    (page / "src").mkdir()
    (page / "src" / "main.js").write_text("import 'three';")
    three = tmp_path / "three"
    (three / "build").mkdir(parents=True)
    (three / "build" / "three.module.js").write_text("export const REVISION = '186';")
    (tmp_path / "secret.txt").write_text("outside")
    server = wc.PageServer(str(page), str(three), os.path.join(FIXTURES, "_kit"))
    try:
        status, kind, html = _get(server.url)
        assert status == 200 and kind.startswith("text/html")
        assert html.startswith('<!doctype html><script type="importmap">')
        imports = json.loads(html.split('<script type="importmap">')[1].split("</script>")[0])["imports"]
        assert imports["three"] == server.url + "__three/build/three.module.js"
        assert imports["aura-kit"] == server.url + "__kit/kit.js"
        assert _get(server.url + "src/main.js")[1].startswith("text/javascript")
        assert "REVISION" in _get(server.url + "__three/build/three.module.js")[2]
        assert "createScene" in _get(server.url + "__kit/kit.js")[2]
        for escape in ("../secret.txt", "%2e%2e/secret.txt", "__three/../secret.txt", "__kit/../../secret.txt",
                       "__three/%2e%2e/secret.txt"):
            with pytest.raises(urllib.error.HTTPError):
                _get(server.url + escape)
    finally:
        server.close()


def test_a_page_with_its_own_import_map_keeps_it_alone(tmp_path):
    own = '<script type="importmap">{"imports": {"three": "./lib/three.module.js", "lil-gui": "./lib/gui.js"}}</script>'
    (tmp_path / "index.html").write_text("<!doctype html><head>" + own + "</head>")
    server = wc.PageServer(str(tmp_path), str(tmp_path), os.path.join(FIXTURES, "_kit"))
    try:
        html = _get(server.url)[2]
        assert html.count("importmap") == 1 and own in html  # (a second map would be ignored or merged under it)
    finally:
        server.close()


def test_without_a_local_three_the_page_gets_the_cdn(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html>")
    server = wc.PageServer(str(tmp_path))
    try:
        html = _get(server.url)[2]
        assert wc.THREE_CDN + "build/three.module.js" in html and "aura-kit" not in html
    finally:
        server.close()


def link(target, at):
    """A symbolic link at `at` (the test is skipped where links can't be made: Windows without the privilege)."""
    try:
        os.symlink(target, at)
    except (OSError, NotImplementedError):
        pytest.skip("this machine can't make symbolic links")


def test_safe_join_keeps_inside_the_root(tmp_path):
    root = os.path.realpath(str(tmp_path / "page"))
    os.makedirs(root)
    assert wc.safe_join(root, "a/b.js") == os.path.join(root, "a", "b.js")
    assert wc.safe_join(root, "../../etc/passwd") is None
    assert wc.safe_join(root, "a/../../x") is None
    os.makedirs(root + "-private")  # (a sibling whose name starts with the root's)
    assert wc.safe_join(root, "../page-private/x") is None
    (tmp_path / "outside.txt").write_text("outside")
    link(str(tmp_path / "outside.txt"), os.path.join(root, "link.txt"))
    assert wc.safe_join(root, "link.txt") is None  # (a link out of the folder isn't followed)
    assert wc.safe_join(root, ".env") is None and wc.safe_join(root, ".git/config") is None


def test_an_index_html_that_links_out_of_the_folder_is_not_served(tmp_path):
    page = tmp_path / "page"
    page.mkdir()
    (tmp_path / "elsewhere.html").write_text("<!doctype html><title>elsewhere</title>")
    link(str(tmp_path / "elsewhere.html"), str(page / "index.html"))
    server = wc.PageServer(str(page))
    try:
        with pytest.raises(urllib.error.HTTPError):
            _get(server.url)
    finally:
        server.close()


def test_the_page_server_serves_no_dotfiles_or_folder_listings(tmp_path):
    page = tmp_path / "page"
    (page / "src").mkdir(parents=True)
    (page / "index.html").write_text("<!doctype html>")
    (page / ".env").write_text("X=1")
    server = wc.PageServer(str(page))
    try:
        assert _get(server.url)[0] == 200
        for path in (".env", "src/", "src"):
            with pytest.raises(urllib.error.HTTPError):
                _get(server.url + path)
    finally:
        server.close()


def test_the_page_server_serves_no_link_out_of_the_folder(tmp_path):
    page = tmp_path / "page"
    page.mkdir()
    (page / "index.html").write_text("<!doctype html>")
    (tmp_path / "outside.txt").write_text("outside")
    link(str(tmp_path / "outside.txt"), str(page / "link.txt"))
    server = wc.PageServer(str(page))
    try:
        with pytest.raises(urllib.error.HTTPError):
            _get(server.url + "link.txt")
    finally:
        server.close()


# -- the protocol ------------------------------------------------------------------------------------------------------

class FakeWs:
    """The brain's end of the bridge: the frames the connector sent, and the frames it is sent (a queue)."""

    def __init__(self, frames):
        self.sent = []
        self.incoming = queue.Queue()
        for f in frames:
            self.incoming.put(f)

    def send(self, text):
        self.sent.append(json.loads(text))

    def recv(self, timeout=None):
        return json.dumps(self.incoming.get(timeout=timeout))

    def __iter__(self):
        while True:
            f = self.incoming.get(timeout=10)
            if f is None:
                return
            yield json.dumps(f)


class FakeBackend:
    """Answers ops as WebBackend does (handle -> (result, t)), records the inputs in the order they came."""

    name = "fx-page"
    t = 1.5

    def __init__(self):
        self.inputs = []
        self.emit = None

    def handle(self, op, args):
        if op == "ping":
            return {"t": self.t}, self.t
        if op == "key":
            self.inputs.append(args["key"])
            return {}, self.t
        if op == "find":
            raise wc.OpFailed(404, "no object /9")
        raise RuntimeError("boom")


def _serve(frames, share=None):
    ws, backend = FakeWs(frames), FakeBackend()
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("why", wc.serve_connection(ws, backend, share=share,
                                                                                  log=lambda s: None)))
    t.start()
    return ws, backend, t, out


def _responses(ws, n):
    import time

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        got = {f["id"]: f for f in list(ws.sent) if f.get("type") == "response"}
        if len(got) >= n:
            return got
        time.sleep(0.02)
    raise AssertionError(f"only {ws.sent}")


def test_the_connector_says_hello_as_web_and_answers_requests():
    frames = [{"type": "welcome", "session": "s1"},
              {"type": "request", "id": 1, "op": "ping"},
              {"type": "request", "id": 2, "op": "find", "args": {"name": "x"}},
              {"type": "request", "id": 3, "op": "context"}]
    ws, backend, t, out = _serve(frames, share=False)
    got = _responses(ws, 3)
    ws.incoming.put(None)
    t.join(5)
    hello = ws.sent[0]
    assert hello["type"] == "hello" and hello["engine"] == "web" and hello["project"] == "fx-page"
    assert hello["share"] is False and "pointer" in hello["features"]
    assert got[1] == {"type": "response", "id": 1, "ok": True, "result": {"t": 1.5}, "t": 1.5}
    assert got[2]["ok"] is False and got[2]["status"] == 404 and "no object" in got[2]["error"]
    assert got[3]["ok"] is False and got[3]["status"] == 500 and "boom" in got[3]["error"]
    assert out["why"] == "the brain closed the connection"


def test_the_hello_leaves_sharing_to_the_brain_unless_told():
    assert "share" not in wc.hello(FakeBackend())
    assert wc.hello(FakeBackend(), share=False)["share"] is False


def test_inputs_reach_the_page_in_the_order_they_came():
    keys = ["W", "A", "S", "D", "SpaceBar", "W", "Q", "E"]
    frames = [{"type": "welcome", "session": "s1"}] + [
        {"type": "request", "id": i, "op": "key", "args": {"key": k, "mode": "press"}} for i, k in enumerate(keys)]
    ws, backend, t, out = _serve(frames)
    _responses(ws, len(keys))
    ws.incoming.put(None)
    t.join(5)
    assert backend.inputs == keys


def test_a_brain_that_does_not_welcome_is_refused():
    ws, backend, t, out = _serve([{"type": "error", "error": "wrong protocol"}])
    t.join(5)
    assert out["why"].startswith("the brain didn't welcome the connector")


def test_the_connector_answers_every_op_the_brain_requires_of_an_engine():
    from autopilot import bridge

    missing = [op for op in bridge.required_ops({"engine": "web"}) if not hasattr(wc.WebBackend, f"op_{op}")]
    assert missing == []
    for op in ("capture", "pointer", "ui_act", "levels", "record", "detectors"):
        assert hasattr(wc.WebBackend, f"op_{op}"), op


def test_the_page_size_can_be_made_smaller_for_software_drawing(monkeypatch):
    monkeypatch.delenv("AUTOPILOT_WEB_VIEWPORT", raising=False)
    assert wc.viewport_size() == (1280, 720)
    monkeypatch.setenv("AUTOPILOT_WEB_VIEWPORT", "1000x640")
    assert wc.viewport_size() == (1000, 640)
    for bad in ("big", "0x10", "10", "-5x5"):
        monkeypatch.setenv("AUTOPILOT_WEB_VIEWPORT", bad)
        assert wc.viewport_size() == (1280, 720), bad


def test_the_probe_ships_in_the_package_and_playwright_is_the_web_extra():
    import fnmatch
    import tomllib

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "pyproject.toml"), "rb") as f:
        project = tomllib.load(f)
    data = project["tool"]["setuptools"]["package-data"]["autopilot"]
    assert os.path.isfile(wc.PROBE_FILE)
    assert any(fnmatch.fnmatch("engines/web_probe.js", pattern) for pattern in data)
    # (1.47.0 on 3.12, for its Chromium build; it doesn't install on 3.13 and later, where 1.55.0 does)
    assert project["project"]["optional-dependencies"]["web"] == ["playwright==1.47.0; python_version < '3.13'",
                                                                  "playwright==1.55.0; python_version >= '3.13'"]


# -- inputs without a browser (a stand-in page) ----------------------------------------------------------------------

class FakeMouse:
    def __init__(self, log):
        self.log = log

    def move(self, x, y, steps=1):
        self.log.append(("move", x, y))

    def down(self, button="left"):
        self.log.append(("down", button))

    def up(self, button="left"):
        self.log.append(("up", button))


class FakeKeyboard:
    def __init__(self, log):
        self.log = log

    def press(self, key, delay=0):
        self.log.append(("press", key))

    def down(self, key):
        self.log.append(("kdown", key))

    def up(self, key):
        self.log.append(("kup", key))


class FakePage:
    def __init__(self):
        self.log = []
        self.mouse, self.keyboard = FakeMouse(self.log), FakeKeyboard(self.log)

    def wait_for_timeout(self, ms):
        pass


def bare_backend(page=True):
    """A WebBackend with no browser behind it: calls run on the caller's thread, the probe records what it is asked."""
    import time

    b = object.__new__(wc.WebBackend)
    b.viewport, b.pointer_at, b.held, b.held_buttons = (1280, 720), None, {}, {}
    b.lock, b.t0, b.running = threading.Lock(), time.monotonic(), page
    b.page = FakePage() if page else None
    b.call = lambda fn, timeout=60.0: fn()
    b.probe = lambda op, args=None: b.page.log.append(("probe", op)) or {}
    return b


def test_turning_one_way_for_long_keeps_every_mouse_move_the_same_way():
    b = bare_backend()
    for _ in range(200):  # 200 x 10 counts x 2 px: 4000 px to the right, three page widths
        b.handle("key", {"key": "MouseX", "mode": "press", "value": 10})
    x, swallowing, seen = 640.0, False, 0
    for entry in b.page.log:
        if entry == ("probe", "swallow_moves"):
            swallowing = True
        elif entry == ("probe", "feel_moves"):
            swallowing = False
        elif entry[0] == "move":
            if not swallowing:
                assert entry[1] - x == pytest.approx(20.0), entry  # (what the page feels: always +20 px)
                seen += 1
            x = entry[1]
            assert 0 <= entry[1] <= 1279 and entry[2] == 360
    assert seen == 200


def test_inputs_before_the_page_is_open_are_a_409():
    b = bare_backend(page=False)
    for op, args in (("key", {"key": "W", "mode": "press"}), ("key", {"key": "MouseX", "value": 1}),
                     ("key", {"key": "LeftMouseButton", "mode": "press"}), ("pointer", {"screen_x": 0, "screen_y": 0}),
                     ("ui_act", {"id": "#walk"})):
        with pytest.raises(wc.OpFailed) as e:
            b.handle(op, args)
        assert e.value.status == 409, op


def test_a_press_of_a_held_key_lets_go_of_the_hold():
    b = bare_backend()
    b.handle("key", {"key": "W", "mode": "hold", "seconds": 5})
    b.handle("key", {"key": "W", "mode": "press"})
    assert b.held == {}
    assert b.page.log == [("kdown", "KeyW"), ("kup", "KeyW"), ("press", "KeyW")]


def test_a_browser_that_cannot_start_fails_at_once_with_its_reason(monkeypatch, tmp_path):
    import sys
    import time
    import types

    (tmp_path / "index.html").write_text("<!doctype html>")

    def no_browser():
        raise RuntimeError("Executable doesn't exist: run playwright install chromium")

    fake = types.ModuleType("playwright.sync_api")
    fake.sync_playwright = no_browser
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake)
    t0 = time.monotonic()
    with pytest.raises(RuntimeError, match="playwright install chromium"):
        wc.WebBackend(str(tmp_path))
    assert time.monotonic() - t0 < 5
    assert wc.main(["connect", "--project", str(tmp_path), "--url", "ws://127.0.0.1:9/v1/bridge", "--retry", "0"]) == 2


def test_broken_links_and_links_out_of_the_page_folder_are_left_out_of_the_codex(tmp_path):
    from autopilot import engines

    page = tmp_path / "page"
    (page / "src").mkdir(parents=True)
    (page / "index.html").write_text("<!doctype html>")
    (page / "src" / "main.js").write_text("")
    (tmp_path / "notes.txt").write_text("outside")
    link(str(page / "gone.js"), str(page / "broken.js"))
    link(str(tmp_path / "notes.txt"), str(page / "notes.txt"))
    link(str(page / "src" / "main.js"), str(page / "alias.js"))  # (a link inside the folder is kept)
    out = tmp_path / "codex"
    assert engines.get("web").copy_source(str(page), str(out)) == 3
    assert not (out / "notes.txt").exists() and (out / "alias.js").exists()


def test_a_hold_the_page_refused_is_not_counted_as_held():
    b = bare_backend()

    def refuse(key):
        raise ValueError(f"Unknown key: {key}")

    b.page.keyboard.down = refuse
    with pytest.raises(ValueError):
        b.handle("key", {"key": "NoSuchKey", "mode": "hold", "seconds": 5})
    assert b.held == {}


def test_a_press_of_a_held_mouse_button_lets_go_of_the_hold():
    b = bare_backend()
    b.handle("key", {"key": "LeftMouseButton", "mode": "hold", "seconds": 5})
    b.handle("key", {"key": "LeftMouseButton", "mode": "press"})
    assert b.held_buttons == {}
    assert [e for e in b.page.log if e[0] in ("down", "up")] == [("down", "left"), ("up", "left"), ("down", "left"),
                                                                 ("up", "left")]


def test_a_job_whose_caller_gave_up_is_not_run_later():
    import time

    b = object.__new__(wc.WebBackend)
    b.jobs = queue.Queue()
    b.thread = threading.Thread(target=b._serve_jobs, daemon=True)
    b.thread.start()
    gate, ran = threading.Event(), []
    with pytest.raises(wc.OpFailed) as e:
        b.call(lambda: gate.wait(5), timeout=0.1)  # (a page that doesn't answer)
    assert e.value.status == 504
    with pytest.raises(wc.OpFailed):
        b.call(lambda: ran.append("key down"), timeout=0.1)  # (queued behind it: given up too)
    gate.set()
    assert b.call(lambda: "answered", timeout=2) == "answered"
    time.sleep(0.1)
    assert ran == []  # (the key isn't pressed once nobody waits for it)
    b.jobs.put(None)
    b.thread.join(2)


def test_drawing_less_is_asked_from_the_environment_and_off_by_default():
    assert wc.draw_config({}) == {}
    assert wc.draw_config({"AUTOPILOT_WEB_PIXEL_RATIO": "0.5", "AUTOPILOT_WEB_LEAN": "1"}) == {"pixelRatio": 0.5,
                                                                                              "lean": True}
    for bad in ({"AUTOPILOT_WEB_PIXEL_RATIO": "0"}, {"AUTOPILOT_WEB_PIXEL_RATIO": "9"},
                {"AUTOPILOT_WEB_PIXEL_RATIO": "half"}, {"AUTOPILOT_WEB_LEAN": "0"}):
        assert wc.draw_config(bad) == {}, bad

