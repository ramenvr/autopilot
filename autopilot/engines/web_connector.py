"""A three.js page (a Slice, or any page that draws with three.js), played in a headless Chromium through Playwright:
the engine "web". No plugin runs inside the page: this connector stands in for one, as engines/roblox_connector.py does
for Roblox Studio. It serves the page's folder over HTTP on this machine, opens it in Chromium with a small probe added
to every document before the page's scripts (engines/web_probe.js), connects out to the brain over the bridge's
WebSocket, says hello as engine "web", and answers the protocol's requests:

- reads (context, find, transforms, pose, view, screen, ui, rc) are calls into the probe (page.evaluate): the scene
  graph three.js announces to window.__THREE_DEVTOOLS__, the camera the renderer drew with last, the page's HTML
  interface, and what a Slice exposes (AuraSlice.expose: game.get("slice", "<name>"));
- inputs: Playwright's keyboard and mouse (trusted events at the page, as a player's);
- the session: start and restart load the page afresh; `capture` is a screenshot (JPEG stills);
- the errors the page logs (console errors, uncaught exceptions): `log` events and log_error findings.

Playwright's sync API keeps to the thread that started it: every call into the browser runs on one thread (the
backend's queue), in the order the requests came, so a held key and its release reach the page in order.

three.js's frame: x right, y up, -z forward (a camera at rest), the page's units (metres by convention), right-handed.
The kit's: X forward, Y right, Z up, centimetres:
    kit (X, Y, Z) = 100 * (-z, x, y);  kit yaw = -deg(rotation.y);  kit pitch = deg(rotation.x)
"""

import base64
import http.server
import json
import math
import os
import queue
import re
import sys
import threading
import time
import urllib.parse

from ..kit.geom import Vec, wrap

HERE = os.path.dirname(os.path.abspath(__file__))
PROBE_FILE = os.path.join(HERE, "web_probe.js")
CM = 100.0  # centimetres per three.js unit (metres by convention)
VIEWPORT = (1280, 720)  # the page's size in pixels; AUTOPILOT_WEB_VIEWPORT ("1000x640") sets another
EVAL_SECONDS = 10.0  # how long game.call("page", "eval", ...) waits for a promise it answers to settle
LOAD_SECONDS = 20.0  # how long a start waits for the page to draw with three.js
# The CDN the Aura Slice server's import map points at (when no local three.js folder is given)
THREE_VERSION = "0.186.1"
THREE_CDN = f"https://cdn.jsdelivr.net/npm/three@{THREE_VERSION}/"
INPUT_OPS = ("key", "input", "pointer", "ui_act", "move")
MOUSE_BUTTONS = {"LeftMouseButton": "left", "RightMouseButton": "right", "MiddleMouseButton": "middle"}
PIXELS_PER_COUNT = 2.0  # pointer pixels one MouseX / MouseY count moves (a page turns its camera from movementX/Y)
DIGITS = ("Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")
# FKey names (what the kit and every plugin use) as Playwright's key names, where they differ
KEYS = {"SpaceBar": "Space", "BackSpace": "Backspace", "LeftShift": "ShiftLeft", "RightShift": "ShiftRight",
        "LeftControl": "ControlLeft", "RightControl": "ControlRight", "LeftAlt": "AltLeft", "RightAlt": "AltRight",
        "LeftCmd": "MetaLeft", "RightCmd": "MetaRight", "Up": "ArrowUp", "Down": "ArrowDown", "Left": "ArrowLeft",
        "Right": "ArrowRight", "Tilde": "Backquote", "Hyphen": "Minus", "Equals": "Equal", "Semicolon": "Semicolon",
        "Comma": "Comma", "Period": "Period", "Slash": "Slash", "Backslash": "Backslash", "Apostrophe": "Quote",
        "LeftBracket": "BracketLeft", "RightBracket": "BracketRight", "CapsLock": "CapsLock",
        **{d: f"Digit{i}" for i, d in enumerate(DIGITS)}}
INPUT_NOTES = [
    "Keys and clicks are Playwright's: trusted keyboard and mouse events at the page, as a player's browser sends "
    "them. "
    "Key names: FKey names (W, SpaceBar, LeftShift, Up...) or the DOM's own codes (KeyW, Space, ArrowUp).",
    f"MouseX / MouseY move the pointer by {PIXELS_PER_COUNT:g} pixels a count (pages turn their camera from the "
    "mouse's movementX / movementY); pointer lock is stood in for (the page is told it has the lock).",
    "game.get('slice', name) reads what the Slice exposes (AuraSlice.expose); game.get('slice') reads all of it.",
    "game.call('page', 'eval', args=['<JavaScript expression>']) evaluates JavaScript in the page and answers its "
    "value (research only: a harness should play through inputs).",
    "There is no character: game.pose() is the camera's (the one the page drew with last).",
]


class OpFailed(Exception):
    def __init__(self, status, error):
        super().__init__(f"{status}: {error}")
        self.status, self.error = status, error


# -- the kit frame -------------------------------------------------------------------------------------------------

def kit_of(v):
    """A three.js position or velocity ({"x","y","z"}) in the kit's frame (a Vec, cm)."""
    n = Vec.of(v)
    return None if n is None else Vec(-CM * n.z, CM * n.x, CM * n.y)


def native_of(v):
    k = Vec.of(v)
    return {"x": k.y / CM, "y": k.z / CM, "z": -k.x / CM}


def kit_dir(v):
    n = Vec.of(v)
    return None if n is None else Vec(-n.z, n.x, n.y)


def kit_extent(size):
    """A three.js box size (full) as the kit's half extent (cm)."""
    s = Vec.of(size) or Vec()
    return Vec(abs(s.z), abs(s.x), abs(s.y)) * (CM / 2.0)


def yaw_pitch(forward):
    if forward is None or forward.length < 1e-9:
        return 0.0, 0.0
    return (math.degrees(math.atan2(forward.y, forward.x)),
            math.degrees(math.atan2(forward.z, math.hypot(forward.x, forward.y))))


def gl_flags():
    """Chromium's WebGL: AUTOPILOT_WEB_GL "swiftshader" (drawn in software, as on a Linux machine with no GPU) or
    "gpu" (the machine's own). Default: swiftshader on Linux, the GPU elsewhere (Playwright's macOS Chromium has no
    SwiftShader: WebGL fails there with it)."""
    default = "swiftshader" if sys.platform.startswith("linux") else "gpu"
    mode = (os.environ.get("AUTOPILOT_WEB_GL") or default).lower()
    return ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] if mode == "swiftshader" else []


def viewport_size():
    """The page's size: AUTOPILOT_WEB_VIEWPORT ("<width>x<height>", e.g. a smaller page drawn faster in software), else
    VIEWPORT."""
    m = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", os.environ.get("AUTOPILOT_WEB_VIEWPORT") or "")
    if m and int(m.group(1)) > 0 and int(m.group(2)) > 0:
        return int(m.group(1)), int(m.group(2))
    return VIEWPORT


def draw_config(env=None):
    """How the probe draws the page (window.__apConfig), for a machine that draws in software; all off by default:
    AUTOPILOT_WEB_PIXEL_RATIO (the most device pixels per CSS pixel, 0.1 to 4: 0.5 draws a quarter of the pixels),
    AUTOPILOT_WEB_LEAN=1 (shadow maps, post-processing passes and multisample antialiasing off while Autopilot
    plays)."""
    env = os.environ if env is None else env
    cfg = {}
    try:
        ratio = float(env.get("AUTOPILOT_WEB_PIXEL_RATIO") or 0)
        if 0.1 <= ratio <= 4:
            cfg["pixelRatio"] = ratio
    except ValueError:
        pass
    if (env.get("AUTOPILOT_WEB_LEAN") or "").strip().lower() in ("1", "true", "on", "yes"):
        cfg["lean"] = True
    return cfg


def key_name(key):
    """An FKey name (or a DOM code) as Playwright's key."""
    k = str(key)
    if k in KEYS:
        return KEYS[k]
    if len(k) == 1 and k.isalpha():
        return "Key" + k.upper()
    if len(k) == 1 and k.isdigit():
        return "Digit" + k
    return k


# -- serving the page ----------------------------------------------------------------------------------------------

def import_map(three_url, kit_url=None):
    imports = {"three": three_url + "build/three.module.js", "three/addons/": three_url + "examples/jsm/"}
    if kit_url:
        imports.update({"aura-kit": kit_url + "kit.js", "aura-kit/": kit_url})
    return {"imports": imports}


OWN_IMPORT_MAP = re.compile(r"<script\b[^>]*\btype\s*=\s*[\"']?importmap", re.I)


def inject(html, block):
    """The page's HTML with block put right after its doctype (where Aura's Slice server puts its import map)."""
    m = re.match(r"\s*<!doctype[^>]*>", html, re.I)
    return html[:m.end()] + block + html[m.end():] if m else block + html


class PageServer:
    """The page's folder over HTTP on 127.0.0.1 (a free port): its index.html with the import map Aura's Slice server
    injects (three, three/addons/, and aura-kit when a kit folder is given; none when the page has its own), three.js
    from a local folder (an npm package's) or the CDN, and the kit at /__kit/."""

    def __init__(self, folder, three_dir=None, kit_dir=None):
        self.folder, self.three_dir, self.kit_dir = os.path.abspath(folder), three_dir, kit_dir
        server = self

        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def translate_path(self, path):
                """The file a URL path names (None: none that may be served)."""
                p = urllib.parse.unquote(path.split("?", 1)[0].split("#", 1)[0])
                for prefix, root in (("/__three/", server.three_dir), ("/__kit/", server.kit_dir)):
                    if root and p.startswith(prefix):
                        return safe_join(root, p[len(prefix):])
                return safe_join(server.folder, p.lstrip("/"))

            def send_head(self):
                """Files only: no folder listings, nothing outside the folders served, no dotfiles (a 404)."""
                path = self.translate_path(self.path)
                if path is None or not os.path.isfile(path):
                    self.send_error(404)
                    return None
                return super().send_head()

            def do_GET(self):
                p = self.path.split("?", 1)[0]
                if p in ("/", "/index.html"):
                    index = safe_join(server.folder, "index.html")
                    try:
                        if index is None:
                            raise OSError("index.html is outside the page's folder")
                        with open(index, encoding="utf-8") as f:
                            html = f.read()
                    except OSError:
                        self.send_error(404)
                        return
                    # (a page with its own import map keeps it alone: Chromium takes one map, or merges a second under
                    # the first, and the page knows its own imports)
                    data = (html if OWN_IMPORT_MAP.search(html) else inject(html, server.head())).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(data)
                    return
                super().do_GET()

            def end_headers(self):
                self.send_header("Cache-Control", "no-store")
                super().end_headers()

        Handler.extensions_map = {**Handler.extensions_map, ".js": "text/javascript", ".mjs": "text/javascript"}
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        threading.Thread(target=self.httpd.serve_forever, name="web-page-server", daemon=True).start()

    def head(self):
        three = self.url + "__three/" if self.three_dir else THREE_CDN
        kit = self.url + "__kit/" if self.kit_dir else None
        return f'<script type="importmap">{json.dumps(import_map(three, kit))}</script>'

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def safe_join(root, rel):
    """root/rel when it stays inside root, links resolved; None for a path out of it (.., a link out) or a dotfile."""
    parts = [p for p in rel.replace("\\", "/").split("/") if p not in ("", ".")]
    if any(p.startswith(".") for p in parts):  # (.. and dotfiles: .env, .git)
        return None
    real = os.path.realpath(root)
    full = os.path.realpath(os.path.join(real, *parts))
    try:
        return full if os.path.commonpath([real, full]) == real else None
    except ValueError:  # (another drive)
        return None


# -- the backend ---------------------------------------------------------------------------------------------------

class WebBackend:
    """The protocol's requests answered in a headless Chromium (Playwright) showing the page."""

    def __init__(self, folder, three_dir=None, kit_dir=None, headless=True, emit=None, viewport=None,
                 console_file=None, draw=None, frames_file=None):
        from .web import Web

        self.engine = Web()
        self.folder = os.path.abspath(folder)
        self.server = PageServer(self.folder, three_dir, kit_dir)
        self.emit = emit or (lambda event: None)
        self.viewport = viewport or viewport_size()
        self.draw = draw_config() if draw is None else dict(draw)
        self.frames_file = frames_file
        self.headless = headless
        self.console_file = console_file
        self.jobs = queue.Queue()
        self.running = False
        self.t0 = time.monotonic()
        self.held = {}  # Playwright key -> lease end (time.monotonic())
        self.held_buttons = {}
        self.pointer_at = None
        self.detectors_on = True
        self.findings_seen = set()
        self.async_errors = []
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.started = threading.Event()
        self.start_error = None
        self.thread = threading.Thread(target=self._browser_thread, name="web-browser", daemon=True)
        self.thread.start()
        if not self.started.wait(60) or self.start_error:
            self.server.close()
            raise self.start_error or RuntimeError("the browser didn't start in 60 s")
        threading.Thread(target=self._lease_worker, name="web-leases", daemon=True).start()
        if self.frames_file:
            threading.Thread(target=self._frame_worker, name="web-frames", daemon=True).start()

    @property
    def t(self):
        return round(time.monotonic() - self.t0, 3)

    def _frame_worker(self):
        """Every half second: the page's real frame times since the last read, a JSON line each to frames_file."""
        while not self.stopped.wait(0.5):
            if not self.page or not self.running:
                continue
            try:
                f = self.call(lambda: self.page and self.page.evaluate("window.__ap && window.__ap.op('frames')"),
                              timeout=30) or {}
            except Exception:
                continue
            with open(self.frames_file, "a", encoding="utf-8") as out:
                out.write(json.dumps({"wall": round(time.time(), 3), "t": self.t, "real": f.get("real"),
                                      "intervals": f.get("intervals") or [], "pixel_ratio": f.get("pixel_ratio"),
                                      "lean": f.get("lean")}) + "\n")

    # -- the browser's thread ------------------------------------------------------------------------------------

    def _browser_thread(self):
        self.page = None
        try:
            from playwright.sync_api import sync_playwright

            with open(PROBE_FILE, encoding="utf-8") as f:
                probe = f.read()
            self.pw = sync_playwright().start()
            self.browser = self.pw.chromium.launch(headless=self.headless, args=gl_flags() + [
                "--autoplay-policy=no-user-gesture-required", "--mute-audio", "--hide-scrollbars"])
            self.context = self.browser.new_context(viewport={"width": self.viewport[0], "height": self.viewport[1]})
            self.context.add_init_script(f"window.__apConfig = {json.dumps(self.draw)};")
            self.context.add_init_script(probe)
        except BaseException as e:  # (no Playwright, no Chromium: the caller raises it, at once)
            self.start_error = e
            self.started.set()
            return
        self.started.set()
        self._serve_jobs()
        try:
            self.browser.close()
            self.pw.stop()
        except Exception:
            pass

    def _serve_jobs(self):
        """The browser's thread: each call's job in turn, until close. A job whose caller gave up waiting (the page
        didn't answer in time) is not run when its turn comes: an input nobody waits for any more never lands late."""
        while True:
            job = self.jobs.get()
            if job is None:
                break
            fn, box, done = job
            if not box.get("gave_up"):
                try:
                    box["result"] = fn()
                except BaseException as e:  # (handed to the caller's thread)
                    box["error"] = e
            done.set()

    def call(self, fn, timeout=60.0):
        """fn() run on the browser's thread; its result (or its exception, raised here). A page whose own thread is
        stuck (a loop that never ends) answers nothing: each call then fails after `timeout` (504) until the run
        ends."""
        if threading.current_thread() is self.thread:
            return fn()
        box, done = {}, threading.Event()
        self.jobs.put((fn, box, done))
        if not done.wait(timeout):
            box["gave_up"] = True
            raise OpFailed(504, "the browser didn't answer in time")
        if "error" in box:
            raise box["error"]
        return box.get("result")

    def probe(self, op, args=None):
        def run():
            if not self.page:
                raise OpFailed(409, "the page isn't open: start the session first")
            return self.page.evaluate("([op, args]) => window.__ap.op(op, args)", [op, args or {}])

        try:
            return self.call(run) or {}
        except OpFailed:
            raise
        except Exception as e:
            msg = str(e).split("\n")[0]
            raise OpFailed(404 if "no object" in msg or "exposes no" in msg else 500, msg) from None

    # -- answering -------------------------------------------------------------------------------------------------

    def handle(self, op, args=None):
        fn = getattr(self, f"op_{op}", None)
        if fn is None:
            raise OpFailed(400, f"unknown op {op}")
        return fn(args or {}), self.t

    def post(self, op, args=None, on_done=None):
        """An input, answered in order (the browser's thread is one queue)."""
        try:
            result, error = self.handle(op, args), None
        except Exception as e:
            result, error = None, e
        if on_done:
            on_done(result, error)

    # -- the session -----------------------------------------------------------------------------------------------

    def _open(self):
        def run():
            self._release_now()
            if self.page:
                try:
                    self.page.close()
                except Exception:
                    pass
            self.findings_seen.clear()  # (the same error in the fresh page is a finding again)
            self.page = self.context.new_page()
            self.page.on("console", self._console)
            self.page.on("pageerror", lambda e: self._log("Error", f"uncaught: {e}"))
            self.page.goto(self.server.url, wait_until="load", timeout=30000)
            self.t0 = time.monotonic()
            # (a new page's mouse is at its corner: taken to the middle, unfelt, where pointer() says it is)
            x, y = self.viewport[0] / 2, self.viewport[1] / 2
            self.page.evaluate("window.__ap && window.__ap.op('swallow_moves')")
            try:
                self.page.mouse.move(x, y)
            finally:
                self.page.evaluate("window.__ap && window.__ap.op('feel_moves')")
            self.pointer_at = (x, y)

        self.call(run)
        self.running = True
        deadline = time.monotonic() + LOAD_SECONDS
        c = {}
        while time.monotonic() < deadline:
            c = self.probe("context")
            if c.get("drawn"):
                break
            time.sleep(0.2)
        self.emit({"kind": "session", "t": 0.0, "running": True, "scene": self.name})
        return c

    @property
    def name(self):
        return self.engine.project_name(self.folder)

    def op_session(self, args):
        action = args.get("action") or "status"
        if action == "status":
            return {"running": self.running, "loading": False, "map": self.name}
        if action in ("start", "restart"):
            if action == "start" and self.running:
                return {"running": True, "map": self.name}
            c = self._open()
            return {"running": True, "map": self.name, "drawn": bool(c.get("drawn"))}
        if action == "stop":
            def run():
                self._release_now()
                if self.page:
                    self.page.close()
                    self.page = None
            self.call(run)
            self.running = False
            self.emit({"kind": "session", "t": self.t, "running": False, "scene": self.name})
            return {"running": False}
        raise OpFailed(400, f"session: unknown action {action}")

    def op_ping(self, args):
        return {"t": self.t}

    def op_levels(self, args):
        return {"levels": [self.name], "open": self.name, "playing": self.name if self.running else ""}

    def op_pause(self, args):
        return {"paused": False, "why": "the page runs on while the agent reads and thinks"}

    def op_timestep(self, args):
        raise OpFailed(501, "web: no fixed time step")

    def op_record(self, args):
        if args.get("action") == "stop":
            return {"recording": False}
        raise OpFailed(501, "web: no video yet, only stills (capture)")

    def op_detectors(self, args):
        if isinstance(args.get("enabled"), bool):
            self.detectors_on = args["enabled"]
        return {}

    # -- reads -----------------------------------------------------------------------------------------------------

    def op_context(self, args):
        c = self.probe("context") if self.running else {}
        return {"world": c.get("title") or self.name, "character": "", "controller": "",
                "camera_manager": c.get("camera") or "", "player": "", "game_time": self.t,
                "project_dir": self.folder, "controls": [], "tags": [], "exposed": c.get("exposed") or [],
                "three": {"scenes": c.get("scenes"), "renderers": c.get("renderers"), "drawn": c.get("drawn"),
                          "objects": c.get("objects")},
                "input": {"notes": INPUT_NOTES, "keys": True}}

    def op_find(self, args):
        return self.probe("find", {k: args[k] for k in ("class", "name", "limit", "things") if k in args})

    def op_transforms(self, args):
        objects = list(args.get("objects") or [])
        got = (self.probe("transforms", {"objects": objects}) or {}).get("objects") or {}
        out = {}
        for path in objects:
            t = got.get(path)
            if not t:
                out[path] = None
                continue
            rot = t.get("rotation") or {}
            out[path] = {"location": kit_of(t["location"]).ue(), "center": kit_of(t.get("center")).ue(),
                         "extent": kit_extent(t.get("size")).ue(), "velocity": kit_of(t.get("velocity") or {}).ue(),
                         "rotation": {"Pitch": math.degrees(float(rot.get("x", 0.0))),
                                      "Yaw": wrap(-math.degrees(float(rot.get("y", 0.0)))),
                                      "Roll": math.degrees(float(rot.get("z", 0.0)))},
                         "active": t.get("active")}
        return {"objects": out}

    def op_pose(self, args):
        p = self.probe("pose")
        if not p.get("at"):
            return {"at": None}
        yaw, pitch = yaw_pitch(kit_dir(p.get("look")))
        return {"at": kit_of(p["at"]).ue(), "eye": kit_of(p["at"]).ue(), "yaw": yaw, "pitch": pitch,
                "velocity": {"X": 0.0, "Y": 0.0, "Z": 0.0}, "on_ground": None, "camera": p.get("camera")}

    def op_movement(self, args):
        return {}

    def op_view(self, args):
        a = {"max_count": args.get("max_count"), "only": args.get("only")}
        if args.get("max_distance"):
            a["max_distance"] = float(args["max_distance"]) / CM
        v = self.probe("view", {k: x for k, x in a.items() if x is not None})
        for t in v.get("visible") or []:
            t["center"] = kit_of(t["center"]).ue()
            t["size"] = (kit_extent(t["size"]) * 2).ue()
            t["distance"] = float(t["distance"]) * CM
        cam = v.get("camera") or {}
        if cam.get("location") is not None:
            cam["location"] = kit_of(cam["location"]).ue()
        if cam.get("look") is not None:
            cam["look"] = kit_dir(cam["look"]).ue()
        return v

    def op_screen(self, args):
        return self.probe("screen")

    def op_ui(self, args):
        return self.probe("ui")

    def op_rc(self, args):
        """game.get / props / set / call / describe on scene paths ("/2:Player/0:Mesh"), on "slice" (what the Slice
        exposes) and on "page" (call "eval")."""
        verb, body = args.get("verb"), args.get("body") or {}
        if verb == "probe":
            return {}
        path = str(body.get("objectPath") or "")
        if verb == "describe":
            return self.probe("describe", {"path": path})
        if verb == "property":
            prop = body.get("propertyName")
            if body.get("access") == "WRITE_ACCESS":
                self.probe("set", {"path": path, "prop": prop, "value": (body.get("propertyValue") or {}).get(prop)})
                return {}
            got = self.probe("get", {"path": path, "prop": prop})
            return got.get("value") if not prop and isinstance(got.get("value"), dict) else {prop: got.get("value")}
        if verb == "call":
            fn = body.get("functionName")
            params = dict(body.get("parameters") or {})
            given = list(params.pop("args", None) or [])
            if path == "page" and fn == "eval":
                code = given[0] if given else params.get("code")
                return self.probe("eval", {"code": str(code or ""), "timeout_ms": int(EVAL_SECONDS * 1000)})
            raise OpFailed(400, f"web: call {fn} on {path}: only game.call('page', 'eval', args=[expression])")
        raise OpFailed(400, f"rc: unknown verb {verb}")

    def op_watch(self, args):
        objects, seconds = list(args.get("objects") or []), float(args.get("seconds") or 1.0)
        if not objects:
            time.sleep(min(seconds, 0.05))
            return {"changes": []}
        moved = float(args.get("moved") or 2.0) * 100.0
        first = self.op_transforms({"objects": objects})["objects"]
        changes, found = [], set()
        t0 = time.monotonic()
        while time.monotonic() - t0 < seconds:
            time.sleep(min(0.25, max(0.0, seconds - (time.monotonic() - t0))))
            now = self.op_transforms({"objects": objects})["objects"]
            for o in objects:
                a, b = first.get(o) or {}, now.get(o) or {}
                if a and not b and (o, "gone") not in found:
                    found.add((o, "gone"))
                    changes.append({"t": self.t, "object": o, "what": "gone"})
                if a.get("location") and b.get("location") and (o, "moved") not in found:
                    if Vec.of(a["location"]).dist(Vec.of(b["location"])) > moved:
                        found.add((o, "moved"))
                        changes.append({"t": self.t, "object": o, "what": "moved"})
        return {"changes": changes}

    # -- pictures --------------------------------------------------------------------------------------------------

    def op_capture(self, args):
        quality = int(args.get("quality") or 80)

        def run():
            if not self.page:
                raise OpFailed(409, "the page isn't open")
            return self.page.screenshot(type="jpeg", quality=quality)

        data = self.call(run)
        return {"jpeg": base64.b64encode(data).decode("ascii"), "width": self.viewport[0],
                "height": self.viewport[1], "t": self.t}

    # -- inputs ----------------------------------------------------------------------------------------------------

    def pointer(self):
        return self.pointer_at or (self.viewport[0] / 2, self.viewport[1] / 2)

    def _need_page(self):
        if not self.page:
            raise OpFailed(409, "the page isn't open: start the session first")

    def op_key(self, args):
        key, mode = str(args.get("key") or ""), args.get("mode") or "press"
        if mode == "release_all":
            self.call(self._release_now)
            return {}
        if not key:
            return {}
        if mode == "release":
            return self._let_go(key)
        self._need_page()
        if key in ("MouseX", "MouseY"):
            if mode == "press":
                self._mouse_by(float(args.get("value") or 0.0) * PIXELS_PER_COUNT, key == "MouseX")
            return {}
        if key in ("MouseScrollUp", "MouseScrollDown", "MouseWheelAxis"):
            delta = float(args.get("value") or 1.0) * (-1 if key == "MouseScrollDown" else 1)
            self.call(lambda: self.page.mouse.wheel(0, -100 * delta))
            return {}
        if key in MOUSE_BUTTONS:
            return self._button(MOUSE_BUTTONS[key], mode, float(args.get("lease") or 0.6), args.get("seconds"))
        name = key_name(key)
        lease = time.monotonic() + float(args.get("seconds") or args.get("lease") or 0.6)
        if mode == "press":
            with self.lock:
                was = self.held.pop(name, None)
            if was is not None:  # (a press of a held key ends the hold)
                self.call(lambda: self.page.keyboard.up(name))
            self.call(lambda: self.page.keyboard.press(name, delay=60))
        elif mode == "hold":
            with self.lock:
                new = name not in self.held
                if not new:
                    self.held[name] = max(self.held[name], lease)
            if new:  # (counted as held once the page has it down: a key the page refused isn't)
                self.call(lambda: self.page.keyboard.down(name))
                with self.lock:
                    self.held[name] = max(self.held.get(name, 0.0), lease)
        return {}

    def _let_go(self, key):
        if key in MOUSE_BUTTONS:
            return self._button(MOUSE_BUTTONS[key], "release", 0.0)
        name = key_name(key)
        with self.lock:
            was = self.held.pop(name, None)
        if was is not None and self.page:
            self.call(lambda: self.page.keyboard.up(name))
        return {}

    def _mouse_by(self, d, horizontal):
        """The pointer d pixels right (horizontal) or up: the page feels a move of exactly d. A move that would leave
        the page first takes the pointer back to its middle, unfelt (the probe holds back the mouse's move events)."""
        w, h = self.viewport
        x, y = self.pointer()
        nx, ny = (x + d, y) if horizontal else (x, y - d)
        if not (0 <= nx <= w - 1 and 0 <= ny <= h - 1):  # (the page hears no move outside its pixels)
            x, y = w / 2, h / 2
            self.probe("swallow_moves")
            try:
                self.call(lambda: self.page.mouse.move(x, y))
            finally:
                self.probe("feel_moves")
            nx, ny = (min(max(x + d, 0), w - 1), y) if horizontal else (x, min(max(y - d, 0), h - 1))
        self.call(lambda: self.page.mouse.move(nx, ny, steps=4))
        self.pointer_at = (nx, ny)

    def _button(self, button, mode, lease, seconds=None):
        if mode != "release":
            self._need_page()
        x, y = self.pointer()

        def at():
            self.page.mouse.move(x, y)

        if mode == "press":
            with self.lock:
                was = self.held_buttons.pop(button, None)
            if was is not None:  # (a press of a held button ends the hold)
                self.call(lambda: self.page.mouse.up(button=button))
            self.call(lambda: (at(), self.page.mouse.down(button=button), self.page.wait_for_timeout(60),
                               self.page.mouse.up(button=button)))
        elif mode == "hold":
            end = time.monotonic() + float(seconds or lease)
            with self.lock:
                new = button not in self.held_buttons
                if not new:
                    self.held_buttons[button] = end
            if new:  # (counted as held once the page has it down)
                self.call(lambda: (at(), self.page.mouse.down(button=button)))
                with self.lock:
                    self.held_buttons[button] = end
        elif mode == "release":
            with self.lock:
                was = self.held_buttons.pop(button, None)
            if was is not None and self.page:
                self.call(lambda: self.page.mouse.up(button=button))
        return {}

    def op_input(self, args):
        if args.get("mode") == "release":
            return {}
        raise OpFailed(404, f"web: no named input actions ({args.get('action')!r}): press its keys")

    def op_pointer(self, args):
        self._need_page()
        w, h = self.viewport
        if "screen_x" in args:
            sx, sy = float(args.get("screen_x") or 0.0), float(args.get("screen_y") or 0.0)
            x, y = (sx + 1) / 2 * w, (1 - sy) / 2 * h
            on = abs(sx) <= 1 and abs(sy) <= 1
        elif "x" in args and "y" in args and not args.get("object") and args.get("world") is None:
            x, y = float(args["x"]), h - float(args["y"])
            on = 0 <= x <= w and 0 <= y <= h
            sx, sy = x / w * 2 - 1, 1 - y / h * 2
        else:
            a = {"object": args["object"]} if args.get("object") else {"world": native_of(args.get("world"))}
            p = self.probe("point", a)
            x, y, on = float(p.get("x") or 0.0), float(p.get("y") or 0.0), bool(p.get("on_screen"))
            sx, sy = x / w * 2 - 1, 1 - y / h * 2
        self.pointer_at = (x, y)
        self.call(lambda: self.page.mouse.move(x, y, steps=4))
        return {"screen_x": sx, "screen_y": sy, "x": x, "y": h - y, "on_screen": on}

    def op_ui_act(self, args):
        self._need_page()
        target, action = str(args.get("id") or ""), args.get("action") or "click"

        def run():
            loc = self.page.locator(target).first
            if action in ("click", "double_click", "right_click") or action == "set" and loc.evaluate(
                    "e => e.type === 'checkbox'"):
                box = loc.bounding_box(timeout=5000)  # (a click takes the mouse to the middle of its box)
                if box:
                    self.pointer_at = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            if action in ("click", "double_click", "right_click"):
                if action == "double_click":
                    loc.dblclick(timeout=5000)
                else:
                    loc.click(button="right" if action == "right_click" else "left", timeout=5000)
            elif action == "set":
                value = args.get("text") if args.get("text") is not None else args.get("value")
                kind = loc.evaluate("e => e.tagName.toLowerCase() + ':' + (e.type || '')")
                if kind.startswith("select"):
                    loc.select_option(str(value))
                elif kind.endswith(":checkbox"):
                    loc.set_checked(bool(value))
                elif kind.endswith(":range"):
                    loc.evaluate("(e, v) => { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true}));"
                                 " e.dispatchEvent(new Event('change', {bubbles: true})); }", str(value))
                else:
                    loc.fill(str(value if value is not None else ""))
            else:
                raise OpFailed(400, f"ui_act: web clicks and sets only ({action})")

        try:
            self.call(run)
        except OpFailed:
            raise
        except Exception as e:
            raise OpFailed(404, f"ui_act {target}: {str(e).splitlines()[0]}") from None
        return {"ok": True, "id": target}

    def op_move(self, args):
        raise OpFailed(501, "web: no navigation (there is no character): press the page's keys")

    def _release_now(self):
        with self.lock:
            keys, buttons = list(self.held), list(self.held_buttons)
            self.held.clear()
            self.held_buttons.clear()
        if not self.page:
            return
        for k in keys:
            try:
                self.page.keyboard.up(k)
            except Exception:
                pass
        for b in buttons:
            try:
                self.page.mouse.up(button=b)
            except Exception:
                pass

    def _lease_worker(self):
        """Lets go of a held key whose lease ran out (the brain stopped renewing it)."""
        while not self.stopped.wait(0.05):
            now = time.monotonic()
            with self.lock:
                keys = [k for k, end in self.held.items() if end < now]
                buttons = [b for b, end in self.held_buttons.items() if end < now]
                for k in keys:
                    self.held.pop(k, None)
                for b in buttons:
                    self.held_buttons.pop(b, None)
            for k in keys:
                try:
                    self.call(lambda k=k: self.page and self.page.keyboard.up(k), timeout=10)
                except Exception:
                    pass
            for b in buttons:
                try:
                    self.call(lambda b=b: self.page and self.page.mouse.up(button=b), timeout=10)
                except Exception:
                    pass

    # -- the page's errors -----------------------------------------------------------------------------------------

    def _console(self, msg):
        if msg.type in ("error", "warning"):
            self._log("Error" if msg.type == "error" else "Warning", msg.text)

    def _log(self, level, text):
        line = str(text)[:2000]
        if self.console_file:
            with open(self.console_file, "a", encoding="utf-8") as f:
                f.write(f"[{level}] {line}\n")
        self.emit({"kind": "log", "t": self.t, "verbosity": level, "category": "JS", "message": line})
        if level == "Error" and self.detectors_on:
            sig = "log_error:" + re.sub(r"\d+", "#", line)[:200]
            if sig not in self.findings_seen:
                self.findings_seen.add(sig)
                self.emit({"kind": "finding", "t": self.t, "finding": {
                    "detector": "log_error", "severity": "error", "summary": f"JS error: {line[:300]}",
                    "signature": sig}})

    def poll_console(self):
        return 0  # (the page's console comes as events: _console)

    def close(self):
        self.stopped.set()
        self.jobs.put(None)
        self.thread.join(10)
        self.server.close()


# -- the connector -------------------------------------------------------------------------------------------------

def hello(backend, project_name=None, share=None):
    h = {"type": "hello", "protocol": 1, "engine": "web", "plugin_version": "web-0.1",
         "project": project_name or backend.name, "host": "editor", "features": ["levels", "pointer", "media"],
         "input": {"notes": INPUT_NOTES, "keys": True}}
    if share is not None:
        h["share"] = bool(share)
    return h


def serve_connection(ws, backend, project_name=None, share=None, log=print):
    """Be the plugin on a WebSocket to the brain (as engines/roblox_connector.serve_connection): say hello, then answer
    its requests, inputs in order and reads each on a thread of its own (both end on the browser's one thread)."""
    send_lock = threading.Lock()
    events = queue.Queue()

    def send(frame):
        with send_lock:
            ws.send(json.dumps(frame, default=str))

    backend.emit = events.put
    send(hello(backend, project_name, share))
    first = json.loads(ws.recv(timeout=30))
    if first.get("type") != "welcome":
        return f"the brain didn't welcome the connector: {first}"
    log(f"Connected to the brain (session {first.get('session')})")
    done = threading.Event()
    inputs = queue.Queue()

    def reply(rid, result, error):
        if error is None:
            frame = {"type": "response", "id": rid, "ok": True, "result": result[0], "t": result[1]}
        elif isinstance(error, OpFailed):
            frame = {"type": "response", "id": rid, "ok": False, "status": error.status, "error": error.error,
                     "t": backend.t}
        else:
            frame = {"type": "response", "id": rid, "ok": False, "status": 500,
                     "error": f"{type(error).__name__}: {error}"}
        try:
            send(frame)
        except Exception:
            done.set()

    def answer(frame):
        try:
            result, error = backend.handle(frame.get("op"), frame.get("args") or {}), None
        except Exception as e:
            result, error = None, e
        reply(frame.get("id"), result, error)

    def input_worker():
        while not done.is_set():
            try:
                frame = inputs.get(timeout=0.2)
            except queue.Empty:
                continue
            answer(frame)

    def pump():
        last_beat = 0.0
        while not done.is_set():
            batch = []
            try:
                batch.append(events.get(timeout=0.2))
                while True:
                    batch.append(events.get_nowait())
            except queue.Empty:
                pass
            if time.monotonic() - last_beat >= 2.0:
                batch.append({"kind": "heartbeat", "t": backend.t})
                last_beat = time.monotonic()
            if batch:
                try:
                    send({"type": "events", "events": batch, "t": backend.t})
                except Exception:
                    done.set()
                    return

    threading.Thread(target=pump, name="web-events", daemon=True).start()
    threading.Thread(target=input_worker, name="web-inputs", daemon=True).start()
    why = "the brain closed the connection"
    try:
        for message in ws:
            try:
                frame = json.loads(message)
            except ValueError:
                continue
            if frame.get("type") == "request" and frame.get("op") in INPUT_OPS:
                inputs.put(frame)
            elif frame.get("type") == "request":
                threading.Thread(target=answer, args=(frame,), daemon=True).start()
            elif frame.get("type") == "result":
                log(f"Result: {json.dumps(frame.get('result'))[:400]}")
    except Exception as e:
        why = str(e) or "connection lost"
    done.set()
    return why


def default_url():
    from .. import bridge

    try:
        with open(bridge.brain_file(), encoding="utf-8") as f:
            return json.load(f).get("url") or "ws://127.0.0.1:8765/v1/bridge"
    except (OSError, ValueError, AttributeError):
        return "ws://127.0.0.1:8765/v1/bridge"


def main(argv=None):
    """python -m autopilot.engines.web_connector connect --project FOLDER [--url ws://...] [--three DIR] [--kit DIR]
    [--watch] [--log FILE] [--console FILE]"""
    import argparse

    ap = argparse.ArgumentParser(prog="python -m autopilot.engines.web_connector",
                                 description="Play a three.js page (a Slice's folder) in a headless Chromium for "
                                             "Autopilot (stands in for a plugin).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("connect", help="connect to the brain and serve it the page")
    c.add_argument("--project", required=True, help="the page's folder (with its index.html)")
    c.add_argument("--url", help="the brain's bridge (default: brain.json's, else ws://127.0.0.1:8765/v1/bridge)")
    c.add_argument("--three", help="a local three.js package folder (with build/ and examples/jsm/); default: the CDN")
    c.add_argument("--kit", help="a folder with Aura's Slice kit (kit.js), served as aura-kit")
    c.add_argument("--watch", action="store_true", help="show the browser's window")
    c.add_argument("--no-share", action="store_true")
    c.add_argument("--log", help="also write what the connector says to this file")
    c.add_argument("--console", help="also append the page's console errors and warnings to this file")
    c.add_argument("--retry", type=float, default=60.0, help="seconds to keep trying to reach the brain")
    c.add_argument("--frames", help="also write the page's frame times to this file (JSON lines, every half second)")
    args = ap.parse_args(argv)
    from websockets.sync.client import connect

    out = open(args.log, "a", encoding="utf-8") if args.log else None

    def log(text):
        print(text, flush=True)
        if out:
            out.write(text + "\n")
            out.flush()

    from .web import Web

    folder = Web().project_at(args.project)
    if not folder:
        log(f"no index.html at {args.project}")
        return 2
    try:
        backend = WebBackend(folder, args.three, args.kit, headless=not args.watch, console_file=args.console,
                             frames_file=args.frames)
    except Exception as e:
        log(f"the browser didn't start: {type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}")
        return 2
    url = args.url or default_url()
    deadline = time.monotonic() + args.retry
    code = 0
    while True:
        try:
            with connect(url, max_size=None, open_timeout=10) as ws:
                why = serve_connection(ws, backend, share=False if args.no_share else None, log=log)
            log(f"Disconnected: {why}")
            break
        except OSError as e:
            if time.monotonic() > deadline:
                log(f"couldn't reach the brain at {url}: {e}")
                code = 1
                break
            time.sleep(1.0)
    backend.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
