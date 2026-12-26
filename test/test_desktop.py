import json
import re

import pytest
from conftest import SHARE
from yomi import desktop


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop, "STATE", str(tmp_path))
    return tmp_path


def test_choices_are_remembered():
    assert (desktop.voice(), desktop.translation(), desktop.direction(), desktop.size()) == ("female", "shown", None, 1)
    desktop.voice("male"), desktop.direction("v"), desktop.size("1.25")
    assert (desktop.voice(), desktop.direction(), desktop.size()) == ("male", "v", 1.25)
    assert desktop.direction("auto") is None


def test_unknown_values_are_not_taken(state):
    (state / "voice").write_text("loud\n")
    (state / "model-he").write_text("one that is gone\n")
    assert desktop.voice() == "female" and desktop.model("he") == next(iter(desktop.LLM["he"]))


def test_the_models_that_are_installed(server, monkeypatch):
    models = {"A": ("one", False), "B": ("two:4b", True), "C": ("hf.co/x/Three:Q4", True), "D": ("four", False)}
    monkeypatch.setattr(desktop, "LLM", {"ja": {"D": models["D"]}, "he": models})
    monkeypatch.setattr(desktop, "OLLAMA", server.address)
    there = [{"name": name} for name in ("one:latest", "two:4b", "hf.co/x/three:q4", "four:1b")]
    server.reply = lambda what, data: (200, {"models": there})
    assert desktop.installed() == {"ja": [], "he": ["A", "B", "C"]}
    server.reply = lambda what, data: (500, {"error": "no"})
    assert desktop.installed() is None
    monkeypatch.setattr(desktop, "OLLAMA", "http://127.0.0.1:1")
    assert desktop.installed() is None


def test_updates(state):
    assert desktop.updates() == 0
    (state / "updates.json").write_text("{")
    assert desktop.updates() == 0
    (state / "updates.json").write_text('{"updates": [1, 2]}')
    assert desktop.updates() == 2


@pytest.mark.parametrize("name", ["page.html", "strip.html"])
def test_pages_are_filled(name):
    html = desktop.page((SHARE / name).read_text(encoding="utf-8"))
    assert not re.findall("@[A-Z]+@", html)


def test_the_page_gets_no_commands():
    assert json.loads(desktop.page("@LOOKUP@")) == {"ja": {"click": "GoldenDict"}, "he": {"click": "GoldenDict"}}


def test_look_up(monkeypatch):
    started = []
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda command, **_: started.append(command))
    monkeypatch.setitem(
        desktop.LOOKUP["ja"], "shift", {"name": "Jisho", "run": ["xdg-open", "https://jisho.org/search/{word}"]}
    )
    assert desktop.look_up("ja", "click", "a b;$(c)") is None and desktop.look_up("ja", "shift", "日 本&x") is None
    assert started == [
        ["goldendict", "-s", "a b;$(c)"],
        ["xdg-open", "https://jisho.org/search/%E6%97%A5%20%E6%9C%AC%26x"],
    ]


def test_look_up_from_a_video_in_gnome(monkeypatch):
    """yomyomi itself runs in X11 there, the dictionary must not."""
    found = []
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda _, env, **__: found.append(env.get("GDK_BACKEND")))
    monkeypatch.setenv("GDK_BACKEND", "x11")
    desktop.look_up("ja", "click", "犬")  # as the user has it
    monkeypatch.setenv("YOMYOMI_X11", "1")
    monkeypatch.setenv("GDK_GL", "disable")
    desktop.look_up("ja", "click", "犬")
    assert found == ["x11", None]


def test_look_up_without_the_program(monkeypatch):
    monkeypatch.setitem(desktop.LOOKUP["he"], "click", {"name": "None", "run": ["/nonexistent/dictionary", "{word}"]})
    assert "/nonexistent/dictionary does not start" in desktop.look_up("he", "click", "שלום")


def test_programs_have_a_memory_limit():
    assert "MemoryMax=6G" in desktop.WORKER and "MemoryMax=10G" in desktop.LISTENER
    assert desktop.WORKER[-1].endswith("/worker.py") and desktop.LISTENER[-1].endswith("/listener.py")


def test_the_language_model_is_loaded_early(server, monkeypatch):
    fast, slow = ("fast", False), ("slow", True)
    monkeypatch.setattr(desktop, "LLM", {"ja": {"A": fast}, "he": {"A": fast, "B": slow}})
    monkeypatch.setattr(desktop, "LANGUAGES", ["ja", "he"])
    monkeypatch.setattr(desktop, "READING_MODEL", "readings")
    monkeypatch.setattr(desktop, "OLLAMA", server.address)
    server.reply = lambda what, data: (200, {})
    desktop.wake().join(10)
    desktop.model("he", "B")
    assert desktop.wake() is None  # which one is needed is not known yet
    desktop.wake("he").join(10)
    desktop.wake("ja").join(10)
    asked = [(d["model"], d["options"]["num_ctx"]) for _, d in server.asked]
    fast, slow, readings = (("fast", desktop.CONTEXT), ("slow", desktop.CONTEXT), ("readings", desktop.READING_CONTEXT))
    assert sorted(asked[:2]) == [fast, readings] and asked[2] == slow and sorted(asked[3:]) == [fast, readings]
    assert {what for what, _ in server.asked} == {"generate"}
    monkeypatch.setattr(desktop, "OLLAMA", "http://127.0.0.1:1")
    desktop.wake("ja").join(10)  # nothing is told
