"""The web: a page that draws with three.js (an Aura Slice, or any three.js page), played in a headless Chromium. No
plugin runs inside the page: the connector (engines/web_connector.py) serves the page's folder, opens it in Chromium
through Playwright, and answers the engine-neutral ops (find, transforms, pose, movement) in the kit frame from a probe
it adds to the page (engines/web_probe.js), as a plugin would.

three.js's frame: x right, y up, -z forward, the page's units (metres by convention), right-handed. The kit's: X
forward, Y right, Z up, centimetres:
    kit (X, Y, Z) = 100 * (-z, x, y);  kit yaw = -deg(rotation.y);  kit pitch = deg(rotation.x)

The codex is the page's own text files (its HTML, scripts, styles, JSON), from this machine's disk.
"""

import math
import os
import sys

from ..kit.geom import Vec, wrap
from .base import CODEX_OWN, OpEngine, safe_rel

CODE_EXT = (".html", ".htm", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx", ".css", ".json", ".md", ".glsl", ".vert",
            ".frag", ".wgsl", ".txt")
MAX_FILE = 1_000_000  # a file bigger than this isn't code (a bundled library, a data dump): left out of the codex


class Web(OpEngine):
    name = "web"
    title = "three.js (a web page)"
    error_log = True  # (the connector sends the page's console errors and uncaught exceptions: `log` events)

    def project_at(self, path):
        """The page's folder: the one with index.html (the folder itself, or the folder of that file)."""
        if not path:
            return None
        path = os.path.abspath(path)
        if os.path.isfile(path):
            return os.path.dirname(path) if os.path.basename(path).lower() == "index.html" else None
        return path if os.path.isfile(os.path.join(path, "index.html")) else None

    def all_actors(self, game):
        """The scene's things: the scene's direct children and every named object."""
        return list((game.request("find", {"things": True}) or {}).get("objects") or [])

    def name_of(self, path):
        """"/2:Submarine/0:Mesh" -> "Mesh"; an object without a name is named by its type."""
        last = str(path).rstrip("/").rsplit("/", 1)[-1]
        return last.split(":", 1)[-1]

    # -- the codex ---------------------------------------------------------------------------------------

    def codex_path(self, rel):
        parts = safe_rel(rel)
        if parts is None or rel in CODEX_OWN:
            return None
        if parts[-1].startswith(".") or any(p.startswith(".") or p in ("node_modules", "dist", "build") for p in parts):
            return None
        return rel if rel.lower().endswith(CODE_EXT) else None

    def copy_source(self, project, codex_root):
        import shutil

        folder = self.project_folder(project)
        real = os.path.realpath(folder)
        n = 0
        for rel in self.walk_project(folder):
            dest = self.codex_path(rel)
            full = os.path.join(folder, rel)
            try:
                if not dest or os.path.commonpath([real, os.path.realpath(full)]) != real:
                    continue  # (a link out of the folder isn't the page's code)
                if os.path.getsize(full) > MAX_FILE:
                    continue
                out = os.path.join(codex_root, dest)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                shutil.copyfile(full, out)
            except (OSError, ValueError):  # (a broken link, a file gone or unreadable, another drive: left out)
                continue
            n += 1
        return n

    def skip_dir(self, rel):
        name = os.path.basename(rel)
        return name.startswith(".") or name in ("node_modules", "dist", "build")

    def index_notes(self, codex_root):
        lines = ["", "## Where to start", "",
                 "- index.html: the page; its <script type=\"module\"> names the entry script (often src/main.js).",
                 "- The scripts import three.js as `three` (and its addons as `three/addons/...`); an Aura Slice may "
                 "also import Aura's Slice kit as `aura-kit` (createScene, panel, createInput, fpsMeter...), which is "
                 "not in the codex.",
                 "- tests/*.js, when there: the Slice's own playtests (a `t` harness: t.key, t.read, t.check), which "
                 "say what its author expected it to do."]
        return lines

    # -- the kit frame -----------------------------------------------------------------------------------

    def to_kit(self, v):
        n = Vec.of(v)
        return None if n is None else Vec(-100.0 * n.z, 100.0 * n.x, 100.0 * n.y)

    def to_native(self, v):
        k = Vec.of(v)
        return {"x": k.y / 100.0, "y": k.z / 100.0, "z": -k.x / 100.0}

    def rotation_to_kit(self, r):
        r = r or {}
        return wrap(-math.degrees(float(r.get("y", 0.0)))), wrap(math.degrees(float(r.get("x", 0.0))))

    def rotation_to_native(self, yaw, pitch=0.0):
        return {"x": math.radians(pitch), "y": -math.radians(wrap(yaw)), "z": 0.0}

    # -- a headless game ---------------------------------------------------------------------------------

    def launch_command(self, project, url, log, map=None, exe=None, headless=True):
        """The connector: Chromium on the page's folder, connecting to the brain at url (exe: the Python to run it
        with). AUTOPILOT_WEB_THREE / AUTOPILOT_WEB_KIT: local three.js and Slice kit folders (default: three.js from the
        CDN, no kit)."""
        cmd = [exe or sys.executable, "-m", "autopilot.engines.web_connector", "connect", "--url", url, "--log", log,
               "--console", os.path.join(os.path.dirname(os.path.abspath(log)), "console.txt"),
               "--project", self.project_folder(project)]
        for env, flag in (("AUTOPILOT_WEB_THREE", "--three"), ("AUTOPILOT_WEB_KIT", "--kit")):
            if os.environ.get(env):
                cmd += [flag, os.environ[env]]
        if not headless:
            cmd.append("--watch")
        return cmd
