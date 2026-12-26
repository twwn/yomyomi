"""The text over videos, as far as it needs neither mpv nor a screen. Only where the system's Python has GTK."""

import contextlib
import json
import os
import runpy
import socket
import sys
import time
import types

import pytest
from conftest import SHARE, load

gi = pytest.importorskip("gi")
pytest.importorskip("cairo")
try:
    for part, version in {"Gtk": "3.0", "WebKit2": "4.1", "GtkLayerShell": "0.1"}.items():
        gi.require_version(part, version)
except ValueError as e:
    pytest.skip(str(e), allow_module_level=True)
strip = load(SHARE / "strip.py")


@pytest.mark.parametrize(
    "network, duration, cache, live",
    [
        (False, None, None, False),
        (True, None, None, True),
        (True, 100.0, {"debug-ts-last": 98.0}, True),  # its end is where the buffer ends
        (True, 100.0, {"debug-ts-last": 98.0, "eof": True}, False),
        (True, 1400.0, {"debug-ts-last": 98.0}, False),
    ],
)
def test_which_streams_are_live(network, duration, cache, live):
    properties = {"demuxer-via-network": network, "duration": duration, "demuxer-cache-state": cache}
    assert bool(strip.is_live(properties)) == live


@pytest.mark.parametrize(
    "languages, now, then",
    [
        (["ja", "he"], "ja", "he"),
        (["ja", "he"], "he", "ja"),
        (["ja", "he"], None, "ja"),  # the sound is said to be in English
        (["he", "ja"], None, "he"),
        (["ja"], None, "ja"),
        (["ja"], "ja", None),
        (["ja", "he", "xx"], "he", "xx"),
        (["ja", "he", "xx"], "xx", "ja"),
    ],
)
def test_the_other_language(monkeypatch, languages, now, then):
    monkeypatch.setattr(strip, "LANGUAGES", languages)
    monkeypatch.setattr("yomi.languages.LANGUAGES", languages)
    opened, said = [], []
    window = types.SimpleNamespace(
        starts=[], time=0, lang=now, lines=[], open=opened.append, note=lambda *x: said.append(x)
    )
    strip.Strip.key(window, "language")
    assert opened == ([then] if then else []) and bool(said) == (then is None)


def test_nothing_is_left_of_the_last_video():
    """Paused, with two lines on the screen that were not explained yet: the next one could not begin."""
    window = strip.Strip.__new__(strip.Strip)
    line = {"id": 1, "start": 1.0, "end": 2.0, "text": "a"}
    vars(window).update(
        video=0, listening=0, lines=[line, {**line, "id": 2}], shown=[1, 2], time=1.5, stop_listening=lambda: None,
        paused=True, chosen=None, waits=False,
        show_lines=lambda changed: window.lines == [] or pytest.fail("the old lines are still there"),
        explain_or_not=lambda: pytest.fail("nothing to explain"),
    )  # fmt: skip
    window.clear()
    assert window.video == 1 and window.lines == []


# --- a video, with stand-ins for mpv, the window, the listener and the worker ---
GLib, desktop = strip.GLib, strip.desktop


def settle(until=lambda: True):
    """GTK's main loop, until all is done that waits in it and this is true."""
    context, end = GLib.MainContext.default(), time.monotonic() + 5
    while context.pending() or not until():
        if not context.iteration(False):
            time.sleep(0.001)
        assert time.monotonic() < end, "this does not come"


class Mpv(strip.Mpv):
    """`properties`: what can be asked for. `commands`: what it was told. `fails`: whom to tell that a command failed."""

    def __init__(self, path, on_event, on_end):
        self.properties, self.commands, self.fails = {**path}, [], {}
        self.tell = lambda **event: GLib.idle_add(lambda: on_event(event) and False)

    def __call__(self, *command, then=None, fails=None, wait=True):
        self.commands.append(command)
        self.fails[command[0]] = fails
        match command:
            case "set_property", name, value:
                self.set(name, value)
            case "observe_property", _, name:
                self.tell(event="property-change", name=name, data=self.properties.get(name))
            case "get_property", name:
                then(self.properties.get(name))

    def set(self, name, value):
        """Also what the user does."""
        self.properties[name] = value
        self.tell(event="property-change", name=name, data=value)

    @property
    def paused(self):
        settle()
        return self.properties["pause"]


class Process:
    """The listener or the worker. `asked`: what it was sent."""

    def __init__(self, command, on_event, on_end):
        self.asked, self.closed = [], False
        self.says = lambda event, **data: on_event({"event": event, **data})
        self.process = types.SimpleNamespace(wait=lambda: self.status)
        self.on_end = on_end

    def send(self, **data):
        self.asked.append(data)

    def close(self):
        self.closed = True

    def ends(self, status=0):
        self.status = status
        self.on_end(self)

    def of(self, op):
        return [d for d in self.asked if d["op"] == op]


SOUND = {"type": "audio", "id": 1, "lang": "jpn", "selected": True, "demux-samplerate": 48000}
VIDEO = {
    "path": "/x/video.mkv",
    "working-directory": "/x",
    "track-list": [SOUND],
    "duration": 100.0,
    "time-pos": 0.0,
    "pause": False,
    "media-title": "video",
    "filename": "video.mkv",
}


@pytest.fixture
def play(monkeypatch, tmp_path):
    """Plays a video with these subtitles, {"text": ("ja", [(start, end, text, voice), ...], track), "en": ...}, and
    these properties of mpv. `pages`: what the page is told; `started`: the listeners and workers so far. `pid`: that
    of the mpv that wants the text."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setattr(strip, "LOG", str(tmp_path / "video.log"))
    monkeypatch.setattr(strip, "Mpv", Mpv)
    monkeypatch.setattr(strip.Gtk, "main_quit", lambda: None)

    def go(texts=(), pid=None, **properties):
        started, pages = [], []

        def process(command, *callbacks):
            started.append(Process(command, *callbacks))
            started[-1].listens = command is strip.LISTENER
            return started[-1]

        class Strip(strip.Strip):
            def build(self):
                self.window = types.SimpleNamespace(hide=lambda: None)
                self.page = lambda **d: pages.append(d)

            def follow(self, pid):
                self.pid = pid

            def locate(self):
                return False

        monkeypatch.setattr(strip, "Process", process)
        monkeypatch.setattr(strip, "read_subtitles", lambda *_: dict(texts))
        s = Strip(VIDEO | {name.replace("_", "-"): value for name, value in properties.items()}, pid)
        s.started, s.pages = started, pages
        settle(lambda: s.source or ("playlist-play-index", "current") in s.mpv.commands or hasattr(s, "wrong"))
        return s

    yield go
    desktop.translation("shown")


def line(start, end, text="猫がいる。", voice=0):
    return {"start": start, "end": end, "text": text, "voice": voice}


def hears(s, *lines, until=20, begin=0, end=False):
    s.listener.says("lines", lines=list(lines), ranges=[[begin, until]])
    s.listener.says("until", time=until, end=end, ranges=[[begin, until]], begin=begin)


def analyses(s):
    """The worker answers all questions about words."""
    for d in s.worker.of("annotate"):
        if d["id"] in s.analysing:
            s.worker.says("annotation", id=d["id"], sentences=[{"text": d["text"]}], kanji=[])


def translates(s, *texts, **more):
    s.worker.says("translation", id=s.translating[0], lines=list(texts), **more)


def notes(s):
    settle()
    return [d["message"] for d in s.pages if d["event"] == "note"]


def shown(s):
    settle()
    return next(d["lines"] for d in s.pages[::-1] if d["event"] == "lines")


def subtitles(*texts, voice=None, lang="ja"):
    return lang, [(2.0 * i, 2.0 * i + 1.5, text, voice) for i, text in enumerate(texts, 1)], {}


def ready(play, *lines, **properties):
    """A video that goes on, with these lines from its sound."""
    s = play(**properties)
    s.english = [(x["start"], x["end"], "A cat.", None) for x in lines]
    hears(s, *lines, until=90)
    analyses(s)
    assert not s.mpv.paused
    return s


# --- its place ---
def test_a_compositor_that_does_not_answer_is_asked_again(play, monkeypatch, capsys):
    s = play()
    timers, looked = [], []

    def changes(_pid):
        raise OSError

    display, ended = types.SimpleNamespace(connect=lambda change, _: timers.append(change)), []

    @contextlib.contextmanager
    def announces(_pid):
        with open(os.devnull, encoding="utf-8") as stream:
            yield stream
        ended.append(1)

    broken = types.SimpleNamespace(changes=changes)
    monkeypatch.setattr(strip, "compositor", lambda: broken)
    monkeypatch.setattr(strip.GLib, "timeout_add", lambda *call: timers.append(call))
    s.locate = lambda: looked.append(1)
    assert strip.Strip.follow(s, 7) is None  # or the timer would go on
    assert timers == [(2000, s.follow, 7)] and not looked
    assert "does not answer" in capsys.readouterr().err
    timers.clear()
    monkeypatch.setattr(strip, "compositor", lambda: None)  # it has been found already
    broken.changes = announces
    monkeypatch.setattr(strip.Gdk.Display, "get_default", lambda: display)
    monkeypatch.setattr(strip.GLib, "io_add_watch", lambda *_: 0)
    strip.Strip.follow(s, 7)
    # sway and Hyprland do not announce that the mouse moves a window
    assert timers == [(300, s.look_again), "monitor-added", "monitor-removed"] and looked and not ended
    s.quit()
    assert ended  # or a script would stay in KDE


@pytest.mark.parametrize("display, webkit, opengl", [("", 54, ""), (":7", 54, ""), (":7", 52, "disable")])
def test_without_a_layer_shell_it_starts_again_in_x11(monkeypatch, display, webkit, opengl):
    started = []

    def execv(*call):
        started.append((call, os.environ["GDK_BACKEND"]))
        assert os.environ["YOMYOMI_X11"] and os.environ["GDK_GL"] == opengl
        raise SystemExit

    monkeypatch.setattr(strip.GtkLayerShell, "is_supported", lambda: False)
    monkeypatch.setattr(strip.WebKit2, "get_minor_version", lambda: webkit)
    monkeypatch.setattr(os, "execv", execv)
    monkeypatch.setattr(sys, "argv", ["strip.py", "socket", "7"])
    monkeypatch.setenv("DISPLAY", display)
    monkeypatch.setenv("GDK_BACKEND", "wayland")
    for name in "YOMYOMI_X11", "GDK_GL":
        monkeypatch.setenv(name, "")  # and is as before afterwards
    with pytest.raises(SystemExit) as end:
        runpy.run_path(strip.__file__, run_name="__main__")
    if display:
        assert started == [((sys.executable, [sys.executable, strip.__file__, "socket", "7"]), "x11")]
    else:
        assert "neither a layer shell nor Xwayland" in str(end.value) and not started


def test_the_place_of_the_picture(play, monkeypatch, capsys):
    s = play()
    looked = []
    s.locate_soon = lambda: looked.append(1)
    assert s.look_again() and not looked  # nothing to follow while it cannot be seen
    s.visible = True
    assert s.look_again() and not looked  # nor where every move is announced
    s.wanders = True
    assert s.look_again() and looked

    s.compositor = None
    monkeypatch.setattr(s, "screens", lambda: {"DP-1": (0, 0, 1920, 1200), "DP-2": (1920, 0, 2560, 1440)})
    assert s.picture() is None
    s.on_mpv({"event": "property-change", "name": "display-names", "data": ["unknown", "DP-2", "DP-1"]})
    assert s.picture() == ((1920, 0, 2560, 1440), True, False) and len(looked) == 2
    s.on_mpv({"event": "property-change", "name": "display-names", "data": None})
    assert s.picture() is None

    def broken(pid):
        raise ValueError("odd")

    s.compositor = types.SimpleNamespace(picture=broken)
    assert strip.Strip.locate(s) is False and s.visible  # it stays where it is
    assert "no place for the window: ValueError at" in capsys.readouterr().err
    s.compositor.picture, s.place = lambda pid: None, lambda: looked.append(s.visible)
    strip.Strip.locate(s)
    assert looked[-1] is False


# --- waiting for the first lines ---
def test_the_video_waits_until_its_first_lines_are_analysed_and_translated(play):
    s = play()
    assert s.mpv.paused and s.mpv.properties["user-data/yomyomi/holds"]
    hears(s, line(1, 3))
    assert s.mpv.paused
    analyses(s)
    assert s.mpv.paused and notes(s)[-1] == "Translating …"
    translates(s, "There is a cat.")
    assert not s.mpv.paused and not s.mpv.properties["user-data/yomyomi/holds"]
    assert shown(s) == [] and notes(s)[-1] == ""


def test_with_english_subtitles_nothing_is_translated(play):
    s = play({"en": subtitles("There is a cat.", lang="en")})
    hears(s, line(2, 3))
    analyses(s)
    assert not s.mpv.paused and s.worker.of("translate") == []


def test_a_line_that_the_worker_cannot_analyse_does_not_stop_the_video(play):
    s = play({"en": subtitles("There is a cat.", lang="en")})
    hears(s, line(2, 3))
    s.worker.says("error", id=s.lines[0]["id"], message="odd")
    assert not s.mpv.paused and notes(s)[-1] == "odd"


def test_what_the_model_does_not_translate_is_not_asked_for_again(play):
    s = play()
    hears(s, line(1, 3))
    analyses(s)
    translates(s, "")
    assert not s.mpv.paused and len(s.worker.of("translate")) == 1


def test_a_live_stream_stays_behind_what_was_heard(play):
    s = play(path="https://example.com/live", duration=None, demuxer_via_network=True)
    hears(s, until=10)
    assert s.mpv.paused
    hears(s, until=16)
    assert not s.mpv.paused


def test_a_video_that_the_user_has_paused_stays_paused(play):
    s = play(pause=True)
    hears(s, line(1, 3))
    analyses(s)
    translates(s, "There is a cat.")
    assert s.mpv.paused and ("set_property", "pause", False) not in s.mpv.commands


def test_who_goes_on_and_pauses_again_is_not_overruled(play):
    s = play()
    timer = s.wait_over
    for paused in False, True:
        s.mpv.set("pause", paused)
        settle()
    hears(s, until=20)
    assert s.mpv.paused
    assert not GLib.MainContext.default().find_source_by_id(timer)  # or it ends the waiting for the next video


def test_a_video_without_sound_goes_on(play):
    s = play(track_list=[])
    assert not s.mpv.paused and notes(s)[-1] == "This video has no sound" and s.started == []


def test_a_video_in_another_language_goes_on(play):
    s = play(track_list=[{**SOUND, "lang": "fre"}])
    assert not s.mpv.paused and "another language" in notes(s)[-1] and s.started == []


def test_a_window_only_over_the_mpv_that_wants_it(play):
    """Several have the same socket if it is in mpv.conf."""
    s = play(pid=2)
    assert "belongs to another mpv" in s.wrong and s.started == []


def test_sound_from_a_file_beside_the_video(play, tmp_path):
    (tmp_path / "video.ja.flac").touch()
    s = play(track_list=[{**SOUND, "id": 2, "external": True, "external-filename": f"{tmp_path}/video.ja.flac"}])
    assert (s.listener.asked[0]["path"], s.listener.asked[0]["track"]) == (f"{tmp_path}/video.ja.flac", None)


# --- subtitles in the file ---
def test_subtitles_that_name_the_voices_need_no_listener(play):
    s = play({"text": subtitles("猫がいる。", voice=3)})
    assert not s.listener and s.lines[0]["voice"] == 3


def test_for_other_subtitles_only_the_voices_are_heard(play):
    s = play({"text": subtitles("猫がいる。", "犬もいる。")})
    assert s.listener.asked[0]["lines"] == [[2.0, 3.5], [4.0, 5.5]]
    s.listener.says("voices", voices=[1, None])
    assert [x["voice"] for x in s.lines] == [1, None]


def test_the_delay_of_subtitles(play):
    s = play({"text": subtitles("猫がいる。"), "en": subtitles("There is a cat.", lang="en")})
    s.mpv.set("sub-delay", 1.5)
    settle()
    assert (s.lines[0]["start"], s.lines[0]["end"], s.english[0][:2]) == (3.5, 5.0, (3.5, 5.0))
    first = s.listener
    s.moved_by(s.video)  # what the timer does a moment later
    assert first.closed and s.listener.asked[0]["lines"] == [[3.5, 5.0]]


# --- the listener ---
def test_after_a_jump_the_listener_goes_there(play):
    s = ready(play, line(1, 3))
    s.mpv.set("time-pos", 95.0)
    settle()
    assert s.listener.asked[-1] == {"op": "at", "time": 95.0} and notes(s)[-1] == "Listening …"


def test_a_jump_to_before_the_sound_that_was_read(play):
    s = play(path="https://example.com/x", demuxer_via_network=True, duration=5000.0, time_pos=900.0)
    hears(s, line(901, 903), until=920, begin=870)
    first = s.listener
    s.mpv.set("time-pos", 100.0)
    settle()
    assert first.closed and (s.listener.asked[0]["time"], s.listener.asked[0]["known"]) == (100.0, []) and s.lines == []


def test_the_next_video_gets_nothing_from_the_last_one(play):
    s = play()
    last, number = s.listener, s.video
    s.mpv.properties |= {"path": "/x/next.mkv", "media-title": "next"}
    s.mpv.tell(event="file-loaded")
    settle(lambda: s.listener and s.listener is not last)
    assert last.closed and s.listener.asked[0]["path"] == "/x/next.mkv"
    last.says("lines", lines=[line(1, 3)], ranges=[[0, 20]])
    s.opened(number, None, {**s.mpv.properties, "path": "/x/last.mkv"})  # mpv has answered late
    assert s.lines == [] and s.path == "/x/next.mkv"


def test_nobody_listens_to_a_video_that_has_ended(play):
    s = play()
    listener = s.listener
    s.mpv.tell(event="end-file")
    assert not s.mpv.paused and listener.closed  # which frees the graphics card


@pytest.mark.parametrize("status, crashed", [(0, False), (3, False), (1, True)])  # 3: it has said why
def test_the_end_of_the_listener(play, status, crashed):
    s = play()
    s.listener.ends(status)
    assert any("ended unexpectedly" in x for x in notes(s)) == crashed and s.mpv.paused != crashed


def test_why_nothing_is_heard_is_told_again_when_the_video_is_paused(play):
    s = play()
    s.listener.says("note", message="No memory", error=True)
    assert not s.mpv.paused  # it does not wait for what will not come
    s.note()
    s.mpv.set("pause", True)
    assert notes(s)[-1].startswith("No memory")


# --- live streams ---
LIVE = {"path": "https://example.com/live", "duration": None, "demuxer_via_network": True}


def test_mpv_passes_a_live_stream_on(play, tmp_path):
    s = play(**LIVE, time_pos=50.0)
    fifo = s.listener.asked[0]["live"]
    s.mpv.properties |= {"ab-loop-a": 31.5, "ab-loop-b": "no"}
    s.listener.says("ready")
    assert ("dump-cache", 30.0, "no", fifo) in s.mpv.commands and s.listener.of("begins")
    s.quit()
    assert ("dump-cache", 0, "no", "") in s.mpv.commands and not list(tmp_path.glob("*.nut"))


def test_a_live_stream_that_mpv_cannot_pass_on(play):
    s = play(**LIVE)
    s.listener.says("ready")
    s.mpv.fails["dump-cache"]("error running command")
    assert not s.mpv.paused and "cannot pass on" in notes(s)[-1] and not s.listener


def test_a_live_stream_is_opened_again_only_once(play):
    s = play(**LIVE, track_list=[{**SOUND, "demux-samplerate": None}])
    assert ("change-list", "script-opts", "append", "ytdl_hook-all_formats=no") in s.mpv.commands
    s.mpv.tell(event="file-loaded")
    settle(lambda: s.listener)
    assert s.mpv.commands.count(("playlist-play-index", "current")) == 1
    s.quit()  # and the option is as it was
    assert s.mpv.commands[-1] == ("change-list", "script-opts", "remove", "ytdl_hook-all_formats")


def test_the_formats_that_the_user_has_chosen_return(play):
    options = {"ytdl_hook-all_formats": "yes"}
    s = play(**LIVE, track_list=[{**SOUND, "demux-samplerate": None}], script_opts=options)
    s.quit()
    assert s.mpv.commands[-1] == ("change-list", "script-opts", "append", "ytdl_hook-all_formats=yes")


# --- the end ---
def test_the_video_does_not_stay_held_at_the_end(play):
    s = play()
    s.quit()
    assert not s.mpv.paused and len(s.started) == 2 and all(p.closed for p in s.started)
    s = ready(play, line(1, 3))
    s.on_motion()
    s.rests()
    assert s.mpv.paused
    worker = s.worker
    s.quit()
    assert not s.mpv.paused and worker.closed


# --- the mouse ---
def rests(s):
    s.on_motion()
    s.rests()  # what the timers do a moment later


def leaves(s):
    s.on_leave()
    s.left()


def test_the_mouse_on_the_text_holds_the_video(play):
    s = ready(play, line(1, 3))
    rests(s)
    assert s.mpv.paused
    leaves(s)
    assert not s.mpv.paused


def test_the_mouse_does_not_start_a_video_that_the_user_has_paused(play):
    s = ready(play, line(1, 3))
    s.mpv.set("pause", True)
    settle()
    rests(s)
    leaves(s)
    assert s.mpv.paused
    s.mpv.set("pause", False)
    settle()
    rests(s)
    for paused in False, True:  # by a key, while the mouse is there
        s.mpv.set("pause", paused)
        settle()
    leaves(s)
    assert s.mpv.paused


def test_after_a_click_the_video_waits(play, monkeypatch):
    s = ready(play, line(1, 3))
    looked_up = []
    monkeypatch.setattr(desktop, "look_up", lambda *x: looked_up.append(x))
    rests(s)
    click = json.dumps({"op": "lookup", "lang": "ja", "key": "click", "word": "猫"})
    value = types.SimpleNamespace(to_string=lambda: click)
    s.on_page(None, types.SimpleNamespace(get_js_value=lambda: value))
    leaves(s)
    assert looked_up == [("ja", "click", "猫")] and s.mpv.paused


# --- what is on the screen ---
def test_a_line_stays_for_a_moment_after_its_last_word(play):
    s = ready(play, line(1, 3))
    for t, there in (0.5, False), (2.0, True), (4.0, True), (4.5, False):
        s.mpv.set("time-pos", t)
        assert [x["text"] for x in shown(s)] == ["猫がいる。"] * there, t


def test_english_subtitles_for_what_was_not_recognised(play):
    s = play({"en": ("en", [(5.0, 6.0, "Yes.", None), (30.0, 31.0, "No.", None)], {})})
    hears(s, line(1, 3), until=20)
    s.mpv.set("time-pos", 5.5)
    assert [(x["text"], x["english"]) for x in shown(s)] == [("(not recognised)", "Yes.")]
    s.mpv.set("time-pos", 30.5)  # nobody has listened there yet
    assert shown(s) == []


def test_a_line_that_was_explained_costs_the_language_model_nothing_more(play):
    s = ready(play, line(1, 3))
    s.mpv.set("time-pos", 2.0)
    settle()
    s.mpv.set("pause", True)
    settle()
    assert s.worker.of("explain")[0]["text"] == "猫がいる。"
    s.mpv.set("pause", False)
    settle()
    assert s.worker.asked[-1]["op"] == "stop" and s.pages[-1]["event"] != "details"


# --- keys ---
def press(s, name):
    s.mpv.tell(event="client-message", args=["yomyomi", name])
    settle()


def test_the_keys_for_the_lines_before_and_after(play):
    s = ready(play, line(1, 3, "一"), line(4, 6, "二"), line(7, 8, "三"))
    for name, start in ("before", 0.85), ("after", 6.85), ("again", 3.85):
        s.mpv.set("time-pos", 5.5)
        press(s, name)
        assert s.mpv.commands[-1] == ("seek", start, "absolute+exact")
    s.mpv.set("pause", True)
    settle()
    assert s.worker.of("explain")[-1]["text"] == "二"
    press(s, "after")  # the text does not wait for the picture
    assert ("seek", 7, "absolute+exact") in s.mpv.commands and s.worker.of("explain")[-1]["text"] == "三"


def test_a_line_is_explained_only_once(play):
    s = ready(play, line(1, 3))
    s.mpv.set("time-pos", 2.0)
    s.mpv.set("pause", True)
    settle()
    for delta, state in ("A cat ", "text"), ("is there.", "text"), ("", "done"):
        s.worker.says("llm", id=s.chosen, model="Gemma", delta=delta, state=state)
    s.mpv.set("pause", False)
    s.mpv.set("pause", True)
    settle()
    assert len(s.worker.of("explain")) == 1
    assert [d["delta"] for d in s.pages if d["event"] == "llm"][-2:] == ["A cat is there.", ""]


def test_a_translation_that_is_hidden_is_not_made(play):
    s = play()
    press(s, "translation")
    hears(s, line(1, 3))
    analyses(s)
    assert not s.mpv.paused and s.worker.of("translate") == [] and s.pages[-1].get("translation") != "shown"
    press(s, "translation")
    assert len(s.worker.of("translate")) == 1


def test_the_key_for_the_line_before_the_one_that_has_just_begun(play):
    s = ready(play, line(1, 3), line(4, 6), line(6.1, 8))
    s.mpv.set("time-pos", 6.5)
    press(s, "again")
    assert s.mpv.commands[-1] == ("seek", 3.85, "absolute+exact")
    s.mpv.set("time-pos", 7.5)
    press(s, "again")
    assert s.mpv.commands[-1][:2] == ("seek", pytest.approx(5.95))


@pytest.mark.skipif(len(strip.LANGUAGES) < 2, reason="needs both languages")
def test_the_other_language_and_back(play):
    s = ready(play, line(1, 3))
    press(s, "language")
    settle(lambda: s.source)
    assert (s.lang, s.lines, s.listener.asked[0]["lang"]) == ("he", [], "he")
    press(s, "language")
    settle(lambda: s.source)
    assert s.lang == "ja" and [x["text"] for x in s.lines] == ["猫がいる。"]
    assert s.listener.asked[0]["known"] == [[0, 90]]  # nothing is heard twice


# --- the worker ---
def test_no_more_than_four_lines_are_analysed_at_once(play):
    s = play()
    hears(s, *(line(i, i + 1) for i in range(1, 9)))
    assert len(s.worker.of("annotate")) == 4
    analyses(s)
    assert len(s.worker.of("annotate")) == 8


def test_a_worker_that_crashes_is_started_again_but_not_for_ever(play):
    s = play()
    hears(s, line(1, 3), until=20)
    for _ in range(9):
        if s.worker:
            s.worker.ends(1)
    assert len([p for p in s.started if not p.listens]) == 5 and not s.mpv.paused
    assert "ended unexpectedly" in notes(s)[-1]


def test_what_went_wrong_with_the_translation_is_told_until_it_works(play):
    s = play()
    hears(s, line(1, 3))
    analyses(s)
    translates(s, "", error="Ollama does not answer")
    assert notes(s)[-1] == "Ollama does not answer" and not s.mpv.paused
    s.prepare()
    translates(s, "There is a cat.")
    assert notes(s)[-1] == ""


# --- lyrics ---
SONG = {"title": "雨の歌", "artist": "山田花子", "seconds": 90, "lang": "ja", "english": []}
SONG["lines"] = [(1.0, 3.0, "雨が降る夜に"), (3.0, 5.0, "傘を持って")]


@pytest.fixture
def sing(play, monkeypatch, tmp_path):
    """Plays a song and presses the key for its lyrics; `asked`: what lrclib.net was asked for."""

    def go(found=(SONG,), **properties):
        (tmp_path / "song.flac").touch()
        s = play(**{"path": str(tmp_path / "song.flac"), "metadata": {"TITLE": "雨の歌"}, **properties})
        hears(s, until=20)
        s.asked = []
        monkeypatch.setattr(strip, "search", lambda *question: s.asked.append(question) or list(found))
        press(s, "lyrics")
        settle(lambda: s.songs is None or s.songs)
        return s

    return go


def test_lyrics_that_fit_are_shown_and_kept_beside_the_song(sing, tmp_path):
    s = sing()
    assert s.listener.asked[0]["lyrics"] == [SONG["lines"]] and "Comparing the lyrics" in notes(s)[-1]
    next(p for p in s.started if p.listens).ends()  # the one from before is only now gone
    s.listener.says("lyrics", which=0, move=0.5)
    assert [(x["start"], x["text"]) for x in s.lines] == [(1.5, "雨が降る夜に"), (3.5, "傘を持って")]
    assert "[00:01.50]雨が降る夜に" in (tmp_path / "song.lrc").read_text(encoding="utf-8") and notes(s)[-1] == ""


def test_lyrics_that_cannot_be_saved_are_there_again_the_next_time(sing, tmp_path):
    (tmp_path / "song.lrc").write_text("[00:01.00]mine", encoding="utf-8")
    s = sing()
    s.listener.says("lyrics", which=0, move=0)
    assert "are not saved" in notes(s)[-1] and (tmp_path / "song.lrc").read_text(encoding="utf-8") == "[00:01.00]mine"
    number = s.video
    s.mpv.tell(event="file-loaded")
    settle(lambda: s.video > number and s.source)
    assert [x["text"] for x in s.lines] == ["雨が降る夜に", "傘を持って"]


def test_after_lyrics_that_do_not_fit_the_listener_goes_on_where_it_was(sing):
    s = sing()
    s.listener.says("lyrics", which=None, move=0)
    assert "do not fit" in notes(s)[-1]
    assert s.listener.asked[0]["known"] == [[0, 20]] and "lyrics" not in s.listener.asked[0]


def test_lyrics_for_the_last_song_are_not_taken_for_the_next_one(sing):
    s = sing()
    before = s.listener
    s.compare_lyrics(s.video - 1, [SONG], "")
    assert s.listener is before
    s = sing(found=())
    assert "has no timed lyrics" in notes(s)[-1] and s.songs is None


def test_lyrics_are_looked_for_once_and_only_for_songs(sing):
    s = sing()
    press(s, "lyrics")
    assert len(s.asked) == 1
    s = sing(duration=5000.0)
    assert s.asked == [] and "a single song" in notes(s)[-1]


def test_an_address_is_not_sent_to_the_service_for_lyrics(sing):
    """It may contain a password or a key."""
    address = {"path": "https://example.com/a.mp3?key=secret", "media_title": "a.mp3?key=secret"}
    s = sing(**address, filename="a.mp3?key=secret", demuxer_via_network=True)
    assert s.asked == [("雨の歌", "", "", "", 100.0)]


# --- mpv's socket ---
def test_the_answers_of_mpv_arrive_in_their_place(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # the whole path may be too long for a socket
    server = socket.socket(socket.AF_UNIX)
    server.bind("mpv")
    server.listen()
    got = []
    mpv = strip.Mpv("mpv", lambda d: got.append(d["event"]), lambda: got.append("end"))
    mpv.ask(("pause", "path"), got.append)
    mpv("dump-cache", then=lambda _: got.append("done"), fails=got.append)
    connection, _ = server.accept()
    asked = [json.loads(x) for x in connection.recv(10000).splitlines()]
    assert [x["command"][0] for x in asked] == ["get_property", "get_property", "dump-cache"]
    first, second, third = (x["request_id"] for x in asked)
    for answer in (
        {"request_id": second, "error": "success", "data": "/x"},
        {"event": "seek"},
        {"request_id": first, "error": "success", "data": True},
        {"request_id": third, "error": "invalid parameter"},
    ):
        connection.sendall(json.dumps(answer).encode() + b"\n")
    connection.close()
    settle(lambda: "end" in got)
    assert got == ["seek", {"path": "/x", "pause": True}, "invalid parameter", "end"]
    mpv("get_property", "pause")  # it has ended: nothing happens
    server.close()


def clicks(s, **message):
    """What the page sends."""
    value = types.SimpleNamespace(to_string=lambda: json.dumps(message))
    s.on_page(None, types.SimpleNamespace(get_js_value=lambda: value))
    settle()


def test_what_the_page_asks_for(play):
    s = ready(play, line(1, 4), line(3, 6, "犬もいる。"))
    placed = []
    s.place = lambda: placed.append(s.boxes)
    clicks(s, op="fit", boxes=[[1, 2, 3, 4]])
    assert placed == [[[1, 2, 3, 4]]]
    s.mpv.set("time-pos", 4.1)
    s.mpv.set("pause", True)
    settle()
    first, second = (x["id"] for x in s.lines)
    assert s.chosen == second
    clicks(s, op="line", id=first)
    assert s.chosen == first and s.worker.of("explain")[-1]["text"] == "猫がいる。"
    clicks(s, op="speak", text="猫", lang="ja", part=None)
    assert s.worker.of("speak")[-1] == {
        "op": "speak",
        "lang": "ja",
        "id": first,
        "voice": desktop.voice(),
        "text": "猫",
        "part": None,
    }
    clicks(s, op="hush")
    assert s.worker.of("hush")
    clicks(s, op="under", id=first)
    assert s.under == first


def test_a_dictionary_that_is_not_there_is_told(play, monkeypatch):
    s = ready(play, line(1, 3))
    monkeypatch.setattr(desktop, "look_up", lambda *_: "goldendict does not start")
    clicks(s, op="lookup", lang="ja", key="click", word="猫")
    assert notes(s)[-1] == "goldendict does not start"


def test_the_line_under_the_mouse_is_the_one_that_is_meant(play):
    s = ready(play, line(1, 3), line(2.5, 5, "犬もいる。"))
    s.mpv.set("time-pos", 2.7)
    settle()
    clicks(s, op="under", id=s.lines[0]["id"])
    rests(s)
    settle()
    assert s.chosen == s.lines[0]["id"]


def test_subtitles_that_cannot_be_read_are_left_out(play, monkeypatch):
    def broken(*_):
        raise ValueError("odd")

    s = play()
    monkeypatch.setattr(strip, "read_subtitles", broken)
    s.open()
    settle(lambda: any("odd" in n for n in notes(s)))
    with open(strip.LOG, encoding="utf-8") as f:
        assert "subtitles: ValueError at" in f.read()


def test_what_the_worker_says_to_a_line(play):
    s = ready(play, line(1, 3))
    s.mpv.set("time-pos", 1.5)
    s.mpv.set("pause", True)
    settle()
    s.worker.says("llm", id=s.chosen, state="text", delta="cat")
    assert s.pages[-1]["delta"] == "cat" and s.lines[0]["notes"][-1]["delta"] == "cat"
    s.worker.says("speech", id=s.chosen, state="playing")
    assert s.pages[-1]["state"] == "playing"


def test_the_text_goes_above_subtitles_in_the_picture(play):
    shape = {"h": 1000, "mt": 100, "mb": 100}
    s = play(**{"osd-dimensions": shape})
    s.listener.says("picture", top=0.75)
    hears(s, line(1, 3), line(4, 6))
    settle()
    assert "Reading the subtitles in the picture …" in notes(s)
    assert s.mpv.properties["sub-pos"] == pytest.approx(100 * (0.7 - 0.01) / 0.925, abs=0.1)
    s.mpv.set("sub-pos", 90)
    s.mpv.properties["user-data/yomyomi/chosen"] = True  # by the user
    s.mpv.set("osd-dimensions", {**shape, "h": 900})
    settle()
    assert s.mpv.properties["sub-pos"] == 90


def test_an_error_goes_after_a_while(play, monkeypatch):
    s, timers = play(), []
    monkeypatch.setattr(GLib, "timeout_add_seconds", lambda _, then: timers.append(then) or 1)
    monkeypatch.setattr(GLib, "source_remove", lambda _: None)
    s.note("wrong", True)
    timers[-1]()
    assert notes(s)[-1] == ""


def test_lyrics_that_cannot_be_looked_for_or_kept(sing, monkeypatch, tmp_path):
    def offline(*_):
        raise OSError("no network")

    s = sing()
    monkeypatch.setattr(strip, "search", offline)
    s.taken = {}
    s.songs = None
    press(s, "lyrics")
    settle(lambda: any("no network" in n for n in notes(s)))

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(strip, "write_lrc", full)
    s = sing()
    s.listener.says("lyrics", which=0, move=0.0)
    assert "The lyrics cannot be saved: No space left on device" in notes(s)
