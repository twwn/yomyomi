"""The window for text on the screen. bin/yomyomi starts it; later calls of it reach the one that runs, also while it is hidden."""

import base64
import contextlib
import json
import os
import subprocess
import threading

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

from .compositor import compositor, selection
from .desktop import (
    BASE,
    WORKER,
    direction,
    furigana,
    installed,
    look_up,
    model,
    page,
    size,
    spelling,
    translation,
    updates,
    voice,
)
from .languages import KNOWN, detect
from .log import wrong
from .settings import LANGUAGES, LLM
from .webpage import Page

APP = "yomyomi"  # the window's app_id
IDLE_MINUTES = 15
WIDTH, HEIGHT = 920, 1100
SHOT_WIDTH = 900  # at most, beside vertical text; the window grows by the width of the picture


def beside(selection, window, screen, stay=False):
    """(width, height, x, y) of a window of this size beside the selection (x, y, width), on the side with more
    room. `stay`: `selection` is where the window is, and it moves only as far as it would leave the screen."""
    (x, y, w), (width, height) = selection, window
    width, height = min(width, screen["width"]), min(height, screen["height"] - 40)
    left, right = x - screen["x"], screen["x"] + screen["width"] - (x + w)
    to = x if stay else x + w + 20 if right >= left else x - width - 20
    to = max(screen["x"], min(to, screen["x"] + screen["width"] - width))
    down = max(screen["y"] + (0 if stay else 40), min(y, screen["y"] + screen["height"] - height))
    return width, height, to, down


class App(Gtk.Application):
    """`options` reads a command line: another `yomyomi` hands over its own, and ends. `updater` is the program behind the button."""

    def __init__(self, options, updater):
        self.options, self.updater = options, updater
        # or the installed one, still in the background, would answer
        trial = ".Trial" * bool(os.environ.get("YOMYOMI_BASE"))
        super().__init__(
            application_id=f"io.github.twwn.Yomyomi{trial}", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE
        )
        self.window = self.worker = None
        self.request, self.shot, self.idle, self.placing = 0, None, 0, 0
        self.area, self.size, self.left = None, None, False  # of the picture; whether it is beside the text
        self.height, self.fitted = HEIGHT, False  # whether the height of this text is known
        self.compositor, self.asked_for = compositor(), (False, False)  # of the last placement: here, stay
        self.models = {}  # to choose from for each language: those that Ollama has
        self.lang = None  # of the text that is analysed

    # --- requests from this or a later `yomyomi` ---
    def do_command_line(self, cmd):
        try:
            args = self.options(cmd.get_arguments()[1:])
        except SystemExit:
            return 2
        if args.quit:
            self.quit()
            return 0
        if not self.window:
            self.build()
        image, self.area, self.size, self.height, self.fitted = None, args.area, None, HEIGHT, False
        self.forget_shot()
        if args.image:  # one that `capture` has made is removed afterwards
            captured = os.path.basename(args.image).startswith("yomyomi.") and bool(args.area)
            self.shot = (args.image, captured)
            try:
                with open(args.image, "rb") as f:
                    image = base64.b64encode(f.read()).decode()
            except OSError as e:
                wrong("the picture", e)
                return 1
            self.size = GdkPixbuf.Pixbuf.get_file_info(args.image)[1:]
        # Until the direction is known, a tall picture counts as vertical text
        vertical = any(KNOWN[lang].vertical for lang in ([args.lang] if args.lang else LANGUAGES))
        self.left = bool(image) and self.size[1] > self.size[0] and vertical and direction() != "h"
        self.page(
            event="start",
            message="Reading …" if image else "Analysing …",
            image=image,
            left=self.left,
            text=args.text or "",
            lang=args.lang or (detect(args.text) if args.text else None),
            updates=updates(),
            voice=voice(),
            translation=translation(),
            furigana=furigana(),
            spelling=spelling(),
            size=size(),
            models=self.choice(),
        )
        self.show()
        self.look_for_models()
        if args.image:
            self.ask("ocr", path=args.image, lang=args.lang)
        else:
            self.ask("analyze", text=args.text or "", lang=args.lang)
        return 0

    def do_activate(self):
        pass

    def do_shutdown(self):
        self.forget_shot()
        if self.worker:
            self.worker.stdin.close()
        Gtk.Application.do_shutdown(self)

    def forget_shot(self):
        if self.shot and self.shot[1] and os.path.exists(self.shot[0]):
            os.remove(self.shot[0])
        self.shot = None

    # --- the language models ---
    def choice(self):
        """{language: the model in use}, of those for which there is another one to change to."""
        return {lang: model(lang) for lang, there in self.models.items() if len(there) > 1}

    def look_for_models(self):
        def look():
            GLib.idle_add(found, installed())

        def found(models):
            if models is not None and models != self.models:
                self.models = models
                for lang, there in models.items():
                    if there and model(lang) not in there:
                        model(lang, there[0])
                self.page(event="models", models=self.choice(), again=False)

        if any(len(LLM[lang]) > 1 for lang in LANGUAGES):
            threading.Thread(target=look, daemon=True).start()

    def next_model(self, lang, again):
        """`again`: this text has been explained, and is by the next one too."""
        if lang in self.choice():
            there = self.models[lang]
            model(lang, there[(there.index(model(lang)) + 1) % len(there)])
            self.page(event="models", models=self.choice(), again=again)
            if again:
                self.ask("explain")

    # --- worker process ---
    def ask(self, op, **data):
        if op in ("ocr", "analyze"):
            self.request += 1
        if op == "ocr":
            data["direction"] = direction()
        if op in ("explain", "ask"):
            data["model"] = model(self.lang) if self.lang else None
        if not self.worker or self.worker.poll() is not None:
            self.worker = subprocess.Popen(
                WORKER, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1
            )
            threading.Thread(target=self.listen, args=(self.worker,), daemon=True).start()
        self.worker.stdin.write(json.dumps({"id": self.request, "op": op, **data}) + "\n")
        self.worker.stdin.flush()

    def listen(self, worker):
        with contextlib.suppress(OSError), worker:
            with contextlib.suppress(ValueError):  # the last line, cut off
                for line in worker.stdout:
                    GLib.idle_add(self.event, json.loads(line))
            GLib.idle_add(self.ended, worker)

    def event(self, d):
        if d["id"] == self.request and self.window.get_visible():
            if d["event"] == "text":
                d["fixed"] = direction()
                if "direction" in d and self.size:
                    left = KNOWN[d["lang"]].vertical and (d["fixed"] or d["direction"]) == "v"
                    if left != self.left:
                        self.left = left
                        self.place(stay=self.fitted)
                d["left"] = self.left
            if d["event"] == "analysis":
                self.lang, glosses = d["lang"], KNOWN[d["lang"]].glosses
                tokens = [t for s in d["sentences"] for t in s["tokens"]]
                words = [t for t in tokens if t.get("n")]
                d["alone"] = (
                    len(words) == 1
                    and (not glosses or bool(words[0]["gloss"]))
                    and not any(c.isalnum() for t in tokens if not t.get("n") for c in t["s"])
                )
                d["llm"] = not (d["alone"] and glosses)  # the dictionaries say all there is
                if d["llm"]:
                    self.ask("explain")
            self.page(**d)
        return False

    def ended(self, worker):
        if worker is self.worker:
            self.page(
                event="error", ended=True, message="The worker process ended (journalctl --user -n 50); try again"
            )
            self.worker = None
        return False

    # --- window ---
    def build(self):
        self.hold()
        with open(f"{BASE}/page.html", encoding="utf-8") as f:
            self.web = Page(page(f.read()), self.message)
        self.page = self.web.send
        self.window = Gtk.ApplicationWindow(application=self, title="yomyomi")
        self.window.set_default_size(WIDTH, HEIGHT)
        self.window.connect("delete-event", lambda *_: self.close())
        self.window.add(self.web.view)
        self.web.view.show()

    def show(self):
        if self.idle:
            GLib.source_remove(self.idle)
            self.idle = 0
        # A window left open keeps its workspace. present() would give it no focus, and KDE would go to that workspace
        if not (self.compositor and self.window.get_visible()):
            self.window.hide()  # only a new one comes to the workspace in use, where the compositor cannot be asked
            self.window.resize(*self.wanted())
            self.window.present()
        self.place(here=True)

    def wanted(self):
        """Wide enough for the picture and the text."""
        return WIDTH + (min(self.size[0], SHOT_WIDTH) + 22 if self.left else 0), self.height

    def place(self, here=False, stay=False):
        """In the wanted size, and beside the selection, on the side with more room.
        `here`: on the workspace in use, and focused.
        `stay`: where the user may have moved it, unless it would leave the screen."""
        size = self.wanted()
        if not self.compositor:
            self.window.resize(*size)
            return  # with one, not both: KDE moves a window that changes its size itself
        if self.placing:  # it is not on the screen yet: what was asked for then still counts
            GLib.source_remove(self.placing)
            here, stay = here or self.asked_for[0], stay and self.asked_for[1]
        self.asked_for = here, stay
        tries = iter(range(40))

        def put():
            try:
                again = not self.put(size, here, stay) and next(tries, None) is not None
            except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as e:
                wrong("no place for the window", e)
                again = False
            if not again:
                self.placing = 0
            return again

        self.placing = GLib.timeout_add(50, put)

    def put(self, size, here, stay):
        """False while the compositor does not have the window on the screen."""
        at = None if stay else selection(self.area)
        if not at:
            stay = True
            if here and not self.compositor.put(APP, here=True):
                return False
            found = self.compositor.position(APP)
            if not found:  # niri has it among the tiled ones
                return True
            here = False
            at = (*found, 0)
        x, y, _ = at
        *size, px, py = beside(at, size, self.screen(x, y), stay)
        return self.compositor.put(APP, size, None if stay and (px, py) == (x, y) else (px, py), here)

    def screen(self, x, y):
        g = Gdk.Display.get_default().get_monitor_at_point(x, y).get_geometry()
        return {"x": g.x, "y": g.y, "width": g.width, "height": g.height}

    def close(self):
        if self.idle:  # closed already
            return True
        self.window.hide()
        if self.worker and self.worker.poll() is None:
            self.ask("stop")
        self.idle = GLib.timeout_add_seconds(IDLE_MINUTES * 60, self.quit)
        return True

    def message(self, _manager, result):
        d = json.loads(result.get_js_value().to_string())
        match d.pop("op"):
            case "close":
                self.close()
            case "fit":
                height = min(HEIGHT, d["height"]) or HEIGHT
                if height != self.height:
                    self.height = height
                    self.place(stay=self.fitted)
                self.fitted = True
            case "voice":
                self.page(event="voice", voice=voice("male" if voice() == "female" else "female"))
            case "model":
                self.next_model(d["lang"], d["again"])
            case "copy":
                Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(d["text"], -1)
            case "lookup":
                if wrong := look_up(d["lang"], d["key"], d["word"]):
                    self.page(event="failed", message=wrong)
            case "translation":
                translation(d["value"])
            case "furigana":
                furigana(d["value"])
            case "spelling":
                spelling(d["value"])
            case "size":
                size(f"{d['value']:g}")
            case "updates":
                subprocess.Popen([self.updater], start_new_session=True)
            case "direction":
                direction(d["value"] or "auto")
                if self.shot:
                    self.ask("ocr", path=self.shot[0], lang="ja")
            case "other" if self.shot and not d["edited"]:
                self.ask("ocr", path=self.shot[0], lang=d["lang"])
            case "other":
                self.ask("analyze", text=d["text"], lang=d["lang"])
            case "speak":
                self.ask("speak", voice=voice(), **d)
            case op:  # hush, analyze, explain (again)
                self.ask(op, **d)


def run(argv, options, updater):
    GLib.set_prgname(APP)
    return App(options, updater).run(["yomyomi", *argv])
