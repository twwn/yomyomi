"""The window for text on the screen, without a screen: what it asks the worker, what it tells the page."""

import sys
import time
import types

import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("WebKit2", "4.1")
except ValueError as e:
    pytest.skip(str(e), allow_module_level=True)
from yomi import desktop, window

SCREEN = {"x": 1920, "y": 0, "width": 2560, "height": 1440}


@pytest.mark.parametrize(
    "selection, size, stay, place",
    [
        ((2000, 300, 400), (920, 1100), False, (920, 1100, 2420, 300)),  # more room on its right
        ((3900, 300, 400), (920, 1100), False, (920, 1100, 2960, 300)),  # on its left
        ((2000, 900, 400), (920, 1100), False, (920, 1100, 2420, 340)),  # not below the screen
        ((2000, 0, 400), (920, 1100), False, (920, 1100, 2420, 40)),  # nor under the bar
        ((1920, 100, 2560), (920, 1100), False, (920, 1100, 3560, 100)),  # no room at all
        ((2000, 0, 0), (920, 1100), True, (920, 1100, 2000, 0)),  # where the user has moved it
        ((4400, 1000, 0), (920, 1100), True, (920, 1100, 3560, 340)),  # but on the screen
        ((2000, 0, 400), (5000, 3000), False, (2560, 1400, 1920, 40)),  # a small screen
    ],
)
def test_beside_the_selection(selection, size, stay, place):
    assert window.beside(selection, size, SCREEN, stay) == place


class Command:
    def __init__(self, *arguments):
        self.arguments = ["yomyomi", *arguments]

    def get_arguments(self):
        return self.arguments


@pytest.fixture
def app(monkeypatch, tmp_path):
    """With a page and a worker that only write down what they get."""
    monkeypatch.setattr(desktop, "STATE", str(tmp_path))
    monkeypatch.setattr(window, "installed", lambda: None)  # nobody asks the real Ollama
    from conftest import REPO, load

    app = window.App(load(REPO / "bin/yomyomi").options, "/bin/true")
    app.told, app.asked, app.placed = [], [], []

    def build():
        app.page = lambda **event: app.told.append(event)
        app.window = types.SimpleNamespace(get_visible=lambda: True, hide=lambda: None)

    app.build, app.show = build, lambda: None
    app.place = lambda first="", stay=False: app.placed.append(stay)

    def ask(op, **data):
        if op in ("ocr", "analyze"):
            app.request += 1
        app.asked.append((op, data))

    app.ask = ask
    return app


def picture(path, size):
    from gi.repository import GdkPixbuf

    GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, *size).savev(str(path), "png", [], [])
    return str(path)


def test_text(app):
    assert app.do_command_line(Command("-t", "猫がいる。", "-l", "ja")) == 0
    assert app.told[-1]["event"] == "start" and app.told[-1]["text"] == "猫がいる。" and not app.told[-1]["image"]
    assert app.asked == [("analyze", {"text": "猫がいる。", "lang": "ja"})]
    assert app.do_command_line(Command("--nonsense")) == 2


def test_only_its_own_pictures_are_removed(app, tmp_path):
    theirs, ours = picture(tmp_path / "page.png", (30, 90)), picture(tmp_path / "yomyomi.x.png", (90, 30))
    app.do_command_line(Command("-i", theirs, "--area", "1,2 30x90"))
    assert app.left and app.asked[-1] == ("ocr", {"path": theirs, "lang": None})  # tall: vertical until it is read
    app.do_command_line(Command("-i", ours, "--area", "1,2 90x30"))
    assert not app.left and (tmp_path / "page.png").exists()
    app.do_command_line(Command("-t", "猫"))
    assert not (tmp_path / "yomyomi.x.png").exists()
    app.do_command_line(Command("-i", picture(tmp_path / "yomyomi.y.png", (30, 30))))  # not captured: no area
    app.forget_shot()
    assert (tmp_path / "yomyomi.y.png").exists()
    assert app.do_command_line(Command("-i", str(tmp_path / "nothing.png"))) == 1


def word(text, n=1, **more):
    return {"s": text, "n": n, "gloss": [], **more}


@pytest.mark.parametrize(
    "lang, tokens, alone, explained",
    [
        ("ja", [word("猫", gloss=["cat"])], True, False),  # the dictionaries say all there is
        ("ja", [word("猫", gloss=["cat"]), {"s": "。"}], True, False),
        ("ja", [word("ニャンコ")], False, True),
        ("ja", [word("猫", gloss=["cat"]), {"s": "2"}], False, True),
        ("he", [word("חתול")], True, True),
        ("he", [word("חתול"), word("שחור", 2)], False, True),
    ],
)
def test_what_is_explained(app, lang, tokens, alone, explained):
    app.do_command_line(Command("-t", "x"))
    app.event({"id": app.request, "event": "analysis", "lang": lang, "sentences": [{"tokens": tokens}]})
    assert (app.told[-1]["alone"], app.told[-1]["llm"]) == (alone, explained)
    assert (app.asked[-1][0] == "explain") == explained


def test_answers_to_an_earlier_text_are_left_out(app):
    app.do_command_line(Command("-t", "x"))
    app.do_command_line(Command("-t", "y"))
    before = len(app.told)
    app.event({"id": app.request - 1, "event": "llm", "state": "text", "delta": "old"})
    assert len(app.told) == before


def test_the_picture_changes_its_side(app, tmp_path):
    app.do_command_line(Command("-i", picture(tmp_path / "wide.png", (90, 30))))
    app.event({"id": app.request, "event": "text", "lang": "ja", "text": "猫", "direction": "v"})
    assert app.left and app.placed == [False] and app.told[-1]["left"]
    app.event({"id": app.request, "event": "text", "lang": "ja", "text": "猫", "direction": "v"})
    assert len(app.placed) == 1
    app.event({"id": app.request, "event": "text", "lang": "he", "text": "חתול", "direction": "v"})
    assert not app.left


def said(app, **message):
    result = types.SimpleNamespace(to_string=lambda: __import__("json").dumps(message))
    app.message(None, types.SimpleNamespace(get_js_value=lambda: result))


def test_keys(app, tmp_path):
    path = picture(tmp_path / "wide.png", (90, 30))
    app.do_command_line(Command("-i", path))
    said(app, op="voice")
    assert app.told[-1] == {"event": "voice", "voice": "male"} and desktop.voice() == "male"
    said(app, op="speak", text="猫", lang="ja", part=None)
    assert app.asked[-1] == ("speak", {"voice": "male", "text": "猫", "lang": "ja", "part": None})
    said(app, op="direction", value="v")
    assert desktop.direction() == "v" and app.asked[-1] == ("ocr", {"path": path, "lang": "ja"})
    said(app, op="other", edited=False, text="猫", lang="he")
    assert app.asked[-1] == ("ocr", {"path": path, "lang": "he"})  # read again
    said(app, op="other", edited=True, text="猫", lang="he")
    assert app.asked[-1] == ("analyze", {"text": "猫", "lang": "he"})  # what was typed
    said(app, op="hush")
    assert app.asked[-1] == ("hush", {})
    said(app, op="translation", value="hidden")
    assert desktop.translation() == "hidden"
    said(app, op="furigana", value="hidden")
    assert desktop.furigana() == "hidden"
    said(app, op="spelling", value="kanji")
    assert desktop.spelling() == "kanji"
    said(app, op="size", value=1.25)
    assert desktop.size() == 1.25
    app.models = {"he": list(desktop.LLM["he"])}
    said(app, op="model", lang="he", again=True)
    assert (
        app.asked[-1][0] == "explain"
        and app.told[-1]["models"] == {"he": "DictaLM"}
        and desktop.model("he") == "DictaLM"
    )
    said(app, op="explain", earlier="One")
    assert app.asked[-1] == ("explain", {"earlier": "One"})
    said(app, op="ask", question="Why?", turns=[], seen="")
    assert app.asked[-1] == ("ask", {"question": "Why?", "turns": [], "seen": ""})


def test_only_models_that_ollama_has_can_be_chosen(app, monkeypatch):
    from gi.repository import GLib

    def told(models):
        """What the page is told of the models once Ollama has answered."""
        done = []
        there = None if models is None else {"ja": ["C"], "he": models}
        monkeypatch.setattr(window, "installed", lambda: done.append(1) or there)
        app.told.clear()
        app.do_command_line(Command("-t", "x"))
        end = time.monotonic() + 0.5
        while time.monotonic() < end and not (done and len(app.told) > 1):
            GLib.MainContext.default().iteration(False)
        return [d["models"].get("he") for d in app.told]

    models = {"ja": {"C": ("c", False)}, "he": {"A": ("a", False), "B": ("b", False)}}
    monkeypatch.setattr(window, "LLM", models)
    monkeypatch.setattr(desktop, "LLM", models)
    assert told(None) == [None]  # no button while Ollama does not answer
    assert told(["A"]) == [None, None]
    before = len(app.asked)
    said(app, op="model", lang="he", again=True)
    assert len(app.asked) == before and desktop.model("he") == "A"
    assert told(["A", "B"]) == [None, "A"]
    said(app, op="model", lang="ja", again=False)  # only one
    said(app, op="model", lang="he", again=False)
    assert app.told[-1] == {"event": "models", "models": {"he": "B"}, "again": False}
    assert told(["A", "B"]) == told(None) == ["B"]
    assert told(["A"]) == ["B", None] and desktop.model("he") == "A"  # B has been removed
    monkeypatch.setattr(window, "LLM", {"ja": models["ja"], "he": {"A": ("a", False)}})
    assert told(["A"]) == [None]


class Desktop:
    """A compositor that shows the window only when it is asked for the `late`th time."""

    def __init__(self, late=0, at=(100, 0)):
        self.late, self.at, self.done = late, at, []

    def position(self, app):
        return self.at

    def put(self, app, size=None, at=None, here=False):
        self.late -= 1
        if self.late < 0:
            self.done.append((size and tuple(size), at, here))
        return self.late < 0


@pytest.mark.parametrize(
    "area, late, calls, done",
    [
        ("2000,300 400x90", 2, [{"here": True}], [((920, 1100), (2420, 300), True)]),
        (None, 2, [{"here": True}], [(None, None, True), ((920, 1100), None, False)]),
        # its height is known before it is on the screen: only that one counts, and it still gets the focus
        ("2000,300 400x90", 2, [{"here": True}, {}], [((920, 1100), (2420, 300), True)]),
        ("2000,300 400x90", 2, [{"here": True}, {"stay": True}], [((920, 1100), (2420, 300), True)]),
        # it was not to get the focus, as the user has gone on in another window
        ("2000,300 400x90", 0, [{}, {"stay": True}], [((920, 1100), (2420, 300), False)]),
        ("2000,300 400x90", 0, [{"stay": True}], [((920, 1100), None, False)]),  # the user has moved it
        ("2000,300 400x90", 99, [{"here": True}], []),
        (None, "tiled", [{"here": True}], [(None, None, True)]),
        (None, "tiled", [{"stay": True}], []),
    ],
)
def test_the_window_gets_its_place_when_it_is_there(app, monkeypatch, area, late, calls, done):
    timers = {}
    monkeypatch.setattr(
        window.GLib, "timeout_add", lambda ms, run: timers.update({len(timers) + 1: run}) or len(timers)
    )
    monkeypatch.setattr(window.GLib, "source_remove", lambda n: timers.update({n: lambda: False}))
    app.window, app.area = types.SimpleNamespace(resize=lambda *_: None), area
    # a tiled window in niri has no place, and must not get the focus again and again
    app.compositor = Desktop(0, None) if late == "tiled" else Desktop(late)
    app.screen = lambda x, y: SCREEN if x >= 1920 else SCREEN | {"x": 0}
    for call in calls:
        window.App.place(app, **call)
    for run in timers.values():
        for _ in range(60):
            if not run():
                break
        else:
            pytest.fail("never ends")
    assert app.compositor.done == done and not app.placing

    def broken(*_, **__):
        raise OSError

    app.compositor.put = broken
    window.App.place(app, here=True)
    assert not timers[len(timers)]()
    app.compositor = None
    window.App.place(app, here=True)


def test_it_is_as_tall_as_its_text(app):
    app.do_command_line(Command("-t", "x"))
    said(app, op="fit", height=400)
    said(app, op="fit", height=400)
    assert app.height == 400 and app.placed == [False]
    said(app, op="fit", height=9000)  # from now on it stays where it is
    assert app.height == window.HEIGHT and app.placed == [False, True]


def test_a_worker_that_is_killed_in_the_middle_of_an_answer(app, monkeypatch):
    """As when the memory is full: the window must not wait for ever, and the next text gets a new worker."""
    from gi.repository import GLib

    say = """import json, sys; json.loads(sys.stdin.readline())
print('{"id": 1, "event": "text"}', end="\\n" + '{"id": 1, "ev')"""
    monkeypatch.setattr(window, "WORKER", [sys.executable, "-c", say])
    del app.ask  # the real one
    app.do_command_line(Command("-t", "x"))
    until = time.monotonic() + 5
    while app.worker and time.monotonic() < until:
        GLib.MainContext.default().iteration(False)
    assert [e["event"] for e in app.told] == ["start", "text", "error"] and app.told[-1]["ended"]
    app.do_command_line(Command("-t", "y"))
    worker = app.worker
    assert worker.poll() is None
    worker.stdin.close()  # its output is read, and closed, by the window
    until = time.monotonic() + 5
    while app.worker and time.monotonic() < until:
        GLib.MainContext.default().iteration(False)
    assert not app.worker and worker.wait(5) is not None


def test_the_worker_ends(app):
    app.do_command_line(Command("-t", "x"))
    app.worker = "new"
    app.ended("old")
    assert app.worker == "new" and app.told[-1]["event"] == "start"
    app.ended("new")
    assert app.worker is None and app.told[-1]["event"] == "error" and app.told[-1]["ended"]


def test_a_dictionary_that_is_not_there_is_told(app, monkeypatch):
    app.do_command_line(Command("-t", "x"))
    monkeypatch.setitem(desktop.LOOKUP["ja"], "click", {"name": "none", "run": ["/no/such/program", "{word}"]})
    said(app, op="lookup", lang="ja", key="click", word="猫")
    assert app.told[-1]["event"] == "failed" and "/no/such/program does not start" in app.told[-1]["message"]


def test_the_button_for_updates(app, monkeypatch):
    started = []
    monkeypatch.setattr(window.subprocess, "Popen", lambda command, **how: started.append((command, how)))
    app.updater = "/x/yomyomi-update"
    app.do_command_line(Command("-t", "x"))
    said(app, op="updates")
    assert started == [(["/x/yomyomi-update"], {"start_new_session": True})]  # it outlives this window
