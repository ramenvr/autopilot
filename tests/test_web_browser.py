"""The web connector's browser side (engines/web_connector.py WebBackend, engines/web_probe.js) on three fixture pages
(tests/fixtures/web/: a submarine steered with keys, a dungeon generator with a walk mode, a petal field with a settings
panel), each in a headless Chromium.

These need what the other tests don't: Playwright with its Chromium (`pip install -e ".[web]"`, then
`playwright install chromium`) and a local copy of three.js 0.186's npm package, named by AUTOPILOT_WEB_THREE (the
folder with build/ and examples/jsm/), so nothing is fetched from the network. Without them they are skipped. The
pages import 'aura-kit' from a small stand-in (tests/fixtures/web/_kit/kit.js)."""

import base64
import json
import os
import time

import pytest

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "web")
THREE = os.environ.get("AUTOPILOT_WEB_THREE") or ""


def _why_skip():
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return "Playwright isn't installed (the web extra)"
    if not os.path.isfile(os.path.join(THREE, "build", "three.module.js")):
        return "AUTOPILOT_WEB_THREE doesn't name a local three.js package"
    return None


pytestmark = pytest.mark.skipif(_why_skip() is not None, reason=_why_skip() or "")


@pytest.fixture
def page(request):
    """A WebBackend on the fixture named by the test's parameter, its session started (the page drawn)."""
    from autopilot.engines import web_connector as wc

    events = []
    backend = wc.WebBackend(os.path.join(FIXTURES, request.param), THREE, os.path.join(FIXTURES, "_kit"),
                            emit=events.append)
    backend.events = events
    try:
        started = backend.handle("session", {"action": "start"})[0]
        assert started["running"] and started["drawn"], started
        yield backend
    finally:
        backend.close()


def op(backend, name, **args):
    return backend.handle(name, args)[0]


def slice_value(backend, name):
    return op(backend, "rc", verb="property", body={"objectPath": "slice", "propertyName": name})[name]


def wait_for(fn, seconds=5.0):
    deadline = time.monotonic() + seconds
    while True:
        value = fn()
        if value or time.monotonic() > deadline:
            return value
        time.sleep(0.1)


def counter(backend):
    """The petal counter's number, as the page shows it (its <strong> in #petal-count)."""
    texts = op(backend, "screen")["texts"]
    return next((v for k, v in texts.items() if k.startswith("#petal-count > strong")), None)


def first_pixel(png):
    """The top-left pixel of a PNG (whatever a row's filter, its first pixel is stored as it is)."""
    import struct
    import zlib

    at, data = 8, b""
    while at < len(png):
        n, kind = struct.unpack(">I4s", png[at:at + 8])
        if kind == b"IDAT":
            data += png[at + 8:at + 8 + n]
        at += 12 + n
    return tuple(zlib.decompress(data)[1:4])


def errors(backend):
    return [e for e in backend.events if e.get("kind") == "log" and e.get("verbosity") == "Error"]


@pytest.mark.parametrize("page", ["fx-submarine", "fx-wfc", "fx-petals"], indirect=True)
def test_each_page_is_found_and_read_without_a_change_to_it(page):
    c = op(page, "context")
    assert c["three"]["scenes"] >= 1 and c["three"]["renderers"] >= 1 and c["three"]["drawn"]
    assert c["three"]["objects"] > 0 and c["exposed"]
    things = op(page, "find", things=True)["objects"]
    assert things and all(p.startswith("/") for p in things)
    t = op(page, "transforms", objects=things[:3])["objects"]
    assert all(t[p] and set(t[p]["location"]) == {"X", "Y", "Z"} for p in things[:3])
    assert op(page, "pose")["at"] is not None
    shot = op(page, "capture")
    assert base64.b64decode(shot["jpeg"])[:2] == b"\xff\xd8"
    assert errors(page) == []


@pytest.mark.parametrize("page", ["fx-submarine"], indirect=True)
def test_holding_w_speeds_the_submarine_up_and_it_coasts_after(page):
    assert slice_value(page, "speed") == pytest.approx(0.0, abs=0.01)
    op(page, "key", key="W", mode="hold", seconds=1.2)
    assert wait_for(lambda: slice_value(page, "speed") > 0.15)
    time.sleep(1.0)
    fast = slice_value(page, "speed")
    op(page, "key", key="W", mode="release")
    time.sleep(0.3)
    after = slice_value(page, "speed")
    assert fast > 1.0 and 0.05 < after < fast  # (slowing down, not stopped at once)
    assert "m/s" in " ".join(op(page, "screen")["texts"].values())


@pytest.mark.parametrize("page", ["fx-submarine"], indirect=True)
def test_a_held_key_whose_lease_runs_out_is_let_go(page):
    op(page, "key", key="W", mode="hold", seconds=0.3)
    assert wait_for(lambda: slice_value(page, "activeInputs")["thrust"])
    assert wait_for(lambda: not slice_value(page, "activeInputs")["thrust"], 3.0)


@pytest.mark.parametrize("page", ["fx-submarine"], indirect=True)
def test_restart_loads_the_page_afresh(page):
    op(page, "key", key="W", mode="hold", seconds=1.0)
    assert wait_for(lambda: slice_value(page, "speed") > 0.5)
    assert op(page, "session", action="restart")["drawn"]
    assert slice_value(page, "speed") == pytest.approx(0.0, abs=0.05)


@pytest.mark.parametrize("page", ["fx-wfc"], indirect=True)
def test_the_walk_button_switches_to_walk_mode_and_w_moves_the_walker(page):
    walk = [e for e in op(page, "ui")["elements"] if e["id"] == "#walk"]
    assert walk and walk[0]["kind"] == "button" and "Walk" in walk[0]["label"]
    time.sleep(1.0)  # (the dungeon generates over its first frames)
    assert op(page, "ui_act", id="#walk", action="click")["ok"]
    assert wait_for(lambda: "Overview" in op(page, "screen")["texts"].get("#walk", ""))
    before = op(page, "pose")["at"]
    op(page, "key", key="W", mode="hold", seconds=1.0)
    time.sleep(1.2)
    after = op(page, "pose")["at"]
    moved = sum((after[k] - before[k]) ** 2 for k in "XYZ") ** 0.5
    assert moved > 30.0  # cm: 0.3 of the page's units


@pytest.mark.parametrize("page", ["fx-petals"], indirect=True)
def test_the_petal_counter_follows_the_cluster_count_slider(page):
    assert wait_for(lambda: counter(page) == "4,800")
    sliders = [e for e in op(page, "ui")["elements"] if e["kind"] == "slider" and "Cluster count" in e["label"]]
    assert sliders and sliders[0]["value"] == "12"
    op(page, "ui_act", id=sliders[0]["id"], action="set", value=8)
    assert wait_for(lambda: counter(page) == "3,200")
    assert slice_value(page, "clusterCount") == 8


@pytest.mark.parametrize("page", ["fx-petals"], indirect=True)
def test_an_eval_that_never_settles_is_an_error_and_the_page_still_answers(page, monkeypatch):
    from autopilot.engines import web_connector as wc

    monkeypatch.setattr(wc, "EVAL_SECONDS", 1.0)
    t0 = time.monotonic()
    with pytest.raises(wc.OpFailed) as e:
        op(page, "rc", verb="call", body={"objectPath": "page", "functionName": "eval",
                                          "parameters": {"args": ["new Promise(() => {})"]}})
    assert "didn't settle" in e.value.error and time.monotonic() - t0 < 5
    assert slice_value(page, "clusterCount") == 12


@pytest.mark.parametrize("page", ["fx-petals"], indirect=True)
def test_page_eval_answers_json_and_an_unknown_slice_name_is_a_404(page):
    from autopilot.engines.web_connector import OpFailed

    assert op(page, "rc", verb="call", body={"objectPath": "page", "functionName": "eval",
                                             "parameters": {"args": ["1 + 2"]}}) == {"value": 3}
    with pytest.raises(OpFailed) as e:
        slice_value(page, "nothing")
    assert e.value.status == 404


@pytest.mark.parametrize("page", ["fx-submarine"], indirect=True)
def test_the_pointer_goes_to_an_object_on_screen(page):
    things = op(page, "find", limit=5, **{"class": "Mesh"})["objects"]
    assert things
    p = op(page, "pointer", object=things[0])
    assert set(p) >= {"screen_x", "screen_y", "on_screen"}
    q = op(page, "pointer", screen_x=0.0, screen_y=0.0)
    assert q["on_screen"] and q["x"] == pytest.approx(page.viewport[0] / 2)


def record_moves(backend):
    code = "window.__moves = []; addEventListener('mousemove', e => __moves.push([e.movementX, e.movementY])); 1"
    backend.handle("rc", {"verb": "call", "body": {"objectPath": "page", "functionName": "eval",
                                                   "parameters": {"args": [code]}}})


def recorded_moves(backend):
    """The moves the page felt: [dx, dy] each (read in parts: an answer's lists stop at 200 items)."""
    moves = []
    while True:
        code = f"__moves.slice({len(moves)}, {len(moves) + 100})"
        part = backend.handle("rc", {"verb": "call", "body": {"objectPath": "page", "functionName": "eval",
                                                              "parameters": {"args": [code]}}})[0]["value"]
        moves += part
        if len(part) < 100:
            return moves


@pytest.mark.parametrize("page", ["fx-submarine"], indirect=True)
def test_a_long_turn_moves_the_mouse_one_way_only_from_the_first_move(page):
    record_moves(page)
    for _ in range(60):  # 60 x 20 counts x 2 px: 2400 px to the right, about two page widths
        op(page, "key", key="MouseX", mode="press", value=20)
    moves = recorded_moves(page)
    assert moves and all(0 <= dx <= 40 and dy == 0 for dx, dy in moves), moves[:5]
    assert sum(dx for dx, _ in moves) == pytest.approx(2400, abs=8)


@pytest.mark.parametrize("page", ["fx-wfc"], indirect=True)
def test_a_turn_after_a_click_starts_where_the_click_left_the_pointer(page):
    op(page, "ui_act", id="#regen", action="click")
    record_moves(page)
    op(page, "key", key="MouseX", mode="press", value=10)
    moves = recorded_moves(page)
    assert moves and all(0 <= dx <= 20 and dy == 0 for dx, dy in moves), moves


SCENE_PAGE = """<!doctype html><body style="margin:0"><script type="module">
import * as THREE from 'three';
const renderer = new THREE.WebGLRenderer(); renderer.setSize(innerWidth, innerHeight);
document.body.appendChild(renderer.domElement);
const scene = new THREE.Scene(); const camera = new THREE.PerspectiveCamera(50, innerWidth / innerHeight, 0.1, 100);
camera.position.set(0, 0, 8);
const made = {};
for (const [i, name] of ['A', 'B', 'C'].entries()) {
  made[name] = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial());
  made[name].name = name; made[name].position.x = i * 2 - 2; scene.add(made[name]);
}
window.removeA = () => { scene.remove(made.A); return true; };
%s
renderer.setAnimationLoop(() => renderer.render(scene, camera));
</script></body>"""


def test_a_three_page_with_its_own_import_map_is_played(tmp_path):
    import shutil

    from autopilot.engines import web_connector as wc

    (tmp_path / "lib").mkdir()
    for name in ("three.module.js", "three.core.js"):
        shutil.copy(os.path.join(THREE, "build", name), tmp_path / "lib" / name)
    page = SCENE_PAGE.replace('<body style="margin:0">', '<script type="importmap">{"imports": {"three": '
                              '"./lib/three.module.js"}}</script><body style="margin:0">')
    (tmp_path / "index.html").write_text(page % "")
    events = []
    backend = wc.WebBackend(str(tmp_path), THREE, emit=events.append)
    try:
        assert backend.handle("session", {"action": "start"})[0]["drawn"]
        assert backend.handle("find", {"name": "C"})[0]["objects"] == ["/2:C"]
        assert [e for e in events if e.get("kind") == "log" and e.get("verbosity") == "Error"] == []
    finally:
        backend.close()


def test_a_path_whose_object_left_the_scene_names_nothing_not_its_neighbour(tmp_path):
    from autopilot.engines import web_connector as wc

    (tmp_path / "index.html").write_text(SCENE_PAGE % "")
    backend = wc.WebBackend(str(tmp_path), THREE)
    try:
        assert backend.handle("session", {"action": "start"})[0]["drawn"]
        assert backend.handle("find", {"name": "B"})[0]["objects"] == ["/1:B"]
        backend.handle("rc", {"verb": "call", "body": {"objectPath": "page", "functionName": "eval",
                                                       "parameters": {"args": ["removeA()"]}}})
        with pytest.raises(wc.OpFailed) as e:
            backend.handle("rc", {"verb": "property", "body": {"objectPath": "/1:B", "propertyName": "name"}})
        assert e.value.status == 404
        assert backend.handle("transforms", {"objects": ["/1:B"]})[0]["objects"]["/1:B"] is None
        assert backend.handle("find", {"name": "B"})[0]["objects"] == ["/0:B"]
    finally:
        backend.close()


def test_a_page_error_is_a_finding_again_after_a_restart(tmp_path):
    from autopilot.engines import web_connector as wc

    (tmp_path / "index.html").write_text(SCENE_PAGE % "console.error('boom at start');")
    events = []
    backend = wc.WebBackend(str(tmp_path), THREE, emit=events.append)
    try:
        backend.handle("session", {"action": "start"})
        backend.handle("session", {"action": "restart"})
        backend.handle("ping", {})
        findings = [e for e in events if e.get("kind") == "finding" and "boom" in e["finding"]["summary"]]
        assert len(findings) == 2
    finally:
        backend.close()


def test_a_render_inside_a_render_a_mirror_does_not_take_the_camera(tmp_path):
    from autopilot.engines import web_connector as wc

    # (as three's Reflector and Water do: from a mesh's onBeforeRender, the scene again from a virtual camera)
    mirror = """const virtual = new THREE.PerspectiveCamera(50, 1, 0.1, 100); virtual.position.set(0, 9, 0);
const target = new THREE.WebGLRenderTarget(64, 64); let inside = false;
made.B.onBeforeRender = (r) => {
  if (inside) return; inside = true; const was = r.getRenderTarget();
  r.setRenderTarget(target); r.render(scene, virtual); r.setRenderTarget(was); inside = false;
};
camera.name = 'Main'; scene.add(camera);"""
    (tmp_path / "index.html").write_text(SCENE_PAGE % mirror)
    backend = wc.WebBackend(str(tmp_path), THREE)
    try:
        assert backend.handle("session", {"action": "start"})[0]["drawn"]
        time.sleep(0.3)
        pose = backend.handle("pose", {})[0]
        assert pose["camera"] == "/3:Main" and pose["at"]["X"] == pytest.approx(-800.0)
    finally:
        backend.close()


def test_the_camera_is_the_scenes_not_a_later_hud_or_full_screen_pass(tmp_path):
    from autopilot.engines import web_connector as wc

    (tmp_path / "index.html").write_text("""<!doctype html><body style="margin:0"><script type="module">
import * as THREE from 'three';
const renderer = new THREE.WebGLRenderer(); renderer.setSize(innerWidth, innerHeight);
document.body.appendChild(renderer.domElement); renderer.autoClear = false;
const scene = new THREE.Scene(); const camera = new THREE.PerspectiveCamera(50, innerWidth / innerHeight, 0.1, 100);
camera.name = 'Main'; camera.position.set(0, 0, 5); scene.add(camera);
scene.add(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshBasicMaterial()));
const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.MeshBasicMaterial({ transparent: true }));
const ortho = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
const hud = new THREE.Scene();
hud.add(new THREE.Mesh(new THREE.PlaneGeometry(0.2, 0.2), new THREE.MeshBasicMaterial()));
renderer.setAnimationLoop(() => {
  renderer.render(scene, camera); renderer.render(hud, ortho); renderer.render(quad, ortho);
});
</script></body>""")
    backend = wc.WebBackend(str(tmp_path), THREE)
    try:
        assert backend.handle("session", {"action": "start"})[0]["drawn"]
        pose = backend.handle("pose", {})[0]
        assert pose["camera"] == "/0:Main" and pose["at"]["X"] == pytest.approx(-500.0)
        # (the scene's box, not the HUD's plane)
        assert backend.handle("find", {"class": "Mesh"})[0]["objects"] == ["/1:Mesh"]
    finally:
        backend.close()



def test_drawing_less_reports_its_frame_times_and_draws_a_smaller_buffer(tmp_path):
    from autopilot.engines import web_connector as wc

    frames = tmp_path / "frames.jsonl"
    backend = wc.WebBackend(os.path.join(FIXTURES, "fx-petals"), THREE, os.path.join(FIXTURES, "_kit"),
                            viewport=(800, 450), draw={"pixelRatio": 0.5, "lean": True}, frames_file=str(frames))
    try:
        assert backend.handle("session", {"action": "start"})[0]["drawn"]
        size = op(backend, "rc", verb="call", body={"objectPath": "page", "functionName": "eval", "parameters": {
            "args": ["(() => { const c = document.querySelector('canvas'); const gl = c.getContext('webgl2');"
                     " return [c.width, c.height, gl.getContextAttributes().antialias]; })()"]}})["value"]
        assert size == [400, 225, False]  # (half the pixels a side, and no multisampling)
        assert wait_for(lambda: frames.exists() and sum(len(json.loads(x)["intervals"]) for x in frames.open()) > 3)
        line = json.loads(frames.read_text().splitlines()[-1])
        assert line["pixel_ratio"] == 0.5 and line["lean"] == {"shadows_off": 0, "passes_skipped": 0, "to_screen": 0}
        assert counter(backend) == "4,800"
    finally:
        backend.close()


def test_lean_drawing_skips_a_post_processing_pass_and_draws_the_scene_to_the_screen(tmp_path):
    from autopilot.engines import web_connector as wc

    (tmp_path / "index.html").write_text("""<!doctype html><body style="margin:0"><script type="module">
import * as THREE from 'three';
const renderer = new THREE.WebGLRenderer(); renderer.setSize(innerWidth, innerHeight);
renderer.shadowMap.enabled = true; document.body.appendChild(renderer.domElement);
const scene = new THREE.Scene(); scene.background = new THREE.Color(0x00ff00);
const camera = new THREE.PerspectiveCamera(50, innerWidth / innerHeight, 0.1, 100); camera.position.set(0, 0, 5);
const target = new THREE.WebGLRenderTarget(innerWidth, innerHeight);
const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.MeshBasicMaterial({ color: 0xff0000 }));
const ortho = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
renderer.setAnimationLoop(() => {  // (as a composer does: the scene into a buffer, then a pass to the screen)
  renderer.setRenderTarget(target); renderer.render(scene, camera);
  renderer.setRenderTarget(null); renderer.render(quad, ortho);
});
</script></body>""")
    backend = wc.WebBackend(str(tmp_path), THREE, draw={"lean": True})
    try:
        assert backend.handle("session", {"action": "start"})[0]["drawn"]
        time.sleep(0.5)
        f = op(backend, "rc", verb="call", body={"objectPath": "page", "functionName": "eval", "parameters": {
            "args": ["window.__ap.op('frames').lean"]}})["value"]
        assert f["shadows_off"] == 1 and f["passes_skipped"] > 3 and f["to_screen"] > 3, f
        png = backend.call(lambda: backend.page.screenshot(type="png"))
        r, g, b = first_pixel(png)
        assert g > 200 and r < 60, (r, g, b)  # (the scene's green, not the pass's red)
    finally:
        backend.close()
