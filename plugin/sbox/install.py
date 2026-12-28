"""Put the Autopilot plugin into an s&box project, or take it out again.

    python plugin/sbox/install.py <project folder>
    python plugin/sbox/install.py <project folder> --remove

Copies Editor/*.cs into the project's Editor/Autopilot/ (an older copy is replaced), and notes in .sbox/autopilot.json
which `autopilot` command the panel starts: the one beside this Python. Run it again after updating this checkout.
"""

import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SERVICE = "agent_service"  # (a download's: package.py. A checkout's plugin needs none)
TEXTS = {"README.txt", "LICENSE.txt"}
MARK = "namespace AutopilotSbox"  # (every file of the plugin has it: how its files are told from anyone else's)


def project_folder(path):
    path = os.path.abspath(path)
    folder = os.path.dirname(path) if path.lower().endswith(".sbproj") else path
    if not os.path.isdir(folder) or not any(n.lower().endswith(".sbproj") for n in os.listdir(folder)):
        raise SystemExit(f"No s&box project (a folder with a .sbproj) at {path}")
    return folder


def ours(folder):
    """The plugin's files in the project; stops when the folder holds a file that isn't the plugin's."""
    found = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        path = os.path.join(folder, name)
        if name in TEXTS or name == SERVICE and os.path.isfile(os.path.join(path, "agent-service.json")):
            found.append(path)
            continue
        text = ""
        if name.endswith(".cs"):
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                text = f.read()
        if MARK not in text:
            raise SystemExit(f"{path} isn't the plugin's: move it out of {folder} first. Nothing was changed")
        found.append(path)
    return found


def delete(path):
    if os.path.isdir(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


def command():
    """The `autopilot` command beside the Python running this, else on PATH; None when there is none."""
    name = "autopilot.exe" if os.name == "nt" else "autopilot"
    beside = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), name)
    return beside if os.path.isfile(beside) else shutil.which("autopilot")


def install(project, source=os.path.join(HERE, "Editor")):
    folder = os.path.join(project, "Editor", "Autopilot")
    old = ours(folder)
    files = sorted(n for n in os.listdir(source) if n.endswith(".cs"))
    os.makedirs(folder, exist_ok=True)
    for path in old:
        if os.path.basename(path) not in files:
            delete(path)
    for name in files:
        shutil.copyfile(os.path.join(source, name), os.path.join(folder, name))
    exe = command()
    if exe:
        os.makedirs(os.path.join(project, ".sbox"), exist_ok=True)
        with open(os.path.join(project, ".sbox", "autopilot.json"), "w", encoding="utf-8") as f:
            json.dump({"command": exe}, f)
    return files, exe


def remove(project):
    folder = os.path.join(project, "Editor", "Autopilot")
    old = ours(folder)
    for path in old:
        delete(path)
    if os.path.isdir(folder):
        os.rmdir(folder)
    noted = os.path.join(project, ".sbox", "autopilot.json")
    if os.path.isfile(noted):
        os.remove(noted)
    return old


def main():
    p = argparse.ArgumentParser(description="Put the Autopilot plugin into an s&box project")
    p.add_argument("project", help="the project's folder (the one with the .sbproj)")
    p.add_argument("--remove", action="store_true", help="take it out (the reports in .sbox/autopilot/ stay)")
    args = p.parse_args()
    project = project_folder(args.project)
    if args.remove:
        print(f"Removed {len(remove(project))} files from {project}. Reports in .sbox/autopilot/ were kept")
        return
    files, exe = install(project)
    print(f"Installed {len(files)} files in {os.path.join(project, 'Editor', 'Autopilot')}")
    print(f"The panel starts {exe}" if exe else
          "No `autopilot` command here: pip install -e . in the Autopilot checkout, then run this again")
    print("Open the project in s&box, then View > Autopilot")


if __name__ == "__main__":
    main()
