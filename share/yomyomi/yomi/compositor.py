"""What only the compositor knows and can do: put the window beside the selection, and tell where mpv's window is.
Wayland has no common way for either, so sway, Hyprland, niri and KDE are asked each in its own. With any other one,
such as GNOME, the window goes where the compositor puts it, and the text over a video to the foot of the screen that
mpv names.

Each class has the same methods. Positions and sizes are those of the whole desktop, as slurp and GTK have them."""

import contextlib
import json
import os
import pathlib
import re
import socket
import subprocess
import tempfile

PATIENCE = 3000  # milliseconds


class Sway:
    """Also compositors made from it. Another program than swaymsg is not needed."""

    def ask(self, what):
        return json.loads(subprocess.run(["swaymsg", "-t", what, "-r"], capture_output=True, check=True).stdout)

    def windows(self):
        nodes = [self.ask("get_tree")]
        for node in nodes:  # grows
            yield node
            nodes += node["nodes"] + node["floating_nodes"]

    def put(self, app, size=None, at=None, here=False):
        """Gives the window this size and place, and with `here` first brings it to the workspace in use and focuses it.
        False if there is no such window yet."""
        commands = [
            *(["move container to workspace current", "focus"] if here else []),
            *([f"resize set {size[0]} {size[1]}"] if size else []),
            *([f"move absolute position {at[0]} {at[1]}"] if at else []),
        ]
        r = subprocess.run(["swaymsg", f'[app_id="^{app}$"] ' + ", ".join(commands)], capture_output=True, text=True)
        return "No matching node" not in r.stdout + r.stderr

    def position(self, app):
        """(x, y), None if there is no such window."""
        return next(((n["rect"]["x"], n["rect"]["y"]) for n in self.windows() if n.get("app_id") == app), None)

    def picture(self, pid):
        """Of the window of this process: ((x, y, width, height) of what it shows, whether it can be seen, whether it may
        move without an event from `changes`). None without one."""
        for n in self.windows():
            if n.get("pid") == pid:
                r, inner = n["rect"], n["window_rect"]
                size = inner["width"] or r["width"], inner["height"] or r["height"]
                return (r["x"] + inner["x"], r["y"] + inner["y"], *size), n["visible"], n["type"] == "floating_con"
        return None

    @contextlib.contextmanager
    def changes(self, _pid):
        """A file that has something to read whenever the window of this process may have changed, and ends with the
        compositor."""
        what = ["swaymsg", "-t", "subscribe", "-m", '["window","workspace"]']
        with subprocess.Popen(what, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            yield process.stdout
            process.terminate()


class Hyprland:
    def __init__(self, folder):
        self.folder = folder

    def connect(self, name):
        s = socket.socket(socket.AF_UNIX)
        try:
            s.settimeout(3)
            s.connect(f"{self.folder}/{name}")
        except OSError:
            s.close()
            raise
        return s

    def say(self, what):
        with self.connect(".socket.sock") as s:  # a Hyprland before 0.57 stands still until it has been asked
            s.sendall(what.encode())
            return b"".join(iter(lambda: s.recv(1 << 16), b"")).decode(errors="replace")

    def ask(self, what):
        return json.loads(self.say("j/" + what))

    def windows(self):
        return [w for w in self.ask("clients") if w["mapped"]]

    def do(self, lua, old):
        """`old`: the same for a Hyprland whose configuration is not written in Lua."""
        if self.say("dispatch " + lua).strip() != "ok":
            self.say("dispatch " + old)

    def put(self, app, size=None, at=None, here=False):
        found = next((w for w in self.windows() if w["class"] == app), None)
        if not found:
            return False
        window = f"address:{found['address']}"
        lua = f'window = "{window}"'
        if here:
            monitor = max(self.ask("monitors"), key=lambda m: m["focused"])
            # a special one that is open covers the other, and would close when a window goes to that
            space = monitor["specialWorkspace"] if monitor["specialWorkspace"]["name"] else monitor["activeWorkspace"]
            if space != found["workspace"]:
                name, number = space["name"], space.get("id", 0)
                if number > 0:  # it may have a name of its own besides
                    name = str(number)
                elif not name.startswith("special:"):
                    name = f"name:{name}"
                self.do(
                    f"hl.dsp.window.move({{ workspace = {json.dumps(name, ensure_ascii=False)}, {lua} }})",
                    f"movetoworkspace {name},{window}",
                )
            self.do(f"hl.dsp.focus({{ {lua} }})", f"focuswindow {window}")
        if found["floating"]:
            for name, old, to in ("resize", "resizewindowpixel", size), ("move", "movewindowpixel", at):
                if to:
                    x, y = to
                    self.do(f"hl.dsp.window.{name}({{ x = {x}, y = {y}, {lua} }})", f"{old} exact {x} {y},{window}")
        return True

    def position(self, app):
        return next((tuple(w["at"]) for w in self.windows() if w["class"] == app), None)

    def picture(self, pid):
        windows = self.windows()
        for w in windows:
            if w["pid"] == pid:
                return (*w["at"], *w["size"]), self.is_seen(w, windows), True
        return None

    def is_seen(self, w, windows):
        space = w["workspace"]["name"]
        shown = [m[x]["name"] for m in self.ask("monitors") for x in ("activeWorkspace", "specialWorkspace")]
        # `visible` tells of tabs that are behind and of floating windows under a full screen, but not of workspaces
        if w["hidden"] or not w.get("visible", True) or not (w["pinned"] or space in shown):
            return False
        above = [o for o in windows if o is not w and o["fullscreen"] and o["workspace"]["name"] == space]
        if w["fullscreen"] or not above:
            return True
        # Before 0.55 there is no `visible`: a floating window is above if it had the focus later
        return w["floating"] and ("visible" in w or w["focusHistoryID"] < above[0]["focusHistoryID"])

    @contextlib.contextmanager
    def changes(self, _pid):
        with self.connect(".socket2.sock") as s:
            yield s


class Niri:
    def __init__(self, path):
        self.path = path

    def connect(self, what):
        s = socket.socket(socket.AF_UNIX)
        try:
            s.settimeout(3)
            s.connect(self.path)
            s.sendall(json.dumps(what).encode() + b"\n")
        except OSError:
            s.close()
            raise
        return s

    def ask(self, what):
        with self.connect(what) as s, s.makefile(encoding="utf-8") as answers:
            answer = json.loads(answers.readline())
        if "Ok" not in answer:
            raise OSError(f"niri: {answer.get('Err')}")
        return answer["Ok"][what] if isinstance(what, str) else None

    def do(self, action, **options):
        self.ask({"Action": {action: options}})

    def corner(self, w, spaces):
        """Of a floating window: (x, y). None of a tiled one, or while the mouse moves it, as niri does not tell then."""
        place, space = w["layout"]["tile_pos_in_workspace_view"], spaces.get(w["workspace_id"])
        if not place or not space or not space["output"]:
            return None
        screen = self.ask("Outputs")[space["output"]]["logical"]
        return tuple(round(screen[k] + place[i] + w["layout"]["window_offset_in_tile"][i]) for i, k in enumerate("xy"))

    def spaces(self):
        return {space["id"]: space for space in self.ask("Workspaces")}

    def put(self, app, size=None, at=None, here=False):
        found = next((w for w in self.ask("Windows") if w["app_id"] == app), None)
        if not found:
            return False
        number, spaces = found["id"], self.spaces()
        if here:
            current = next((n for n, space in spaces.items() if space["is_focused"]), found["workspace_id"])
            if current != found["workspace_id"]:
                self.do("MoveWindowToWorkspace", window_id=number, reference={"Id": current}, focus=False)
            self.do("FocusWindow", id=number)
        if found["is_floating"]:
            if size:
                self.do("SetWindowWidth", id=number, change={"SetFixed": size[0]})
                self.do("SetWindowHeight", id=number, change={"SetFixed": size[1]})
            if at:
                # A place would count from beside the panels, but a distance does not
                now = next(w for w in self.ask("Windows") if w["id"] == number)
                if corner := self.corner(now, spaces):
                    x, y = ({"AdjustFixed": float(to - of)} for to, of in zip(at, corner, strict=True))
                    self.do("MoveFloatingWindow", id=number, x=x, y=y)
        return True

    def position(self, app):
        found = next((w for w in self.ask("Windows") if w["app_id"] == app), None)
        return self.corner(found, self.spaces()) if found else None

    def picture(self, pid):
        """Of a tiled window niri does not tell the place: then the whole screen."""
        windows, spaces = self.ask("Windows"), self.spaces()
        found = next((w for w in windows if w["pid"] == pid), None)
        space = spaces.get(found["workspace_id"]) if found else None
        if not space or not space["output"]:
            return None
        screen = self.ask("Outputs")[space["output"]]["logical"]
        whole = [screen["width"], screen["height"]]
        # Only while it has the focus a full screen is above floating windows, and no tiled one is beside it
        front = next((w for w in windows if w["id"] == space["active_window_id"]), found)
        full = all(a > b - 1 for a, b in zip(front["layout"]["tile_size"], whole, strict=True))
        covered = front is not found and not front["is_floating"] and full
        size = found["layout"]["window_size"]
        if found["is_floating"] and (corner := self.corner(found, spaces)):
            return (*corner, *size), space["is_active"] and not covered, False
        return (screen["x"], screen["y"], *whole), space["is_active"] and not covered, False

    @contextlib.contextmanager
    def changes(self, _pid):
        with self.connect("EventStream") as s:
            yield s


class KWin:
    """The compositor of KDE runs scripts, and these answer over D-Bus: the way of kdotool."""

    INTERFACE = """<node><interface name="io.github.twwn.yomyomi">
        <method name="Tell"><arg type="s" direction="in"/></method>
    </interface></node>"""
    COMMON = """
        // One that is closed stays in the list for a moment
        const list = () => workspace.stackingOrder.filter((w) => !w.deleted), windows = list();
        const desktop = (w) =>
            workspace.currentDesktopForScreen ? workspace.currentDesktopForScreen(w.output) : workspace.currentDesktop;
        const isHere = (w) => !w.minimized && !w.hidden
            && (w.onAllDesktops || w.desktops.some((d) => d.id === desktop(w).id))
            && (!w.activities.length || w.activities.includes(workspace.currentActivity));
        const covers = (a, b) => a.x <= b.x && a.y <= b.y
            && a.x + a.width >= b.x + b.width && a.y + a.height >= b.y + b.height;
        const tell = (x) => callDBus(NAME, PATH, "io.github.twwn.yomyomi", "Tell", JSON.stringify(x));
        const picture = () => {
            const all = list(), at = all.findIndex((w) => w.pid === PID && w.normalWindow);
            if (at < 0) return null;
            const w = all[at], g = w.clientGeometry;
            const covered = all.slice(at + 1).some((o) =>
                o.normalWindow && o.pid !== PID && isHere(o) && covers(o.frameGeometry, w.frameGeometry));
            return [[g.x, g.y, g.width, g.height].map(Math.round), isHere(w) && !covered];
        };
    """
    PUT = """
        const w = windows.filter((w) => w.resourceClass === APP).pop();
        if (w && HERE) {
            if (!w.onAllDesktops) w.desktops = [desktop(w)];
            w.minimized = false;
            workspace.activeWindow = w;
        }
        if (w && (SIZE || AT) && !w.fullScreen && !w.maximizeMode) {
            // Place and size are those of the content, without the title
            const g = Object.assign({}, w.frameGeometry), c = w.clientGeometry;
            const [left, top, wider, higher] = [c.x - g.x, c.y - g.y, g.width - c.width, g.height - c.height];
            if (SIZE) [g.width, g.height] = [SIZE[0] + wider, SIZE[1] + higher];
            if (AT) [g.x, g.y] = [AT[0] - left, AT[1] - top].map(Math.round);
            w.frameGeometry = g;
        }
        tell(Boolean(w));
    """
    POSITION = """
        const w = windows.filter((w) => w.resourceClass === APP).pop();
        tell(w ? [w.clientGeometry.x, w.clientGeometry.y].map(Math.round) : null);
    """
    FOLLOW = """
        let last;
        const look = () => {
            const now = picture();
            if (JSON.stringify(now) !== last) tell(now);
            last = JSON.stringify(now);
        };
        const follow = (w) => {
            for (const change of ["clientGeometryChanged", "stackingOrderChanged", "minimizedChanged", "hiddenChanged",
                                  "desktopsChanged", "activitiesChanged"])
                if (w[change]) w[change].connect(look);
        };
        windows.forEach(follow);
        workspace.windowAdded.connect((w) => { follow(w); look(); });
        for (const change of ["windowRemoved", "currentDesktopChanged", "currentActivityChanged"])
            workspace[change].connect(look);
        // mpv kills yomyomi when it ends: then nobody else removes this script
        const bus = (...x) => callDBus("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", ...x);
        workspace.windowRemoved.connect(() => bus("NameHasOwner", NAME, (there) => {
            if (!there) callDBus("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript", SCRIPT);
        }));
        look();
    """

    def __init__(self):
        from gi.repository import Gio, GLib  # only there for the windows, which run in the system's Python

        self.Gio, self.GLib = Gio, GLib
        self.scripts, self.told = 0, None
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        except GLib.Error as e:
            raise OSError(f"D-Bus: {e.message}") from e
        self.call(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "GetNameOwner",
            "(s)",
            "org.kde.KWin",
        )

    def call(self, name, path, interface, method, signature="()", *values):
        """The first value of the answer, None without one."""
        try:
            answer = self.bus.call_sync(
                name, path, interface, method, self.GLib.Variant(signature, values), None, 0, PATIENCE, None
            )
        except self.GLib.Error as e:
            raise OSError(f"{name}: {e.message}") from e
        return next(iter(answer.unpack()), None)

    @contextlib.contextmanager
    def script(self, code, answer, **values):
        """While it runs. `answer` gets what it tells, in the main context of the moment. It has to tell something."""
        self.scripts += 1
        name = f"yomyomi-{os.getpid()}-{id(self)}-{self.scripts}"
        path = f"/io/github/twwn/yomyomi/{self.scripts}"
        values |= {"NAME": self.bus.get_unique_name(), "PATH": path, "SCRIPT": name}
        given = "".join(f"const {k} = {json.dumps(v)};\n" for k, v in values.items())

        def told(*call):
            call[-1].return_value(None)
            file.unlink(missing_ok=True)
            answer(json.loads(call[5].unpack()[0]))

        interface = self.Gio.DBusNodeInfo.new_for_xml(self.INTERFACE).interfaces[0]
        served = self.bus.register_object_with_closures2(path, interface, told, None, None)
        scripting = "org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting"
        f = tempfile.NamedTemporaryFile("w", prefix="yomyomi.", suffix=".js", encoding="utf-8", delete=False)  # noqa: SIM115
        file = pathlib.Path(f.name)
        try:
            with f:
                f.write(f"{given} {self.COMMON} try {{ {code} }} catch (e) {{ tell({{ error: String(e) }}); }}")
            self.call(*scripting, "loadScript", "(ss)", f.name, name)
            # Not `run` of this one: KWin gives a number twice after another script has ended
            self.call(*scripting, "start")
            yield
        finally:
            file.unlink(missing_ok=True)
            with contextlib.suppress(OSError):  # it may have ended
                self.call(*scripting, "unloadScript", "(s)", name)
            self.bus.unregister_object(served)

    def ask(self, code, **values):
        context, told = self.GLib.MainContext(), []
        context.push_thread_default()
        try:
            late = self.GLib.timeout_source_new(PATIENCE)
            late.set_callback(lambda *_: told.append({"error": "no answer"}))
            late.attach(context)
            with self.script(code, told.append, **values):
                while not told:
                    context.iteration(True)
            late.destroy()
        finally:
            context.pop_thread_default()
        match told[0]:
            case {"error": wrong}:
                raise OSError(f"KWin: {wrong}")
        return told[0]

    def put(self, app, size=None, at=None, here=False):
        return bool(self.ask(self.PUT, APP=app, SIZE=size, AT=at, HERE=here))

    def position(self, app):
        found = self.ask(self.POSITION, APP=app)
        return tuple(found) if found else None

    def picture(self, pid):
        found = self.told[0] if self.told else self.ask("tell(picture());", PID=pid)
        return (tuple(found[0]), found[1], False) if found else None

    @contextlib.contextmanager
    def changes(self, pid):
        ours, theirs = os.pipe()

        def told(found):
            self.told = [found]
            os.write(theirs, b".")

        with open(ours, "rb", 0) as stream, open(theirs, "wb", 0), self.script(self.FOLLOW, told, PID=pid):
            yield stream


def compositor():
    """The one that runs, None if it is another. The variables and the sockets may be left over from an earlier session."""
    value = os.environ.get
    if signature := value("HYPRLAND_INSTANCE_SIGNATURE"):
        found = Hyprland(f"{value('XDG_RUNTIME_DIR', '')}/hypr/{signature}")
        with contextlib.suppress(OSError):
            found.say("version")
            return found
    if path := value("NIRI_SOCKET"):
        niri = Niri(path)
        with contextlib.suppress(OSError, ValueError):
            niri.ask("Version")
            return niri
    if path := value("SWAYSOCK"):
        with contextlib.suppress(OSError), socket.socket(socket.AF_UNIX) as s:
            s.connect(path)
            return Sway()
    if "KDE" in value("XDG_CURRENT_DESKTOP", "").split(":"):
        with contextlib.suppress(OSError):
            return KWin()
    return None


def selection(area):
    """(x, y, width) of what slurp says, None without it."""
    found = re.match(r"(-?\d+),(-?\d+) (\d+)x", area or "")
    return tuple(map(int, found.groups())) if found else None
