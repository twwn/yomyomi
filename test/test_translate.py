"""What the language model is asked, and what is taken from its answer. Ollama is a stand-in."""

import sys
import time
import types

import pytest

pytest.importorskip("requests")
from yomi import translate
from yomi.core import Outdated

LINES = [(0, "猫がいる。"), (None, "そう。")]


@pytest.fixture
def ask(ollama, monkeypatch):
    """Translates lines with this answer of the model, or function that gives it; returns (lines, error)."""
    monkeypatch.setattr(translate, "OLLAMA", ollama.address)

    def go(answer="1. A cat.\n2. Yes.", lang="ja", lines=LINES, **more):
        ollama.answer = answer if callable(answer) else lambda _: answer
        return translate.translate(lang, lines, **more)

    return go


def question(ollama):
    return ollama.asked[-1][1]["messages"][0]["content"]


@pytest.mark.parametrize(
    "answer, right",
    [
        ("1. A cat.\n2. Yes.", ["A cat.", "Yes."]),
        ("Here you are:\n1) A: **A cat.**\n2) ?: Yes.", ["A cat.", "Yes."]),
        ("1. A [unclear] cat.\n2. Yes.", ["A … cat.", "Yes."]),
        ("2. Yes.", ["", "Yes."]),
        ("1. A cat.\n2. Yes.\n\nNotes:\n1. Cats are animals.", ["A cat.", "Yes."]),
        ("I cannot do that.", ["", ""]),
    ],
)
def test_each_line_gets_its_translation(ask, answer, right):
    assert ask(answer) == (right, None)


def test_the_model_is_told_who_speaks_and_what_comes_before_and_after(ask, ollama):
    ask(before=[(1, "何かいる？")], after=[(1, "かわいい。")], title="猫の話")
    before, after = question(ollama).split("Translate these lines")
    assert "1. A: 猫がいる。\n2. ?: そう。" in after
    assert "猫の話" in before and "B: 何かいる？" in before and "B: かわいい。" in after


def test_the_model_is_told_set_phrases_and_names(ask, ollama, monkeypatch):
    monkeypatch.setitem(sys.modules, "yomi.hebrew", types.SimpleNamespace(names_in=lambda texts: ["נועה"]))
    assert ask("1. Never ever, Noa.", "he", [(0, "בחיים לא, נועה.")]) == (["Never ever, Noa."], None)
    assert "בחיים לא = never ever" in question(ollama) and "lines: נועה." in question(ollama)


def test_a_newer_request_does_not_cost_the_translation(ask, monkeypatch):
    def names_in(_):
        raise Outdated

    monkeypatch.setitem(sys.modules, "yomi.hebrew", types.SimpleNamespace(names_in=names_in))
    assert ask("1. Hello.", "he", [(0, "שלום.")]) == (["Hello."], None)


@pytest.mark.parametrize(
    "model, advice", [(translate.LLM["ja"]["Gemma"][0], "yomyomi-update --join"), ("x:1b", "ollama pull x:1b")]
)
def test_a_model_that_is_missing(ask, monkeypatch, model, advice):
    monkeypatch.setitem(translate.LLM, "ja", {"Mine": (model, False)})
    lines, error = ask(404)
    assert lines == ["", ""] and model in error and error.endswith(advice)


def test_what_went_wrong_is_told(ask, monkeypatch):
    lines, error = ask(500)
    assert lines == ["", ""] and error.startswith("No translation: 500")
    assert "took longer than 0.05 s" in ask(lambda _: time.sleep(0.2) or "", wait=0.05)[1]
    monkeypatch.setattr(translate, "OLLAMA", "http://127.0.0.1:9")
    assert ask() == (["", ""], "Ollama does not answer (systemctl status ollama)")


def test_the_model_is_loaded_for_a_while_and_put_away(ollama, monkeypatch):
    monkeypatch.setattr(translate, "OLLAMA", ollama.address)
    translate.load("ja", "5m")
    translate.load("ja", 0)
    assert [(what, data["keep_alive"]) for what, data in ollama.asked] == [("generate", "5m"), ("generate", 0)]
