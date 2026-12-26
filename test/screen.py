"""A screen that does not exist, for tests with real windows: sway without a monitor. The two processes with the models
have stand-ins."""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import time

import pytest
from conftest import BUS, SHARE

NEEDS = "sway swaymsg Xwayland dbus-run-session grim wtype wl-paste ffmpeg mpv".split()
SWAY = """
output HEADLESS-1 mode 1920x1200 bg #26282c solid_color
default_border none
default_floating_border none
for_window [app_id="^yomyomi(-update)?$"] floating enable
exec printf %s "$DISPLAY" > "$XDG_RUNTIME_DIR/display"
exec printf %s "$DBUS_SESSION_BUS_ADDRESS" > "$XDG_RUNTIME_DIR/bus"
"""

# Answers as the worker does. "asked": everything that it was told
WORKER = """
import json, sys
from pathlib import Path

def tell(d, event, **data):
    print(json.dumps({"id": d.get("id"), "event": event, **data}), flush=True)

def analysis(d, event, text):
    words = [{"n": i, "s": w, "lemma": w, "form": ["noun"], "gloss": ["word"], "minor": False} for i, w in enumerate(text.split(), 1)]
    tell(d, event, lang=d.get("lang") or "ja", text=text, sentences=[{"text": text, "tokens": words}], kanji={})

for line in sys.stdin:
    with open(Path(__file__).parent / "asked", "a", encoding="utf-8") as f:
        f.write(line)
    d = json.loads(line)
    match d["op"]:
        case "ocr":
            tell(d, "text", lang="ja", text="猫 が", direction="v")
            analysis(d, "analysis", "猫 が")
        case "analyze":
            analysis(d, "analysis", d["text"])
        case "annotate":
            analysis(d, "annotation", d["text"])
        case "explain":
            tell(d, "llm", state="text", model="a", delta="WORDS\\n1 | word\\n")
            tell(d, "llm", state="done", model="a")
        case "translate":
            tell(d, "translation", lines=[f"English {i}" for i, _ in enumerate(d["lines"])], error=None)
        case "speak":
            tell(d, "speech", state="playing")
            tell(d, "speech", state="done")
"""
LISTENER = """
import json, sys
from pathlib import Path

for line in sys.stdin:
    with open(Path(__file__).parent / "heard", "a", encoding="utf-8") as f:
        f.write(line)
    if json.loads(line)["op"] == "open":
        print(json.dumps({"id": 0, "event": "ready"}), flush=True)
"""


def needed():
    """Leaves the tests of a file out where sway, mpv or the system's GTK are missing."""
    if missing := [name for name in NEEDS if not shutil.which(name)]:
        pytest.skip(f"not installed: {', '.join(missing)}", allow_module_level=True)
    gi = pytest.importorskip("gi")
    try:
        for part, version in {"Gtk": "3.0", "WebKit2": "4.1", "GtkLayerShell": "0.1"}.items():
            gi.require_version(part, version)
    except ValueError as e:
        pytest.skip(str(e), allow_module_level=True)


def until(what, seconds=12):
    """Waits for this to be true, and gives it."""
    end = time.monotonic() + seconds
    while not (found := what()):
        if time.monotonic() > end:
            pytest.fail("waited in vain")
        time.sleep(0.03)
    return found


class Screen:
    """Programs run on it with `run`, and find their stand-ins in `programs`."""

    def __init__(self, folder):
        self.folder, self.started = folder, []
        for name in "runtime", "state", "config", "programs":
            (folder / name).mkdir(mode=0o700)
        (folder / "sway.conf").write_text(SWAY, encoding="utf-8")
        (folder / "bus.conf").write_text(BUS, encoding="utf-8")
        (folder / "config/yomyomi").mkdir()
        (folder / "config/yomyomi/settings.toml").write_text(
            'ollama = "http://127.0.0.1:1"\n', encoding="utf-8"
        )  # nobody
        self.env = os.environ | {
            "XDG_RUNTIME_DIR": str(folder / "runtime"),
            "XDG_STATE_HOME": str(folder / "state"),
            "XDG_CONFIG_HOME": str(folder / "config"),
            "SWAYSOCK": str(folder / "runtime/sway.sock"),
            "PATH": f"{folder / 'programs'}:{os.environ['PATH']}",
            "YOMYOMI_BASE": str(folder / "base"),
            "GTK_A11Y": "none",
            "NO_AT_BRIDGE": "1",
            "GVFS_DISABLE_FUSE": "1",
            "LIBGL_ALWAYS_SOFTWARE": "1",
        }
        screenless = {"WLR_BACKENDS": "headless", "WLR_LIBINPUT_NO_DEVICES": "1", "WLR_RENDERER": "pixman"}
        with open(folder / "sway.log", "wb") as log:
            self.sway = subprocess.Popen(
                ["dbus-run-session", f"--config-file={folder}/bus.conf", "--", "sway", "-c", str(folder / "sway.conf")],
                env=self.env | screenless,
                stdout=log,
                stderr=log,
            )
        bus = folder / "runtime/bus"
        for path in bus, folder / "runtime/display":
            until(lambda path=path: path.exists() and path.read_text(encoding="utf-8"))
        self.env["DBUS_SESSION_BUS_ADDRESS"] = bus.read_text(encoding="utf-8")
        self.env["DISPLAY"] = (folder / "runtime/display").read_text(encoding="utf-8")
        self.env["WAYLAND_DISPLAY"] = next((folder / "runtime").glob("wayland-?")).name
        about = json.loads(self.say("swaymsg", "-t", "get_version", "-r"))
        # sway 1.11 can hang or end when a screen is unplugged, with mpv alone too
        self.unplugs = (about["major"], about["minor"]) >= (1, 12)
        self.stand_ins()

    def stand_ins(self):
        base = self.folder / "base"
        base.mkdir()
        for path in SHARE.iterdir():
            if path.name != "__pycache__":
                (base / path.name).symlink_to(path)
        for name, script in ("worker", WORKER), ("listener", LISTENER), ("makeroom", ""):
            (base / f"{name}.py").unlink()
            (base / f"{name}.py").write_text(script, encoding="utf-8")
        self.program("systemd-run", 'while [ "$1" != -- ]; do shift; done; shift; exec "$@"')
        (base / "venv/bin").mkdir(parents=True)
        (base / "venv/bin/python").symlink_to(self.program("own-python", f'exec "{sys.executable}" "$@"'))

    def program(self, name, script):
        path = self.folder / "programs" / name
        path.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        path.chmod(0o755)
        return path

    def run(self, *command, **env):
        log = open(self.folder / "programs.log", "ab")  # noqa: SIM115  # for the program
        with log:
            process = subprocess.Popen(command, env=self.env | env, stdout=log, stderr=log)
        self.started.append(process)
        return process

    def say(self, *command):
        """What it answers."""
        return subprocess.run(command, env=self.env, capture_output=True, text=True, timeout=20).stdout

    def key(self, *keys):
        # its keyboard is a new one each time: the program needs a moment to see it, and its end
        self.say("wtype", "-s", "40", *keys, "-s", "40")

    @contextlib.contextmanager
    def keyboard(self, *keys):
        """It stays until the end of the block. Without one no window has the focus."""
        process = self.run("wtype", "-s", "400", *keys, "-s", "20000")
        yield
        process.kill()
        process.wait()

    def window(self, name):
        """The rectangle of its window, None while there is none on the screen."""
        nodes = [json.loads(self.say("swaymsg", "-t", "get_tree", "-r"))]
        for n in nodes:
            if n.get("app_id") == name and n["visible"]:
                return n["rect"]
            nodes += n["nodes"] + n["floating_nodes"]
        return None

    def told(self, name):
        """What a stand-in was told so far."""
        path = self.folder / "base" / name
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def picture(self, x, y, w, h):
        """The colours of a part of the screen."""
        data = subprocess.run(
            ["grim", "-t", "ppm", "-g", f"{x},{y} {w}x{h}", "-"], env=self.env, capture_output=True, check=True
        ).stdout
        return data.split(b"\n", 3)[3]

    def png(self, x, y, w, h):
        return subprocess.run(
            ["grim", "-g", f"{x},{y} {w}x{h}", "-"], env=self.env, capture_output=True, check=True
        ).stdout

    def forget(self):
        for name in "asked", "heard":
            (self.folder / "base" / name).unlink(missing_ok=True)

    def logs(self):
        """What the programs have said, for a test that has failed."""
        state = self.folder / "state/yomyomi"
        found = [
            self.folder / "sway.log",
            self.folder / "programs.log",
            *state.glob("*.log"),
            *(self.folder / "base" / x for x in ("asked", "heard")),
        ]
        return "\n".join(f"--- {p.name}\n{p.read_text(encoding='utf-8')[-3000:]}" for p in found if p.exists())

    def close(self):
        for process in self.started:
            process.kill()
            process.wait()
        self.say("swaymsg", "exit")
        self.sway.wait(10)
        until(self.unmounted)

    def unmounted(self):
        """The document portal, which WebKit starts, mounts a folder in the runtime folder. It ends a little later than the
        bus, and until then the folder of the test cannot be deleted."""
        try:
            return (self.folder / "runtime/doc").stat().st_dev == self.folder.stat().st_dev
        except FileNotFoundError:
            return True
        except OSError:  # its process is gone, the mount not yet
            return False
