"""Where windows are and how they are moved: stand-ins for swaymsg, for the sockets of Hyprland and niri, and for KDE.
test_screen.py asks a real sway."""

import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

import pytest
from conftest import BUS, REPO
from yomi import capture, compositor


def test_which_one_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert compositor.compositor() is None
    monkeypatch.setenv("SWAYSOCK", str(tmp_path / "sway.sock"))  # left over from an earlier session
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "abc")
    assert compositor.compositor() is None
    (tmp_path / "hypr/abc").mkdir(parents=True)
    for path in "sway.sock", "hypr/abc/.socket.sock":  # nobody listens
        with socket.socket(socket.AF_UNIX) as s:
            s.bind(str(tmp_path / path))
    assert compositor.compositor() is None
    (tmp_path / "sway.sock").unlink()
    with socket.create_server(str(tmp_path / "sway.sock"), family=socket.AF_UNIX):
        assert isinstance(compositor.compositor(), compositor.Sway)
        (tmp_path / "hypr/abc/.socket.sock").unlink()
        there = Hyprland(tmp_path / "hypr/abc", True)
        assert compositor.compositor().folder == f"{tmp_path}/hypr/abc"
        there.close()
        monkeypatch.setenv("NIRI_SOCKET", str(tmp_path / "niri.sock"))
        assert isinstance(compositor.compositor(), compositor.Sway)
        there = Niri(tmp_path / "niri.sock")
        assert isinstance(compositor.compositor(), compositor.Niri)
        there.close()


@pytest.mark.parametrize(
    "area, found", [("300,200 120x400", (300, 200, 120)), ("-1920,-5 7x9", (-1920, -5, 7)), (None, None), ("x", None)]
)
def test_the_selection(area, found):
    assert compositor.selection(area) == found


# --- sway ---
def node(**more):
    return {"type": "con", "rect": {"x": 0, "y": 0, "width": 0, "height": 0}, "nodes": [], "floating_nodes": [], **more}


@pytest.fixture
def sway(programs, tmp_path, monkeypatch):
    def rect(x, y, w, h):
        return {"x": x, "y": y, "width": w, "height": h}

    mpv = node(pid=7, app_id="mpv", rect=rect(1920, 30, 800, 480), window_rect=rect(2, 28, 796, 450), visible=True)
    full = node(pid=8, app_id=None, rect=rect(0, 0, 1920, 1200), window_rect=rect(0, 0, 0, 0), visible=False)
    ours = node(
        type="floating_con",
        pid=9,
        app_id="yomyomi",
        rect=rect(50, 60, 920, 1100),
        window_rect=rect(0, 0, 920, 1100),
        visible=True,
    )
    tree = node(nodes=[node(nodes=[mpv]), node(nodes=[full], floating_nodes=[ours])])
    (tmp_path / "tree").write_text(json.dumps(tree))
    programs.put(
        "swaymsg",
        f"""case "$1$2" in
            -tget_tree) cat {tmp_path}/tree;;
            -tsubscribe) echo '{{"change": "focus"}}'; exec sleep 20;;
            *yomyomi*) echo "$1" >> {tmp_path}/said;;
            *) echo 'Error: No matching node.' >&2; exit 2;;
        esac""",
    )
    monkeypatch.setenv("PATH", f"{programs.folder}:{os.environ['PATH']}")
    return compositor.Sway()


def test_sway(sway, tmp_path):
    assert sway.position("yomyomi") == (50, 60) and sway.position("other") is None
    assert sway.picture(7) == ((1922, 58, 796, 450), True, False)  # without its frame
    assert sway.picture(8) == ((0, 0, 1920, 1200), False, False)
    assert sway.picture(9) == ((50, 60, 920, 1100), True, True)  # may be dragged
    assert sway.picture(1) is None
    assert sway.put("yomyomi", (920, 400), (10, 20), here=True) and sway.put("yomyomi", (920, 300))
    assert not sway.put("other", here=True)
    assert (tmp_path / "said").read_text().splitlines() == [
        '[app_id="^yomyomi$"] move container to workspace current, focus, resize set 920 400, move absolute position 10 20',
        '[app_id="^yomyomi$"] resize set 920 300',
    ]
    with sway.changes(7) as changes:
        assert b"focus" in os.read(changes.fileno(), 100)


# --- Hyprland ---
# What 0.57.2 and 0.53.3 themselves say of workspaces and windows, without what nobody asks for
class Hyprland:
    """`lua`: whether it is 0.57, which takes commands in Lua, or 0.53."""

    def __init__(self, folder, lua):
        self.lua, self.said, self.windows = lua, [], []
        self.monitors = [self.monitor("1")]
        self.events = socket.create_server(f"{folder}/.socket2.sock", family=socket.AF_UNIX)
        self.server = socket.create_server(f"{folder}/.socket.sock", family=socket.AF_UNIX)
        threading.Thread(target=self.serve, daemon=True).start()

    def space(self, name, number=0):
        """`number`: of one that has a name besides."""
        number = number or int(name) if name.isdigit() or number else 0
        if not self.lua:
            return {"id": number or (-98 if "special" in name else -1337 if name else 0), "name": name}
        kind = "special" if "special" in name else "normal" if name else ""
        return {"address": str(number or name), "type": kind, "name": name} | ({"id": number} if number else {})

    def monitor(self, name, number=0, special="", focused=True):
        return {
            "focused": focused,
            "activeWorkspace": self.space(name, number),
            "specialWorkspace": self.space(special),
        }

    def window(self, address, pid, name="mpv", **more):
        new = {"visible": True} if self.lua else {}
        return {
            "address": address,
            "mapped": True,
            "hidden": False,
            "at": [5, 6],
            "size": [800, 450],
            "workspace": self.space("1"),
            "floating": True,
            "pinned": False,
            "fullscreen": 0,
            "focusHistoryID": pid,
            "class": name,
            "pid": pid,
            **new,
            **more,
        }

    def serve(self):
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            with client:
                for part in self.answer(client.recv(4096).decode()):
                    client.sendall(part.encode())

    def answer(self, what):
        match what:
            case "version":
                return ["Hyprland"]
            case "j/clients":
                text = json.dumps(self.windows)
                return text[:50], text[50:]
            case "j/monitors":
                return [json.dumps(self.monitors)]
        command = what.removeprefix("dispatch ")
        if command.startswith("hl.") != self.lua:
            return ["error: ')' expected" if self.lua else "Invalid dispatcher"]
        self.said.append(command)
        return ["ok"]

    def close(self):
        self.server.shutdown(socket.SHUT_RDWR)
        self.server.close()
        self.events.close()


@pytest.fixture(params=[True, False], ids=["0.57", "0.53"])
def hyprland(request, tmp_path):
    found = Hyprland(tmp_path, request.param)
    yield found, compositor.Hyprland(str(tmp_path))
    found.close()


def test_hyprland_puts_the_window(hyprland):
    there, ours = hyprland
    assert not ours.put("yomyomi", (920, 400), (10, 20), here=True) and ours.position("yomyomi") is None
    there.windows = [there.window("0xa", 7), there.window("0xb", 9, "yomyomi", at=[50, 60])]
    assert ours.position("yomyomi") == (50, 60)
    assert ours.put("yomyomi", (920, 400), (10, 20), here=True)
    assert there.said == (
        [
            'hl.dsp.focus({ window = "address:0xb" })',
            'hl.dsp.window.resize({ x = 920, y = 400, window = "address:0xb" })',
            'hl.dsp.window.move({ x = 10, y = 20, window = "address:0xb" })',
        ]
        if there.lua
        else [
            "focuswindow address:0xb",
            "resizewindowpixel exact 920 400,address:0xb",
            "movewindowpixel exact 10 20,address:0xb",
        ]
    )
    there.windows[1]["floating"] = False  # without the rule for it: only Hyprland decides
    there.said.clear()
    assert ours.put("yomyomi", (920, 400), (10, 20)) and not there.said


@pytest.mark.parametrize(
    "monitor, name",
    [
        ({"name": "2"}, "2"),
        ({"name": "web", "number": 7}, "7"),
        ({"name": 'read "x"'}, 'name:read "x"'),
        ({"name": "1", "special": "special:pad"}, "special:pad"),  # stays open
    ],
)
def test_hyprland_brings_it_to_the_workspace_in_use(hyprland, monitor, name):
    there, ours = hyprland
    there.windows = [there.window("0xb", 9, "yomyomi")]
    there.monitors = [there.monitor("5", focused=False), there.monitor(**monitor)]
    assert ours.put("yomyomi", here=True)
    move, focus = there.said
    assert move == (
        f'hl.dsp.window.move({{ workspace = {json.dumps(name)}, window = "address:0xb" }})'
        if there.lua
        else f"movetoworkspace {name},address:0xb"
    )
    assert "focus" in focus
    there.windows[0]["workspace"] = there.space(monitor.get("special") or monitor["name"], monitor.get("number", 0))
    there.said.clear()
    assert ours.put("yomyomi", here=True) and there.said == [focus]  # is there already


def test_where_mpv_is_in_hyprland(hyprland):
    there, ours = hyprland
    mpv, other = there.window("0xa", 7), there.window("0xb", 8, "foot")
    there.windows = [other, mpv]

    def seen(**changed):
        mpv.update(changed)
        place, visible, _ = ours.picture(7)
        assert place == (5, 6, 800, 450)
        return visible

    assert ours.picture(1) is None and seen()
    for full in 1, 2:  # as large as the screen without its bars; the whole screen
        other["fullscreen"] = full
        assert seen(floating=True, focusHistoryID=0)
        other["focusHistoryID"] = 0
        assert not seen(focusHistoryID=1, **({"visible": False} if there.lua else {}))
        mpv.update(visible=True) if there.lua else None
        assert not seen(floating=False)
        assert seen(fullscreen=2)
        mpv["fullscreen"] = 0
        other["workspace"] = there.space("2")
        assert seen()
        other["workspace"], other["focusHistoryID"] = there.space("1"), 8
    other["fullscreen"] = 0
    assert not seen(workspace=there.space("2"))
    there.monitors.append(there.monitor("2", focused=False))
    assert seen()
    assert not seen(workspace=there.space("3")) and seen(pinned=True)
    assert not seen(pinned=False, workspace=there.space("special:pad"))
    there.monitors[1] = there.monitor("2", special="special:pad")
    assert seen()
    # behind another tab of its group
    assert not seen(**({"visible": False} if there.lua else {"hidden": True}))
    mpv["mapped"] = False
    assert ours.picture(7) is None


def test_hyprland_tells_of_changes(hyprland):
    there, ours = hyprland
    with ours.changes(7) as changes:
        client, _ = there.events.accept()
        with client:
            client.sendall(b"workspacev2>>2,2\n")
            assert os.read(changes.fileno(), 100) == b"workspacev2>>2,2\n"
        assert os.read(changes.fileno(), 100) == b""  # it has ended


# --- niri ---
class Niri:
    """What 26.04 says, without what nobody asks for. There is a panel of 40 pixels at the left and the top."""

    def __init__(self, path):
        self.said, self.windows = [], []
        self.active = {1: True, 2: False, 3: True}  # workspaces, the third one on another screen
        self.fronts = {}
        self.server = socket.create_server(str(path), family=socket.AF_UNIX)
        threading.Thread(target=self.serve, daemon=True).start()

    def window(self, number, app, pid, place, size, **more):
        layout = {"tile_size": [float(n) for n in size], "window_size": size}
        layout |= {"tile_pos_in_workspace_view": place, "window_offset_in_tile": [2.0, 2.0] if place else [0.0, 0.0]}
        new = {"id": number, "app_id": app, "pid": pid, "workspace_id": 1, "is_floating": bool(place), "layout": layout}
        self.windows.append(new | more)
        return self.windows[-1]

    def serve(self):
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            with client, client.makefile(encoding="utf-8") as asked:
                answer = self.answer(json.loads(asked.readline()))
                client.sendall(json.dumps(answer).encode() + b"\n")

    def answer(self, what):
        match what:
            case "Version":
                return {"Ok": {"Version": "26.04"}}
            case "EventStream":
                return {"Ok": "Handled"}
            case "Windows":
                return {"Ok": {"Windows": self.windows}}
            case "Workspaces":
                screens = {1: "DP-1", 2: "DP-1", 3: "DP-2"}
                spaces = [
                    {
                        "id": n,
                        "output": screens[n],
                        "is_active": on,
                        "is_focused": on and n < 3,
                        "active_window_id": self.fronts.get(n),
                    }
                    for n, on in self.active.items()
                ]
                return {"Ok": {"Workspaces": spaces}}
            case "Outputs":
                first = {"logical": {"x": 0, "y": 0, "width": 1706, "height": 960, "scale": 1.5}}
                second = {"logical": {"x": 1706, "y": 100, "width": 1920, "height": 1200, "scale": 1.0}}
                return {"Ok": {"Outputs": {"DP-1": first, "DP-2": second}}}
            case {"Action": {"MoveFloatingWindow": {"x": {"AdjustFixed": float()}, "y": {"AdjustFixed": float()}}}}:
                self.said.append(what["Action"])
            case {"Action": {"MoveFloatingWindow": _}}:
                return {"Err": "error parsing request"}
            case {"Action": action}:
                self.said.append(action)
                if there := action.get("MoveWindowToWorkspace"):
                    window = next(w for w in self.windows if w["id"] == there["window_id"])
                    window["workspace_id"] = there["reference"]["Id"]
                    window["layout"]["tile_pos_in_workspace_view"] = [200.0, 60.0]
        return {"Ok": "Handled"}

    def close(self):
        self.server.shutdown(socket.SHUT_RDWR)
        self.server.close()


@pytest.fixture
def niri(tmp_path):
    there = Niri(tmp_path / "niri.sock")
    yield there, compositor.Niri(str(tmp_path / "niri.sock"))
    there.close()


def test_niri_puts_the_window(niri):
    there, ours = niri
    assert not ours.put("yomyomi", (920, 400), (10, 20), here=True) and ours.position("yomyomi") is None
    window = there.window(4, "yomyomi", 9, [100.0, 50.5], [696, 490])
    assert ours.position("yomyomi") == (102, 52)
    assert ours.put("yomyomi", (920, 400), (300, 40), here=True)
    assert there.said == [
        {"FocusWindow": {"id": 4}},
        {"SetWindowWidth": {"id": 4, "change": {"SetFixed": 920}}},
        {"SetWindowHeight": {"id": 4, "change": {"SetFixed": 400}}},
        {"MoveFloatingWindow": {"id": 4, "x": {"AdjustFixed": 198.0}, "y": {"AdjustFixed": -12.0}}},
    ]
    there.said.clear()
    window["workspace_id"] = 3
    assert ours.position("yomyomi") == (1808, 152)
    assert ours.put("yomyomi", here=True)
    move = {"window_id": 4, "reference": {"Id": 1}, "focus": False}
    assert there.said == [{"MoveWindowToWorkspace": move}, {"FocusWindow": {"id": 4}}]
    window["workspace_id"] = 3
    assert ours.put("yomyomi", at=(302, 62), here=True)  # from the place that it has after the change
    assert there.said[-1]["MoveFloatingWindow"] == {"id": 4, "x": {"AdjustFixed": 100.0}, "y": {"AdjustFixed": 0.0}}
    there.windows.clear()
    there.said.clear()
    there.window(4, "yomyomi", 9, None, [696, 490])  # tiled, without the rule for it: only niri decides
    assert ours.put("yomyomi", (920, 400), (10, 20)) and not there.said and ours.position("yomyomi") is None
    with pytest.raises(OSError, match="niri: error parsing"):
        ours.do("MoveFloatingWindow", id=4, x=1)


def test_where_mpv_is_in_niri(niri):
    there, ours = niri
    assert ours.picture(7) is None
    mpv = there.window(2, "mpv", 7, [100.0, 50.0], [600, 338])
    assert ours.picture(7) == ((102, 52, 600, 338), True, False)
    other = there.window(3, "foot", 8, None, [1706, 960])
    there.fronts[1] = 3  # in full screen, and it has the focus
    assert ours.picture(7) == ((102, 52, 600, 338), False, False)
    other["layout"]["tile_size"] = [1705.33, 960.0]  # the pixels of a scale of 1.5
    assert not ours.picture(7)[1]
    other["layout"]["tile_size"] = [800.0, 960.0]
    assert ours.picture(7)[1]
    other["layout"]["tile_size"], other["is_floating"] = [1706.67, 960.0], True
    assert ours.picture(7)[1]
    other["is_floating"], there.fronts[1] = False, 2
    assert ours.picture(7)[1]
    there.active = {1: False, 2: True, 3: True}
    assert not ours.picture(7)[1]
    mpv["workspace_id"] = None  # the mouse moves it
    assert ours.picture(7) is None
    there.windows.clear()
    there.window(2, "mpv", 7, None, [612, 650], workspace_id=3)
    assert ours.picture(7) == ((1706, 100, 1920, 1200), True, False)  # tiled: niri does not say where


def test_niri_tells_of_changes(niri):
    with niri[1].changes(7) as changes:
        assert changes.recv(100) == b'{"Ok": "Handled"}\n'
        assert changes.recv(100) == b""


# --- KDE, and the picture of the screen ---
@pytest.fixture
def desktop(monkeypatch, tmp_path):
    """Starts kde.py on a D-Bus of its own. Answers of the portal; gives a function that runs JavaScript in KWin."""
    gi = pytest.importorskip("gi")
    try:
        gi.require_version("JavaScriptCore", "4.1")
    except ValueError as e:
        pytest.skip(str(e))
    if not shutil.which("dbus-daemon"):
        pytest.skip("not installed: dbus-daemon")
    from gi.repository import Gio, GLib

    started = []

    config = tmp_path / "bus.conf"
    config.write_text(BUS, encoding="utf-8")

    def start(*answers):
        said = subprocess.Popen(
            ["dbus-daemon", f"--config-file={config}", "--nofork", "--print-address"], stdout=subprocess.PIPE, text=True
        )
        started.append(said)
        address = said.stdout.readline().strip()
        monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", address)
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        bus = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
        monkeypatch.setattr(Gio, "bus_get_sync", lambda _kind: bus)  # else GLib keeps the first one for ever
        there = subprocess.Popen(
            [sys.executable, REPO / "test/kde.py", *answers],
            stdout=subprocess.PIPE,
            text=True,
            env=os.environ | {"GIO_USE_VFS": "local"},
        )
        started.append(there)
        assert there.stdout.readline() == "ready\n"

        def ask(method, *text):
            given = GLib.Variant("(s)", text) if text else None
            scripting = "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting"
            return bus.call_sync(*scripting, method, given, None, 0, 5000, None).unpack()[0]

        return ask

    yield start
    for process in reversed(started):
        process.kill()
        process.communicate()


@pytest.fixture
def kde(desktop, monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:KDE")
    ask = desktop()
    ours = compositor.compositor()
    assert isinstance(ours, compositor.KWin)
    return ask, ours


def test_kde_puts_the_window(kde):
    ask, ours = kde
    assert not ours.put("yomyomi", (920, 400), (10, 20), here=True) and ours.position("yomyomi") is None
    ask("Do", 'var w = add(9, "yomyomi", 100.6, 50, 696, 490, { minimized: true, desktops: [desktops[1]] })')
    assert ours.position("yomyomi") == (102, 80)  # of the content, without the title
    assert ours.put("yomyomi", (920, 400), (301, 70))
    state = "JSON.stringify([w.frameGeometry, w.minimized, w.desktops[0].id, workspace.activeWindow === w])"
    place = {"x": 300, "y": 40, "width": 922, "height": 431}  # with the title and the borders
    assert json.loads(ask("Do", state)) == [place, True, "b", False]
    assert ours.put("yomyomi", at=(6, 36), here=True)
    assert json.loads(ask("Do", state)) == [place | {"x": 5, "y": 6}, False, "a", True]
    for change in "w.fullScreen = true", "w.fullScreen = false; w.maximizeMode = 3":
        ask("Do", change)
        assert ours.put("yomyomi", (9, 9)) and json.loads(ask("Do", state))[0]["width"] == 922
    # 6.6.0 has only one desktop for all screens; and a window that is on all of them stays there
    ask("Do", "w.output = 'second'; delete workspace.currentDesktopForScreen; w.desktops = [desktops[1]]")
    assert ours.put("yomyomi", here=True) and json.loads(ask("Do", state))[2] == "a"
    ask("Do", "w.onAllDesktops = true; w.desktops = [desktops[1]]")
    assert ours.put("yomyomi", here=True) and json.loads(ask("Do", state))[2] == "b"
    assert ask("loaded") == 0


def test_where_mpv_is_in_kde(kde):
    ask, ours = kde
    assert ours.picture(7) is None
    ask("Do", 'var mpv = add(7, "mpv", 99, 20, 602, 369)')
    assert ours.picture(7) == ((100, 50, 600, 338), True, False)
    ask("Do", 'var o = add(8, "foot", 0, 0, 1920, 1200)')
    for change, seen in {
        "": False,
        "o.pid = 7": True,  # another one of mpv
        "o.pid = 8; o.normalWindow = false": True,  # the desktop itself, panels
        "o.normalWindow = true; o.minimized = true": True,
        "o.minimized = false; o.desktops = [desktops[1]]": True,
        "o.desktops = [desktops[0]]; o.frameGeometry.width = 700": True,
        "o.frameGeometry.x = 50": False,
        "workspace.stackingOrder.reverse()": True,
        "mpv.minimized = true": False,
        "mpv.minimized = false; workspace.currentDesktop = desktops[1]": False,
        "mpv.onAllDesktops = true": True,
        "mpv.onAllDesktops = false; mpv.output = 'second'; mpv.desktops = [desktops[1]]": True,
        "mpv.activities = ['work']": False,
        "mpv.activities = ['work', 'home']": True,
        "mpv.hidden = true": False,
    }.items():
        ask("Do", change)
        assert ours.picture(7)[1] == seen, change


def test_kde_tells_of_changes(kde):
    from gi.repository import GLib

    ask, ours = kde
    context = GLib.MainContext.default()

    def told(changes):
        os.set_blocking(changes.fileno(), False)
        end = time.monotonic() + 5
        while time.monotonic() < end:
            context.iteration(False)
            with contextlib.suppress(BlockingIOError):
                if os.read(changes.fileno(), 100):
                    return ours.picture(7)
        return "nothing"

    with ours.changes(7) as changes:
        assert told(changes) is None
        ask("Do", 'var mpv = add(7, "mpv", 99, 20, 602, 369)')
        assert told(changes) == ((100, 50, 600, 338), True, False)
        ask("Do", 'var o = add(8, "foot", 0, 0, 1920, 1200)')
        assert told(changes) == ((100, 50, 600, 338), False, False)
        ask("Do", "workspace.stackingOrder.reverse(); mpv.stackingOrderChanged()")
        assert told(changes) == ((100, 50, 600, 338), True, False)
        ask("Do", "o.clientGeometryChanged()")  # nothing new for mpv
        ask("Do", "mpv.frameGeometry.x = 199; mpv.clientGeometryChanged()")
        assert told(changes) == ((200, 50, 600, 338), True, False)
        ask("Do", "workspace.stackingOrder.reverse(); o.stackingOrderChanged()")
        assert told(changes) == ((200, 50, 600, 338), False, False)
        ask("Do", "close(o)")
        assert told(changes) == ((200, 50, 600, 338), True, False)
        for away, back, change in (
            ("mpv.minimized = true", "mpv.minimized = false", "mpv.minimizedChanged()"),
            ("mpv.desktops = [desktops[1]]", "mpv.desktops = [desktops[0]]", "mpv.desktopsChanged()"),
            ("mpv.activities = ['work']", "mpv.activities = ['home']", "mpv.activitiesChanged()"),
            (
                "workspace.currentDesktop = desktops[1]",
                "workspace.currentDesktop = desktops[0]",
                "workspace.currentDesktopChanged()",
            ),
            (
                "workspace.currentActivity = 'work'",
                "workspace.currentActivity = 'home'",
                "workspace.currentActivityChanged()",
            ),
        ):
            for now, seen in (away, False), (back, True):
                ask("Do", f"{now}; {change}")
                assert told(changes) == ((200, 50, 600, 338), seen, False), now
        # Two videos: the number of a script that has ended is given again
        with ours.changes(8):
            assert ours.position("mpv") == (200, 50)
        assert ours.position("mpv") == (200, 50) and ask("loaded") == 1
    assert ask("loaded") == 0 and not left_behind()


def left_behind():
    return list(Path(tempfile.gettempdir()).glob("yomyomi.*.js"))


def test_nothing_stays_in_kde_when_yomyomi_is_killed(kde):
    """As mpv does it when it ends."""
    ask, _ = kde
    ask("Do", 'var mpv = add(7, "mpv", 99, 20, 602, 369); var o = add(8, "foot", 0, 0, 9, 9)')
    say = """import select, sys, time; sys.path.insert(0, sys.argv[1])
from gi.repository import GLib
from yomi import compositor
with compositor.KWin().changes(7) as changes:
    while not select.select([changes], [], [], 0)[0]: GLib.MainContext.default().iteration(False)
    print("told", flush=True); time.sleep(60)"""
    process = subprocess.Popen([sys.executable, "-c", say, REPO / "share/yomyomi"], stdout=subprocess.PIPE, text=True)
    assert process.stdout.readline() == "told\n"
    ask("Do", "close(o)")  # not yet
    assert ask("loaded") == 1
    process.kill()
    process.communicate()
    ask("Do", "close(mpv)")
    end = time.monotonic() + 5
    while ask("loaded") and time.monotonic() < end:
        time.sleep(0.02)
    assert ask("loaded") == 0 and not left_behind()


def test_a_script_that_fails_in_kde(kde, monkeypatch):
    ask, ours = kde
    with pytest.raises(OSError, match="TypeError"):
        ours.ask("windows.findLast((w) => w)")
    assert ask("loaded") == 0
    monkeypatch.setattr(ours, "call", lambda *_: 0)  # as if KWin ran nothing
    monkeypatch.setattr(compositor, "PATIENCE", 50)
    with pytest.raises(OSError, match="no answer"):
        ours.position("yomyomi")


def test_the_desktop_takes_the_picture(desktop, tmp_path):
    shot, path = tmp_path / "Screenshot from today.png", tmp_path / "yomyomi.png"
    shot.write_bytes(b"picture")
    desktop(shot.as_uri(), "1", "2", "0", "ends")
    assert capture.take(None, str(path))
    assert path.read_bytes() == b"picture" and not shot.exists()
    assert not capture.take(None, str(path)) and not capture.take(None, str(path))  # Escape, also as GNOME says it
    with pytest.raises(OSError, match="took no picture"):
        capture.take(None, str(path))
    with pytest.raises(OSError, match="portal has ended"):
        capture.take(None, str(path))
    with pytest.raises(OSError, match=r"ServiceUnknown"):  # there is none
        capture.take(None, str(path))


@pytest.mark.parametrize("places", [((100, 20), (50, 10)), ((50, 10), (100, 20))])
def test_the_area_in_the_picture_of_all_screens(monkeypatch, tmp_path, places):
    """No screen is at 0,0, and the picture has two pixels for each unit."""
    gi = pytest.importorskip("gi")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GdkPixbuf, GLib

    screens = [types.SimpleNamespace(x=x, y=y, width=50, height=40) for x, y in places]
    monitors = [types.SimpleNamespace(get_geometry=lambda s=s: s) for s in screens]
    display = types.SimpleNamespace(get_n_monitors=lambda: 2, get_monitor=lambda i: monitors[i])
    monkeypatch.setattr(Gdk.Display, "get_default", lambda: display)
    pixels = b"".join(bytes((x, y, 0)) for y in range(100) for x in range(200))
    path = str(tmp_path / "all.png")
    whole = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(pixels), GdkPixbuf.Colorspace.RGB, False, 8, 200, 100, 600)
    for area, corner, size in ("110,30 20x10", (120, 40), (40, 20)), ("140,50 20x20", (180, 80), (20, 20)):
        whole.savev(path, "png", [], [])
        capture.crop(path, area)
        found = GdkPixbuf.Pixbuf.new_from_file(path)
        assert (*found.get_pixels()[:2],) == corner and (found.get_width(), found.get_height()) == size


def test_no_picture_of_the_screen(programs, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(programs.folder))
    (tmp_path / "a.png").touch()
    programs.put("grim", "echo 'no protocol' >&2; exit 1")
    with pytest.raises(OSError, match=r"^no protocol$"):
        capture.take("1,2 3x4", str(tmp_path / "a.png"))
    programs.put("spectacle", "exit 0")  # and no file
    with pytest.raises(OSError, match="no protocol"):  # it cannot do anything outside of KDE
        capture.take("1,2 3x4", str(tmp_path / "a.png"))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    with pytest.raises(OSError, match="Spectacle took none"):
        capture.take("1,2 3x4", str(tmp_path / "a.png"))
    programs.put("spectacle", '/usr/bin/sleep 2; for last; do :; done; echo late > "$last"')
    monkeypatch.setattr(capture, "TIMEOUT", 0.1)
    with pytest.raises(OSError, match="Spectacle took none"):
        capture.take("1,2 3x4", str(tmp_path / "a.png"))
    programs.put("grim", 'shift 4; echo picture > "$1"')
    assert capture.take("1,2 3x4", str(tmp_path / "a.png"))
