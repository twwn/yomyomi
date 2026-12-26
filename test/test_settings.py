import io
import re

import pytest
from conftest import REPO
from yomi import settings


def own(tmp_path, text):
    path = tmp_path / "settings.toml"
    path.write_text(text, encoding="utf-8")
    return settings.own(str(path), settings.PRESETS)


def test_no_file(tmp_path):
    assert settings.own(str(tmp_path / "none.toml"), settings.PRESETS) == {}


def test_values_are_merged_with_the_presets(tmp_path):
    taken = own(
        tmp_path,
        """
languages = ["he"]
font = "Inter"
voicevox_voices = {female = 8}
[lookup.ja]
shift = {name = "Jisho", run = ["xdg-open", "https://jisho.org/search/{word}"]}
[llm.he]
Small = ["gemma4:4b", false]
""",
    )
    assert taken["LANGUAGES"] == ["he"] and taken["FONT"] == "Inter"
    assert taken["VOICEVOX_VOICES"] == {"female": 8, "male": settings.PRESETS["VOICEVOX_VOICES"]["male"]}
    assert set(taken["LOOKUP"]["ja"]) == {"click", "shift"}  # the preset one stays
    assert taken["LLM"]["he"] == {"Small": ["gemma4:4b", False]}  # a list of its own replaces the presets
    assert taken["LLM"]["ja"] == settings.PRESETS["LLM"]["ja"]


def test_wrong_values_are_told_and_left_out(tmp_path, capsys):
    assert own(
        tmp_path,
        'languages = ["fr"]\nfont = 3\nhebrew_noise = "much"\nthreads = true\nmodel = "x"\nFont = "Inter"\nloudness = -16',
    ) == {"LOUDNESS": -16}
    told = capsys.readouterr().err
    for word in (
        "languages has to be",
        "font has to be a text",
        "hebrew_noise has to be a number",
        "threads has to be",
        "no setting model",
        "no setting Font",
    ):
        assert word in told


def test_a_file_that_is_not_toml(tmp_path, capsys):
    assert own(tmp_path, "languages = ja") == {}
    assert "not used" in capsys.readouterr().err


def test_the_files_of_models_are_no_settings():
    assert not {"HEBREW_VOICES", "MADE", "READING_CONTEXT", "GEMMA", "FILE"} & set(settings.PRESETS)


# nothing is known: half of os.process_cpu_count()
@pytest.mark.parametrize(
    "files, cores",
    [
        # two fast ones of two threads, two slow ones
        ({"cpu_core/cpus": "0-3", "0": "0-1", "1": "0-1", "2": "2-3", "3": "2-3", "4": "4", "5": "5"}, 2),
        ({"0": "0,3", "1": "1,4", "2": "2,5", "3": "0,3", "4": "1,4", "5": "2,5"}, 3),  # all alike
        ({}, 6),
    ],
)
def test_fast_cores(monkeypatch, files, cores):
    paths = {
        (
            "/sys/devices/" + name
            if "/" in name
            else f"/sys/devices/system/cpu/cpu{name}/topology/thread_siblings_list"
        ): text
        for name, text in files.items()
    }

    def fake_open(path, encoding):
        if path not in paths:
            raise FileNotFoundError(path)
        return io.StringIO(paths[path])

    monkeypatch.setattr(settings.os, "sched_getaffinity", lambda _: set(range(6)))
    monkeypatch.setattr(settings.os, "process_cpu_count", lambda: 12)
    monkeypatch.setattr(settings.os.path, "exists", paths.__contains__)
    monkeypatch.setattr(settings, "open", fake_open, raising=False)
    assert settings.fast_cores() == cores


@pytest.mark.parametrize(
    "line",
    [
        "threads = 2.5",
        "threads = 0",
        "llm_answer = -3",
        "context = -5.5",
        'ollama = "localhost:11434"',
        'ollama = "https://gpu.lan/ollama"',
        'speech_on = "gpu"',
        "hebrew_gap = [0, -1]",
        "voicevox_voices = {female = 1.5}",
        "hebrew_syllable = 0",
    ],
)
def test_values_that_would_fail_later(tmp_path, capsys, line):
    assert own(tmp_path, line) == {} and "has to be" in capsys.readouterr().err


@pytest.mark.parametrize(
    "text",
    [
        (REPO / "examples/settings.toml").read_text(encoding="utf-8"),
        *re.findall("```toml\n(.*?)```", (REPO / "docs/settings.md").read_text(encoding="utf-8"), re.DOTALL),
    ],
)
def test_the_examples_are_right(tmp_path, capsys, text):
    assert own(tmp_path, text) and not capsys.readouterr().err


def test_every_documented_setting_exists():
    names = re.findall(r"^`([a-z_]+)` \|", (REPO / "docs/settings.md").read_text(encoding="utf-8"), re.MULTILINE)
    assert len(names) > 3 and {n.upper() for n in names} <= set(settings.PRESETS)


def test_the_documents_list_every_setting():
    text = (REPO / "docs/settings.md").read_text(encoding="utf-8")
    assert [name for name in settings.PRESETS if not re.search(rf"\b{name.lower()}\b", text)] == []
