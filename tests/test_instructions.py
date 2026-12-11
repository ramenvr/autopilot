"""The user's instructions for Autopilot (autopilot/instructions.py): the project's workflows/all.md, read and written
by the plugins' Settings box through the agent service (an `instructions` frame), shown in every briefing as "How to
play this game", never written by Autopilot's own agents, and kept with Aura like the rest of the project's memory."""

import asyncio
import json
import os
import types

import pytest
from test_aura_memory import Storage, read, write
from test_detectors import Plugin
from test_opencode import decide

from autopilot import aura_memory, bridge, cli, codex, instructions, memory, workflows
from autopilot.agents import claude_code as cc
from autopilot.agents import opencode
from autopilot.agents import session as sessionmod
from autopilot.agents.files import FileTools


@pytest.fixture
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(codex, "MEMORY", str(tmp_path / "mem"))
    return tmp_path / "mem"


# The file

def test_the_text_is_written_read_and_removed_when_empty(tmp_path):
    folder = str(tmp_path / "Game")
    assert instructions.read(folder) == ""
    assert instructions.path(folder) == os.path.join(folder, "workflows", "all.md")
    instructions.write(folder, "Pitfall: the door opens only with E held for 1 second.\n")
    assert instructions.read(folder) == "Pitfall: the door opens only with E held for 1 second."
    assert (tmp_path / "Game" / "workflows" / "all.md").read_text("utf-8").startswith("Pitfall")
    instructions.write(folder, "  \n ")  # (an empty box: no file, so the briefing has no part for it)
    assert not os.path.exists(instructions.path(folder)) and instructions.read(folder) == ""
    instructions.write(folder, "")  # (no file to remove: nothing happens)


def test_more_than_the_limit_is_refused_and_the_file_stays(tmp_path):
    folder = str(tmp_path / "Game")
    assert instructions.LIMIT == 8000
    instructions.write(folder, "keep")
    instructions.write(folder, "x" * instructions.LIMIT)  # (exactly the limit: taken)
    assert len(instructions.read(folder)) == instructions.LIMIT
    with pytest.raises(instructions.TooLong):
        instructions.write(folder, "y" * (instructions.LIMIT + 1))
    assert instructions.read(folder) == "x" * instructions.LIMIT


def test_a_write_that_fails_before_its_rename_leaves_the_old_file(tmp_path, monkeypatch):
    folder = str(tmp_path / "Game")
    instructions.write(folder, "old")

    def broken(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(memory.os, "replace", broken)
    with pytest.raises(OSError):
        instructions.write(folder, "new")
    monkeypatch.undo()
    assert instructions.read(folder) == "old"
    assert [n for n in os.listdir(tmp_path / "Game" / "workflows")] == ["all.md"]  # (no temporary file left)


def test_the_folder_is_the_one_project_of_names(mem, quiet):
    # (the same rule as every run's memory: the name, then name-<8 digits> when the name's folder is another id's)
    (mem / "Game").mkdir(parents=True)
    (mem / "Game" / "project.json").write_text(json.dumps({"project_id": "other"}), "utf-8")
    link = Plugin([{"type": "instructions", "text": "Use the lift, not the stairs."}])
    link.hello = {"project": "Game", "project_id": "ABCDEF12-3456"}
    _serve(link)
    assert instructions.read(str(mem / "Game-abcdef12")) == "Use the lift, not the stairs."
    assert not (mem / "Game" / "workflows").exists()
    (answer,) = _answers(link)
    assert answer["path"] == instructions.path(str(mem / "Game-abcdef12"))


# The call

def _serve(link):
    with pytest.raises(KeyboardInterrupt):
        cli.cmd_serve(link, types.SimpleNamespace(path=None, model=None))


def _answers(link):
    return [f for f in link.sent if f.get("type") == "instructions"]


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(cli.account, "send_state", lambda *a, **k: None)
    monkeypatch.setattr(cli.account, "SignIn", lambda link: None)


def test_the_agent_service_offers_the_call_in_its_welcome():
    # (a plugin shows the box only when the welcome's features say so; an older agent service's don't: "update
    # Autopilot" there, never an error)
    assert "instructions" in bridge.BRAIN_FEATURES


def test_the_plugin_reads_writes_and_clears_the_instructions(mem, quiet):
    folder = str(mem / "Game")
    link = Plugin([{"type": "instructions"},
                   {"type": "instructions", "text": "Pitfall: jump twice at the gap."},
                   {"type": "instructions"},
                   {"type": "instructions", "text": ""}])
    _serve(link)
    first, wrote, again, cleared = _answers(link)
    where = instructions.path(folder)
    assert first == {"type": "instructions", "ok": True, "text": "", "path": where, "limit": 8000}
    assert wrote == {"type": "instructions", "ok": True, "text": "Pitfall: jump twice at the gap.", "path": where,
                     "limit": 8000}
    assert again == wrote
    assert cleared == {"type": "instructions", "ok": True, "text": "", "path": where, "limit": 8000}
    assert not os.path.exists(where)


def test_too_long_or_not_text_is_refused_with_a_reason_and_the_file_kept(mem, quiet):
    folder = str(mem / "Game")
    instructions.write(folder, "keep this")
    link = Plugin([{"type": "instructions", "text": "z" * 8001},
                   {"type": "instructions", "text": 42}])
    _serve(link)
    long, odd = _answers(link)
    assert long["ok"] is False and "8,000" in long["message"] and long["text"] == "keep this"
    assert odd["ok"] is False and odd["path"] == instructions.path(folder) and odd["text"] == "keep this"
    assert instructions.read(folder) == "keep this"


def test_a_write_that_fails_says_why(mem, quiet, monkeypatch):
    def broken(folder, text, base=None):
        raise OSError("read-only folder")

    monkeypatch.setattr(instructions, "write", broken)
    link = Plugin([{"type": "instructions", "text": "anything"}])
    _serve(link)
    (answer,) = _answers(link)
    assert answer["ok"] is False and "read-only folder" in answer["message"]


# The briefing

def test_the_briefing_shows_the_file_as_how_to_play_this_game(tmp_path):
    root = str(tmp_path)
    instructions.write(root, "- Always read the HUD after a death.")
    flow = workflows.text("goal", root)
    assert flow.startswith("## The workflow for this request") and "Always read the HUD" not in flow
    told = workflows.instructions(root)
    assert told.startswith("## How to play this game")
    assert "written by the user" in told.lower() and "never edit it" in told.lower()
    assert "workflows/all.md" in told and "Always read the HUD after a death." in told
    assert workflows.instructions(str(tmp_path / "none")) == ""


def test_every_kind_of_run_gets_it_in_its_briefing(tmp_path, monkeypatch):
    from test_autopilot import FakeLink

    from autopilot.kit.game import Game

    monkeypatch.setenv("AUTOPILOT_SANDBOX", "off")
    monkeypatch.setattr(codex, "MEMORY", str(tmp_path))
    instructions.write(os.path.join(str(tmp_path), "fake"), "Pitfall: the door opens only with E held.")
    for i, prompt in enumerate(("Open the crate and reach the roof", "Verify that the crate opens with E",
                                "Explore the game for bugs")):
        s = sessionmod.Session(Game(FakeLink()), "fake", prompt, f"r{i}")
        text = sessionmod.briefing(s)
        assert "## How to play this game" in text and "Pitfall: the door opens only with E held." in text, prompt
        flow = text.split("## The workflow for this request", 1)[1].split("\n## ", 1)[0]
        assert "Pitfall" not in flow, prompt  # (no longer under the workflow for the request)


# Autopilot's own agents never write it

GAME_FILES = ("workflows/all.md", "workflows/goal.md", "workflows/new.md")


def _game(tmp_path):
    root = tmp_path / "memory" / "Farm"
    (root / "runs" / "r1").mkdir(parents=True)
    instructions.write(str(root), "the user's words")
    return root


def test_autopilots_file_tools_refuse_the_users_instructions(tmp_path):
    root = _game(tmp_path)
    files = FileTools(str(root), "runs/r1", sessionmod.PACKAGE)
    assert "the user's words" in files.call("read_file", {"path": "workflows/all.md"})  # (read: yes)
    for path in GAME_FILES:
        assert files.call("write_file", {"path": path, "content": "x"}).startswith("Refused"), path
    assert files.call("edit_file", {"path": "workflows/all.md", "old": "user's", "new": "agent's"}).startswith(
        "Refused")
    assert instructions.read(str(root)) == "the user's words"


def test_claude_codes_guard_refuses_the_users_instructions(tmp_path):
    root = _game(tmp_path)
    session = types.SimpleNamespace(root=str(root), run_dir=str(root / "runs" / "r1"), run_rel="runs/r1",
                                    research_budget=600.0, research_over=lambda: False)
    (matcher,) = cc._guard(session)["PreToolUse"]

    def decision(name, args):
        data = {"hook_event_name": "PreToolUse", "tool_name": name, "tool_input": args}
        out = asyncio.run(matcher.hooks[0](data, "toolu_x", {}))
        return out.get("hookSpecificOutput", {}).get("permissionDecision", "allow")

    assert decision("Read", {"file_path": str(root / "workflows" / "all.md")}) == "allow"
    assert decision("Write", {"file_path": str(root / "runs" / "r1" / "harness.py"), "content": "x"}) == "allow"
    for rel in GAME_FILES:
        full = str(root / rel)
        assert decision("Write", {"file_path": full, "content": "x"}) == "deny", rel
        assert decision("Edit", {"file_path": full, "old_string": "a", "new_string": "b"}) == "deny", rel
        assert decision("Write", {"file_path": rel, "content": "x"}) == "deny", rel


def test_opencodes_rules_refuse_the_users_instructions(tmp_path):
    root = _game(tmp_path)
    rules = opencode.permissions(str(root), "runs/r1")
    full = os.path.realpath(str(root)).replace("\\", "/")
    assert decide(rules, "edit", "runs/r1/harness.py") == "allow"
    assert decide(rules, "read", "workflows/all.md") == "allow"
    for rel in GAME_FILES:
        assert decide(rules, "edit", rel) == "deny", rel
        assert decide(rules, "edit", f"{full}/{rel}") == "deny", rel


# Team sync (autopilot/aura_memory.py, unchanged): the file is synced; which edit wins

def test_team_sync_carries_the_instructions(tmp_path):
    assert aura_memory.is_synced("workflows/all.md")
    folder = str(tmp_path / "Game")
    instructions.write(folder, "words")
    write(folder, "project.json", "{}")
    assert "workflows/all.md" in aura_memory.synced_files(folder)
    assert "project.json" not in aura_memory.synced_files(folder)
    assert not aura_memory.is_learned("workflows/all.md")  # (so not merged by line, and kept by a Reset memory)


@pytest.fixture
def storage():
    s = Storage()
    yield s
    s.server.shutdown()


def test_an_edit_reaches_the_other_machine_at_its_next_run(storage, tmp_path):
    a, b = str(tmp_path / "one" / "Farm"), str(tmp_path / "two" / "Farm")
    instructions.write(a, "from a")
    storage.sync().save(a)  # (after a's run)
    storage.sync().restore(b)  # (before b's run)
    assert instructions.read(b) == "from a"


def test_both_machines_edit_it_the_first_saved_wins_and_the_other_is_kept_aside(storage, tmp_path):
    # Both changed it since they last agreed: the copy stored with Aura (the machine whose run saved first) is taken,
    # whichever edit was made later; the other machine's is moved to <memory>/.restore-backup/<project>/<time>/,
    # which nothing reads
    a, b = str(tmp_path / "one" / "Farm"), str(tmp_path / "two" / "Farm")
    instructions.write(a, "shared")
    storage.sync().save(a)
    storage.sync().restore(b)
    instructions.write(a, "edited on a")
    instructions.write(b, "edited on b, later")
    storage.sync().save(a)  # (a's run ends first)
    storage.sync().save(b)  # (b's run ends: its own edit is replaced by a's)
    assert instructions.read(a) == instructions.read(b) == "edited on a"
    assert storage.files["workflows/all.md"] == b"edited on a\n"
    backup = tmp_path / "two" / aura_memory.RESTORE_BACKUP / "Farm"
    (kept,) = [p for p in backup.rglob("all.md")]
    assert read(str(kept.parent.parent), "workflows/all.md") == "edited on b, later\n"


def test_the_users_own_agent_is_told_the_file_is_the_users():
    # (its own native file tools are outside Autopilot's control: it is told in words)
    from autopilot.agents import external

    assert "workflows/all.md" in external.EXTERNAL_TOOLS and "never change it" in external.EXTERNAL_TOOLS


# The project's folder must be inside the memory folder: a name from the editor's hello never leads elsewhere

@pytest.mark.parametrize("name", ["../../escape", "..", ".", "a/b", "a\\b", "   ", 42, "x\x00y"])
def test_a_name_that_leaves_the_memory_folder_is_refused_and_nothing_is_read_or_written(mem, quiet, tmp_path, name):
    outside = tmp_path / "escape"
    (outside / "workflows").mkdir(parents=True)
    (outside / "workflows" / "all.md").write_text("someone else's file\n", "utf-8")
    hello = {"project": name, "project_id": "ABCDEF12"} if name is not None else {"project_id": "ABCDEF12"}
    link = Plugin()
    link.hello = hello
    before = sorted(str(p) for p in tmp_path.rglob("*"))
    # (the call itself: the serve loop's other answers to such a hello are as on staging)
    cli.answer_instructions(link, {"type": "instructions"})
    cli.answer_instructions(link, {"type": "instructions", "text": "planted"})
    read, wrote = _answers(link)
    for answer in (read, wrote):
        assert answer["ok"] is False and answer["text"] == "" and answer["path"] == "", answer
        assert "folder" in answer["message"]
    assert sorted(str(p) for p in tmp_path.rglob("*")) == before  # (nothing made, no project.json either)
    assert (outside / "workflows" / "all.md").read_text("utf-8") == "someone else's file\n"


def test_an_absolute_path_as_the_name_is_refused(mem, quiet, tmp_path):
    target = tmp_path / "abs"
    link = Plugin()
    link.hello = {"project": str(target)}
    cli.answer_instructions(link, {"type": "instructions", "text": "planted"})
    (answer,) = _answers(link)
    assert answer["ok"] is False and not target.exists()


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks")
def test_a_symlinked_folder_that_leaves_the_memory_folder_is_refused(mem, quiet, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    mem.mkdir(parents=True)
    try:
        os.symlink(outside, mem / "Game", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks not allowed here")
    link = Plugin([{"type": "instructions"}, {"type": "instructions", "text": "planted"}])
    _serve(link)
    assert all(a["ok"] is False for a in _answers(link))
    assert list(outside.iterdir()) == []
    # (and a workflows/ folder inside the project's that points out of it)
    os.remove(mem / "Game")
    (mem / "Game").mkdir()
    os.symlink(outside, mem / "Game" / "workflows", target_is_directory=True)
    link = Plugin([{"type": "instructions", "text": "planted"}])
    _serve(link)
    (answer,) = _answers(link)
    assert answer["ok"] is False and list(outside.iterdir()) == []


# Bad text never ends the agent service

def test_half_an_emoji_is_refused_and_the_service_goes_on(mem, quiet):
    folder = str(mem / "Game")
    instructions.write(folder, "keep this")
    link = Plugin([{"type": "instructions", "text": "a\ud83d"}, {"type": "instructions"}])
    _serve(link)
    bad, after = _answers(link)  # (the second frame is still answered: the service didn't end)
    assert bad["ok"] is False and "character" in bad["message"] and bad["text"] == "keep this"
    assert after["ok"] is True and instructions.read(folder) == "keep this"
    assert [n for n in os.listdir(os.path.join(folder, "workflows"))] == ["all.md"]


# The file's form: one rule (stripped at both ends, line ends as \n, characters counted, the text plus one newline)

def test_line_ends_are_kept_as_newlines_and_counted_once(tmp_path):
    folder = str(tmp_path / "Game")
    instructions.write(folder, "  a\r\nb\rc\n\n")
    with open(instructions.path(folder), "rb") as f:
        assert f.read() == b"a\nb\nc\n"
    lines = "\r\n".join(["x"] * 2668)  # (8,002 characters with CRLF, 7,999 with \n: taken)
    instructions.write(folder, lines)
    assert len(instructions.read(folder)) == 2668 * 2 - 1
    assert len("\U0001f600" * instructions.LIMIT) == instructions.LIMIT  # (an emoji is one character)
    instructions.write(folder, "\U0001f600" * instructions.LIMIT)


# No blind overwrite: a save says what it was edited from, and a file changed since is not replaced

def test_a_save_from_an_old_read_does_not_replace_a_newer_file(mem, quiet):
    folder = str(mem / "Game")
    instructions.write(folder, "changed elsewhere")
    link = Plugin([{"type": "instructions", "text": "my edit", "base": "what the box read"},
                   {"type": "instructions", "text": "my edit", "base": "changed elsewhere"}])
    _serve(link)
    stale, fresh = _answers(link)
    assert stale["ok"] is False and stale["text"] == "changed elsewhere" and "changed" in stale["message"]
    assert fresh["ok"] is True and fresh["text"] == "my edit"
    assert instructions.read(folder) == "my edit"


def test_the_base_is_compared_in_the_files_form(mem, quiet):
    folder = str(mem / "Game")
    instructions.write(folder, "a\nb")
    link = Plugin([{"type": "instructions", "text": "c", "base": "  a\r\nb \n"}])  # (the same text, as a box has it)
    _serve(link)
    (answer,) = _answers(link)
    assert answer["ok"] is True and instructions.read(folder) == "c"


# The briefing: the short form too, and nothing when there is no file

def test_the_short_briefing_and_no_file(tmp_path, monkeypatch):
    from test_autopilot import FakeLink

    from autopilot.kit.game import Game

    monkeypatch.setenv("AUTOPILOT_SANDBOX", "off")
    monkeypatch.setattr(codex, "MEMORY", str(tmp_path))
    prompts = ("Open the crate and reach the roof", "Verify that the crate opens with E", "Explore the game for bugs")
    for i, prompt in enumerate(prompts):
        s = sessionmod.Session(Game(FakeLink()), "fake", prompt, f"n{i}")
        assert "## How to play this game" not in sessionmod.briefing(s), prompt
        assert "## How to play this game" not in sessionmod.briefing(s, short=True, room=20000), prompt
    words = "Pitfall: the door opens only with E held. " * 150  # (about 6,300 characters: kept whole)
    instructions.write(os.path.join(str(tmp_path), "fake"), words)
    for i, prompt in enumerate(prompts):
        s = sessionmod.Session(Game(FakeLink()), "fake", prompt, f"s{i}")
        text = sessionmod.briefing(s, short=True, room=20000)
        assert text.count("## How to play this game") == 1 and words.strip() in text, prompt


def test_a_never_synced_machines_text_is_replaced_by_the_teams(storage, tmp_path):
    # A machine that never synced this project (a new teammate) typed its own text first: there is no copy both agreed
    # on, so the team's stored copy is taken before its next run, and its own text goes to .restore-backup
    a, b = str(tmp_path / "one" / "Farm"), str(tmp_path / "two" / "Farm")
    instructions.write(a, "the team's")
    storage.sync().save(a)
    instructions.write(b, "the new teammate's")
    storage.sync().restore(b)  # (before b's first run)
    assert instructions.read(b) == "the team's"
    (kept,) = list((tmp_path / "two" / aura_memory.RESTORE_BACKUP / "Farm").rglob("all.md"))
    assert kept.read_text("utf-8") == "the new teammate's\n"


def test_clearing_the_box_clears_it_for_the_team(storage, tmp_path):
    a, b = str(tmp_path / "one" / "Farm"), str(tmp_path / "two" / "Farm")
    instructions.write(a, "shared")
    write(a, "notes.md", "what runs learned\n")  # (a store with nothing else in it is taken as erased, not cleared)
    storage.sync().save(a)
    storage.sync().restore(b)
    instructions.write(a, "")  # (the box emptied on a)
    storage.sync().save(a)
    storage.sync().restore(b)
    assert instructions.read(b) == "" and "workflows/all.md" not in storage.files


# The four plugins, read as source (no editor here: what each one's code says, not how it draws). Each one fails if
# its box goes back to throwing away a refused save, saving without the text it was typed over, or reading only on
# connect, or if its words drift from the others'.

PLUGINS = {
    "roblox": ("roblox/src/Editor.luau", "roblox/src/SettingsPage.luau", "roblox/src/Dock.luau"),
    "godot": ("godot/addons/autopilot/editor_bridge.gd", "godot/addons/autopilot/ui/settings_page.gd",
              "godot/addons/autopilot/dock.gd"),
    "unity": ("unity/com.ramenvr.autopilot/Runtime/PlaytestClient.cs",
              "unity/com.ramenvr.autopilot/Editor/AutopilotView.Settings.cs",
              "unity/com.ramenvr.autopilot/Editor/AutopilotView.cs"),
    "unreal": ("unreal/Autopilot/Source/AutopilotPlaytest/Private/PlaytestSubsystem.cpp",
               "unreal/Autopilot/Source/AutopilotPlaytestEditor/Private/SPlaytestPanel.cpp",
               "unreal/Autopilot/Source/AutopilotPlaytestEditor/Private/SPlaytestPanel.cpp"),
}


def _plugin(name):
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent / "plugin"
    client, page, opener = (" ".join((root / rel).read_text("utf-8").split()) for rel in PLUGINS[name])
    return client, page, opener


@pytest.mark.parametrize("name", sorted(PLUGINS))
def test_each_plugin_sends_the_base_and_keeps_a_refused_save_in_the_box(name):
    client, page, _ = _plugin(name)
    sends_base = {"roblox": 'base = self.instructionsBase', "godot": '"base": instructions_base',
                  "unity": '["base"] = instructionsBase', "unreal": 'SetStringField(TEXT("base"), InstructionsBase)'}
    assert sends_base[name] in client
    # (the answer to a save: refused, the base moves to the file's text and the draft stays; taken, the draft goes
    # unless it was typed on while the answer was out)
    kept = {"roblox": "if frame.ok == false then self.instructionsBase = self.instructions.text elseif "
                      "self.instructionsDraft ~= nil and self.instructionsDraft ~= sentText then "
                      "self.instructionsBase = self.instructions.text self.instructionsDirty = true else "
                      "self.instructionsDraft = nil end",
            "godot": "if not saved: instructions_base = str(instructions[\"text\"]) elif instructions_draft != null "
                     "and instructions_draft != sent_text: instructions_base = str(instructions[\"text\"]) "
                     "instructions_dirty = true else: instructions_draft = null",
            "unity": 'if (InstructionsMessage != "") instructionsBase = Instructions; else if (InstructionsDraft '
                     "!= null && InstructionsDraft != sentText) { instructionsBase = Instructions; "
                     "instructionsDirty = true; } else InstructionsDraft = null;",
            "unreal": "if (!bSaved) { InstructionsBase = Instructions; } else if (bInstructionsDraft && "
                      "!InstructionsDraft.Equals(SentText.GetValue(), ESearchCase::CaseSensitive)) { "
                      "InstructionsBase = Instructions; bInstructionsDirty = true; } else { "
                      "bInstructionsDraft = false; InstructionsDraft.Empty(); }"}
    assert kept[name] in client
    # (a save only when the words changed since the last read or answer)
    dirty = {"roblox": "if not self.instructionsDirty then return false end",
             "godot": "if not instructions_dirty or not can_set_instructions(): return false",
             "unity": "if (!instructionsDirty) return;", "unreal": "if (!bInstructionsDirty) {"}
    assert dirty[name] in client


@pytest.mark.parametrize("name", sorted(PLUGINS))
def test_each_plugin_reads_again_when_settings_opens(name):
    _, _, opener = _plugin(name)
    opens = {"roblox": "self.editor:askAccount() self.editor:readInstructions()",
             "godot": "ask_account() bridge.read_instructions()",
             "unity": 'if (Page == "settings") EditorHost.Client?.ReadInstructions();',
             "unreal": "Bridge->RequestAccount(); Bridge->ReadInstructions();"}
    assert opens[name] in opener


def test_the_four_plugins_say_the_same_words():
    words = ("Instructions for Autopilot",
             "How to play this game: pitfalls to avoid, the steps needed to do basic things. Autopilot's agent runs "
             "(verify, goal, explore) follow them; play, run and regress don't. Autopilot never edits them.",
             "Update Autopilot to edit these instructions here: the agent service in use is older than this plugin.",
             "Connect to the agent service to edit these instructions.",
             "Not saved yet: leave the box to save.",
             "Not connected: connect first to save the Instructions for Autopilot")
    import pathlib

    header = (pathlib.Path(__file__).resolve().parent.parent / "plugin" / "unreal" / "Autopilot" / "Source" /
              "AutopilotPlaytest" / "Public" / "PlaytestSubsystem.h").read_text("utf-8")  # (the older-service line)
    for name in PLUGINS:
        text = " ".join(_plugin(name)) + (header if name == "unreal" else "")
        text = text.replace('" .. "', "").replace('" + "', "").replace('"\n\t+ "', "")
        for w in words:
            assert w in text, (name, w)


def test_the_roblox_mirror_gets_the_text_only_when_it_changed():
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent / "plugin"
    dock = (root / "roblox" / "src" / "Dock.luau").read_text("utf-8")
    state = dock[dock.index("function Dock.editorState(ed: any): any"):]
    state = state[:state.index("\nend\n")]
    assert "local told = if ed.instructions ~= ed.instructionsSent then ed.instructions else nil" in state
    assert "instructions = told," in state and "instructions = ed.instructions," not in state
    assert "s.ed.instructions = ed.instructions" in dock  # (the snapshot: whole)


# Windows paths (checked with ntpath on any machine: not run on Windows itself)

@pytest.mark.parametrize("name", ["D:foo", "D:", "C:foo", "\\\\server\\share\\x", "//server/share/x", "C:\\mem2"])
def test_a_windows_drive_or_share_in_the_name_is_refused(name):
    import ntpath

    assert instructions._bad_name(name, ntpath)  # (a drive or a share: another place than the memory folder)


@pytest.mark.parametrize("full", ["D:foo", "D:\\mem\\Game", "\\\\server\\share\\mem\\Game", "C:\\other\\Game"])
def test_a_path_on_another_drive_or_share_is_not_inside_and_never_raises(full):
    import ntpath

    assert instructions._inside(full, "C:\\mem", ntpath) is False
    assert instructions._inside("C:\\mem\\Game", "C:\\mem", ntpath) is True


def test_a_containment_check_that_fails_is_a_refusal_not_an_end_of_the_service(mem, quiet, monkeypatch):
    def no_common(paths):
        raise ValueError("Paths don't have the same drive")

    monkeypatch.setattr(instructions.os.path, "commonpath", no_common)
    link = Plugin()
    cli.answer_instructions(link, {"type": "instructions", "text": "x"})
    (answer,) = _answers(link)
    assert answer["ok"] is False and answer["path"] == ""


def test_a_folder_that_cant_be_made_is_a_refusal(mem, quiet, monkeypatch):
    # (project_of records the project's id in its folder: a name too long for the disk, or a file in the way)
    def broken(hello):
        raise OSError("File name too long")

    monkeypatch.setattr(codex, "project_of", broken)
    link = Plugin()
    cli.answer_instructions(link, {"type": "instructions"})
    (answer,) = _answers(link)
    assert answer["ok"] is False and "File name too long" in answer["message"]


@pytest.mark.parametrize("name", [".restore-backup", ".restore-staging", ".reset-backup", ".hidden"])
def test_a_name_that_starts_with_a_dot_is_refused(mem, quiet, name):
    # (the sync's and the reset's own folders sit beside the projects' and start with a dot)
    link = Plugin()
    link.hello = {"project": name}
    cli.answer_instructions(link, {"type": "instructions", "text": "x"})
    (answer,) = _answers(link)
    assert answer["ok"] is False and not (mem / name).exists()


def test_saving_the_text_the_file_already_holds_is_taken_whatever_the_base(mem, quiet):
    folder = str(mem / "Game")
    instructions.write(folder, "same words")
    link = Plugin()
    cli.answer_instructions(link, {"type": "instructions", "text": "same words", "base": "an old read"})
    (answer,) = _answers(link)
    assert answer["ok"] is True and instructions.read(folder) == "same words"


@pytest.mark.parametrize("name", sorted(PLUGINS))
def test_each_plugin_forgets_awaited_answers_on_a_new_or_ended_connection_and_keeps_the_typed_text(name):
    # (a source tripwire, not a run of the plugin: a save whose answer never came must not let the next read's answer
    # drop the typed words; they are sent again the next time the box is left)
    client, _, _ = _plugin(name)
    forget = {"roblox": "self.instructionsAwaited = {} if self.instructionsDraft ~= nil then self.instructionsDirty = "
                        "true end",
              "godot": "instructions_awaited.clear() if instructions_draft != null: instructions_dirty = true",
              "unity": "instructionsAwaited.Clear(); if (InstructionsDraft != null) instructionsDirty = true;",
              "unreal": "InstructionsAwaited.Reset(); if (bInstructionsDraft) { bInstructionsDirty = true; }"}
    assert forget[name] in client
    on_welcome = {"roblox": "self:_forgetInstructionAnswers() self:readInstructions()",
                  "godot": "_forget_instruction_answers() read_instructions()",
                  "unity": "ForgetInstructionAnswers(); ReadInstructions();",
                  "unreal": "ForgetInstructionAnswers(); ReadInstructions();"}
    assert on_welcome[name] in client
    on_end = {"roblox": 'self:_forgetInstructionAnswers() self:_fire("connection", false)',
              "godot": "func _forget_memory() -> void: _forget_instruction_answers()",
              "unity": "ForgetInstructionAnswers(); // (either way",
              "unreal": "ForgetInstructionAnswers(); // (every way a connection ends"}
    assert on_end[name] in client
    # (an answer is a save's only when the oldest awaited one was a save)
    in_order = {"roblox": "local sentText = table.remove(self.instructionsAwaited, 1) "
                          "if type(sentText) == \"string\" then",
                "godot": "var sent_text = null if instructions_awaited.is_empty() else "
                         "instructions_awaited.pop_front() if sent_text is String:",
                "unity": "string sentText = instructionsAwaited.Count > 0 ? instructionsAwaited.Dequeue() : null; "
                         "if (sentText != null)",
                "unreal": "SentText = InstructionsAwaited[0]; InstructionsAwaited.RemoveAt(0); } if (SentText.IsSet())"}
    assert in_order[name] in client


@pytest.mark.parametrize("name", sorted(PLUGINS))
def test_each_plugin_keeps_words_typed_while_a_save_was_out(name):
    # (a source tripwire; Roblox's and Godot's are also run: tests/test_roblox.py's Luau test and
    # plugin/godot/tests/dock_units.gd. A save remembers the text it sent; its answer, taken, clears the draft only when
    # the box still holds that text: typed on meanwhile, the rest stays unsaved and goes next over the saved words)
    client, _, _ = _plugin(name)
    remembers = {"roblox": "table.insert(self.instructionsAwaited, text)",
                 "godot": "instructions_awaited.append(text)",
                 "unity": "instructionsAwaited.Enqueue(text);",
                 "unreal": "InstructionsAwaited.Add(TOptional<FString>(Text));"}
    assert remembers[name] in client
    typed_on = {"roblox": "elseif self.instructionsDraft ~= nil and self.instructionsDraft ~= sentText then "
                          "self.instructionsBase = self.instructions.text self.instructionsDirty = true",
                "godot": "elif instructions_draft != null and instructions_draft != sent_text: instructions_base = "
                         "str(instructions[\"text\"]) instructions_dirty = true",
                "unity": "else if (InstructionsDraft != null && InstructionsDraft != sentText) { instructionsBase = "
                         "Instructions; instructionsDirty = true; }",
                "unreal": "else if (bInstructionsDraft && !InstructionsDraft.Equals(SentText.GetValue(), "
                          "ESearchCase::CaseSensitive)) { InstructionsBase = Instructions; "
                          "bInstructionsDirty = true; }"}
    assert typed_on[name] in client


# A file the user wrote by hand that isn't UTF-8 (CONTRIBUTING says it may be written by hand)

CP1252 = "Don't use the caf\u00e9's debug menu\n".encode("cp1252")


def _hand_written(folder, raw=CP1252):
    where = instructions.path(folder)
    os.makedirs(os.path.dirname(where), exist_ok=True)
    with open(where, "wb") as f:
        f.write(raw)
    return where


def test_a_file_that_isnt_utf8_is_never_replaced_and_the_box_says_why(mem, quiet):
    folder = str(mem / "Game")
    where = _hand_written(folder)
    link = Plugin([{"type": "instructions"},
                   {"type": "instructions", "text": "new words", "base": ""},
                   {"type": "instructions", "text": "", "base": ""}])
    _serve(link)
    for answer in _answers(link):
        assert answer["ok"] is False and answer["path"] == where and answer["text"] == "", answer
        assert "UTF-8" in answer["message"], answer
    with open(where, "rb") as f:
        assert f.read() == CP1252  # (the user's file, byte for byte)
    with pytest.raises(instructions.Unreadable):
        instructions.read(folder)
    with pytest.raises(instructions.Unreadable):
        instructions.write(folder, "new words", base="")
    assert instructions.read(str(mem / "None")) == ""  # (no file: none, as before)


def test_the_briefing_keeps_a_file_that_isnt_utf8_and_says_so(tmp_path):
    root = str(tmp_path)
    _hand_written(root)
    told = workflows.instructions(root)
    assert told.startswith("## How to play this game")
    assert "Don't use the caf" in told and "s debug menu" in told  # (the rest of the words, the one character replaced)
    assert "UTF-8" in told


def test_a_save_waits_for_the_projects_lock_and_is_refused_while_it_is_held(mem, quiet, monkeypatch):
    # (the team's sync holds the project's lock while it compares and places files: a save in between would be put
    # over by the team's copy, so a save waits for it, and is refused, the words kept in the box, when it holds on)
    folder = str(mem / "Game")
    monkeypatch.setattr(instructions, "LOCK_WAIT", 0.2)
    with memory.locked(folder, "fetching the memory"):
        link = Plugin()
        cli.answer_instructions(link, {"type": "instructions", "text": "my words", "base": ""})
    (answer,) = _answers(link)
    assert answer["ok"] is False and "fetching the memory" in answer["message"], answer
    assert instructions.read(folder) == ""
    cli.answer_instructions(link, {"type": "instructions", "text": "my words", "base": ""})
    assert _answers(link)[-1]["ok"] is True and instructions.read(folder) == "my words"


@pytest.mark.parametrize("hello", [{}, {"project": ""}, {"project": None, "project_id": "ABCDEF12"}])
def test_a_hello_without_a_name_uses_the_folder_its_runs_use(mem, quiet, hello):
    # (codex.project_of names it "game": the box writes where those runs read)
    link = Plugin()
    link.hello = hello
    cli.answer_instructions(link, {"type": "instructions", "text": "x"})
    (answer,) = _answers(link)
    assert answer["ok"] is True, answer
    assert answer["path"] == instructions.path(codex.project_dir(codex.project_of(hello)))
    assert os.path.basename(os.path.dirname(os.path.dirname(answer["path"]))) == "game"
