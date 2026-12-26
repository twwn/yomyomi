"""The windows themselves, on a screen that does not exist: sway without a monitor, and in it GTK, WebKit and mpv.
Only the two processes with the models have stand-ins. Skipped where sway, mpv or the system's GTK are missing."""

import contextlib
import itertools
import json
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import REPO
from screen import needed, until

needed()


@pytest.fixture(autouse=True)
def logs(screen):
    """pytest shows them with a test that has failed."""
    yield
    print(screen.logs(), {name: screen.window(name) for name in ("yomyomi", "mpv")})


class Mouse:
    """A pointer of its own, by the protocol wlr-virtual-pointer. As long as this is there, the screen has a mouse."""

    MANAGER = "zwlr_virtual_pointer_manager_v1"

    def __init__(self, screen):
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(10)
        self.socket.connect(str(screen.folder / "runtime" / screen.env["WAYLAND_DISPLAY"]))
        display, registry, done, manager, self.pointer = 1, 2, 3, 4, 5
        self.send(display, 1, registry)
        self.send(display, 0, done)
        with self.socket.makefile("rb") as said:
            while True:
                from_, what = struct.unpack("=II", said.read(8))
                data = said.read((what >> 16) - 8)
                if from_ == done:
                    break
                if from_ == registry and self.MANAGER.encode() in data:
                    name = struct.unpack_from("=I", data)[0]
        self.send(registry, 0, name, self.MANAGER, 1, manager)
        self.send(manager, 0, 0, self.pointer)

    def send(self, to, what, *arguments):
        data = b""
        for x in arguments:
            if isinstance(x, str):
                text = x.encode() + b"\0"
                data += struct.pack("=I", len(text)) + text + b"\0" * (-len(text) % 4)
            else:
                data += struct.pack("=I", x)
        self.socket.sendall(struct.pack("=II", to, (len(data) + 8) << 16 | what) + data)

    def now(self):
        return int(time.monotonic() * 1000) & 0xFFFFFFFF

    def move(self, x, y):
        self.send(self.pointer, 1, self.now(), x, y, 1920, 1200)
        self.send(self.pointer, 4)

    def click(self):
        for pressed in 1, 0:
            self.send(self.pointer, 2, self.now(), 0x110, pressed)
            self.send(self.pointer, 4)

    def close(self):
        self.socket.close()


@pytest.fixture
def mouse(screen):
    found = Mouse(screen)
    found.move(5, 5)
    yield found
    found.close()


def pages_of(process):
    """WebKit's processes that show its pages."""
    children = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            pid, rest = stat.read_text(encoding="utf-8", errors="replace").split(" (", 1)
        except OSError:  # has just ended
            continue
        name, fields = rest.rsplit(") ", 1)
        children.setdefault(int(fields.split()[1]), []).append((int(pid), name))
    found, look = [], [process.pid]
    for pid in look:  # grows
        look += [child for child, _ in children.get(pid, ())]
        found += [child for child, name in children.get(pid, ()) if name.startswith("WebKitWebProc")]
    return found


# --- text on the screen ---
@pytest.fixture
def yomyomi(screen):
    """Runs the command; ends the process in the background afterwards."""
    screen.forget()

    def run(*arguments):
        return screen.run(sys.executable, str(REPO / "bin/yomyomi"), *arguments)

    first = run("-t", "猫 が いる")
    yield first, run
    run("--quit").wait(20)
    first.wait(20)


def asked(screen, op):
    return [d for d in screen.told("asked") if d["op"] == op]


def test_a_text_from_the_first_call_to_the_last(screen, yomyomi):
    first, run = yomyomi
    until(lambda: screen.window("yomyomi"))
    until(lambda: asked(screen, "explain"))  # the page has the analysis
    assert asked(screen, "analyze")[0]["text"] == "猫 が いる"
    until(lambda: screen.key(" ") or asked(screen, "speak"))
    assert asked(screen, "speak")[0]["voice"] == "female"
    screen.key("v")
    until((screen.folder / "state/yomyomi/voice").exists)
    screen.key("-k", "Escape")
    until(lambda: not screen.window("yomyomi"))
    assert first.poll() is None and until(lambda: asked(screen, "stop"))
    assert run("-t", "犬").wait(20) == 0  # hands its text over to the first one
    until(lambda: screen.window("yomyomi"))
    until(lambda: [d["text"] for d in asked(screen, "analyze")] == ["猫 が いる", "犬"])
    until(lambda: screen.key("c") or screen.say("wl-paste", "-n") == "犬")


def test_a_selected_area(screen, yomyomi):
    _, run = yomyomi
    until(lambda: screen.window("yomyomi"))
    # crashes at its first start, as the real one does now and then
    screen.program(
        "slurp", f"cd {screen.folder}; [ -e crashed ] || {{ touch crashed; kill -SEGV $$; }}; echo '300,200 120x400'"
    )
    run()
    (ocr,) = until(lambda: asked(screen, "ocr"))
    picture = Path(ocr["path"])
    assert picture.parent == screen.folder / "runtime" and picture.read_bytes()[1:4] == b"PNG"
    # beside the selection, as high as a text gets it, and wide enough for the picture beside the text
    until(lambda: screen.window("yomyomi") == {"x": 440, "y": 100, "width": 920 + 120 + 22, "height": 1100})
    run("-t", "犬")
    until(lambda: not picture.exists())


def test_a_stdin_that_stays_open(screen):
    """KDE gives such a one to the commands of its shortcuts if systemd does not start them. slurp reads it to its end."""
    screen.program("slurp", "cat; echo 'selection cancelled' >&2; exit 1")
    command = [sys.executable, str(REPO / "bin/yomyomi")]
    with subprocess.Popen(command, env=screen.env, stdin=subprocess.PIPE) as process:
        assert process.wait(10) == 0


def test_the_picture_in_kde(screen, yomyomi, monkeypatch):
    """grim cannot take it there, and spectacle only that of the whole desktop, which has more pixels than units."""
    _, run = yomyomi
    until(lambda: screen.window("yomyomi"))
    grim, notes = shutil.which("grim"), screen.folder / "notes"
    screen.program("slurp", "echo '300,200 120x400'")
    screen.program("spectacle", f'[ "$1$2$3$4$5" = -i-b-n-f-o ] && exec {grim} "$6"')
    monkeypatch.setitem(screen.env, "XDG_CURRENT_DESKTOP", "KDE")
    screen.program("notify-send", f'echo "$5 $6" >> {notes}')
    screen.say("swaymsg", "output HEADLESS-1 scale 1.5")
    wanted = screen.png(300, 200, 120, 400)
    without = screen.program("grim", "echo 'no protocol' >&2; exit 1")
    try:
        run()
        (ocr,) = until(lambda: asked(screen, "ocr"))
        assert picture_size(Path(ocr["path"]).read_bytes()) == picture_size(wanted) == (180, 600)
        (screen.folder / "programs/spectacle").unlink()
        assert run().wait(20) == 1
        assert "No picture of the screen: no protocol" in notes.read_text(encoding="utf-8")
    finally:
        without.unlink()
        notes.unlink(missing_ok=True)
        screen.say("swaymsg", "output HEADLESS-1 scale 1")


def picture_size(png):
    return struct.unpack(">II", png[16:24])


def test_the_picture_in_gnome(screen, yomyomi):
    """The desktop's own tool selects and takes it."""
    _, run = yomyomi
    until(lambda: screen.window("yomyomi"))
    screen.program("slurp", 'echo "compositor doesn\'t support zwlr_layer_shell_v1" >&2; exit 1')
    screen.program("notify-send", 'echo "$*"')
    shot = screen.folder / "Screenshot from today.png"
    shot.write_bytes(screen.png(0, 0, 90, 200))
    portal = screen.run(sys.executable, str(REPO / "test/kde.py"), shot.as_uri(), "2")  # 2: Escape
    until(lambda: "org.freedesktop.portal.Desktop" in names(screen))
    run()
    (ocr,) = until(lambda: asked(screen, "ocr"))
    assert picture_size(Path(ocr["path"]).read_bytes()) == (90, 200) and not shot.exists()
    until(lambda: screen.window("yomyomi")["width"] == 920 + 90 + 22)  # and stays where it is
    assert run().wait(20) == 0  # Escape
    assert len(asked(screen, "ocr")) == 1
    assert len(list((screen.folder / "runtime").glob("yomyomi.*"))) == 1  # the one that is shown
    portal.kill()
    run("-t", "犬")
    until(lambda: not Path(ocr["path"]).exists())


def names(screen):
    bus = "--session", "--print-reply", "--dest=org.freedesktop.DBus", "/"
    return screen.say("dbus-send", *bus, "org.freedesktop.DBus.ListNames")


def test_a_window_without_help_of_the_compositor(screen):
    """Only a new window comes to the workspace in use, and gets the focus."""
    command = sys.executable, str(REPO / "bin/yomyomi"), "-t"
    first = screen.run(*command, "猫", SWAYSOCK="")
    until(lambda: screen.window("yomyomi"))
    screen.say("swaymsg", "workspace 2")
    try:
        until(lambda: not screen.window("yomyomi"))
        screen.run(*command, "犬", SWAYSOCK="")
        until(lambda: screen.window("yomyomi"))
    finally:
        screen.say("swaymsg", "workspace 1")
        screen.run(sys.executable, str(REPO / "bin/yomyomi"), "--quit").wait(20)
        first.wait(20)


def test_a_window_left_open_comes_to_the_workspace_in_use(screen, yomyomi):
    _, run = yomyomi
    until(lambda: screen.window("yomyomi"))
    screen.say("swaymsg", "workspace 2")
    try:
        # until it is gone: it may only just get its first place, and come along
        away = "swaymsg", '[app_id="^yomyomi$"] move container to workspace 1'
        until(lambda: screen.say(*away) and not screen.window("yomyomi"))
        run("-t", "犬")
        until(lambda: screen.window("yomyomi"))
        until(lambda: screen.say("swaymsg", "-t", "get_tree", "-r").count('"focused": true') == 1)
        # one that would leave the screen is brought back onto it
        screen.say("swaymsg", '[app_id="^yomyomi$"] move absolute position 1500 900')
        until(lambda: screen.window("yomyomi")["x"] == 1500)
        run("-t", "鳥")
        until(lambda: (r := screen.window("yomyomi"))["x"] + r["width"] == 1920 and r["y"] + r["height"] <= 1200)
    finally:
        screen.say("swaymsg", "workspace 1")


def test_no_area_and_no_marked_text(screen, yomyomi):
    _, run = yomyomi
    screen.program("notify-send", f'echo "$*" >> {screen.folder}/notes')
    screen.program("slurp", "echo 'selection cancelled' >&2; exit 1")
    assert run().wait(20) == 0
    screen.program("slurp", "echo 'no screen' >&2; exit 1")
    assert run().wait(20) == 1
    screen.program("slurp", "kill -SEGV $$")
    assert run().wait(20) == 1
    screen.program("wl-paste", "exit 1")
    assert run("-p").wait(20) == 1
    screen.program("wl-paste", "echo 鳥")
    assert run("-p", "-l", "ja").wait(20) == 0
    (screen.folder / "programs/wl-paste").unlink()
    assert run("-i", "/nowhere.png").wait(20) == 1
    until(lambda: asked(screen, "analyze")[-1] == {"id": 2, "op": "analyze", "text": "鳥\n", "lang": "ja"})
    notes = (screen.folder / "notes").read_text(encoding="utf-8")
    assert notes.count("\n") == 3 and "slurp: no screen" in notes and "No text is marked" in notes
    assert "slurp: it ended with -11" in notes


def test_a_page_that_crashes_comes_back(screen, yomyomi):
    first, _ = yomyomi
    until(lambda: asked(screen, "explain"))
    (page,) = pages_of(first)
    os.kill(page, signal.SIGKILL)
    until(lambda: pages_of(first) not in ([], [page]))
    voice = screen.folder / "state/yomyomi/voice"
    voice.unlink(missing_ok=True)
    until(lambda: screen.key("v") or voice.exists())


# --- text over a video ---
SUBTITLES = """1
00:00:00,000 --> 00:00:04,000
שלום לכולם

2
00:00:05,000 --> 00:00:30,000
מה שלומך היום
"""


class Player:
    """mpv with the script, spoken to through its socket."""

    def __init__(self, screen, *arguments, **env):
        path, script = screen.folder / "runtime/mpv", screen.folder / "yomyomi.lua"
        lua = (REPO / "share/mpv/yomyomi.lua").read_text(encoding="utf-8")
        script.write_text(lua.replace("/usr/bin/python3", sys.executable), encoding="utf-8")
        self.process = screen.run(
            "mpv", "--no-config", f"--script={script}", f"--input-ipc-server={path}",
            "--ao=null", "--vo=wlshm", "--no-osc", "--geometry=1600x900", "--msg-level=yomyomi=debug", *arguments, **env,
        )  # fmt: skip
        until(path.exists)
        self.path = path
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(20)
        self.socket.connect(str(path))
        self.said = self.socket.makefile(encoding="utf-8")

    def __call__(self, *command):
        self.socket.sendall(json.dumps({"command": command, "request_id": 9}).encode() + b"\n")
        for line in self.said:
            if (d := json.loads(line)).get("request_id") == 9:
                return d.get("data")
        return None

    def close(self):
        with contextlib.suppress(OSError):  # has ended already
            self("quit")
        self.said.close()
        self.socket.close()
        self.process.wait(20)
        self.path.unlink(missing_ok=True)


@pytest.fixture
def player(screen, request):
    """`request.param`: more of its environment."""
    screen.forget()
    (screen.folder / "talk.he.srt").write_text(SUBTITLES, encoding="utf-8")
    video = screen.folder / "talk.mkv"
    sources = "-f lavfi -i color=c=0x204060:s=640x360:r=10:d=30 -f lavfi -i anullsrc=d=30".split()
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", *sources, "-metadata:s:a", "language=heb", "-shortest", video], check=True
    )
    found = Player(screen, "--sub-auto=fuzzy", "--pause", str(video), **getattr(request, "param", {}))
    until(lambda: (r := screen.window("mpv")) and screen.picture(r["x"] + 9, r["y"] + 300, 1, 1)[2] > 0x50)  # its blue
    yield found
    found.close()


def strips(screen):
    """The processes of strip.py on it."""
    found = []
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            command = path.read_bytes().split(b"\0")
        except OSError:
            continue
        if str(screen.folder / "base/strip.py").encode() in command:
            found.append(int(path.parent.name))
    return found


def test_the_text_over_a_video(screen, player):
    rect = screen.window("mpv")
    ground = (rect["x"] + 700, rect["y"] + 740, 200, 60)  # where subtitles are
    player("set_property", "sub-visibility", False)  # those of mpv
    until(lambda: max(screen.picture(*ground)) < 0xA0)
    empty = screen.picture(*ground)

    def covered():  # mpv's dithering is another one in each frame
        return any(abs(a - b) > 9 for a, b in zip(screen.picture(*ground), empty, strict=True))

    player("script-binding", "yomyomi/toggle")
    until(lambda: asked(screen, "explain"))  # it is paused
    assert asked(screen, "explain")[0]["text"] == "שלום לכולם"
    until(covered)
    assert len(strips(screen)) == 1
    player("set_property", "fullscreen", True)
    until(lambda: screen.window("mpv")["height"] == 1200)
    time.sleep(0.5)
    until(lambda: max(screen.picture(860, 990, 200, 100)) > 0xC0)  # white letters, also above a full screen
    player("set_property", "fullscreen", False)
    until(lambda: screen.window("mpv") == rect)
    until(covered)

    # another place and another size
    player("set_property", "sub-pos", 40)
    until(lambda: not covered())
    player("set_property", "sub-pos", 100)
    until(covered)
    player("script-message", "yomyomi", "after")
    until(lambda: asked(screen, "explain")[-1]["text"] == "מה שלומך היום")

    # its page crashes
    window = type("", (), {"pid": strips(screen)[0]})
    (page,) = pages_of(window)
    os.kill(page, signal.SIGKILL)
    until(lambda: pages_of(window) not in ([], [page]))
    until(covered)

    # on another workspace there is no video to cover
    screen.say("swaymsg", "workspace 2")

    def plain():
        return len(set(screen.picture(*ground))) <= 3

    until(plain)
    time.sleep(1)  # the page may only just come back after its crash
    assert plain()
    screen.say("swaymsg", "workspace 1")
    until(covered)

    player("script-binding", "yomyomi/toggle")
    until(lambda: not strips(screen))
    until(lambda: not covered())


def test_the_mouse_on_the_text_pauses_the_video(screen, player, mouse):
    rect = screen.window("mpv")
    player("script-binding", "yomyomi/toggle")
    until(lambda: asked(screen, "explain"))
    player("set_property", "time-pos", 6)
    player("set_property", "pause", False)
    until(lambda: player("get_property", "time-pos") > 6.3)
    assert not player("get_property", "pause")
    middle, height = rect["x"] + rect["width"] // 2, rect["y"] + rect["height"]

    ups = itertools.cycle(range(90, 180, 15))

    def over_the_text():
        mouse.move(middle, height - next(ups))
        time.sleep(0.4)  # it has to rest there
        return player("get_property", "pause")

    until(over_the_text)
    mouse.move(5, 5)
    until(lambda: not player("get_property", "pause"))
    mouse.move(middle, rect["y"] + rect["height"] // 2)  # over its window, but not over the text
    until(lambda: player("get_property", "mouse-pos")["y"] > 100)  # mpv has it there
    assert not player("get_property", "pause")
    mouse.move(5, 5)
    until(lambda: not player("get_property", "pause"))
    player("quit")
    until(lambda: not strips(screen))


# --- the window for updates ---
UPDATER = """
import json, os, sys, threading
sys.path.insert(0, sys.argv[1])
from conftest import REPO, load
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

updater = load(REPO / "bin/yomyomi-update")
updater.STATE = os.environ["XDG_STATE_HOME"]
new = {"kind": "model", "name": "a/voice", "old": "a" * 40, "new": "b" * 40, "for": "the voices", "size": 5 << 20, "code": True}
packages = {"kind": "packages", "name": "packages", "old": "3 packages", "new": "", "for": "the rest", "size": None, "code": False}
answers = [([], ["a/voice: no network"]), ([new, packages], []), ([new], []), ([new], []), ([], [])]


def check(step):
    step(1, 2, "a/voice")
    return answers.pop(0)


class Update:
    def __init__(self, updates, report):
        self.names, self.report, self.over, self.stuck = [u["name"] for u in updates], report, threading.Event(), []
        jobs.append(self)

    def everything(self):
        for fraction in 0.5, None:
            self.report(1, len(self.names) + 1, self.names[0], fraction, "5 MB")
        self.over.wait()
        if len(jobs) == 2:
            raise updater.Cancelled
        if len(jobs) == 3:
            self.stuck = ["a/voice"]
            raise RuntimeError("no room on the disk")

    def cancel(self):
        self.over.set()


def click(name):
    return lambda w: getattr(w, name).clicked()


def tick(w):
    w.checks[1][0].set_active(False)


steps = [  # what the head line says, what is done then
    ("No updates found", click("go")),  # "Check again"
    ("2 updates", tick),
    ("2 updates", click("go")),
    ("[1/2] a/voice", lambda w: jobs[-1].over.set()),
    ("Updated and tested in 0.0 min", click("go")),
    ("1 update", click("go")),
    ("[1/2] a/voice", lambda w: w.close()),  # cancels, as long as something is being installed
    ("Cancelled; the versions from before are in use", click("go")),
    ("1 update", click("go")),
    ("[1/2] a/voice", click("other")),
    ("The update failed, but not everything could be put back. Opening this window again tries once more", click("go")),
    ("Everything is current", click("other")),
]
jobs, seen = [], []


def go_on():
    w = next(w for w in Gtk.Window.list_toplevels() if hasattr(w, "head"))
    head, then = steps[0]
    if w.head.get_text() == head:
        steps.pop(0)
        states = [state.get_text() for _, _, state in w.checks]
        seen.append([head, w.detail.get_text(), w.go.get_label() if w.go.get_visible() else None, states])
        then(w)
    return bool(steps)


stuck = ["b/voice"]
updater.check, updater.Update, updater.restore = check, Update, lambda: [stuck.pop()] if stuck else []
GLib.timeout_add(20, go_on)
updater.window()
print(json.dumps({"seen": seen, "installed": [job.names for job in jobs]}), file=open(sys.argv[2], "w"))
"""


def test_the_window_for_updates(screen):
    (screen.folder / "updater.py").write_text(UPDATER, encoding="utf-8")
    result = screen.folder / "seen.json"
    process = screen.run(sys.executable, str(screen.folder / "updater.py"), str(REPO / "test"), str(result))
    until(lambda: screen.window("yomyomi-update"))
    assert process.wait(12) == 0
    found = json.loads(result.read_text(encoding="utf-8"))
    assert found["installed"] == [["a/voice"], ["a/voice"], ["a/voice"]]
    details, buttons, states = zip(*(row[1:] for row in found["seen"]), strict=True)
    assert details[0] == "Could not be checked:\nPutting an earlier update back: b/voice\na/voice: no network"
    assert buttons[1] == buttons[2] == "Download and install (5 MB)" and buttons[3] is None
    assert (states[3] == ["running", ""] and states[4] == ["installed", ""]) or states[4] == ["done", ""]
    assert states[7] == ["not installed"] and details[10] == "no room on the disk\na/voice"


def test_escape_closes_the_window_for_updates(screen):
    (screen.folder / "updater.py").write_text(UPDATER.replace("GLib.timeout_add(20, go_on)", ""), encoding="utf-8")
    process = screen.run(sys.executable, str(screen.folder / "updater.py"), str(REPO / "test"), "/dev/null")
    until(lambda: screen.window("yomyomi-update"))
    until(lambda: screen.key("-k", "Escape") or process.poll() == 0)


@pytest.mark.parametrize("player", [{"SWAYSOCK": ""}], indirect=True)
def test_a_compositor_that_does_not_tell_where_mpv_is(screen, player):
    """The text stands at the foot of the screen, below the window."""
    screen.say("swaymsg", '[app_id="^mpv$"] floating enable, resize set 1600 900, move absolute position 100 20')
    until(lambda: screen.window("mpv") == {"x": 100, "y": 20, "width": 1600, "height": 900})

    def empty():  # only the background, in one colour
        found = screen.picture(860, 1000, 200, 150)
        return found == found[:3] * 200 * 150

    until(empty)
    player("script-binding", "yomyomi/toggle")
    until(lambda: asked(screen, "explain") and not empty())
    player("script-binding", "yomyomi/toggle")
    until(empty)


@pytest.mark.skipif(not shutil.which("Xwayland"), reason="not installed: Xwayland")
@pytest.mark.parametrize("player", [{"SWAYSOCK": "", "GDK_BACKEND": "x11"}], indirect=True)
def test_the_text_without_a_layer_shell(screen, player):
    """A window of X11 then, as in GNOME."""
    ground = (860, 1000, 200, 150)

    def covered():
        return max(screen.picture(*ground)) > 0xC0  # white letters

    player("set_property", "sub-visibility", False)
    until(lambda: not covered())
    player("script-binding", "yomyomi/toggle")
    until(lambda: asked(screen, "explain") and covered())
    # on the second screen
    name = another(screen)
    screen.say("swaymsg", f"output {name} mode 1920x1200 position 1920 0")
    screen.say("swaymsg", f'[app_id="^mpv$"] move container to output {name}')
    until(lambda: screen.window("mpv")["x"] == 1920)
    ground = (1920 + 860, 1000, 200, 150)
    until(covered)
    player("script-binding", "yomyomi/toggle")
    until(lambda: not covered())
    if screen.unplugs:
        screen.say("swaymsg", f"output {name} unplug")


def another(screen):
    """A new screen, by its name."""

    def screens():
        return {o["name"] for o in json.loads(screen.say("swaymsg", "-t", "get_outputs", "-r"))}

    before = screens()
    screen.say("swaymsg", "create_output")
    return until(lambda: screens() - before).pop()


def test_the_screen_of_the_video_is_unplugged(screen, player):
    """The other one takes its place on the desktop, so that nothing else changes for mpv."""
    if not screen.unplugs:
        pytest.xfail("sway before 1.12 can hang then")
    name = another(screen)
    screen.say("swaymsg", f"output HEADLESS-1 position 1920 0, output {name} mode 1920x1200 position 0 0")
    screen.say("swaymsg", f'[app_id="^mpv$"] move container to output {name}')
    until(lambda: screen.window("mpv") == {"x": 0, "y": 0, "width": 1920, "height": 1200})
    ground = (860, 990, 200, 100)

    def covered():
        return max(screen.picture(*ground)) > 0xC0  # white letters

    player("set_property", "sub-visibility", False)
    until(lambda: not covered())
    player("script-binding", "yomyomi/toggle")
    until(lambda: asked(screen, "explain") and covered())
    screen.say("swaymsg", f"output {name} unplug, output HEADLESS-1 position 0 0")
    screen.say("swaymsg", '[app_id="^mpv$"] focus')  # its workspace, which has moved
    until(lambda: screen.window("mpv") == {"x": 0, "y": 0, "width": 1920, "height": 1200})
    until(covered)
