"""The listener with models that are none: what it does with its pieces, and when the graphics memory runs out."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import types
from concurrent.futures import Future
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("budoux")
from conftest import SHARE, load


class OutOfMemory(RuntimeError):
    pass


class Voices:
    end = 60.0

    def follow(self, *_, **__):
        pass

    def speech(self, a, b):
        return max(0, min(b, 60) - a)

    def part(self, a, b):
        return np.ones((1, 8)) * [1, 0, 0, 0, 0, 0, 0, 0]

    def pause(self, a, b):
        return (a + b) / 2, 1.0

    def spoken(self, a, b):
        return a, b


class Sound:
    begin, end, ended = 0, 60.0, True

    def __call__(self, a, b):
        return np.zeros(10)


@pytest.fixture
def listen(monkeypatch):
    """Runs the listener; returns the numbers of pieces heard at once, and the events."""

    def run(picture=None, fails=()):
        calls, events = [], []

        def ear(_):
            def hear(sounds):
                calls.append(len(sounds))
                if len(calls) in fails:
                    raise OutOfMemory
                return [[] for _ in sounds]

            return hear

        monkeypatch.setitem(
            sys.modules,
            "yomi.ears",
            types.SimpleNamespace(
                RATE=16000,
                OutOfMemory=OutOfMemory,
                Voices=Voices,
                ear=ear,
                foreign=lambda *_: False,
                language=lambda _: "ja",
                make_room=lambda: None,
            ),
        )
        module = load(SHARE / "listener.py")
        monkeypatch.setattr(module, "emit", lambda _, event, **data: events.append((event, data)))
        monkeypatch.setattr(module, "Sound", types.SimpleNamespace(of_video=lambda *_: Sound()))
        listener = module.Listener(
            {
                "path": "/x.mkv",
                "video": "/x.mkv",
                "track": 1,
                "track_lang": None,
                "lang": "ja",
                "time": 0,
                "live": None,
                "known": [],
                "lines": None,
            }
        )
        listener.picture, listener.batch = picture, 2
        listener.run()
        return calls, events

    return run


class Picture:
    highest = 0.8

    def read(self, a, b):
        return [x for x in ((2, 5, "最初の字幕"), (31, 34, "次の字幕")) if x[0] < b and x[1] > a]


def texts(events):
    return [line["text"] for event, data in events if event == "lines" for line in data["lines"]]


def test_all_is_heard(listen):
    _, events = listen()
    assert events[-1][0] == "until" and events[-1][1]["end"] and events[-1][1]["ranges"] == [[0, 60.0]]


@pytest.mark.parametrize("fails", [(), (1,)])
def test_subtitles_in_the_picture_come_once_whatever_happens(listen, fails):
    _, events = listen(Picture(), fails)
    assert texts(events) == ["最初の字幕", "次の字幕"]


def test_fewer_pieces_when_the_memory_runs_out(listen):
    calls, events = listen(fails=(1,))
    assert calls[1] < calls[0] and events[-1][1]["end"]


def test_the_end_when_it_runs_out_with_one_piece(listen):
    with pytest.raises(OutOfMemory):
        listen(fails=range(1, 20))


# --- one step at a time ---
class Part(Sound):
    """Sound that is only its times: the stand-in for the speech recognition then knows what to say."""

    def __init__(self, end, ended):
        self.end, self.ended = end, ended

    def __call__(self, a, b):
        return a, b


@pytest.fixture
def make(monkeypatch):
    """A Listener for `end` seconds of sound, all of them with speech, that hears what said(start, end) gives:
    [(start, end, text), ...]. It notes the parts that were listened to in `heard`, and what it tells in `events`."""

    def go(end=60.0, ended=True, said=lambda a, b: (), fails=(), picture=None, foreign=False, finding=None, **request):
        heard, events, room = [], [], []

        def ear(_):
            def hear(parts):
                heard.append(parts)
                if len(heard) in fails:
                    raise OutOfMemory
                return [[(x - a, y - a, text) for x, y, text in said(a, b) if a <= x < b] for a, b in parts]

            return hear

        ears = types.SimpleNamespace(RATE=16000, OutOfMemory=OutOfMemory, Voices=Voices, ear=ear)
        ears.foreign, ears.language, ears.make_room = lambda *_: foreign, lambda _: "ja", lambda: room.append(1)
        monkeypatch.setitem(sys.modules, "yomi.ears", ears)
        module = load(SHARE / "listener.py")
        monkeypatch.setattr(module, "emit", lambda _, event, **data: events.append((event, data)))
        monkeypatch.setattr(module, "onnx_threads", lambda: None)
        sound = Part(end, ended)
        monkeypatch.setattr(module.Sound, "of_video", lambda *_: sound)
        monkeypatch.setattr(module.Sound, "of_stream", lambda *_: sound)
        usual = {"path": "/x.mkv", "track": 1, "track_lang": None, "lang": "ja", "time": 0, "live": None}
        listener = module.Listener({**usual, "known": [], "lines": None, **request}, finding)
        listener.voices.end = end
        listener.voices.speech = lambda a, b: max(0, min(b, end) - a)
        listener.picture = picture
        listener.heard, listener.events, listener.room, listener.module = heard, events, room, module
        return listener

    return go


def of(events, name):
    return [data for event, data in events if event == name]


def ends(listener):
    """Runs it to its end, which has to come within some seconds."""
    done = Future()

    def run():
        try:
            done.set_result(listener.run())
        except Exception as e:
            done.set_exception(e)

    threading.Thread(target=run, daemon=True).start()
    return done.result(5) is None


def test_what_the_picture_shows_is_heard_first(make):
    listener = make(end=600)
    listener.order("at", 300)
    first, second = listener.next_pieces(2)
    assert first[0] == 297 and second[0] == first[1]
    listener.known = [[297, 600]]
    assert listener.next_pieces(1)[0][0] == 0  # what comes before it is the last
    listener.known = [[0, 600]]
    assert listener.next_pieces(1) == []


@pytest.mark.parametrize("length, piece", [(0.1, None), (1.0, [0, 17.0])])
def test_a_sentence_that_goes_on_is_not_cut(make, length, piece):
    listener = make(end=21, ended=False)
    listener.voices.pause = lambda a, b: ((a + b) / 2, length)
    assert listener.next_piece([]) == piece


def test_a_live_stream_is_heard_from_where_it_begins(make):
    listener = make(live="/x.fifo", path="-")
    listener.sound.begin = None  # not known yet
    listener.order("begins", 5.0)
    assert ends(listener) and listener.events[0][0] == "ready"
    assert listener.events[-1][1]["begin"] == 5.0 and listener.events[-1][1]["ranges"] == [[5.0, 60.0]]


@pytest.mark.parametrize(
    "path, time, begin, track",
    [
        ("https://example.com/x", 900, 870, "--alang=jpn"),
        ("https://example.com/x", 500, 0, "--alang=jpn"),
        ("/x.mkv", 900, 0, "--aid=2"),  # a file is read fast enough
    ],
)
def test_from_where_the_sound_is_read(make, monkeypatch, path, time, begin, track):
    listener = make()
    monkeypatch.undo()
    listener.req = {"path": path, "track": 2, "track_lang": "jpn"}
    listener.stream = "://" in path
    asked = []
    monkeypatch.setattr(listener.module.Sound, "__init__", lambda _, command, begin: asked.append((command, begin)))
    listener.read_from(time)
    command, told = asked[0]
    assert told == begin and f"--start={begin}" in command and track in command and command[-1] == path


@pytest.mark.parametrize(
    "stream, new, time, due",
    [
        ({"live": "/x.fifo"}, 5, 0, True),
        ({"live": "/x.fifo"}, 3, 0, False),
        ({}, 70, 0, True),  # around the picture before all of a long film is read
        ({}, 70, 20, False),
        ({}, 70, None, False),  # nobody waits
    ],
)
def test_when_the_voices_are_told_apart(make, stream, new, time, due):
    listener = make(end=new, ended=False, time=time, **stream)
    followed = []
    listener.voices.end, listener.voices.follow = 0, lambda *_, **__: followed.append(1)
    listener.follow_sound()
    assert bool(followed) == due


def test_only_as_many_pieces_as_the_memory_has_room_for(make):
    listener = make(end=200, fails=(1,))
    listener.batch = 4
    listener.voices.speech = lambda a, b: 1  # so little that no words are missing
    assert ends(listener) and listener.room == [1]
    assert [len(parts) for parts in listener.heard] == [4, 2, 2, 2, 2, 2]


def test_a_sound_that_cannot_be_read_is_told(make):
    listener = make(end=0)
    assert ends(listener)
    assert of(listener.events, "note")[0]["error"] and of(listener.events, "until")[0]["end"]


# --- which language ---
def test_the_language_is_told_by_enough_speech(make):
    listener = make(end=2, ended=False, lang=None)
    assert not listener.find_language([[0, 2]]) and listener.events == []
    listener.voices.speech = lambda a, b: b - a
    listener.voices.end = 30
    assert listener.find_language([[0, 2]]) and listener.events == [("language", {"lang": "ja"})]


def test_a_live_stream_goes_on_while_nobody_speaks(make):
    listener = make(end=20, ended=False, lang=None, live="/x.fifo")
    listener.voices.speech = lambda a, b: 0
    assert listener.find_language([[0, 20]]) and listener.lang is None


def test_nobody_is_listened_to_where_nobody_speaks(make):
    listener = make()
    listener.voices.speech = lambda a, b: 0
    assert ends(listener) and listener.heard == [] and listener.events[-1][1]["ranges"] == [[0, 60.0]]


# --- words that are missing ---
def test_where_words_are_missing_it_listens_again(make):
    """As with several people who shout at once: nothing in the long piece, all in the short ones."""
    listener = make(said=lambda a, b: [] if b - a > 7 else [(a + 1, a + 4, f"{a:.0f}番の人")])
    assert [w[2] for w in listener.words([[0, 20]])[0]] == ["0番の人", "5番の人", "10番の人", "15番の人"]


def test_a_word_at_a_seam_does_not_come_twice(make):
    listener = make(said=lambda a, b: [(4.9, 5.4, "猫がいるよ")] if a < 4.9 else [(5.1, 5.4, "猫がいるよ")])
    assert [w[2] for w in listener.words([[0, 10]])[0]] == ["猫がいるよ"]


def test_what_was_heard_is_kept_if_there_is_no_memory_to_listen_again(make):
    listener = make(said=lambda a, b: [(1, 2, "猫")], fails=(2,))
    assert [w[2] for w in listener.words([[0, 20]])[0]] == ["猫"] and listener.room == [1]


# --- until where all is known ---
def test_until_where_the_lines_are_known(make):
    listener = make(end=600)
    listener.hear([[0, 20]])
    listener.hear([[20, 45]])
    assert [x["time"] for x in of(listener.events, "until")] == [20, 45]
    listener.order("at", 100)
    listener.hear([[297, 320]])  # the video has jumped meanwhile
    assert len(of(listener.events, "until")) == 2


# --- subtitles in the picture ---
class Subtitles:
    highest, lang = 0.8, "ja"

    def __init__(self, *lines):
        self.lines = lines

    def read(self, a, b):
        return [x for x in self.lines if x[0] < b and x[1] > a]


def test_the_sound_adds_only_what_no_subtitle_says(make):
    said = [(1, 2, "最初の字幕"), (4.6, 5, "あれ"), (5, 6, "次の字幕"), (8, 9, "猫だ。")]
    listener = make(20, said=lambda a, b: said, picture=Subtitles((0, 4.5, "最初の字幕"), (4.8, 6, "次の字幕")))
    listener.hear([[0, 20]])
    assert texts(listener.events) == ["最初の字幕", "次の字幕", "猫だ。"]
    assert listener.heard[0] == [(5, 20)]  # not the part that has a subtitle


def test_sound_in_another_language_adds_nothing_to_the_subtitles(make):
    listener = make(20, said=lambda a, b: [(8, 9, "猫だ。")], picture=Subtitles((0, 4, "字幕")), foreign=True)
    listener.hear([[0, 20]])
    assert texts(listener.events) == ["字幕"]


def result(value):
    finding = Future()
    finding.set_exception(value) if isinstance(value, Exception) else finding.set_result(value)
    return finding


def test_the_picture_tells_the_language(make):
    listener = make(lang=None, finding=result(Subtitles((0, 4, "字幕"))))
    assert ends(listener)
    assert of(listener.events, "language") == [{"lang": "ja"}] and of(listener.events, "picture") == [{"top": 0.8}]


def test_if_the_picture_cannot_be_read_there_is_still_the_sound(make):
    listener = make(said=lambda a, b: [(1, 2, "猫だ。")], finding=result(ValueError("no picture")))
    assert ends(listener) and texts(listener.events) == ["猫だ。"]


# --- lines and lyrics that are known ---
def test_the_voices_of_known_lines(make):
    listener = make(lines=[[1, 2], [5, 6]])
    listener.voices.end = 0
    listener.voices.follow = lambda *_, **__: setattr(listener.voices, "end", 60.0)
    assert ends(listener)
    assert listener.events == [("voices", {"voices": [0, 0]})] and listener.heard == []


SONG = [[10, 12, "雨が降る夜に"], [14, 16, "傘を持って行こう"], [18, 20, "歌を歌いながら"], [22, 24, "ラララ"]]


def test_the_lyrics_that_say_most_of_what_is_sung(make):
    sung = [(3, 5, "雨が降る夜に"), (7, 9, "傘を持って行こう"), (11, 13, "歌を歌いながら")]
    other = [[1, 2, "全く別の話をしている"]]
    listener = make(said=lambda a, b: sung, lyrics=[other, SONG[:2], SONG])
    assert ends(listener)
    told = of(listener.events, "lyrics")[0]
    assert told["which"] == 2 and abs(told["move"] + 7) < 0.5  # shortened ones fit too, but leave something out


def test_the_voices_belong_to_the_lyrics_where_they_are_sung(make):
    listener = make(said=lambda a, b: [(1, 3, "傘を持って行こう"), (5, 7, "歌を歌いながら")], lyrics=[SONG])
    listener.voices.part = lambda a, b: np.eye(8)[[2 if a < 4 else 3]]
    assert ends(listener)
    assert of(listener.events, "voices") == [{"voices": [2, 3, 3]}]  # the first line would end before the beginning


def test_lyrics_of_another_song(make):
    listener = make(said=lambda a, b: [(3, 5, "全く別の話をしている")], lyrics=[SONG])
    assert ends(listener) and listener.events == [("lyrics", {"which": None, "move": 0})]


# --- the program ---
EARS = """
import numpy as np
RATE = 16000
class OutOfMemory(RuntimeError):
    pass
class Voices:
    end = 0
    def follow(self, sound, whole=False):
        FOLLOW
        self.end = sound.end
    def speech(self, a, b):
        return b - a
    def part(self, a, b):
        return np.eye(8)[:1]
    def pause(self, a, b):
        return (a + b) / 2, 1.0
def ear(lang):
    return lambda sounds: [[(0, 1, "猫だ。")] for _ in sounds]
foreign = language = make_room = None
"""


@pytest.fixture
def program(tmp_path, programs):
    """listener.py as a program, with a stand-in for the models and one for mpv, which lives longer than its sound.
    `measured`: not where a thread ends it; coverage, which follows the others, crashes there in one run of fifty."""
    (tmp_path / "yomi").mkdir()
    for path in *(SHARE / "yomi").glob("*.py"), SHARE / "listener.py", SHARE / "versions.json":  # links, for coverage
        if path.name != "ears.py":
            (tmp_path / path.relative_to(SHARE)).symlink_to(path)
    started = []

    def start(sound="head -c 64000 /dev/zero; exec > /dev/null", follow="pass", measured=True):
        programs.put("mpv", f"echo $$ > '{tmp_path}/mpv'; {sound}; exec sleep 30")
        (tmp_path / "yomi/ears.py").write_text(EARS.replace("FOLLOW", follow), encoding="utf-8")
        process = subprocess.Popen(
            [sys.executable, "-B", tmp_path / "listener.py"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env={k: v for k, v in os.environ.items() if measured or not k.startswith("COVERAGE_")},
        )
        started.append(process)
        request = {"path": "/x.mkv", "video": None, "track": 1, "track_lang": None, "lang": "ja", "time": 0}
        print(
            json.dumps({"op": "open", **request, "live": None, "known": [], "lines": None}),
            file=process.stdin,
            flush=True,
        )
        return process

    yield start
    for process in started:
        with process:
            process.kill()


def pid_of_mpv(tmp_path):
    for _ in range(500):  # it may only be starting
        if (tmp_path / "mpv").exists() and (text := (tmp_path / "mpv").read_text()):
            return int(text)
        time.sleep(0.02)
    raise AssertionError("mpv was not started")


def is_gone(tmp_path):
    """Whether mpv has ended, or does so in a moment."""
    pid = pid_of_mpv(tmp_path)
    for _ in range(100):
        try:
            state = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rpartition(")")[2].split()[0]
        except FileNotFoundError, ProcessLookupError:
            return True
        if state == "Z":  # in a container nobody may take note of its end
            return True
        time.sleep(0.02)
    os.kill(pid, 9)
    return False


def test_the_program_ends_when_all_is_heard(program, tmp_path):
    process = program()
    events = [json.loads(x) for x in process.stdout]
    assert [x["event"] for x in events] == ["lines", "until", "until"] and events[0]["lines"][0]["text"] == "猫だ。"
    assert process.wait(5) == 0 and is_gone(tmp_path)


def test_the_program_ends_when_nobody_needs_it_any_more(program, tmp_path):
    process = program("exec sleep 30", measured=False)  # the sound of a long video
    pid_of_mpv(tmp_path)
    process.stdin.close()
    assert process.wait(5) == 0 and is_gone(tmp_path)


@pytest.mark.parametrize(
    "follow, says", [("raise OutOfMemory", "too little free memory"), ("raise ValueError('odd')", "ValueError: odd")]
)
def test_the_program_says_why_it_fails(program, tmp_path, follow, says):
    process = program(follow=follow)
    events = [json.loads(x) for x in process.stdout]
    assert events[-1]["event"] == "note" and events[-1]["error"] and says in events[-1]["message"]
    assert process.wait(5) == 3 and is_gone(tmp_path)  # 3: strip.py and prepare.py then say nothing more


# --- the sound itself ---
needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("mpv")), reason="no ffmpeg or mpv")


@pytest.fixture
def sounds(monkeypatch):
    """The class Sound; the listener needs a stand-in for the models to be loaded at all."""
    names = dict.fromkeys("OutOfMemory Voices ear foreign language make_room".split())
    monkeypatch.setitem(sys.modules, "yomi.ears", types.SimpleNamespace(RATE=16000, **names))
    return load(SHARE / "listener.py").Sound


def ended(sound):
    for _ in range(1000):
        if sound.ended:
            sound.process.wait()
            sound.process.stdout.close()
            return sound
        time.sleep(0.01)
    raise AssertionError("the sound does not end")


@needs_ffmpeg
def test_the_sound_of_a_video(tmp_path, sounds):
    video = tmp_path / "-a video.mkv"  # begins like an option
    tone = "sine=440:d=2:r=48000,volume=0.8,adelay=1000"  # a second of silence, then a tone
    quiet = "anullsrc=d=3:r=44100"
    sources = ["-f", "lavfi", "-i", quiet, "-f", "lavfi", "-i", tone]
    subprocess.run(["ffmpeg", "-v", "error", *sources, "-map", "0", "-map", "1", video], check=True)
    sound = ended(sounds.of_video(str(video), 2, None, 0))
    assert sound.end == pytest.approx(3, abs=0.1)
    assert abs(sound(0, 0.9)).max() < 0.01 < 0.05 < abs(sound(1.2, 2.8)).max() <= 1
    assert len(sound(2.5, 100)) == pytest.approx(0.5 * 16000, abs=1600)
    later = ended(sounds.of_video(str(video), 2, None, 2))
    assert (later.begin, later.end) == (2, pytest.approx(3, abs=0.1)) and len(later(0, 2.5)) == 8000


@needs_ffmpeg
def test_the_sound_of_a_live_stream(tmp_path, sounds):
    fifo = tmp_path / "stream.nut"
    os.mkfifo(fifo)
    sound = sounds.of_stream(str(fifo))
    tone = ["-f", "lavfi", "-i", "sine=440:d=1"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *tone, "-c:a", "pcm_s16le", "-f", "nut", fifo], check=True)
    assert ended(sound).end == pytest.approx(1, abs=0.1) and abs(sound(0.2, 0.8)).max() > 0.05
