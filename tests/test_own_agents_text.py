"""What Autopilot's own agents (OpenCode, Claude Code, Codex) read first, pinned by hash: their system prompt (for every
engine) and the request message (first_message) for fixed games. An outside agent (`autopilot connect`) is given a
shorter INSTRUCTIONS.md and REQUEST.md, built beside these; these stay byte for byte what they were.

A change to SYSTEM, KIT.md, an engine's kit section, research.DOC, a workflow or the briefing changes these hashes on
purpose: run `python tests/test_own_agents_text.py` and put the hashes it prints in EXPECTED.
"""

import ast
import hashlib
import json
import pathlib
import sys
import tempfile
import types

import pytest
from test_activity import open_run
from test_autopilot import FakeLink

from autopilot import engines
from autopilot.agents import claude_code, codex, opencode, session
from autopilot.kit.game import Game

ENV = ("AUTOPILOT_RESEARCH_SECONDS", "AUTOPILOT_RESEARCH_CALLS", "AUTOPILOT_RESEARCHERS", "AUTOPILOT_REVIEWER")


def _game():
    g = Game(FakeLink())
    g.look = {"x": 0.1, "y": 0.1}
    return g


def _runs(root, n, summary):
    for i in range(n):
        run = root / "runs" / f"r0{i:02}"
        run.mkdir(parents=True)
        (run / "prompt.txt").write_text(f"Request {i} " + "q" * 400, encoding="utf-8")
        (run / "report.json").write_text(json.dumps({"outcome": "achieved", "summary": summary(i)}))


def _rich(root, game):
    (root / "notes.md").write_text("".join(f"- fact {i}: " + "n" * 60 + "\n" for i in range(1000)), encoding="utf-8")
    (root / "lib.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    _runs(root, 30, lambda i: f"Done {i} " + "s" * 600)
    game.level_info = types.SimpleNamespace(levels=[f"/Game/Maps/Level_{i:04}" for i in range(2000)], playing="",
                                            open="/Game/Maps/Level_0000", asked="", hint="", playing_asked=False,
                                            failed="")
    return "screen_texts: " + json.dumps({f"t{i}": "o" * 100 for i in range(300)})


def _long_parts(root, game):
    """A game whose briefing has every part the outside agent's is shorter in: a long codex README, many files with
    the request's words, earlier runs with long summaries over many lines, a live game with long lists."""
    (root / "notes.md").write_text("".join(f"- note {i}: " + "n" * 80 + "\n" for i in range(60)), encoding="utf-8")
    (root / "lib.py").write_text("".join(f"def helper_{i}():\n    return {i}\n\n" for i in range(30)),
                                 encoding="utf-8")
    _runs(root, 8, lambda i: "\n".join(f"Line {k} of run {i}: " + "w" * 140 for k in range(6)))
    codex_dir = root / "codex" / "blueprints"
    codex_dir.mkdir(parents=True)
    head = "".join(f"| table {i} | what is where |\n" for i in range(20))
    (root / "codex" / "README.md").write_text(
        head + "".join(f"- Parent_{i} (25): " + "b" * 150 + "\n" for i in range(100)), encoding="utf-8")
    for i in range(60):
        (codex_dir / f"BP_Crate{i:02}.txt").write_text("open the crate\n" * (1 + i % 5), encoding="utf-8")
    for i in range(200):  # (so the request's words are rare: ranked, not "in most files")
        (codex_dir / f"BP_Other{i:03}.txt").write_text("nothing here\n", encoding="utf-8")
    return "\n".join([
        'level: "/Game/Maps/Demo"',
        "controls: " + json.dumps({f"Action{i}": [f"Key{i}"] for i in range(40)}),
        "screen_texts: " + json.dumps({f"t{i}": "text " * 4 for i in range(200)}),
        "ui: " + json.dumps([{"id": f"button_{i}", "kind": "button", "label": f"Button {i}"} for i in range(300)]),
        "network: " + json.dumps("The game runs as a listen server. " + "n" * 900),
    ])


FIXTURES = {
    "empty": lambda root, game: "(the game)",
    "rich": _rich,
    "rich-going-on": _rich,
    "long-parts": _long_parts,
}


def system_texts():
    """{name: text} of every own agent's system prompt, for every engine."""
    out = {}
    with pytest.MonkeyPatch.context() as mp:
        for name in ENV:
            mp.delenv(name, raising=False)
        for name, engine in engines.ENGINES.items():
            out[f"system opencode {name}"] = opencode.system_text(engine, "runs/r1")
            out[f"system codex {name}"] = codex.system_text(engine, "runs/r1")
            out[f"system claude-code {name}"] = session.system_prompt(
                engine, "runs/r1", agents=claude_code.agents_note(claude_code.RESEARCHERS, True))
    return out


def request_messages():
    """{name: text} of the request message every own agent starts from, for each fixed game."""
    out = {}
    for name, build in FIXTURES.items():
        with tempfile.TemporaryDirectory() as tmp, pytest.MonkeyPatch.context() as mp:
            for env in ENV:
                mp.delenv(env, raising=False)
            game = _game()
            s, _, _ = open_run(game, pathlib.Path(tmp), mp)
            opening = build(pathlib.Path(tmp) / "fake", game)
            mp.setattr(session.Session, "opening", lambda self, text=opening: text)
            s.going_on = name.endswith("going-on")
            out[f"message {name}"] = session.first_message(s)
    return out


def hashes():
    return {name: [len(text), hashlib.sha256(text.encode("utf-8")).hexdigest()]
            for name, text in {**system_texts(), **request_messages()}.items()}


# [characters, sha256], computed at 5c6319c (before the outside agent's files got shorter)
EXPECTED = {
    "message empty": [3089, "8bcbdfc9e1638bc6a3f88b8c02bd0021fbcbea40d97938aad6d163c0f56a4558"],
    "message long-parts": [37933, "815ae46bb5b568aadf7894eafa4f2cc1367c2ddfa3fd2488d81b79e6547d5f4b"],
    "message rich": [39233, "1ababf408872ca2e21c8bf2e514ca4c42a9d29134649f6548458b9e094c60ff6"],
    "message rich-going-on": [39564, "42f3cb8f41aeea822adc51e2ad63e76eddf5129ca674f0c8bf85b9f66eadd5d4"],
    "system claude-code godot": [82445, "29c018d90db733619b92b02b1b46a021286be238b419462c8fac0aebe619aaf6"],
    "system claude-code roblox": [86517, "7bbc75f8dfc1a2e721256c1d4b8d5e7a3584e5571e527b0438a9d8a821708c97"],
    "system claude-code sbox": [76368, "4752b27cb86c304b8f76a40bfa5654534153062412b26054e315352fe412a261"],
    "system claude-code roblox-mcp": [80597, "14a460a30d3cf5b7381d1fcb5179c4f4eae7fd85222e956aed8ba4ff059eb595"],
    "system claude-code unity": [83412, "0eb1eaf0c1be1dea3ee76f0714cdc1090e52794b5df3b62c47bb14e236597600"],
    "system claude-code unreal": [71417, "76272847347a1e803ee590be1340af9bf2268492a8cd57111f89366b3c80deb3"],
    "system codex godot": [82589, "7ae76263c3a215f621b13e098017bed894c3373419c281fd6314a62bb2779fa2"],
    "system codex roblox": [86661, "b46edef927b028a8278b4887e0b183d06c0334522b766077dde27ede33937164"],
    "system codex sbox": [76512, "c872407a1433e5f2962b70789d3336821ac4902450dced0456b9e34ced06d536"],
    "system codex roblox-mcp": [80741, "013491854d7464e1c237351a46b831eac7ae135ebb78b88e19151c9801ffcb67"],
    "system codex unity": [83556, "883ea5fcff12265af8b0f8b8ba2667dcf13ecba451129c55df7b87a7f342eb5b"],
    "system codex unreal": [71561, "0ca239005530f9cd3a32b17d0786ba7b5ca1565247c16c8ea32ae0fbe67000e8"],
    "system opencode godot": [82545, "897612a2976b290d591891e66b5ce7303add345ee51bb302de752bbfd4202cd3"],
    "system opencode roblox": [86617, "96a05e73a5bfd33460ce0f291d73d1524d34a36528d65ecfca8e2a58e482788d"],
    "system opencode sbox": [76468, "a8acb9d90b08bba0d1bc3b1045f270bbdd182c55367c3c860832aa9c33338f49"],
    "system opencode roblox-mcp": [80697, "fcaef326ba936691a5af9f69a59d2f8eb4309d9257fb74252c9d0eddc2f0dee2"],
    "system opencode unity": [83512, "4118eb0e8d240558a1e46be4b0784f50acbfb95cfcbbb02547da7ddcaaef83f6"],
    "system opencode unreal": [71517, "28eb5b69e0a8360f016e35f3f3857fe6d3728019f0bf290ac7e1264a7e22cb28"],
}


def test_the_own_agents_read_what_they_read_before():
    got = hashes()
    assert set(got) == set(EXPECTED)
    changed = [name for name in EXPECTED if got[name] != EXPECTED[name]]
    assert not changed, changed


# The test above calls first_message and system_prompt itself; this one reads the code that calls them, so an own
# agent that asks for the shorter text by mistake fails here. Only the outside agent's path (external.py) and the
# session's own first_message (which hands short on to briefing) may ask for it.
SHORTER = {"first_message": 1, "system_prompt": 3, "briefing": 2}  # (name: positional arguments of the full text)
MAY_ASK = {"external.py", "session.py"}


def _calls(path):
    """[(name, line, asks for the shorter text)] of each call to a SHORTER function in the file at path."""
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
        if name not in SHORTER:
            continue
        asks = (len(node.args) > SHORTER[name] or any(isinstance(a, ast.Starred) for a in node.args)
                or any(k.arg in (None, "short", "room") for k in node.keywords))  # (None: **kwargs)
        out.append((name, node.lineno, asks))
    return out


def test_no_own_agent_asks_for_the_outside_agents_shorter_text():
    package = pathlib.Path(session.__file__).parents[1]
    asking, callers = [], {}
    for path in sorted(package.rglob("*.py")):
        for name, line, asks in _calls(path):
            callers.setdefault(path.name, set()).add(name)
            if asks and path.name not in MAY_ASK:
                asking.append(f"{path.relative_to(package)}:{line} {name}")
    assert not asking, asking
    # (the check reads the own agents' calls: each starts from first_message, and has a system prompt)
    for module in (claude_code, codex, opencode):
        assert {"first_message", "system_prompt"} <= callers[pathlib.Path(module.__file__).name], module.__name__


if __name__ == "__main__":
    json.dump(hashes(), sys.stdout, indent=1, sort_keys=True)
    print()
