"""Build the s&box plugin's download: a zip to unpack into a project's folder.

    python plugin/sbox/package.py [--out dist]

It holds Editor/Autopilot/: the plugin, and in agent_service/ the agent service's wheel and installer (what the other
engines' downloads carry, tools/package_release.py), which the panel's Install button runs. Needs uv, as that does. A
checkout with changes is packaged too, named by its files instead of its commit.
"""

import argparse
import hashlib
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import package_release as release  # noqa: E402

README = """Autopilot for s&box (not an official release).

1. Unpack this zip into your project's folder, the one with the .sbproj: it adds Editor/Autopilot/.
2. Open the project in s&box, then View > Autopilot.
3. Press "Install the agent service", once for this computer, then choose in Setup how runs are paid for.

To take it out, close s&box and delete Editor/Autopilot/. `autopilot uninstall` takes the agent service off the computer.

Built from Autopilot {built_from}.
"""


def build_id():
    """(the ID the agent service and the plugin's stamp name, the wheel's date)."""
    if os.path.exists(os.path.join(ROOT, ".git")) and not release.git("status", "--porcelain"):
        return release.git("rev-parse", "HEAD"), int(release.git("log", "-1", "--format=%ct"))
    h = hashlib.sha256(release.files_hash(ROOT).encode())
    for name in sorted(os.listdir(os.path.join(HERE, "Editor"))):
        h.update(f"{name}\0{release.sha256(os.path.join(HERE, 'Editor', name))}\n".encode())
    return f"files-{h.hexdigest()[:40]}", release.FILES_EPOCH


def pack(path, wheel, built_from):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        release.add_tree(z, os.path.join(HERE, "Editor"), "Editor/Autopilot", skip=lambda rel: not rel.endswith(".cs"))
        z.writestr("Editor/Autopilot/README.txt", README.format(built_from=built_from))
        z.write(os.path.join(ROOT, "LICENSE"), "Editor/Autopilot/LICENSE.txt")
        release.add_agent_service(z, wheel, "Editor/Autopilot/agent_service", built_from)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=os.path.join(ROOT, "dist"))
    out = os.path.abspath(parser.parse_args().out)
    os.makedirs(out, exist_ok=True)
    built_from, epoch = build_id()
    with tempfile.TemporaryDirectory() as temp:
        path = pack(os.path.join(out, "Autopilot-sbox.zip"), release.build_wheel(temp, built_from, epoch), built_from)
    print(f"{path} ({os.path.getsize(path) / 1e6:.1f} MB), built from {built_from}")


if __name__ == "__main__":
    main()
