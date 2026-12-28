"""The s&box adapter (autopilot/engines/sbox.py) without s&box: the project on disk, its codex, and the kit frame."""

import importlib.util
import json
import sys
import zipfile
from pathlib import Path

import pytest
import requests

from autopilot import engines, regress
from autopilot.bridge import required_ops
from autopilot.engines import sbox
from autopilot.kit.geom import Vec


@pytest.fixture
def project(tmp_path):
    d = tmp_path / "drop_it"
    for rel in ("Code/Player.cs", "Code/Hud.razor", "Code/obj/Gen.cs", "Editor/Autopilot/Ops.cs", "Editor/Menu.cs",
                "Assets/scenes/main.scene", "Assets/scenes/main.scene_c", ".sbox/cache.cs",
                "ProjectSettings/Input.config"):
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text("x")
    (d / "drop_it.sbproj").write_text(json.dumps({"Title": "Drop It"}))
    return d


def test_finds_the_project(project):
    for path in (project, project / "drop_it.sbproj"):
        eng, found = engines.find_project(str(path))
        assert eng.name == "sbox" and found == str(project)
    assert eng.project_name(found) == "Drop It"
    assert engines.find_project(str(project / "Code"))[0] is None


def test_codex_has_the_game_and_not_the_plugin(project, tmp_path):
    out = tmp_path / "codex"
    engines.get("sbox").copy_source(str(project), str(out))
    got = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    assert got == {"Code/Player.cs", "Code/Hud.razor", "Editor/Menu.cs", "Assets/scenes/main.scene",
                   "ProjectSettings/Input.config", "drop_it.sbproj"}
    assert engines.get("sbox").codex_path("../secret.cs") is None


def test_kit_frame():
    e = engines.get("sbox")
    assert e.to_kit({"x": 100, "y": 10, "z": 1}).dist(Vec(254, -25.4, 2.54)) < 1e-6
    back = e.to_native(Vec(254, -25.4, 2.54))
    assert back == pytest.approx({"x": 100, "y": 10, "z": 1})
    assert e.rotation_to_kit({"pitch": 10, "yaw": 90, "roll": 0}) == (-90, -10)  # (left and down there)
    assert e.rotation_to_kit(e.rotation_to_native(35, 20)) == pytest.approx((35, 20))


def test_a_hello_gets_the_engine():
    hello = {"type": "hello", "engine": "sbox"}
    assert engines.for_hello(hello).title == "s&box" and "pose" in required_ops(hello)


def test_launch_command(project, tmp_path, monkeypatch):
    s, exe = engines.get("sbox"), tmp_path / "sbox" / ("sbox-dev.exe" if sbox.os.name == "nt" else "sbox-dev")
    exe.parent.mkdir()
    exe.write_text("")
    monkeypatch.setenv("FACEPUNCH_ENGINE", str(exe.parent))
    monkeypatch.setattr(sbox, "open_projects", lambda exe: [str(tmp_path / "other" / "other.sbproj")])
    cmd = s.launch_command(str(project), "ws://127.0.0.1:9/v1/bridge", "a.log", map="scenes/main.scene")
    assert cmd[:3] == [str(exe), "-project", str(project / "drop_it.sbproj")]
    assert {"-PlaytestUrl=ws://127.0.0.1:9/v1/bridge", "-PlaytestLog=a.log", "-PlaytestHidden",
            "-PlaytestMap=scenes/main.scene", "-Playtest=goal"} <= set(cmd)
    assert "-PlaytestHidden" not in s.launch_command(str(project), "ws://x", "a.log", headless=False)
    # (one editor a project: the open one's plugin is waited for)
    monkeypatch.setattr(sbox, "open_projects", lambda exe: [str(project / "drop_it.sbproj")])
    with pytest.raises(NotImplementedError, match="open in the s&box editor"):
        s.launch_command(str(project), "ws://x", "a.log")


def test_launch_needs_the_plugin(project):
    (project / "Editor/Autopilot/Ops.cs").unlink()
    (project / "Editor/Autopilot").rmdir()
    with pytest.raises(NotImplementedError, match="plugin isn't in"):
        engines.get("sbox").launch_command(str(project), "ws://x", "a.log")


@pytest.fixture
def installer():
    path = Path(__file__).resolve().parents[1] / "plugin" / "sbox" / "install.py"
    spec = importlib.util.spec_from_file_location("sbox_install", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_install_update_and_remove(project, installer, monkeypatch):
    folder = project / "Editor/Autopilot"
    (folder / "Ops.cs").write_text("namespace AutopilotSbox; // an older one")
    (folder / "Gone.cs").write_text("namespace AutopilotSbox; // not in this version")
    monkeypatch.setattr(installer, "command", lambda: "/bin/autopilot")
    files, _ = installer.install(str(project))
    assert {"Ops.cs", "Panel.cs", "Space.cs"} <= set(files) == {p.name for p in folder.iterdir()}
    assert "an older one" not in (folder / "Ops.cs").read_text(encoding="utf-8")
    assert json.loads((project / ".sbox/autopilot.json").read_text()) == {"command": "/bin/autopilot"}
    installer.remove(str(project))
    assert not folder.exists() and (project / "Editor/Menu.cs").exists() and (project / ".sbox/cache.cs").exists()


def test_the_download_unpacks_into_a_project(project, installer, tmp_path, monkeypatch):
    folder = Path(__file__).resolve().parents[1] / "plugin" / "sbox"
    spec = importlib.util.spec_from_file_location("sbox_package", folder / "package.py")
    package = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec.loader.exec_module(package)
    wheel = tmp_path / "autopilot-1.0-py3-none-any.whl"
    wheel.write_bytes(b"a wheel")
    with zipfile.ZipFile(package.pack(str(tmp_path / "a.zip"), str(wheel), "files-1")) as z:
        z.extractall(project)
    plugin = project / "Editor" / "Autopilot"
    assert {p.name for p in plugin.glob("*.cs")} == {p.name for p in (folder / "Editor").glob("*.cs")}
    carried = plugin / "agent_service"
    assert json.loads((carried / "agent-service.json").read_text())["wheel"] == wheel.name
    assert {p.name for p in carried.iterdir()} == {wheel.name, "agent-service.json", "install.ps1", "install.sh"}
    # (a checkout's install over it takes the carried service out, and removing leaves nothing)
    monkeypatch.setattr(installer, "command", lambda: "/bin/autopilot")
    installer.install(str(project))
    assert {p.suffix for p in plugin.iterdir()} == {".cs"}
    installer.remove(str(project))
    assert not plugin.exists()


def test_install_leaves_files_of_others(project, installer):
    before = (project / "Editor/Autopilot/Ops.cs").read_text()  # ("x": not the plugin's)
    for change in (installer.install, installer.remove):
        with pytest.raises(SystemExit, match="isn't the plugin's"):
            change(str(project))
    assert (project / "Editor/Autopilot/Ops.cs").read_text() == before
    with pytest.raises(SystemExit, match="No s&box project"):
        installer.project_folder(str(project / "Code"))


def test_the_plugin_brings_its_own_usings():
    # (the template's global usings are in the project's own Editor/Assembly.cs: one without it didn't compile)
    folder = Path(__file__).resolve().parents[1] / "plugin" / "sbox" / "Editor"
    for path in folder.glob("*.cs"):
        text = path.read_text(encoding="utf-8")
        for name in ("Editor", "Sandbox", "System", "System.Collections.Generic", "System.Linq"):
            assert f"\nusing {name};\n" in "\n" + text, f"{path.name}: using {name}"


class Reloading:
    """A link whose editor compiles for a while, then comes back from the reload (or says what is wrong)."""

    def __init__(self, answers, hello=None):
        self.answers, self.resumes, self.hello = list(answers), 0, hello or {"engine": "sbox"}

    def request(self, op, args=None, timeout=None):
        assert op == "code"
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if answer == "reload":
            self.resumes += 1
            raise requests.ConnectionError("the game is reconnecting")
        return answer


BUILDING, DONE = {"building": True, "errors": []}, {"building": False, "errors": []}


def test_a_saved_change_is_waited_for():
    clock = [0.0]
    wait = {"now": lambda: clock[0], "sleep": lambda s: clock.__setitem__(0, clock[0] + s)}
    assert regress.code_swapped_in(Reloading([DONE, BUILDING, "reload", DONE]), 0, **wait) == [] and clock[0] < 3
    wrong = {"building": False, "errors": ["Door.cs:3: ; expected"]}
    assert regress.code_swapped_in(Reloading([BUILDING, wrong]), 0, **wait) == ["Door.cs:3: ; expected"]
    clock[0] = 0.0  # (a comment: nothing to reload)
    assert regress.code_swapped_in(Reloading([DONE]), 0, **wait) == [] and clock[0] >= regress.NO_RELOAD
    assert "hadn't compiled" in regress.code_swapped_in(Reloading([BUILDING]), 0, **wait)[0]


def test_regressions_are_replayed_on_each_save(project, monkeypatch):
    monkeypatch.setattr(regress, "SETTLE", 0.1)
    door = project / "Code" / "Door.cs"
    door.parent.mkdir(exist_ok=True)
    door.write_text("class Door {}")
    said, codes, link = [], [0, 1], Reloading([DONE])
    steps = [lambda: (project / "Editor/Menu.cs").write_text("// the editor's: no replay"),
             lambda: (door.write_text("class Door { int a; }"), setattr(link, "resumes", 1))]

    def sleep(seconds):
        if seconds == 1.0 and said and said[-1].startswith("Waiting"):
            if not steps:
                raise KeyboardInterrupt
            steps.pop(0)()

    assert regress.on_save(link, str(project), lambda: codes.pop(0), say=said.append, sleep=sleep) == 1
    assert not codes and [s for s in said if s.startswith("Saved")] == ["Saved: Code/Door.cs"]
    assert regress.on_save(Reloading([DONE], {"engine": "unity"}), str(project), None, say=said.append) == 1
    assert "for s&box" in said[-1]
