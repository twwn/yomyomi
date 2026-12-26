"""The scripts for KDE in the real KWin, on a screen that does not exist. kde.py, its stand-in, has more cases."""

import os
import shutil
import subprocess
import sys
import time

import pytest
from conftest import BUS, REPO
from yomi import compositor

gi = pytest.importorskip("gi")
if not shutil.which("kwin_wayland"):
    pytest.skip("not installed: kwin_wayland", allow_module_level=True)

from gi.repository import Gio, GLib

LOADED = "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "isScriptLoaded", "(s)"
OF = "const of = (name) => windows.filter((w) => w.resourceClass === name).pop();"


@pytest.fixture(scope="module")
def desktop(tmp_path_factory):
    """Its environment."""
    folder = tmp_path_factory.mktemp("kwin")
    (folder / "bus.conf").write_text(BUS, encoding="utf-8")
    started = [
        subprocess.Popen(
            ["dbus-daemon", f"--config-file={folder}/bus.conf", "--nofork", "--print-address"],
            stdout=subprocess.PIPE,
            text=True,
        )
    ]
    env = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
    env |= {f"XDG_{name}_HOME": str(folder / name) for name in ("CONFIG", "CACHE", "DATA", "STATE")}
    env |= {"XDG_RUNTIME_DIR": str(folder), "XDG_CURRENT_DESKTOP": "KDE", "QT_QPA_PLATFORM": "wayland"}
    env["DBUS_SESSION_BUS_ADDRESS"] = started[0].stdout.readline().strip()
    folder.chmod(0o700)
    size = "--width", "1920", "--height", "1200"
    with open(folder / "log", "wb") as log:
        started.append(
            subprocess.Popen(
                ["kwin_wayland", "--virtual", *size, "--no-lockscreen", "--socket", "wayland-0"],
                env=env,
                stdout=log,
                stderr=log,
            )
        )
    yield env | {"WAYLAND_DISPLAY": "wayland-0"}
    for process in reversed(started):
        process.terminate()
        process.communicate(timeout=20)
    print((folder / "log").read_text(encoding="utf-8")[-3000:])


@pytest.fixture
def kwin(desktop, monkeypatch):
    """yomyomi's side of it, and a function that opens a window."""
    flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
    bus = Gio.DBusConnection.new_for_address_sync(desktop["DBUS_SESSION_BUS_ADDRESS"], flags, None, None)
    monkeypatch.setattr(Gio, "bus_get_sync", lambda _kind: bus)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    ours, started = until(compositor.compositor), []

    def window(name):
        command = (
            "mpv",
            "--no-config",
            "--idle",
            "--force-window",
            "--no-keepaspect-window",
            "--vo=wlshm",
            f"--wayland-app-id={name}",
        )
        started.append(subprocess.Popen([*command, "--geometry=640x360"], env=desktop, stdout=subprocess.DEVNULL))
        until(lambda: ours.position(name))
        return started[-1]

    yield ours, window
    for process in started:
        process.kill()
        process.wait()


def until(what):
    end = time.monotonic() + 15
    while not (found := what()):
        assert time.monotonic() < end, "waited in vain"
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)
    return found


def test_the_window_gets_its_place_and_the_focus(kwin):
    ours, window = kwin
    window("yomyomi")
    pid = window("other").pid
    ours.ask("workspace.createDesktop(1, 'two'); workspace.currentDesktop = workspace.desktops[1]; tell(1)")
    try:
        assert ours.put("yomyomi", (900, 500), (300, 200), here=True)
        until(lambda: ours.position("yomyomi") == (300, 200))
        # the size of its content, without the title
        until(lambda: ours.ask(f"{OF} const g = of('yomyomi').clientGeometry; tell([g.width, g.height])") == [900, 500])
        assert ours.ask(f"{OF} tell([of('yomyomi').active, of('yomyomi').desktops.map((d) => d.name)])") == [
            True,
            ["two"],
        ]
        assert not ours.picture(pid)[1]  # it has stayed
    finally:
        ours.ask(
            "workspace.currentDesktop = workspace.desktops[0]; workspace.removeDesktop(workspace.desktops[1]); tell(1)"
        )


def test_the_text_follows_the_video(kwin):
    ours, window = kwin
    pid = window("video").pid

    def do(code):
        ours.ask(f"{OF} const w = of('video'); {code}; tell(1)")

    with ours.changes(pid):
        until(lambda: ours.told)  # from now on picture() gives what KWin has announced
        assert ours.put("video", at=(700, 300))
        until(lambda: ours.picture(pid)[0][:2] == (700, 300) and ours.picture(pid)[1])
        cover = window("cover")
        do("of('cover').setMaximize(true, true); workspace.activeWindow = of('cover')")
        until(lambda: not ours.picture(pid)[1])
        do("workspace.activeWindow = w")
        until(lambda: ours.picture(pid)[1])
        do("workspace.activeWindow = of('cover')")
        until(lambda: not ours.picture(pid)[1])
        cover.kill()
        until(lambda: ours.picture(pid)[1])
        do("w.minimized = true")
        until(lambda: not ours.picture(pid)[1])
        do("w.minimized = false")
        until(lambda: ours.picture(pid)[1])
        do("workspace.createDesktop(1, 'two'); workspace.currentDesktop = workspace.desktops[1]")
        until(lambda: not ours.picture(pid)[1])
        do("workspace.currentDesktop = workspace.desktops[0]; workspace.removeDesktop(workspace.desktops[1])")
        until(lambda: ours.picture(pid)[1])


def test_two_videos_and_one_of_them_ends(kwin):
    """KWin then gives the number of a script again that still runs."""
    ours, window = kwin
    one, two = window("one").pid, window("two").pid
    first, second = compositor.KWin(), compositor.KWin()
    first.scripts, second.scripts = 100, 200  # as if of other processes
    with second.changes(two):
        with first.changes(one):
            until(lambda: first.told and second.told)
        assert ours.position("two")
    assert ours.position("two")


def test_no_script_stays_when_yomyomi_is_killed(kwin, desktop):
    ours, window = kwin
    pid = window("video").pid
    other = window("other")
    say = """import os, sys; sys.path.insert(0, sys.argv[1])
from gi.repository import GLib
from yomi import compositor
ours = compositor.KWin()
with ours.changes(int(sys.argv[2])):
    while not ours.told: GLib.MainContext.default().iteration(True)
    print(f"yomyomi-{os.getpid()}-{id(ours)}-1", flush=True); GLib.MainLoop().run()"""
    command = sys.executable, "-B", "-c", say, str(REPO / "share/yomyomi"), str(pid)
    killed = subprocess.Popen(command, env=desktop, stdout=subprocess.PIPE, text=True)
    name = killed.stdout.readline().strip()
    assert ours.call(*LOADED, name)
    killed.kill()
    killed.communicate()
    other.kill()
    until(lambda: not ours.call(*LOADED, name))
