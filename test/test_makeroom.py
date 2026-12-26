"""share/yomyomi/makeroom.py: when the language models leave the graphics card, and when not."""

import subprocess
import sys

import makeroom
import pytest
from makeroom import GB, Models, Others, watch
from yomi import desktop

COMMANDS = {
    1: b"/usr/lib/ollama/llama-server\0--model\0x",
    2: b"/usr/bin/game\0--fullscreen",
    3: b"/x/venv/bin/python\0-I\0/x/yomyomi/listener.py",
    4: b"mpv\0film.mkv",
    5: b"/usr/bin/empty\0",
}


@pytest.fixture(autouse=True)
def commands(monkeypatch):
    monkeypatch.setattr(makeroom, "command", lambda pid: COMMANDS.get(pid, b""))


def need(free, processes):
    return Others([(free * GB, {pid: int(used * GB) for pid, used in processes.items()})]).in_need(0)


@pytest.mark.parametrize(
    "free, processes, program",
    [
        (1, {1: 9, 2: 6}, "game"),
        (3, {1: 9, 2: 4}, None),  # there is enough
        (1, {1: 9, 3: 6}, None),  # the speech recognition
        (1, {1: 9, 4: 6}, None),  # the video
        (1, {1: 9, 2: 0.1}, None),  # a window
        (1, {2: 15}, None),  # Ollama is on another card, or on the processor
        (1, {1: 9, 5: 1, 2: 5}, "game"),  # the largest one
        (1, {1: 9, 6: 5}, "6"),  # it has just ended, or belongs to somebody else
    ],
)
def test_who_needs_the_memory(free, processes, program):
    assert need(free, processes) == program


def test_fast_growth_counts_before_the_card_is_full():
    cards = [(6 * GB, {1: 9 * GB, 2: 1 * GB})]
    others = Others(cards)
    assert others.in_need(0) is None  # it may have been there for hours
    cards[0] = (5.9 * GB, {1: 9 * GB, 2: 1.1 * GB})
    assert others.in_need(1) is None
    cards[0] = (4.9 * GB, {1: 9 * GB, 2: 2.1 * GB})
    assert others.in_need(1.25) == "game"  # 4 GB a second


class Time:
    def __init__(self):
        self.now, self.events = 0, {}

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        for at in [at for at in self.events if at <= self.now]:
            self.events.pop(at)()


@pytest.fixture
def ollama(server, monkeypatch):
    """With two of yomyomi's models and one that is not."""
    monkeypatch.setattr(makeroom, "OLLAMA", server.address)
    monkeypatch.setattr(Models, "names", {"large", "small"})
    server.loaded = {"large": 8, "small": 1, "somebody's": 9}
    server.until = dict.fromkeys(server.loaded, "12:00")
    server.unloaded = []

    def reply(what, data):
        if what == "ps":
            found = [{"name": n, "size_vram": x, "expires_at": server.until[n]} for n, x in server.loaded.items()]
            return 200, {"models": found}
        assert data["keep_alive"] == 0
        server.unloaded.append(data["model"])
        del server.loaded[data["model"]]
        return 200, {}

    server.reply = reply
    return server


def run(ollama, needs, **events):
    time = Time()
    time.events = {float(at[1:]): do for at, do in events.items()}

    class Card:
        def in_need(self, now):
            return "game" if needs(now) else None

    watch(Card(), Models(), time.clock, time.sleep)
    return time.now


def test_the_largest_model_goes_first_and_only_as_long_as_there_is_need(ollama):
    ended = run(ollama, lambda now: "large" in ollama.loaded and now > 60, _100=ollama.loaded.clear)
    assert ollama.unloaded == ["large"] and "small" not in ollama.loaded
    assert 100 + makeroom.GONE <= ended < 110 + makeroom.GONE  # it ends some time after the last model


def test_all_of_yomyomis_go_if_it_is_not_enough_but_nobody_elses(ollama):
    run(ollama, lambda now: True)
    assert ollama.unloaded == ["large", "small"] and list(ollama.loaded) == ["somebody's"]


def test_a_model_in_use_stays(ollama):
    """Each answer moves the time at which Ollama would unload it."""
    unloaded_at = []
    answers = {
        f"_{at}": lambda at=at: ollama.until.update(large=f"12:{at}", small=f"12:{at}") for at in range(10, 60, 10)
    }
    run(ollama, lambda now: ollama.unloaded or unloaded_at.append(now) or True, **answers)
    assert 50 + makeroom.IDLE <= unloaded_at[-1] <= 50 + makeroom.IDLE + 2 * makeroom.ASK


def test_it_ends_without_ollama(monkeypatch):
    monkeypatch.setattr(makeroom, "OLLAMA", "http://127.0.0.1:1")
    time = Time()
    watch(Others([]), Models(), time.clock, time.sleep)
    assert time.now == makeroom.GONE


def test_the_names_are_those_of_the_settings():
    assert {"gemma4:12b-it-qat-drafted", "jasmine-yomi:0.8b"} <= Models.names


def test_no_card_no_work():
    """With a library that is not NVIDIA's."""
    code = "import ctypes, runpy, sys; ctypes.CDLL = lambda _: (_ for _ in ()).throw(OSError('none')); "
    code += f"runpy.run_path({makeroom.__file__!r}, run_name='__main__')"
    ended = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert ended.stdout == "nothing to do: none\n"


def test_it_is_started_with_a_model_but_not_for_each_question(programs, monkeypatch):
    programs.put("systemd-run")
    monkeypatch.setattr(desktop, "_watched", float("-inf"))
    started = []
    real = subprocess.Popen
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda *a, **k: started.append(real(*a, **k)))
    desktop.make_room()
    desktop.make_room()
    (one,) = started
    one.wait(10)
    (call,) = programs.calls("systemd-run")
    assert "--unit=yomyomi-makeroom" in call and call.endswith("/makeroom.py")
