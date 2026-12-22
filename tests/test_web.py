"""The web engine (engines/web.py): a three.js page's folder as a project, its codex, its frame and how its connector
is launched. The connector itself: tests/test_web_connector.py and tests/test_web_browser.py."""

import os

import pytest

from autopilot import engines
from autopilot.kit.geom import Vec

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "web")


def test_web_engine_is_registered_and_finds_a_page(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>t</title>")
    eng = engines.get("web")
    assert eng.name == "web" and eng.error_log
    assert eng.project_at(str(tmp_path)) == str(tmp_path)
    assert eng.project_at(str(tmp_path / "index.html")) == str(tmp_path)
    assert eng.project_at(str(tmp_path / "missing")) is None
    assert eng.project_at(str(tmp_path / "index.htm")) is None
    assert engines.for_hello({"engine": "web"}) is eng


def test_the_fixture_slices_are_web_projects():
    for name in ("fx-submarine", "fx-wfc", "fx-petals"):
        folder = os.path.join(FIXTURES, name)
        assert engines.get("web").project_at(folder) == folder, name


def test_a_folder_without_a_page_is_not_a_web_project(tmp_path):
    (tmp_path / "project.godot").write_text("")
    assert engines.get("web").project_at(str(tmp_path)) is None
    assert engines.get("web").project_at("") is None


def test_three_frame_to_kit_and_back():
    eng = engines.get("web")
    # three.js: x right, y up, -z forward (metres); kit: X forward, Y right, Z up (cm)
    k = eng.to_kit({"x": 1.0, "y": 2.0, "z": -3.0})
    assert (k.x, k.y, k.z) == (300.0, 100.0, 200.0)
    assert eng.to_native(Vec(300.0, 100.0, 200.0)) == {"x": 1.0, "y": 2.0, "z": -3.0}
    # a turn to the left in three.js (+rotation.y) is a negative kit yaw
    assert round(eng.rotation_to_kit({"y": 0.5})[0], 3) == round(-28.6479, 3)
    assert eng.rotation_to_native(*eng.rotation_to_kit({"x": 0.25, "y": 0.5}))["y"] == pytest.approx(0.5)


def test_codex_keeps_the_page_code_only(tmp_path):
    eng = engines.get("web")
    assert eng.codex_path("src/main.js") == "src/main.js"
    assert eng.codex_path("index.html") == "index.html"
    assert eng.codex_path("node_modules/three/build/three.module.js") is None
    assert eng.codex_path("assets/model.glb") is None
    assert eng.codex_path("../escape.js") is None
    assert eng.codex_path(".git/config.json") is None
    assert eng.codex_path(".secrets.json") is None and eng.codex_path("src/.env.txt") is None
    (tmp_path / "index.html").write_text("<!doctype html>")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.js").write_text("console.log(1)")
    (tmp_path / "big.js").write_text("x" * (2_000_000))
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "dep.js").write_text("")
    out = tmp_path / "codex"
    assert eng.copy_source(str(tmp_path), str(out)) == 2
    assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()) == ["index.html", "src/main.js"]
    assert any("tests/*.js" in line for line in eng.index_notes(str(out)))


def test_the_connector_launches_on_the_page_folder(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<!doctype html>")
    monkeypatch.setenv("AUTOPILOT_WEB_THREE", "/opt/three")
    monkeypatch.delenv("AUTOPILOT_WEB_KIT", raising=False)
    cmd = engines.get("web").launch_command(str(tmp_path), "ws://127.0.0.1:1/v1/bridge", str(tmp_path / "game.log"),
                                            exe="py")
    assert cmd[:4] == ["py", "-m", "autopilot.engines.web_connector", "connect"]
    assert cmd[cmd.index("--project") + 1] == str(tmp_path) and cmd[cmd.index("--three") + 1] == "/opt/three"
    assert "--kit" not in cmd and "--watch" not in cmd
    assert "--watch" in engines.get("web").launch_command(str(tmp_path), "ws://x", "game.log", headless=False)


def test_the_kit_section_is_there():
    text = engines.get("web").kit_section()
    assert "three.js" in text and 'game.get("slice"' in text
