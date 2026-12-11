"""Workflows: how a run of each kind goes, step by step, as the agent is told it in its briefing.

A workflow is a short playbook for one kind of request (goal, verify, explore): the order of work, what to read
after each episode and what each reading leads to, when to continue play and when to start over, when to report.
The defaults are the package's (autopilot/workflows/<kind>.md); a project's own (<memory>/<project>/workflows/
<kind>.md) replaces the default for that project. The briefing names the file in use.

<memory>/<project>/workflows/all.md is the user's: how to play this game (pitfalls to avoid, the steps for basic
things; always check the HUD after a death; never use the debug menu in play), typed in the plugins' Settings box
"Instructions for Autopilot" (autopilot/instructions.py) or written by hand. Every run of every kind is shown it, apart
from the workflow, as "How to play this game", and told to follow it and never edit it: Autopilot's agents' file
tools can't write it (autopilot/agents/files.py and each agent's guard; the harness code an agent writes runs as
Python, which these don't hold: autopilot/sandbox.py).

    text(kind, root)       the workflow for a run of `kind` on the project whose memory folder is root, as the
                           briefing shows it ("" when there is none); a kind that has no file falls back on "goal"
    instructions(root)     the user's all.md, as the briefing shows it ("" when there is none)
"""

import os

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.path.join(HERE, "workflows")
KINDS = ("goal", "verify", "explore")
PROJECT_FOLDER = "workflows"  # (in a project's memory folder)
ALL = "all.md"


def _read(path):
    """A file's text, stripped ("" when there is none)."""
    return _read_checked(path)[0]


def _read_checked(path):
    """(a file's text, stripped; whether it was UTF-8). A file that isn't (written by hand in another encoding) is still
    read, the characters UTF-8 can't read as U+FFFD, never dropped: ("", True) when there is none."""
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip(), True
    except UnicodeDecodeError:
        pass
    except OSError:
        return "", True
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip(), False
    except OSError:
        return "", True


def files(kind, root=None):
    """The files a run of `kind` reads its briefing's workflow and how to play from, in order: the project's own for
    the kind (else the package's), then the project's all.md when there is one. [] when the kind has none."""
    kind = kind if kind in KINDS else "goal"
    out = []
    own = os.path.join(root, PROJECT_FOLDER, f"{kind}.md") if root else None
    if own and os.path.isfile(own):
        out.append(own)
    elif os.path.isfile(os.path.join(FOLDER, f"{kind}.md")):
        out.append(os.path.join(FOLDER, f"{kind}.md"))
    everyone = os.path.join(root, PROJECT_FOLDER, ALL) if root else None
    if everyone and os.path.isfile(everyone):
        out.append(everyone)
    return out


def text(kind, root=None):
    """The workflow for the briefing: its heading, where it comes from (so a project can write its own), and the
    files' text. "" when there is none."""
    paths = [p for p in files(kind, root) if not _is_all(p, root)]
    if not paths:
        return ""
    parts = []
    for path in paths:
        body = _read(path)
        if not body:
            continue
        own = root and os.path.abspath(path).startswith(os.path.abspath(root))
        where = (f"this game's {PROJECT_FOLDER}/{os.path.basename(path)}" if own else
                 f"Autopilot's default for a {kind}; this game's own goes in {PROJECT_FOLDER}/{os.path.basename(path)}")
        parts.append(f"({where})\n{body}")
    if not parts:
        return ""
    return "## The workflow for this request\nFollow it in order; it says what each tool result leads to.\n\n" + \
        "\n\n".join(parts)


def _is_all(path, root):
    return bool(root) and os.path.abspath(path) == os.path.abspath(os.path.join(root, PROJECT_FOLDER, ALL))


def instructions(root=None):
    """The user's own words on how to play this game (the project's all.md), for every kind of run: its heading, that
    the user wrote it (follow it, never edit it), and its text. "" when there is none. A file that isn't UTF-8 is still
    shown, saying so (the characters it couldn't read as U+FFFD)."""
    body, utf8 = _read_checked(os.path.join(root, PROJECT_FOLDER, ALL)) if root else ("", True)
    if not body:
        return ""
    odd = "" if utf8 else (" The file isn't UTF-8 text, so a character it couldn't read shows as \ufffd: read around "
                           "it.")
    return (f"## How to play this game\nWritten by the user (Instructions for Autopilot, this game's {PROJECT_FOLDER}/"
            f"{ALL}): follow it. Never edit it.{odd}\n\n{body}")
