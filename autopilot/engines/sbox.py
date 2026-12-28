"""s&box: the Autopilot plugin for the s&box editor (plugin/sbox: C# in the project's Editor/ folder). It
plays the game in the editor and answers the engine-neutral ops (find, transforms, pose, movement) in the kit frame, and
`rc` in s&box's own terms: GameObject paths (/Level/Door), a component as /Level/Door|Door, inches on s&box's axes.

s&box's frame: x forward, y left, z up, inches; Angles in degrees, yaw turning left, pitch tilting the view down. The
kit's: X forward, Y right, Z up, centimetres:
    kit (X, Y, Z) = 2.54 * (x, -y, z);  kit yaw = -yaw;  kit pitch = -pitch

The codex is the project's own files (C# and Razor code, scenes and prefabs: s&box keeps them as JSON text)."""

import json
import os
import re
import subprocess

from ..kit.geom import Vec, wrap
from .base import OpEngine, safe_rel

INCH = 2.54  # centimetres
CODE_EXT = (".cs", ".razor", ".scss", ".scene", ".prefab")
PLUGIN_DIR = "Editor/Autopilot"  # (the plugin's own code: not the game's)
STEAM = (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam", "~/.steam/steam", "~/.local/share/Steam")


def editor():
    """The s&box editor (sbox-dev): in FACEPUNCH_ENGINE's folder, else in a Steam library's; None: not found."""
    name = "sbox-dev.exe" if os.name == "nt" else "sbox-dev"
    folders = [os.environ.get("FACEPUNCH_ENGINE")]
    for steam in map(os.path.expanduser, STEAM):
        try:
            with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace") as f:
                libraries = [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', f.read())]
        except OSError:
            continue
        folders += [os.path.join(lib, "steamapps", "common", "sbox") for lib in libraries]
    return next((p for p in (os.path.join(f, name) for f in folders if f) if os.path.isfile(p)), None)


def open_projects(exe):
    """The .sbproj files open in s&box editors now, as s&box's own sbox-cli lists them (none when it can't say)."""
    cli = os.path.join(os.path.dirname(exe), "bin", "managed", "sbox-cli" + (".exe" if os.name == "nt" else ""))
    try:
        out = subprocess.run([cli, "--list"], capture_output=True, text=True, encoding="utf-8", timeout=15,
                             stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return [e["project"] for e in json.loads(out) if e.get("kind") == "editor" and e.get("project")]
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
        return []


class Sbox(OpEngine):
    name = "sbox"
    title = "s&box"

    # -- the project on disk -----------------------------------------------------------------------------

    def project_at(self, path):
        """The project folder: the one with a .sbproj (the folder itself, or the folder of that file)."""
        if not path:
            return None
        path = os.path.abspath(path)
        if os.path.isfile(path):
            return os.path.dirname(path) if path.lower().endswith(".sbproj") else None
        return path if self._project_file(path) else None

    def _project_file(self, folder):
        try:
            names = sorted(n for n in os.listdir(folder) if n.lower().endswith(".sbproj"))
        except OSError:
            return None
        return os.path.join(folder, names[0]) if names else None

    def project_name(self, project):
        """The project's title (what the plugin's hello says), else the folder's name."""
        folder = self.project_folder(project)
        try:
            with open(self._project_file(folder) or "", encoding="utf-8-sig") as f:
                title = json.load(f).get("Title")
            if isinstance(title, str) and title.strip():
                return title.strip()
        except (OSError, ValueError, AttributeError):
            pass
        return super().project_name(project)

    # -- a game started by Autopilot ---------------------------------------------------------------------

    def launch_command(self, project, url, log, map=None, exe=None, headless=True):
        """The s&box editor on the project, its plugin connecting to url and closing it after the run: the plugin is
        editor code, so neither s&box's dedicated server nor a published game has it. s&box has no windowless editor:
        with headless its window is minimized (it still renders). NotImplementedError when it can't be started; when
        the project is open already, its plugin is waited for (it connects by itself), as s&box keeps a project's
        working files for one editor."""
        folder = self.project_folder(project)
        if not os.path.isdir(os.path.join(folder, *PLUGIN_DIR.split("/"))):
            raise NotImplementedError(f"The Autopilot plugin isn't in {folder} (put it there: plugin/sbox/install.py)")
        exe = exe or editor()
        if not exe:
            raise NotImplementedError("s&box wasn't found (set FACEPUNCH_ENGINE to its folder)")
        file = self._project_file(folder)
        if any(os.path.normcase(os.path.abspath(p)) == os.path.normcase(file) for p in open_projects(exe)):
            raise NotImplementedError("The project is open in the s&box editor already")
        return [exe, "-project", file, "-Playtest=goal", "-PlaytestGoal=autopilot", f"-PlaytestUrl={url}",
                f"-PlaytestLog={log}"] + (["-PlaytestHidden"] if headless else []) + (
                    [f"-PlaytestMap={map}"] if map else [])

    # -- the codex ---------------------------------------------------------------------------------------

    def codex_path(self, rel):
        parts = safe_rel(rel)
        if parts is None or any(self.skip_dir("/".join(parts[:i])) for i in range(1, len(parts))):
            return None
        low = rel.lower()
        if parts[0] in ("Code", "Editor", "Assets", "Libraries") and low.endswith(CODE_EXT):
            return rel
        if len(parts) == 1 and low.endswith(".sbproj"):
            return rel
        return rel if parts[0] == "ProjectSettings" and low.endswith(".config") else None

    def skip_dir(self, rel):
        name = os.path.basename(rel)
        return name.startswith(".") or name in ("obj", "bin", "node_modules") or rel == PLUGIN_DIR

    def index_notes(self, codex_root):
        return ["", "## Where to start", "",
                "- *.sbproj: the project's settings (Metadata.StartupScene: the scene the game starts in).",
                "- Code/: the game's components (C#) and UI (.razor, styled by .scss).",
                "- Assets/**/*.scene, *.prefab: the scenes and prefabs as JSON (GameObjects with their Components).",
                "- ProjectSettings/Input.config: the input actions and their keys (none: s&box's defaults)."]

    # -- the kit frame -----------------------------------------------------------------------------------

    def to_kit(self, v):
        n = Vec.of(v)
        return None if n is None else Vec(INCH * n.x, -INCH * n.y, INCH * n.z)

    def to_native(self, v):
        k = Vec.of(v)
        return {"x": k.x / INCH, "y": -k.y / INCH, "z": k.z / INCH}

    def rotation_to_kit(self, r):
        r = r or {}
        return wrap(-float(r.get("yaw", 0.0))), wrap(-float(r.get("pitch", 0.0)))

    def rotation_to_native(self, yaw, pitch=0.0):
        return {"pitch": -pitch, "yaw": -wrap(yaw), "roll": 0.0}
