"""Readings and accents: the notation, and the program that knows them."""

import shutil
import subprocess
import threading

import pytest
from conftest import SHARE
from yomi import mecari


@pytest.mark.parametrize(
    "kana, morae",
    [
        ("トーキョー", ["ト", "オ", "キョ", "オ"]),
        ("がっこう", ["ガ", "ッ", "コ", "ウ"]),
        ("ヴァイオリン", ["ヴァ", "イ", "オ", "リ", "ン"]),
        ("", []),
    ],
)
def test_morae(kana, morae):
    assert mecari.morae(kana) == morae


def test_a_long_vowel_goes_on_from_the_word_before():
    assert mecari.morae("ー", ["カ"]) == ["ア"]


@pytest.mark.parametrize("a, b", [("トーキョー", "とうきょう"), ("エーガ", "えいが"), ("ユウ", "いう")])
def test_readings_that_sound_alike(a, b):
    assert mecari.sound(a) == mecari.sound(b)


def test_signs_that_the_analysis_fails_with():
    assert mecari.plain("5,000円と①") == "5000円と・"


def test_accent_phrases(monkeypatch):
    # 箸が、 as Mecari's program answers: word, [(reading, the mora before the fall, whether a phrase begins), ...]
    monkeypatch.setattr(
        mecari, "ask", lambda lines: [[("箸", [("ハシ", 1, True)]), ("が", [("ガ", 0, False)]), ("、", [])]]
    )
    assert mecari.phrases("箸が、") == [(["ハ", "シ", "ガ"], 1), ([], 0)]
    monkeypatch.setattr(mecari, "ask", lambda lines: [None])
    assert mecari.phrases("箸") is None


# --- the program ---
WRAPPER = """// a stand-in for Google's build: each character is a word, spoken as it is written
const list = x => ({size: () => x.length, get: i => x[i]});
module.exports = async ({locateFile}) => ({
  HEAPU8: new Uint8Array(1 << 21),
  AllocBuffer: () => 0,
  AlignedByteBuffer: class { reserve(n) { this.size = 0 } appendChunkPtr(at, n) { this.size += n } },
  MecariWebDemoEngine: class {
    loadModelFromBuffer(name, buffer) { return {ok: buffer.size === SIZE, message: "the model is damaged"} }
    analyze(name, line) {
      if (line.includes("!")) while (true);
      if (line.includes("?")) process.exit(0);
      return {ok: true, value: {tokens: list([...line].map(c => ({surface: c, pronParts: list([
        {hasAccent: c !== "、", pronunciation: c, accentType: 1, phraseStart: true}])})))}};
    }
  },
});"""


@pytest.fixture
def program(tmp_path, monkeypatch):
    """mecari.js and node, with a stand-in for what Google has built."""
    if subprocess.run(["node", "--permission", "-e", "0"], capture_output=True).returncode:
        pytest.skip("node is too old")
    (tmp_path / "mecari").mkdir()
    (tmp_path / "mecari.js").write_text((SHARE / "mecari.js").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "mecari/mecari_prons_pitch.bin").write_bytes(b"x" * (3 << 19))  # more than one part
    (tmp_path / "mecari/mecari_wasm_wrapper.js").write_text(WRAPPER.replace("SIZE", str(3 << 19)), encoding="utf-8")
    monkeypatch.setattr(mecari, "BASE", str(tmp_path))
    monkeypatch.setattr(mecari, "_program", None)
    monkeypatch.setattr(mecari, "_heard", {})
    started = []

    class Program(subprocess.Popen):
        def __init__(self, *command, **options):
            super().__init__(*command, **options)
            started.append(self)

    monkeypatch.setattr(mecari.subprocess, "Popen", Program)
    yield tmp_path, started
    for process in started:
        with process:
            process.kill()


needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")


@needs_node
def test_the_program_answers_and_stays(program):
    _, started = program
    assert mecari.ask(["猫、", "", "犬\n"]) == [
        [["猫", [["猫", 1, True]]], ["、", []]],
        [],
        [["犬", [["犬", 1, True]]], [" ", [[" ", 1, True]]]],
    ]
    assert mecari.ask(["猫、"])[0][0][0] == "猫"  # kept
    assert mecari.ask(["鳥"]) == [[["鳥", [["鳥", 1, True]]]]]
    assert len(started) == 1


@needs_node
def test_the_program_starts_again_after_it_has_ended(program, capsys):
    _, started = program
    assert mecari.ask(["何?", "猫"]) == [None, None]  # the rest is not asked for now
    assert "mecari: " in capsys.readouterr().err
    assert mecari.ask(["猫"]) != [None] and len(started) == 2


@needs_node
def test_an_answer_that_does_not_come(program, monkeypatch):
    timer = threading.Timer
    monkeypatch.setattr(mecari.threading, "Timer", lambda seconds, end: timer(seconds / 10, end))
    assert mecari.ask(["だめ!"]) == [None]


@needs_node
def test_a_damaged_model(program):
    folder, _ = program
    (folder / "mecari/mecari_prons_pitch.bin").write_bytes(b"x")
    assert mecari.ask(["猫"]) == [None]


@needs_node
def test_the_program_can_read_nothing_else(program):
    folder, _ = program
    wrapper = folder / "mecari/mecari_wasm_wrapper.js"
    wrapper.write_text(
        'require("fs").readFileSync("/etc/hostname");' + wrapper.read_text(encoding="utf-8"), encoding="utf-8"
    )
    assert mecari.ask(["猫"]) == [None]


def test_without_mecari(monkeypatch, tmp_path):
    monkeypatch.setattr(mecari, "BASE", str(tmp_path))
    monkeypatch.setattr(mecari, "_program", None)
    assert mecari.ask(["この文は初めて"]) == [None]


def test_not_everything_is_kept_for_ever(monkeypatch):
    monkeypatch.setattr(mecari, "_heard", {str(i): [] for i in range(1001)})
    monkeypatch.setattr(mecari.shutil, "which", lambda _: None)
    mecari.ask([])
    assert mecari._heard == {}
