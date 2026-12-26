"""The picture of an area of the screen. grim takes it where the compositor has a protocol for that. KDE has its own
program, and GNOME leaves the selection to its own as well."""

import contextlib
import os
import shutil
import subprocess
import urllib.parse

TIMEOUT = 15  # seconds


def take(area, path):
    """Into this file. `area`: as slurp says it, None if it could not ask. False if the user has given up."""
    if not area:
        return ask_the_desktop(path)
    r = subprocess.run(["grim", "-l", "1", "-g", area, path], capture_output=True, text=True)
    if not r.returncode:
        return True
    if "KDE" not in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":") or not shutil.which("spectacle"):
        raise OSError(r.stderr.strip() or f"grim ended with {r.returncode}")
    # -i: one that is open already would take the picture too late
    with contextlib.suppress(subprocess.TimeoutExpired):  # it waits for ever if KDE runs without OpenGL
        subprocess.run(["spectacle", "-i", "-b", "-n", "-f", "-o", path], stdout=subprocess.DEVNULL, timeout=TIMEOUT)
    if not os.path.getsize(path):  # it ends with 0 all the same
        raise OSError("Spectacle took none. In a terminal, it says why")
    crop(path, area)
    return True


def crop(path, area):
    """From a picture of all screens, which may have more pixels than the desktop has units."""
    import gi

    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GdkPixbuf

    corner, size = area.split()
    (x, y), (w, h) = map(int, corner.split(",")), map(int, size.split("x"))
    display = Gdk.Display.get_default()
    screens = [display.get_monitor(i).get_geometry() for i in range(display.get_n_monitors())]
    left, top = min(s.x for s in screens), min(s.y for s in screens)
    whole = GdkPixbuf.Pixbuf.new_from_file(path)
    scale = whole.get_width() / (max(s.x + s.width for s in screens) - left)
    x, y = round((x - left) * scale), round((y - top) * scale)
    w, h = min(round(w * scale), whole.get_width() - x), min(round(h * scale), whole.get_height() - y)
    whole.new_subpixbuf(x, y, w, h).savev(path, "png", ["compression"], ["1"])


def ask_the_desktop(path):
    """The portal opens the desktop's own tool. That keeps its picture for the user, who has not asked for one."""
    from gi.repository import Gio, GLib

    name, place, token = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop", f"yomyomi{os.getpid()}"
    loop, answers = GLib.MainLoop(), []

    def answer(*signal):
        answers.append(signal[5].unpack())
        loop.quit()

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        sender = bus.get_unique_name()[1:].replace(".", "_")
        request = f"{place}/request/{sender}/{token}"
        bus.signal_subscribe(name, "org.freedesktop.portal.Request", "Response", request, None, 0, answer)
        options = {"handle_token": GLib.Variant("s", token), "interactive": GLib.Variant("b", True)}
        given = GLib.Variant("(sa{sv})", ("", options))
        bus.call_sync(name, place, "org.freedesktop.portal.Screenshot", "Screenshot", given, None, 0, -1, None)
    except GLib.Error as e:
        raise OSError(e.message) from e
    Gio.bus_watch_name_on_connection(bus, name, 0, None, lambda *_: loop.quit())  # it has crashed
    loop.run()
    if not answers:
        raise OSError("the desktop portal has ended")
    status, found = answers[0]
    if status:  # Escape is 1 by the specification, and 2 in GNOME, as an error is
        return False
    if "uri" not in found:
        raise OSError("the desktop took no picture")
    shutil.move(urllib.parse.unquote(urllib.parse.urlsplit(found["uri"]).path), path)
    return True
