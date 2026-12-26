"""The table of the languages, and a made-up one that has only what every language needs: letters, a name and an analysis
of its words. It has to get through the worker, the windows and the videos without a line of code for it."""

import importlib
import json
import sys
import types

import pytest
import yomi
from conftest import REPO, SHARE, load
from yomi import languages, settings
from yomi.languages import KNOWN, Language

TEXT = "ႠႡႢ ႣႤႥ. ႦႧ?"  # of letters that no language here has


@pytest.mark.parametrize(
    "text, lang",
    [("今日は雨です。", "ja"), ("שלום עולם", "he"), ("ABC שלום", "he"), ("12:30", "ja"), ("", "ja"), ("漢字", "ja")],
)
def test_detect(text, lang):
    assert languages.detect(text) == lang


def test_detect_with_one_language(monkeypatch):
    monkeypatch.setattr(languages, "LANGUAGES", ["he"])
    assert languages.detect("今日は雨です。") == "he"


def test_every_language_has_its_settings():
    assert set(KNOWN) == set(settings.PRESETS["LLM"]) == set(settings.PRESETS["LOOKUP"])
    codes = [code for lang, known in KNOWN.items() for code in (lang, *known.codes)]
    assert len(set(codes)) == len(codes) and all(len(known.codes[0]) == 3 for known in KNOWN.values())
    assert all(languages.detect(known.sample) == lang for lang, known in KNOWN.items() if known.sample)


@pytest.fixture
def new(monkeypatch):
    """Sets the language up beside the others. What modules make of the table when they are loaded they make anew."""
    monkeypatch.setitem(KNOWN, "xx", Language(name="Newish", codes=("xxn",), letters="\u10a0-\u10c5"))
    monkeypatch.setitem(settings.LLM, "xx", settings.LLM["ja"])
    monkeypatch.setitem(settings.LOOKUP, "xx", settings.LOOKUP["he"])
    monkeypatch.setattr(settings, "LANGUAGES", [*settings.LANGUAGES, "xx"])
    here, stays = dict(sys.modules), {"yomi.settings", "yomi.languages", "yomi.core"}
    for name in [name for name in here if name.startswith("yomi.") and name not in stays]:
        monkeypatch.setattr(yomi, name.removeprefix("yomi."), here[name], raising=False)
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(languages, "LANGUAGES", settings.LANGUAGES)
    yield lambda name: importlib.import_module(f"yomi.{name}")
    for name in [name for name in sys.modules if name.startswith("yomi.") and name not in here]:
        del sys.modules[name]


def test_a_new_language_in_the_settings(new, monkeypatch, tmp_path):
    path = tmp_path / "settings.toml"
    monkeypatch.setitem(settings.PRESETS["LLM"], "xx", settings.LLM["ja"])
    path.write_text('languages = ["xx", "ja"]\n[llm.xx]\nOwn = ["own:1b", false]\n', encoding="utf-8")
    assert settings.own(str(path), settings.PRESETS)["LANGUAGES"] == ["xx", "ja"]
    assert settings.own(str(path), settings.PRESETS)["LLM"]["xx"] == {"Own": ["own:1b", False]}


def test_a_new_language_in_the_windows(new):
    assert languages.detect(TEXT) == "xx" and languages.detect("猫") == "ja"
    assert [languages.following(lang) for lang in ("ja", "he", "xx", None)] == ["he", "xx", "ja", "ja"]
    fresh = new("desktop")
    pages = json.loads(fresh.page("@LANGUAGES@"))
    assert pages[-1] == {"code": "xx", "name": "Newish", "rtl": False, "spaced": True, "glosses": False}
    assert fresh.model("xx") == "Gemma" and "xx" in json.loads(fresh.page("@LOOKUP@"))
    assert load(REPO / "bin/yomyomi").options(["-l", "xx"]).lang == "xx"


def test_a_new_language_in_the_worker(new, monkeypatch):
    for module in ("numpy", "cv2", "requests", "budoux", "PIL"):
        pytest.importorskip(module)
    worker = load(SHARE / "worker.py")
    told, asked = [], []
    monkeypatch.setattr(worker, "emit", lambda id_, event, **d: told.append((event, d)))
    tokens = [
        {"n": 1, "s": "ႠႡႢ", "lemma": "ႠႡႢ", "lookup": "ႠႡႢ", "pos": "noun", "form": [], "gloss": [], "minor": False}
    ]
    monkeypatch.setitem(worker.ANALYZE, "xx", lambda text: [{"text": text, "tokens": tokens}])
    worker.op_analyze({"id": 1}, None, TEXT)
    assert told[0][0] == "analysis" and (told[0][1]["lang"], told[0][1]["kanji"]) == ("xx", {})
    monkeypatch.setattr(
        worker, "converse", lambda req, event, lang, messages, over: asked.append(messages[0]["content"])
    )
    worker.op_explain({"id": 1}, lambda: False)
    worker.op_ask({"id": 1, "question": "Why?", "turns": [], "seen": ""}, lambda: False)
    explain, question = asked
    assert "learner of Newish" in explain and "1. ႠႡႢ" in explain and "WORDS" in explain
    assert "Newish" in question and question.rstrip().endswith("Why?")


def test_what_a_new_language_lacks_is_told(new, monkeypatch, tmp_path):
    cv2, np = pytest.importorskip("cv2"), pytest.importorskip("numpy")
    ocr = new("ocr")
    monkeypatch.setattr(ocr, "LANGUAGES", ["xx"])
    cv2.imwrite(str(tmp_path / "x.png"), np.zeros((90, 200, 3), np.uint8))
    with pytest.raises(RuntimeError, match="cannot read Newish from pictures yet"):
        ocr.op_ocr({"id": 1, "path": str(tmp_path / "x.png")})


def test_a_new_language_that_has_no_voice_yet(new, monkeypatch):
    for module in ("numpy", "requests"):
        pytest.importorskip(module)
    speech, told = new("speech"), []
    monkeypatch.setattr(speech, "emit", lambda id_, event, **d: told.append(d))
    speech.op_speak({"id": 1, "lang": "xx", "text": TEXT}, speech.player.now)
    assert told[-1] == {"state": "error", "message": "Speech failed: there is no voice for Newish yet"}


def test_a_new_language_in_a_video(new, tmp_path):
    np = pytest.importorskip("numpy")
    pytest.importorskip("budoux")
    voices = types.SimpleNamespace(part=lambda a, b: np.ones((1, 8)), spoken=lambda a, b: (a, b))
    words = [(0, 1, " ႠႡႢ"), (1, 2, " ႣႤႥ."), (5, 6, " ႦႧ?"), (9, 10, " Thanks!")]
    assert [x["text"] for x in new("lines").make_lines(words, voices, "xx")] == ["ႠႡႢ ႣႤႥ.", "ႦႧ?"]  # not the English
    subtitles = new("subtitles")
    assert subtitles.language({"lang": "xxn"}) == "xx" and new("lyrics").guess(f"{TEXT}\n{TEXT}") == "xx"
    subtitles.write_ass(str(tmp_path / "x.ass"), [], "xx")
    assert "Noto Sans" in (tmp_path / "x.ass").read_text(encoding="utf-8")
    assert new("core").split_sentences(TEXT, "xx") == ["ႠႡႢ ႣႤႥ.", " ႦႧ?"]
