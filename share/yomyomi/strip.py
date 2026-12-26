"""yomyomi over a video: what is said in Japanese or Hebrew, as text over mpv's picture.

  strip.py SOCKET [PID]   started by ~/.config/mpv/scripts/yomyomi.lua (Ctrl+u in mpv); PID is that of mpv

Where the text comes from:
  Japanese or Hebrew subtitles in the video   from them; the sound only tells the voices apart
  such subtitles as part of the picture       from them, read by listener.py, in files
  otherwise                                   from the sound (listener.py, on the graphics card)
  the lyrics of a song, with Alt+l            from lrclib.net, which is asked for the title and the singer; they are
                                              compared with the singing and kept beside the file (.lrc)
The translation comes from English subtitles if there are any, otherwise from the language
model. Subtitles that are pictures (DVD, Blu-ray) count as none.

Every voice has its colour; white means that it is not certain who speaks. The mouse on the
text pauses the video and explains the words, as pausing in mpv does; when the mouse leaves,
the video goes on. A click on a word opens it in the dictionary, as in the window of yomyomi;
the video then waits until the mouse has been on the text again.

listener.py reads the sound ahead of the picture, a live stream from mpv's buffer. The picture
of a live stream is held back at the beginning, so that whole sentences are known. worker.py makes
furigana, nikud, word list and translations, page.html with strip.html is the content.
"""

import bisect
import contextlib
import functools
import itertools
import json
import os
import re
import socket
import subprocess
import sys
import threading
import warnings

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell, WebKit2

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from yomi import desktop, log
from yomi.compositor import compositor
from yomi.desktop import LANGUAGES, LISTENER, STATE, WORKER
from yomi.languages import KNOWN, following, names
from yomi.lyrics import MOST, beside, moved, search, write_lrc
from yomi.subtitles import COLOURS, PER_LETTER, pair, read_subtitles, said, wanted_tracks
from yomi.webpage import Page

LOG = os.path.join(STATE, "video.log")  # what both processes report, of the last video
AHEAD = 12  # lines that are analysed before they are heard
TOGETHER = 8  # lines that are translated in one request
STAYS = 1.2  # seconds that a line stays at least after its last word
KEEP = "30m"  # the language model stays loaded after the last question, so that a pause is answered at once
ALL_FORMATS = "ytdl_hook-all_formats"
LEAD = 15  # seconds that a live stream is behind what has been heard


class Mpv:
    """mpv's JSON interface. Events and answers arrive in GTK's main loop."""

    def __init__(self, path, on_event, on_end):
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.connect(path)
        self.answers, self.number = {}, 0
        threading.Thread(target=self.listen, args=(on_event, on_end), daemon=True).start()

    def listen(self, on_event, on_end):
        with (
            contextlib.suppress(OSError, ValueError),  # ValueError: the last line, cut off
            self.socket,
            self.socket.makefile(encoding="utf-8", errors="surrogateescape") as said,  # names of files can be anything
        ):
            for line in said:
                d = json.loads(line)
                if "event" in d:
                    GLib.idle_add(lambda d=d: on_event(d) and False)
                    continue
                then, fails = self.answers.pop(d.get("request_id"), (None, None))
                if fails and d.get("error") != "success":
                    GLib.idle_add(lambda fails=fails, d=d: fails(d["error"]) and False)
                elif then:
                    GLib.idle_add(lambda then=then, d=d: then(d.get("data")) and False)
        GLib.idle_add(on_end)

    def __call__(self, *command, then=None, fails=None, wait=True):
        """`wait`: whether mpv ends this command before it begins the next one of this program."""
        self.number += 1
        if then or fails:
            self.answers[self.number] = then, fails
        message = json.dumps({"command": command, "request_id": self.number, "async": not wait})
        with contextlib.suppress(OSError):  # mpv has ended; listen() notices it
            self.socket.sendall(message.encode() + b"\n")

    def ask(self, names, then):
        """The values of several properties at once."""
        values = {}

        def got(name, value):
            values[name] = value
            if len(values) == len(names):
                then(values)

        for name in names:
            self("get_property", name, then=functools.partial(got, name))


class Process:
    """A program that takes and gives one JSON object per line."""

    def __init__(self, command, on_event, on_end):
        with open(LOG, "a", encoding="utf-8") as file:
            self.process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=file,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
        threading.Thread(target=self.listen, args=(on_event, on_end), daemon=True).start()

    def listen(self, on_event, on_end):
        with contextlib.suppress(OSError), self.process:
            with contextlib.suppress(ValueError):  # the last line, cut off
                for line in self.process.stdout:
                    GLib.idle_add(lambda d=json.loads(line): on_event(d) and False)
            GLib.idle_add(lambda: on_end(self) and False)

    def send(self, **data):
        with contextlib.suppress(OSError, ValueError):  # has ended; listen() notices it
            print(json.dumps(data), file=self.process.stdin, flush=True)

    def close(self):
        with contextlib.suppress(OSError):
            self.process.stdin.close()


def is_live(p):
    """Whether these properties of mpv are those of a live stream: it has no length, or one that is where the buffer ends."""
    if not p["demuxer-via-network"]:
        return False
    cache = p["demuxer-cache-state"] or {}
    return not p["duration"] or (not cache.get("eof") and p["duration"] - cache.get("debug-ts-last", 0) < 5)


class Strip:
    def __init__(self, path, pid=None):
        """`pid`: the mpv that has started this."""
        self.lines, self.starts, self.count = [], [], 0  # by time; the ids are never used twice
        self.title, self.reloaded, self.formats = "", None, ""
        # the lower edge of the text, as a part of the picture's height; of its letters
        self.bottom, self.size = 0.925, 1.0
        self.video, self.lang, self.source = 0, None, None  # number of the video; where its text comes from
        self.opened_one = False
        self.english = []  # English subtitles
        self.top = None  # where subtitles begin that are part of the picture
        self.kept = {}  # {language: what is known of this video in it}, for a change of the language and back
        self.path, self.taken = None, {}  # of the video; {path: the lyrics last taken}, as they cannot always be saved
        self.delay, self.moving = 0, 0  # of subtitles, by mpv's keys z and Z; timer: hear the voices again after that
        self.listened = False  # whether somebody listened before lyrics were compared
        self.sound = None  # what listener.py is told of it
        self.songs = None  # lyrics that are compared with the singing: [{"title", "lines", ...}, ...]
        self.time, self.paused, self.visible = 0.0, False, False
        # mpv's picture: on its screen; that screen; the names of its screens; whether it moves without an event
        self.rect, self.monitor, self.on, self.wanders = None, None, [], False
        self.compositor, self.following, self.watch = None, contextlib.ExitStack(), 0
        self.shown, self.chosen, self.asked = [], None, None  # ids: on the screen, explained, last question to the LLM
        self.missed = []  # English subtitles on the screen for what was not recognised
        # ids: under the mouse; gone to with a key, that while paused
        self.under, self.stepped, self.alone = None, None, None
        # mouse; after a click; whether the strip has paused mpv
        self.inside, self.pinned, self.stopped = False, False, False
        # up to where all lines are known; all known [start, end]; where the sound begins
        self.known, self.ranges, self.begin = 0.0, [], 0.0
        self.waits, self.wait_over = False, 0  # for the first lines
        self.translating, self.analysing = None, set()
        self.boxes = []  # where there is text, for the mouse
        # whether the note tells of one; its timer; whether of a translation
        self.error, self.error_over, self.untranslated = False, 0, False
        self.deaf = ""  # why nothing more is heard
        self.listener = self.worker = None
        self.told = set()  # errors of the word analysis, each shown once
        self.listening, self.crashes = 0, 0  # number of the listener; how often the worker or the page has crashed
        self.live, self.fifo = False, None  # the FIFO: through which mpv passes on a live stream
        self.build()
        self.mpv = Mpv(path, self.on_mpv, self.quit)

        self.mpv("set_property", "user-data/yomyomi/on", True)  # from now on it takes messages

        def begin(owner):
            if pid and owner != pid:  # they have the same input-ipc-server in mpv.conf
                self.wrong = f"{path} belongs to another mpv"
                return self.quit()
            for i, name in enumerate(
                ("time-pos", "pause", "osd-dimensions", "path", "sub-pos", "sub-scale", "sub-delay"), 1
            ):
                self.mpv("observe_property", i, name)
            self.follow(owner)
            return None

        self.mpv("get_property", "pid", then=begin)

    # --- the window over mpv ---
    def build(self):
        self.layered = GtkLayerShell.is_supported()
        if self.layered:
            self.window = Gtk.Window()
            GtkLayerShell.init_for_window(self.window)
            GtkLayerShell.set_namespace(self.window, "yomyomi")
            GtkLayerShell.set_layer(self.window, GtkLayerShell.Layer.OVERLAY)  # also above a full screen
            GtkLayerShell.set_exclusive_zone(self.window, -1)
            for edge in (GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.TOP):
                GtkLayerShell.set_anchor(self.window, edge, True)
        else:  # of X11: the program places it itself, and it is above a full screen as well
            self.window = Gtk.Window(type=Gtk.WindowType.POPUP)
        self.window.set_app_paintable(True)
        self.window.set_visual(self.window.get_screen().get_rgba_visual())
        with open(f"{BASE}/page.html", encoding="utf-8") as f, open(f"{BASE}/strip.html", encoding="utf-8") as g:
            colours = " ".join(f".v{i} {{ --voice:#{c}; }}" for i, c in enumerate(COLOURS))
            page = desktop.page(f.read()).replace(
                "</body>", desktop.page(g.read()).replace("/*COLOURS*/", colours) + "</body>"
            )
        self.web = Page(page, self.on_page, self.on_page_lost, transparent=True)
        self.page, self.view = self.web.send, self.web.view
        self.view.connect("context-menu", lambda *_: True)  # that of a browser
        self.view.connect("motion-notify-event", self.on_motion)
        self.view.connect("enter-notify-event", self.on_enter)
        self.view.connect("leave-notify-event", self.on_leave)
        self.window.add(self.view)
        self.view.show()

    def on_page_lost(self):
        log.note("strip: the page has crashed")
        self.crashes += 1
        if self.crashes < 5:
            self.web.waiting, self.chosen, self.asked = [], None, None
            self.web.load()
            self.fit()
            self.show_lines(True)

    def note(self, message="", error=False):
        """Errors go after a while, but when nothing more is heard only once the video goes on. Other notes go when they are no longer true."""
        if self.error_over:
            GLib.source_remove(self.error_over)
            self.error_over = 0

        def over():
            self.error_over = 0
            if not (self.deaf and self.paused):
                self.note()
            return False

        if not message and self.songs is not None:
            message = (
                "Comparing the lyrics with the singing …" if self.songs else "Looking for the lyrics at lrclib.net …"
            )
        self.error, self.untranslated = error, False
        self.page(event="note", message=message, error=error)
        if error:
            self.error_over = GLib.timeout_add_seconds(20, over)

    def follow(self, pid):
        """Stay over mpv's window."""
        self.pid, self.compositor = pid, self.compositor or compositor()
        if self.compositor:
            try:
                stream = self.following.enter_context(self.compositor.changes(pid))
            except OSError as e:
                log.wrong("strip: the compositor does not answer", e)
                self.watch = GLib.timeout_add(2000, self.follow, pid)
                return
            self.watch = GLib.io_add_watch(stream.fileno(), GLib.IO_IN | GLib.IO_HUP, self.moved)
            GLib.timeout_add(300, self.look_again)
        else:
            self.mpv("observe_property", 8, "display-names")
        display = Gdk.Display.get_default()
        for change in "monitor-added", "monitor-removed":
            display.connect(change, lambda *_: self.locate_soon())
        self.locate()

    def moved(self, stream, _condition):
        if not os.read(stream, 1 << 20):  # the compositor has ended
            self.watch = 0
            return False
        self.locate_soon()
        return True

    def look_again(self):
        if self.visible and self.wanders:
            self.locate_soon()
        return True

    def screens(self):
        """The rectangles of all screens, by their names."""
        display = Gdk.Display.get_default()
        with warnings.catch_warnings():  # GTK 3 has no other way to a name, and calls this one deprecated
            warnings.simplefilter("ignore", DeprecationWarning)
            names = [display.get_default_screen().get_monitor_plug_name(i) for i in range(display.get_n_monitors())]
        rects = [display.get_monitor(i).get_geometry() for i in range(len(names))]
        return {name: (r.x, r.y, r.width, r.height) for name, r in zip(names, rects, strict=True)}

    def picture(self):
        """As that of the compositor. If the compositor does not tell: at the foot of the screen
        that mpv names, also where mpv is on another workspace or covered."""
        if self.compositor:
            return self.compositor.picture(self.pid)
        screens = self.screens()
        return next(((screens[name], True, False) for name in self.on if name in screens), None)

    def locate_soon(self):
        if not getattr(self, "locating", 0):
            self.locating = GLib.timeout_add(60, self.locate)

    def locate(self):
        self.locating = 0
        try:
            found = self.picture()
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
            log.wrong("strip: no place for the window", e)
            return False
        before, rect = (self.visible, self.monitor), self.rect
        over, self.visible, self.wanders = found or (None, False, False)
        if over:
            x, y, w, h = over
            monitor = Gdk.Display.get_default().get_monitor_at_point(x + w // 2, y + h // 2)
            if monitor != self.monitor:  # also when it has taken the place of one that is gone
                self.monitor = monitor
                if self.layered:
                    GtkLayerShell.set_monitor(self.window, monitor)
            of = monitor.get_geometry()
            rect = {"x": x - of.x, "y": y - of.y, "w": w, "h": h}
        if rect != self.rect:
            self.rect = rect
            self.zoom = max(0.6, min(rect["h"] / 1200, 2.2))
            self.width = int(min(rect["w"] * 0.94, 1250 * self.zoom))
            self.view.set_zoom_level(self.zoom)
            self.fit()
        elif before != (self.visible, self.monitor):
            self.place()
        return False

    def fit(self):
        if self.rect:
            self.page(event="size", height=int(self.rect["h"] * (self.bottom - 0.065) / self.zoom), size=self.size)
            self.place()

    def place(self):
        """At the height of subtitles, by default above mpv's controls. The window is always as high as it can become:
        if it grew under a mouse that lies still, GTK and WebKit would take the mouse to be somewhere else."""
        if not self.rect or not self.visible:
            self.window.hide()
            return
        height = max(1, int(self.rect["h"] * (self.bottom - 0.025)))
        self.window.set_size_request(self.width, height)
        self.window.resize(self.width, height)
        left = self.rect["x"] + (self.rect["w"] - self.width) // 2
        top = self.rect["y"] + int(self.rect["h"] * self.bottom) - height
        if self.layered:
            GtkLayerShell.set_margin(self.window, GtkLayerShell.Edge.LEFT, left)
            GtkLayerShell.set_margin(self.window, GtkLayerShell.Edge.TOP, top)
        else:
            of = self.monitor.get_geometry()
            self.window.move(of.x + left, of.y + top)
        self.window.input_shape_combine_region(
            cairo.Region([cairo.RectangleInt(*(round(n * self.zoom) for n in box)) for box in self.boxes])
        )
        self.window.show()

    # --- mpv ---
    def on_mpv(self, d):
        match d["event"], d.get("name"):
            case "property-change", "time-pos":
                if d.get("data") is not None:
                    before, self.time = self.time, d["data"]
                    if abs(self.time - before) > 2:
                        self.alone = None
                        self.forget()
                        self.jumped()
                    self.tick()
            case "property-change", "pause":
                self.paused = bool(d.get("data"))
                if not self.paused:
                    self.stopped, self.pinned, self.alone = False, False, None
                    self.no_longer_wait()  # the user has gone on
                if self.deaf:
                    self.note(self.deaf, True)
                self.show_lines()
                self.explain_or_not()
            case "property-change", "osd-dimensions":
                self.locate_soon()
                self.go_above()
            case "property-change", "sub-pos":  # r and R in mpv, and above()
                self.bottom = 0.925 * min(100, max(20, d.get("data") or 100)) / 100
                self.fit()
            case "property-change", "sub-scale":  # F and G in mpv
                self.size = min(2.5, max(0.4, d.get("data") or 1))
                self.fit()
            case "property-change", "display-names":
                self.on = d.get("data") or []
                self.locate_soon()
            case "property-change", "sub-delay":
                self.shift(d.get("data") or 0)
            case "file-loaded", _:
                self.kept = {}
                self.open()
            case "property-change", "path" if d.get("data") and not self.opened_one:  # one is playing already
                self.open()
            case "end-file", _:
                self.clear()
                self.go_on()
            case "client-message", _ if (args := d.get("args") or [""])[0] == "yomyomi":
                self.key(args[1])

    def key(self, name):
        i = bisect.bisect_right(self.starts, self.time + 0.2) - 1  # the line that is being said or was the last one
        match name:
            case "quit":
                self.quit()
            case "translation":
                desktop.translation("hidden" if desktop.translation() == "shown" else "shown")
                self.show_lines(True)
                self.prepare()
            case "language" if len(LANGUAGES) < 2 and self.lang:
                self.note(f"Only {names('')} is set up (languages in ~/.config/yomyomi/settings.toml)", True)
            case "language":
                if self.lines:
                    self.kept[self.lang] = {
                        k: getattr(self, k)
                        for k in ("lines", "starts", "english", "delay", "source", "known", "ranges", "begin", "top")
                    }
                self.open(following(self.lang))
            case "lyrics":
                self.mpv.ask(
                    ("metadata", "media-title", "filename", "duration"),
                    functools.partial(self.look_for_lyrics, self.video),
                )
            case "before" | "after" | "again" if self.lines:
                reads = self.paused and not self.waits
                if reads and self.line(self.chosen):
                    i = self.lines.index(self.line(self.chosen))
                elif name == "again" and self.just_begun():
                    i -= 1
                line = self.lines[max(0, min(len(self.lines) - 1, i + {"before": -1, "after": 1, "again": 0}[name]))]
                t = line["start"] if reads else max(0, line["start"] - 0.15)
                self.mpv("seek", t, "absolute+exact")
                self.stepped = line["id"]
                if reads:  # the text does not wait for the picture
                    self.forget()
                    self.time, self.alone, self.chosen = t, line["id"], line["id"]
                    self.jumped()
                    self.show_lines(True)
                    self.prepare()

    def just_begun(self):
        """Whether the newest line on the screen has only just begun, so that somebody who pauses means the one before.
        If it is part of the picture, the one before cannot be read there any more."""
        if len(self.shown) < 2 or self.shown[-1] == self.stepped or self.top:
            return False
        return 0 <= self.time + 0.2 - self.line(self.shown[-1])["start"] < 1

    def forget(self):
        """The line that was explained is not the one of interest any more."""
        if self.chosen is not None:
            self.chosen = self.asked = None
            self.page(event="plain")
            if self.worker:
                self.worker.send(op="stop")  # the language model has the next lines to translate

    def clear(self):
        self.video += 1  # what still comes for the last one is not wanted
        self.listening += 1
        self.under = self.stepped = self.alone = self.top = None
        self.lines, self.starts, self.english, self.source, self.known, self.ranges, self.begin = (
            [],
            [],
            [],
            None,
            0,
            [],
            0,
        )
        self.analysing, self.translating, self.deaf, self.sound, self.songs = set(), None, "", None, None
        self.stop_listening()
        self.show_lines(True)

    def open(self, lang=None):
        """The video that mpv plays now. `lang`: chosen by the user."""
        self.clear()
        self.opened_one = True
        self.mpv.ask(
            (
                "path",
                "working-directory",
                "track-list",
                "duration",
                "time-pos",
                "pause",
                "demuxer-via-network",
                "demuxer-cache-state",
                "stream-open-filename",
                "media-title",
            ),
            functools.partial(self.opened, self.video, lang),
        )

    def opened(self, video, chosen, p):
        if video != self.video:
            return None
        if not p["path"]:
            return self.go_on()
        path = p["path"] if "://" in p["path"] else os.path.join(p["working-directory"] or "", p["path"])
        tracks = p["track-list"] or []
        sound = next((t for t in tracks if t["type"] == "audio" and t.get("selected")), None)
        spoken = said((sound or {}).get("lang"))
        self.path, self.time, self.title = path, p["time-pos"] or 0.0, p["media-title"] or ""
        self.live = p["path"] == "-" or is_live(p)  # what comes through a pipe is as unique
        if self.live and sound and not sound.get("demux-samplerate") and path != self.reloaded:
            return self.load_again(path)
        self.wait()
        self.note("Looking for subtitles …")

        def look():
            texts, failed = {}, None
            try:
                if not self.live:
                    texts = read_subtitles(
                        wanted_tracks(tracks, chosen or spoken), p["stream-open-filename"] or path, path, chosen
                    )
                    if path in self.taken and chosen in (None, self.taken[path]["text"][0]):
                        texts = self.taken[path]
            except Exception as e:
                failed = f"The subtitles of this video are left out: {e}"
                with open(LOG, "a", encoding="utf-8") as file:
                    log.wrong("subtitles", e, file)
            GLib.idle_add(lambda: self.found(video, chosen, spoken, path, sound, texts, failed) and False)

        threading.Thread(target=look, daemon=True).start()
        return None

    def load_again(self, path):
        """mpv's youtube-dl hook offers all formats as tracks that it opens late. dump-cache then fails, as mpv
        never learns their sample rate; with a single format it works."""
        self.reloaded = path
        self.note("Opening the live stream again …")

        def load(options):
            self.formats = (options or {}).get(ALL_FORMATS, "")
            self.mpv("change-list", "script-opts", "append", f"{ALL_FORMATS}=no")
            self.mpv("playlist-play-index", "current")  # its file-loaded event opens the video here

        self.mpv("get_property", "script-opts", then=load)

    def found(self, video, chosen, spoken, path, sound, texts, failed):
        if video != self.video:
            return None
        if failed:
            self.note(failed, True)
        written = self.take_texts(texts, chosen, spoken)
        if not sound:
            self.go_on()
            return self.note("" if written else "This video has no sound", not written)
        self.sound = {
            "path": path,
            "track": sound.get("id"),
            "track_lang": sound.get("lang"),
            "video": path if os.path.isfile(path) else None,
        }
        if sound.get("external") and os.path.isfile(sound.get("external-filename") or ""):
            self.sound.update(path=sound["external-filename"], track=None)
        if not written and spoken and spoken not in LANGUAGES and not chosen:
            self.go_on()
            return self.note("The sound is said to be in another language; Alt+u listens all the same", True)
        if not written and not failed and self.waits:
            self.note("Loading the speech recognition " + (f"for {KNOWN[self.lang].name} …" if self.lang else "…"))
        if self.lang:
            self.ask("llm", keep=KEEP)
        # else prepared by yomyomi-subs, or by people who note the speakers
        if self.known != float("inf") or not any(x["voice"] is not None for x in self.lines):
            self.listen()
        self.show_lines(True)
        self.prepare()
        return None

    def take_texts(self, texts, chosen, spoken):
        """The subtitles that were found, or what is known already in this language. Returns the language of the subtitles."""
        self.english = [(a + self.delay, b + self.delay, *rest) for a, b, *rest in texts.get("en", (None, []))[1]]
        written, text, _ = texts.get("text", (None, [], None))
        self.lang = written or chosen or (spoken if spoken in LANGUAGES else None)
        self.source = "subtitles" if written else "sound"
        if chosen in self.kept:
            now = self.delay
            for name, value in self.kept.pop(chosen).items():
                setattr(self, name, value)
            self.shift(now)
            self.go_above()
            self.go_on_if_ready()
        elif written:
            for start, end, what, voice in text:
                self.add({"start": start + self.delay, "end": end + self.delay, "text": what, "voice": voice})
            self.known = float("inf")
            self.go_on_if_ready()
        return written

    def listen(self, **more):
        self.stop_listening()
        self.listening += 1
        self.listener = Process(LISTENER, functools.partial(self.heard, self.listening), self.listener_ended)
        if self.live:
            self.fifo = f"{os.environ['XDG_RUNTIME_DIR']}/yomyomi-{self.pid}-{self.video}.nut"  # mpv writes NUT also without seeking
            with contextlib.suppress(FileNotFoundError):
                os.unlink(self.fifo)  # of a strip that has crashed
            os.mkfifo(self.fifo, 0o600)
        lines = [[x["start"], x["end"]] for x in self.lines] if self.source == "subtitles" else None
        self.listener.send(
            **{
                "op": "open",
                **self.sound,
                "lang": self.lang,
                "time": self.time,
                "live": self.fifo,
                "known": self.ranges,
                "lines": lines,
                **more,
            }
        )

    def stop_listening(self):
        self.stop_passing_on()
        if self.listener:
            self.listener.close()
            self.listener = None

    # --- lyrics ---
    def look_for_lyrics(self, video, p):
        seconds = p["duration"] or 0
        if video != self.video or not self.sound or self.songs is not None:
            return None
        if self.live or seconds > MOST:
            return self.note(
                f"Lyrics are only looked for if a video is a single song, up to {MOST // 60} minutes", True
            )
        tags = {k.lower(): v for k, v in (p["metadata"] or {}).items()}
        title = p["media-title"] or ""
        if not self.sound["video"] and title == p["filename"]:  # a part of the address, which may contain a password
            title = ""
        self.songs = []
        self.note()

        def look():
            songs, failed = [], f"lrclib.net has no timed lyrics of this song in {names(' or ')}"
            try:
                songs = search(
                    tags.get("title", ""),
                    tags.get("artist", ""),
                    re.sub(r"\.\w{2,4}$", "", title),
                    tags.get("uploader", ""),
                    seconds,
                )
            except Exception as e:
                failed = f"The lyrics could not be looked for: {e}"
            GLib.idle_add(lambda: self.compare_lyrics(video, songs, failed) and False)

        threading.Thread(target=look, daemon=True).start()
        return None

    def compare_lyrics(self, video, songs, failed):
        if video != self.video:
            return None
        if not songs:
            self.songs = None
            return self.note(failed, True)
        self.songs, self.listened = songs, bool(self.listener)
        self.note()
        if self.moving:
            GLib.source_remove(self.moving)
            self.moving = 0
        self.listen(
            lang=songs[0]["lang"], time=None, video=None, known=[], lines=None, lyrics=[x["lines"] for x in songs]
        )
        return None

    def take_lyrics(self, which, move):
        songs, self.songs = self.songs, None
        if which is None:
            self.note("The lyrics at lrclib.net do not fit what is sung here", True)
            if self.listened and (self.source == "subtitles" or self.known != float("inf")):
                self.listen()  # goes on where it was
            return
        song, self.deaf = songs[which], ""
        lines, english = moved(song["lines"], move), moved(song["english"], move)
        self.note()
        self.lines, self.starts, self.english, self.analysing, self.translating = (
            [],
            [],
            [(*x, None) for x in english],
            set(),
            None,
        )
        self.source, self.known, self.lang = "subtitles", float("inf"), song["lang"]
        for start, end, text in lines:
            self.add({"start": start, "end": end, "text": text, "voice": None})
        self.taken = {
            self.path: {
                "text": (self.lang, [(*x, None) for x in lines], None),
                **({"en": ("en", self.english, None)} if english else {}),
            }
        }
        self.delay = 0
        self.mpv("set_property", "sub-delay", 0)  # it belonged to other lines
        if self.sound["video"]:  # the file that is played
            path = beside(self.sound["video"])
            try:
                write_lrc(path, lines, english, song["title"], song["artist"])
                self.mpv("rescan-external-files", "keep-selection")  # for the next time that it is opened
            except FileExistsError:
                self.note(
                    "There is an .lrc file from elsewhere already, or one that was changed by hand: it stays, and these lyrics are not saved",
                    True,
                )
            except OSError as e:
                self.note(f"The lyrics cannot be saved: {e.strerror}", True)
        self.ask("llm", keep=KEEP)
        self.show_lines(True)
        self.prepare()
        self.go_on_if_ready()

    def shift(self, delay):
        by, self.delay = delay - self.delay, delay
        if not by:
            return
        self.english = [(a + by, b + by, *rest) for a, b, *rest in self.english]
        if self.source == "subtitles":
            for line in self.lines:
                line["start"] += by
                line["end"] += by
            self.starts = [x["start"] for x in self.lines]
            if self.moving:
                GLib.source_remove(self.moving)
            self.moving = (
                GLib.timeout_add(1500, self.moved_by, self.video) if self.listener and self.songs is None else 0
            )
        self.show_lines(True)

    def moved_by(self, video):
        """The voices of the lines belong to their times."""
        self.moving = 0
        if video == self.video and self.source == "subtitles":
            self.listen()
        return False

    def not_passed_on(self, fifo, error):
        if fifo == self.fifo:
            log.note(f"strip: dump-cache: {error}")
            self.stop_listening()
            self.go_on()
            self.note("mpv cannot pass on the sound of this stream", True)

    def pass_on(self):
        """mpv writes what it has received since shortly before now, and will receive, to the FIFO. It can only
        begin at certain points; ab-loop-align-cache finds the one that it will take."""
        listener, fifo = self.listener, self.fifo

        def begins(loop):
            if not fifo or fifo != self.fifo:  # another video meanwhile
                return
            begin = max(0, self.time - 20)
            self.mpv("set_property", "ab-loop-b", "no")
            self.mpv("set_property", "ab-loop-a", begin)
            self.mpv("ab-loop-align-cache")
            self.mpv(
                "get_property",
                "ab-loop-a",
                then=lambda t: listener.send(op="begins", time=begin if t in (None, "no") else t),
            )
            # Until someone reads the FIFO, opening it for writing takes for ever, and mpv would stand still
            reader = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
            GLib.timeout_add_seconds(3, lambda: os.close(reader))
            self.mpv(
                "dump-cache",
                begin,
                "no",
                fifo,
                wait=False,  # goes on until the end of the stream
                fails=functools.partial(self.not_passed_on, fifo),
            )
            for name, value in loop.items():
                self.mpv("set_property", name, value)

        self.mpv.ask(("ab-loop-a", "ab-loop-b"), begins)

    def stop_passing_on(self):
        if self.fifo:
            self.mpv("dump-cache", 0, "no", "")
            os.unlink(self.fifo)
            self.fifo = None

    def hold(self, on):
        """yomyomi.lua lets the video go on if this program crashes meanwhile."""
        self.mpv("set_property", "user-data/yomyomi/holds", on)
        self.mpv("set_property", "pause", on)

    # --- waiting for the first lines ---
    def wait(self):
        if not self.paused:  # nor waiting already
            self.waits, self.paused, self.only_english = True, True, False
            self.hold(True)
            self.wait_over = GLib.timeout_add_seconds(45, self.go_on, True)

    def go_on_if_ready(self):
        """When the next lines are known and analysed."""
        if self.known > self.time + (LEAD if self.live else 3):
            if not self.error:
                self.note()
            soon = [x for x in self.lines if x["end"] > self.time and x["start"] < self.time + 3]
            if not all(x["sentences"] or x["failed"] for x in soon):
                if self.waits and not self.error:
                    self.note("Analysing the words …")
            else:
                if self.error or self.english or not any(self.lacks_english(x) for x in soon):
                    self.go_on()
                elif self.waits and not self.only_english:
                    self.only_english = True
                    GLib.source_remove(self.wait_over)
                    self.wait_over = GLib.timeout_add_seconds(12, lambda: self.note() or self.go_on(True))
                if self.waits:
                    self.note("Translating …")

    def go_on(self, too_long=False):
        if self.waits:
            self.no_longer_wait(too_long)
            self.paused = False
            self.hold(False)
        return False

    def no_longer_wait(self, too_long=False):
        if self.waits:
            self.waits = False
            if not too_long:  # that ends the timer itself
                GLib.source_remove(self.wait_over)

    def jumped(self):
        if not self.listener:
            return
        self.listener.send(op="at", time=self.time)
        self.listen_before()
        if (
            self.source == "sound"
            and not self.waits
            and self.songs is None
            and not any(a <= self.time + 0.1 < b for a, b in self.ranges)
        ):
            self.note("Reading the subtitles in the picture …" if self.top else "Listening …")  # "until" takes it away

    def listen_before(self):
        """A video from the network has jumped to before the point from which it has been read."""
        if self.source == "sound" and not self.live and not self.songs and self.time < self.begin - 1:
            self.begin = 0  # of the new one it is not known yet
            self.lines, self.starts, self.known, self.ranges = [], [], 0, []  # it numbers the voices anew
            self.listen()

    # --- lines ---
    def add(self, line):
        self.count += 1
        # english: by the language model; asked: how often
        line.update(id=self.count, sentences=None, english="", subtitle="", asked=0, failed=False)
        i = bisect.bisect_right(self.starts, line["start"])
        self.starts.insert(i, line["start"])
        self.lines.insert(i, line)

    def heard(self, number, d):
        if number != self.listening:  # of another video, or closed
            return
        match d["event"]:
            case "ready":
                self.pass_on()
            case "language":
                self.lang = d["lang"]
                self.ask("llm", keep=KEEP)
            case "picture":
                if self.waits:
                    self.note("Reading the subtitles in the picture …")
                self.top = d["top"]
                self.go_above()
            case "lines":
                self.ranges = d["ranges"]
                for line in d["lines"]:
                    self.add(line)
                self.show_lines(True)
                self.prepare()
            case "voices":  # for lines from subtitles, in their order
                for line, voice in zip(self.lines, d["voices"], strict=False):
                    line["voice"] = voice
                self.show_lines(True)
            case "lyrics":
                self.take_lyrics(d["which"], d["move"])
            case "until":  # everything up to there is known
                self.known, self.ranges, self.begin = float("inf") if d["end"] else d["time"], d["ranges"], d["begin"]
                self.go_on_if_ready()
                self.listen_before()
            case "note" if d.get("error"):
                self.hears_no_more(d["message"])
            case "note":
                self.note(d["message"])

    def go_above(self):
        """Go above subtitles that are part of the picture, unless the user has chosen a height for this folder."""

        def place(p):
            d = p["osd-dimensions"]
            if self.top and d and d.get("h") and not p["user-data/yomyomi/chosen"]:
                top = (d["mt"] + self.top * (d["h"] - d["mt"] - d["mb"])) / d["h"]
                self.mpv("set_property", "sub-pos", round(100 * (top - 0.01) / 0.925, 1))

        if self.top:
            self.mpv.ask(("osd-dimensions", "user-data/yomyomi/chosen"), place)

    def listener_ended(self, process):
        if process is self.listener:
            self.songs = None
            self.stop_passing_on()
            self.go_on_if_ready()
            if process.process.wait() not in (0, 3):  # 3: it has said why
                self.hears_no_more(f"The speech recognition ended unexpectedly, see {LOG}")

    def hears_no_more(self, why):
        self.deaf = f"{why}. Ctrl+u twice: try again"
        self.note(self.deaf, True)
        self.go_on()

    def tick(self):
        before = self.shown
        self.show_lines()
        if self.shown != before:
            self.prepare()

    def at(self, t):
        """What belongs on the screen: the lines that are being said, and for a while the last ones."""
        found = []
        for i in range(bisect.bisect_right(self.starts, t + 0.2) - 1, -1, -1):
            line = self.lines[i]
            stays = max(line["end"] + STAYS, line["start"] + len(line["text"]) * PER_LETTER.get(self.lang, 0.1))
            if line["id"] == self.chosen or t < (line["end"] if self.alone else stays):
                found.append(line)
            if not found and self.paused and not self.waits and line["end"] > t - 5:
                found.append(line)  # somebody who pauses now means that one
            if len(found) == 3 or line["start"] < t - 30:
                break
        speaking = [x for x in found if t <= x["end"]]
        if self.top:  # the picture has two rows already, and shows when they are said
            return speaking[::-1] or found[:1]
        return (speaking if len(speaking) > 2 else found[:2])[::-1]

    def show_lines(self, changed=False):
        now = self.at(self.time) if self.source else []
        ids, missed = [x["id"] for x in now], self.not_recognised(self.time)
        if not changed and ids == self.shown and missed == self.missed:
            return
        self.shown, self.missed = ids, missed
        pair(self.lines, self.english, now)
        lines = [
            {
                **{k: x[k] for k in ("id", "start", "text", "voice", "sentences")},
                "english": x["subtitle"] or x["english"],
                "awaits": self.lacks_english(x),
                "past": x is not now[-1] and x["end"] <= self.time + 0.2,
            }
            for x in now
        ]
        lines += [
            {"id": -i, "start": start, "text": "(not recognised)", "voice": None, "sentences": None, "english": english}
            for i, (start, _, english, _) in enumerate(missed, 1)
        ]
        self.page(
            event="lines",
            translation=desktop.translation(),
            lang=self.lang,
            lines=sorted(lines, key=lambda x: x["start"]),
        )
        self.explain_or_not()

    def not_recognised(self, t):
        """The English subtitles of now that belong to no line, where the sound has been heard."""
        if self.source != "sound" or desktop.translation() == "hidden":
            return []
        found = []
        for subtitle in self.english[
            bisect.bisect_left(self.english, (t - 12,)) : bisect.bisect_right(self.english, (t + 0.2,))
        ]:
            start, end, *_ = subtitle
            near = self.lines[bisect.bisect_left(self.starts, start - 30) : bisect.bisect_right(self.starts, end)]
            if (
                t < end
                and any(a <= start and end <= b for a, b in self.ranges)
                and all(x["end"] <= start for x in near)
            ):
                found.append(subtitle)
        return found[-2:]

    # --- words, translation, explanation ---
    def ask(self, op, **data):
        if not self.worker:
            self.worker = Process(WORKER, self.on_worker, self.worker_ended)
        self.worker.send(op=op, lang=self.lang, **data)

    def prepare(self):
        """Analyse and translate the lines that come next."""
        if not self.lines or not self.lang:
            return
        first = max(0, bisect.bisect_right(self.starts, self.time) - 2)
        near = self.lines[first : first + AHEAD]
        pair(self.lines, self.english, near)
        for line in near:
            if (
                not line["sentences"]
                and not line["failed"]
                and line["id"] not in self.analysing
                and len(self.analysing) < 4
            ):
                line["asked"] += 1
                self.analysing.add(line["id"])
                self.ask("annotate", id=line["id"], text=line["text"])
        if self.translating:
            return
        missing = [
            *itertools.takewhile(self.lacks_english, itertools.dropwhile(lambda x: not self.lacks_english(x), near))
        ][:TOGETHER]
        # not for each line alone: together they are understood better
        if missing and (len(missing) >= TOGETHER // 2 or missing[0]["start"] < self.time + 8):
            i = self.lines.index(missing[0])
            self.translating = [x["id"] for x in missing]
            told = [[x["voice"], x["text"]] for x in self.lines[max(0, i - 6) : i + len(missing) + 4]]
            first = min(i, 6)
            self.ask(
                "translate",
                id=missing[0]["id"],
                keep=KEEP,
                title=self.title,
                before=told[:first],
                lines=[[x["voice"], x["text"]] for x in missing],
                after=told[first + len(missing) :],
            )

    def lacks_english(self, line):
        """Whether a translation by the language model is still to come. With English subtitles only of what they leave out."""
        return not (line["subtitle"] or line["english"] or line.get("given_up") or desktop.translation() == "hidden")

    def line(self, id_):
        return next((x for x in self.lines if x["id"] == id_), None)

    def on_worker(self, d):
        match d["event"]:
            case "annotation":
                self.analysing.discard(d["id"])
                if line := self.line(d["id"]):
                    line.update(sentences=d["sentences"], kanji=d["kanji"])
                    if line["id"] in self.shown:
                        self.show_lines(True)
                    if self.waits:
                        self.go_on_if_ready()
                self.prepare()
            case "translation" if self.translating and self.translating[0] == d["id"]:
                error = d.get("error")
                for id_, english in zip(self.translating, d["lines"], strict=False):
                    if line := self.line(id_):
                        line.update(english=english, given_up=not english and not error)
                self.translating = None
                if error:
                    self.note(error, True)
                    self.untranslated = True
                elif self.untranslated:
                    self.note()
                self.show_lines(True)
                if self.waits:
                    self.go_on_if_ready()
                if not error:  # or else with the next line
                    self.prepare()
            case "llm" if d["id"] == self.chosen:
                self.page(**d)
                if line := self.line(d["id"]):
                    line["notes"] = [*line.get("notes", []), d]
            case "error" if d["id"] in self.analysing:
                self.analysing.discard(d["id"])
                if line := self.line(d["id"]):
                    line["failed"] = True  # stays as it is
                if d["message"] not in self.told:
                    self.told.add(d["message"])
                    self.note(d["message"], True)
                self.go_on_if_ready()
            case "speech" | "error":
                self.page(**d)

    def worker_ended(self, process):
        if process is self.worker:
            for line in self.lines:
                if line["id"] in self.analysing and line["asked"] > 1:  # the reason perhaps
                    line["failed"] = True
            self.worker, self.analysing, self.translating = None, set(), None
            self.note(f"The word analysis ended unexpectedly, see {LOG}", True)
            self.crashes += 1
            if self.crashes < 5:
                self.prepare()
            else:
                self.go_on()

    def explain_or_not(self):
        """While the video is paused, the words of a line are explained."""
        if not self.paused or self.waits or not self.shown:
            return self.forget()
        if self.chosen in self.shown:
            self.explain(self.chosen)
        elif self.inside and self.under in self.shown:
            self.explain(self.under)
        else:
            self.explain(self.shown[-2 if self.just_begun() else -1])
        return None

    def explain(self, id_):
        line = self.line(id_)
        if not line or not line["sentences"] or self.asked == id_:
            return None
        self.chosen = self.asked = id_
        self.page(
            event="details",
            id=id_,
            lang=self.lang,
            text=line["text"],
            sentences=line["sentences"],
            kanji=line["kanji"],
            spelling=desktop.spelling(),
            alone=False,
        )
        notes = line.get("notes") or [{}]
        if notes[-1].get("state") == "done":  # explained before
            text = "".join(d.get("delta", "") for d in notes)
            self.page(event="llm", id=id_, state="text", model=notes[-1]["model"], delta=text)
            return self.page(**notes[-1])
        line["notes"] = []
        i = self.lines.index(line)
        self.ask(
            "explain",
            id=id_,
            keep=KEEP,
            text=line["text"],
            sentences=line["sentences"],
            english=line["subtitle"] or line["english"] or "",
            before="\n".join(x["text"] for x in self.lines[max(0, i - 4) : i]),
        )
        return None

    # --- messages from the page ---
    def on_page(self, _manager, result):
        d = json.loads(result.get_js_value().to_string())
        match d.pop("op"):
            case "fit":
                self.boxes = d["boxes"]
                self.place()
            case "under":
                self.under = d["id"]
            case "line":
                if self.paused and d["id"] in self.shown:
                    self.asked = None
                    self.explain(d["id"])
            case "lookup":
                self.pinned = True
                if wrong := desktop.look_up(d["lang"], d["key"], d["word"]):
                    self.note(wrong, True)
            case "speak":
                self.ask(
                    "speak", id=self.chosen or 0, voice=desktop.voice(), **{k: v for k, v in d.items() if k != "lang"}
                )
            case "hush":
                self.ask("hush")

    # --- the mouse ---
    def on_motion(self, *_):
        """Not at once: the mouse may be on its way to mpv's controls. A line that appears under a mouse
        that lies still does not stop the video either."""
        if not self.inside:
            self.inside, self.pinned = True, False
            GLib.timeout_add(200, self.rests)
        return False

    def rests(self):
        if self.inside and not self.paused:
            self.stopped = True
            self.hold(True)
        return False

    def on_enter(self, *_):
        """Back again: then the video does not go on, although the mouse lies still."""
        self.inside = self.inside or self.stopped
        return False

    def on_leave(self, *_):
        self.inside = False
        GLib.timeout_add(350, self.left)  # the window may only have changed its size

    def left(self):
        if not self.inside and not self.pinned and self.stopped:
            self.stopped = False
            self.hold(False)
        return False

    def quit(self):
        self.go_on()
        if self.stopped:
            self.hold(False)
        self.stop_passing_on()
        if self.reloaded and self.formats:
            self.mpv("change-list", "script-opts", "append", f"{ALL_FORMATS}={self.formats}")
        elif self.reloaded:
            self.mpv("change-list", "script-opts", "remove", ALL_FORMATS)
        ended, self.listener, self.worker = (self.listener, self.worker), None, None  # their end is no surprise
        for process in ended:
            if process:
                process.close()
        if self.watch:
            GLib.source_remove(self.watch)
        self.following.close()
        GLib.timeout_add(50, Gtk.main_quit)
        return False


if __name__ == "__main__":
    log.begin()
    if not GtkLayerShell.is_supported() and os.environ.get("GDK_BACKEND") != "x11":
        if not os.environ.get("DISPLAY"):
            sys.exit("this desktop has neither a layer shell nor Xwayland, and the text over a video needs one of them")
        os.environ |= {"GDK_BACKEND": "x11", "YOMYOMI_X11": "1"}  # GNOME
        if WebKit2.get_minor_version() < 54:  # with OpenGL it fills the window with black; 2.54 needs it (webpage.py)
            os.environ["GDK_GL"] = "disable"
        os.execv(sys.executable, [sys.executable, *sys.argv])  # noqa: S606 -- itself, with the same arguments
    os.makedirs(STATE, exist_ok=True)
    open(LOG, "w", encoding="utf-8").close()
    strip = Strip(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else None)
    Gtk.main()
    sys.exit(getattr(strip, "wrong", None))
