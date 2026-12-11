"""The run box's Model dropdown in every plugin (Unreal, Unity, Godot, Roblox), read from their sources: each keeps its
pick per project and never sends it to the agent service as the computer's pair (no `run_choice` in a
save_preferences), each reads the frame's run_choices, command_line (serve's --model wins over the project's pick) and
playable, and each says the same line when the project's pick isn't offered. Each check fails on the plugins' code
before their dropdowns. Tripwires: the plugins' own tests run their logic (Unreal's
automation tests, Unity's RunChoicesTests, Godot's units.gd and dock_units.gd, Roblox's RunChoices_Test.luau)."""

import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGINS = {
    "unreal": os.path.join(ROOT, "plugin", "unreal", "Autopilot", "Source"),
    "unity": os.path.join(ROOT, "plugin", "unity", "com.ramenvr.autopilot"),
    "godot": os.path.join(ROOT, "plugin", "godot", "addons", "autopilot"),
    "roblox": os.path.join(ROOT, "plugin", "roblox", "src"),
}
EXTENSIONS = (".cpp", ".h", ".cs", ".gd", ".luau")
COMMENT = {".cpp": r"//.*", ".h": r"//.*", ".cs": r"//.*", ".gd": r"#.*", ".luau": r"--.*"}


def _code(plugin):
    """The plugin's sources (tests left out), comments taken out, as one text."""
    out = []
    for folder, _dirs, files in os.walk(PLUGINS[plugin]):
        if os.sep + "Tests" in folder or os.sep + "tests" in folder:
            continue
        for name in files:
            ext = os.path.splitext(name)[1]
            if ext in EXTENSIONS and not name.endswith("Tests.cpp"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    text = re.sub(r"/\*.*?\*/", "", f.read(), flags=re.S) if ext != ".luau" else f.read()
                    out.append(re.sub(COMMENT[ext], "", text))
    return "\n".join(out)


def _reads(code, key):
    """Whether the code reads the frame's `key`: as a quoted name ("key", 'key', TEXT("key")) or a field (.key)."""
    return re.search(r"""["']%s["']|\.%s\b""" % (key, key), code) is not None


@pytest.mark.parametrize("plugin", sorted(PLUGINS))
def test_each_plugin_keeps_its_pick_per_project_and_never_sends_it(plugin):
    code = _code(plugin)
    assert not re.search(r"\brun_choice\b", code), plugin  # (never the agent service's pair for the computer)
    assert "isn't offered now: this run plays" in code, plugin
    # (the frame's run_choices read, with command_line, so serve's --model wins over the project's pick, and playable,
    # for greyed entries: keys no plugin read before the dropdowns. chosen, reason and own are read elsewhere too, so a
    # check here would pass without a dropdown: the plugins' own tests cover them)
    for key in ("run_choices", "command_line", "playable"):
        assert _reads(code, key), (plugin, key)
