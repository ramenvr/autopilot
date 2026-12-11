"""The user's instructions for Autopilot: how to play this game (pitfalls to avoid, the steps for basic things), typed
in the plugins' Settings box "Instructions for Autopilot" and kept as the project's workflows/all.md, which every run's
briefing shows under "How to play this game" (autopilot/workflows.py).

The plugins read and write it through the agent service (an `instructions` frame, autopilot/cli.py), which knows the
project's memory folder (codex.project_of). Autopilot's own agents' file tools read it and can't write it
(autopilot/agents/files.py and the guards of each agent; not the harness code they write, which runs as Python:
autopilot/sandbox.py). Like the rest of the folder, it is kept with Aura for runs through Aura
(autopilot/aura_memory.py).

The file's form, one rule for every writer (the plugins' box here, Aura's box): the text with spaces and line ends
stripped at both ends, every line end as "\n" (CRLF and CR become "\n"), at most LIMIT characters (Unicode code
points, not bytes: an emoji is one) counted in that form, stored as UTF-8 with one "\n" after it. An empty text
removes the file.

    LIMIT                    the most characters it may hold
    form(text)               text in the file's form (without its last newline)
    folder_of(hello)         the project's memory folder for a plugin's hello (codex.project_of), or Unsafe when that
                             folder would not be inside the memory folder
    path(folder)             where it is, for the project whose memory folder is folder
    read(folder)             its text ("" when there is none); Unreadable when the file isn't UTF-8 (written by hand
                             in another encoding): never shown as empty, so a save can't replace it unseen
    write(folder, t, base)   replaces it in one step (a reader sees the old text or the new); an empty text removes it.
                             base: the text the box was edited from; when the file holds other text now, Changed and
                             nothing is written. Under the project's lock (memory.locked, held by the team's sync while
                             it compares and places files), waiting up to LOCK_WAIT seconds. Raises TooLong over LIMIT,
                             BadText when it isn't text UTF-8 can hold (half an emoji), Unreadable when the file there
                             isn't UTF-8, memory.Busy when the lock is still held, OSError when it can't be written: the
                             file stays as it was
"""

import os
import re

from . import codex, memory, workflows

LIMIT = 8000
LOCK_WAIT = 5.0  # seconds a save waits for the project's lock (the team's sync holds it while it places files)


class TooLong(ValueError):
    """More than LIMIT characters: nothing was written."""

    def __init__(self, length):
        super().__init__(f"{length:,} characters: at most {LIMIT:,} are kept")
        self.length = length


class BadText(ValueError):
    """Text UTF-8 can't hold (a lone half of an emoji, say): nothing was written."""


class Changed(ValueError):
    """The file holds other text than the box was edited from (another box, a hand edit or the team's sync changed it
    since): nothing was written."""


class Unreadable(ValueError):
    """The file there isn't UTF-8 text (written by hand in another encoding): it is neither shown as empty nor
    replaced."""


class Unsafe(ValueError):
    """The project's folder from a plugin's hello would not be inside the memory folder: nothing is read or written."""


def form(text):
    """text in the file's form, without its last newline: line ends as "\n", stripped at both ends."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _inside(full, root, paths=os.path):
    """Whether full is under root once both are resolved (symlinks followed). False, never an error, for a path on
    another drive or share (Windows: commonpath raises then). paths: os.path, or ntpath to check Windows rules."""
    full, root = paths.realpath(full), paths.realpath(root)
    try:
        return paths.commonpath([full, root]) == root and full != root
    except ValueError:
        return False


def _bad_name(name, paths=os.path):
    """Whether a project name can't be one folder's name in the memory folder: not text, empty, ".", "..", a name
    that starts with a dot (the sync's and a reset's own folders beside the projects' do), a separator, a NUL, an
    absolute path, or a drive or share (Windows: "D:foo", "\\\\server\\share")."""
    return (not isinstance(name, str) or not name.strip() or name.startswith(".") or any(c in name for c in "/\\\0")
            or paths.isabs(name) or bool(paths.splitdrive(name)[0]))


def folder_of(hello):
    """The project's memory folder for a plugin's hello: codex.project_of's, refused (Unsafe) unless the name is one
    folder's name and every folder project_of may pick, and the file in it, resolve inside the memory folder (a
    symlink that leads out included). Checked before project_of, which may record the project's id in its folder."""
    hello = hello or {}
    name = hello.get("project") or "game"  # (as project_of names a game without one: where its runs read)
    if _bad_name(name):
        raise Unsafe(f"the editor's project name {name!r} isn't a folder name Autopilot can use")
    pid = re.sub(r"[^0-9a-z]", "", str(hello.get("project_id") or "").strip().lower())
    for candidate in dict.fromkeys((name, f"{name}-{pid[:8]}", f"{name}-{pid}") if pid else (name,)):
        if not _inside(codex.project_dir(candidate), codex.MEMORY):
            raise Unsafe(f"the project's folder ({candidate}) isn't inside Autopilot's memory folder")
    folder = codex.project_dir(codex.project_of(hello))
    real = os.path.realpath(folder)
    if os.path.dirname(real) != os.path.realpath(codex.MEMORY) or not _inside(path(folder), real):
        raise Unsafe(f"the project's folder ({folder}) leads out of Autopilot's memory folder")
    return folder


def path(folder):
    return os.path.join(folder, workflows.PROJECT_FOLDER, workflows.ALL)


def read(folder):
    try:
        with open(path(folder), encoding="utf-8", newline="") as f:
            return form(f.read())
    except UnicodeDecodeError:
        raise Unreadable(f"{path(folder)} isn't UTF-8 text (written by hand in another encoding?): it was left as it "
                         f"is; save it as UTF-8 to edit it here") from None
    except OSError:  # (missing: none)
        return ""


def write(folder, text, base=None):
    text = form(text)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as e:
        raise BadText(f"a broken character at {e.start + 1:,} (half of an emoji?)") from None
    if len(text) > LIMIT:
        raise TooLong(len(text))
    with memory.locked(folder, "saving the instructions", wait=LOCK_WAIT):
        now = read(folder)
        if base is not None and form(base) != now and text != now:  # (the same words: nothing to lose)
            raise Changed("they were changed elsewhere since this box read them")
        if not text:
            try:
                os.remove(path(folder))
            except FileNotFoundError:
                pass
            return
        memory.write_atomic(path(folder), text + "\n")
