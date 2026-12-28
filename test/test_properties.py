"""What must be true of any text, however odd: files that others have made, lines that a model has heard, numbers.
Hypothesis looks for one that proves it wrong. For more tries: pytest --hypothesis-profile=long test/test_properties.py"""

import math
import re

import pytest

pytest.importorskip("hypothesis")
np = pytest.importorskip("numpy")
from hypothesis import given
from hypothesis import strategies as st
from yomi import core, japanese, lines, lyrics, subtitles
from yomi.languages import KNOWN

JAPANESE = "猫今日本行食一二十々ねこきょうっーをはがネコッャ、。！？「」…"
HEBREW = "אבגדהוזחטיכךלמםנןסעפףצץקרשתּׁ־׳״"
LETTERS = st.sampled_from(JAPANESE + HEBREW + "aeZ019 \t'\"-.,:;[](){}<>\\/%#\u200f\ufeff")
SOME = st.text(LETTERS | st.characters(exclude_categories=["Cs"]), max_size=60)
SECONDS = st.floats(0, 36000, allow_nan=False)


def times(texts, most=12):
    """[(start, end, text), ...] one after the other."""
    step = st.tuples(st.floats(0, 5), st.floats(0.02, 5), texts)

    def laid_out(steps):
        out, t = [], 0
        for gap, long, text in steps:
            out.append((round(t + gap, 2), round(t + gap + long, 2), text))
            t += gap + long + 0.01
        return out

    return st.lists(step, max_size=most).map(laid_out)


# --- files ---
STAMPS = st.sampled_from(
    ["[00:01.00]", "[1:2]", "[00:01:50]", "[offset:-900]", "[ti:x]", "[", "]", "<00:02.10>", "[99:99.99]"]
)


@given(st.lists(st.lists(STAMPS | SOME, max_size=5).map("".join), max_size=8).map("\n".join))
def test_any_text_can_be_a_file_with_lyrics(text):
    for lang, found in lyrics.parse_lrc(text).items():
        assert lang in ("ja", "he", "en") and found == sorted(found)
        assert all(0 <= start < end and words.strip() for start, end, words in found)


@given(times(st.sampled_from(["雨が降る夜に", "傘を持って", "君のことを"])))
def test_lyrics_come_back_as_they_were_written(tmp_path_factory, song):
    path = str(tmp_path_factory.mktemp("lrc") / "x.lrc")
    lyrics.write_lrc(path, song, [], "[雨]", "山田\n花子")
    with open(path, encoding="utf-8") as f:
        found = lyrics.parse_lrc(f.read()).get("ja", [])
    assert [(start, words) for start, _, words in found] == [(start, words) for start, _, words in song]


@given(st.integers(0, 90000), st.sampled_from([1, 2, 500]), st.integers(-10000, 10000))
def test_a_line_that_is_moved_still_takes_time(start, long, by):
    found = lyrics.moved([(start / 100, (start + long) / 100, "猫")], by / 1000)
    assert all(0 <= a < b for a, b, _ in found)


CLOCK = st.sampled_from(["0:00:01.00", "0:00:02.50", "1:00:00.00", "", "x", "0:00", "-1:00:00.00"])
TAGS = st.sampled_from([r"{\an8}", r"{\pos(1,2)}", r"\N", r"\h", "{", "}", r"{\p1}", ","])


@given(st.lists(st.tuples(CLOCK, CLOCK, SOME, st.lists(TAGS | SOME, max_size=4).map("".join)), max_size=8))
def test_any_text_can_be_a_file_with_subtitles(rows):
    text = "\n".join(f"Dialogue: 0,{a},{b},Default,{name},0,0,0,,{said}" for a, b, name, said in rows)
    found = subtitles.parse_ass(text)
    assert [x[0] for x in found] == sorted(x[0] for x in found)
    assert all(start < end and said.strip() and voice in (None, *range(8)) for start, end, said, voice in found)


@given(times(st.text(LETTERS, max_size=20)), st.lists(st.none() | st.integers(0, 7), min_size=12, max_size=12))
def test_subtitles_come_back_as_they_were_written(tmp_path_factory, texts, voices):
    path = str(tmp_path_factory.mktemp("ass") / "x.ass")
    written = [
        {"start": a, "end": b, "text": text, "voice": voice}
        for (a, b, text), voice in zip(texts, voices, strict=False)
        if any(c.isalnum() for c in text)
    ]
    subtitles.write_ass(path, written, "ja")
    with open(path, encoding="utf-8", newline="\n") as f:
        found = subtitles.parse_ass(f.read())
    assert [(x[0], x[3]) for x in found] == [(pytest.approx(x["start"], abs=0.011), x["voice"]) for x in written]


@given(
    st.binary(max_size=300)
    | SOME.flatmap(
        lambda t: st.sampled_from(["cp1255", "cp932", "euc_jp", "utf-16"]).map(lambda c: t.encode(c, "ignore"))
    )
)
def test_any_file_becomes_readable(tmp_path_factory, data):
    folder = tmp_path_factory.mktemp("coding")
    (folder / "x.srt").write_bytes(data)
    with open(subtitles.in_unicode(str(folder / "x.srt"), str(folder)), encoding="utf-8") as f:
        f.read()


@given(SECONDS)
def test_clocks(t):
    assert abs(subtitles.seconds(subtitles.stamp(t, 2, ".")) - t) <= 0.00501
    minutes, seconds = lyrics.stamp(t)[1:-1].split(":")
    assert abs(int(minutes) * 60 + float(seconds) - t) <= 0.00501 and float(seconds) < 60


# --- text ---
@given(SOME, st.sampled_from(["ja", "he"]))
def test_no_letter_is_lost_between_sentences(text, lang):
    found = core.split_sentences(text, lang)
    assert re.sub(r"\s", "", "".join(found)) == re.sub(r"\s", "", text)
    assert all(len(s) <= KNOWN[lang].longest + 40 for s in found)


@given(
    st.text("猫今日ねこきょうっーネコッ々", min_size=1, max_size=6), st.text("ねこきょうっーはがのいち", max_size=10)
)
def test_furigana_say_the_word_and_its_reading(written, kana):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(japanese, "kanjidic", lambda c: {"ons": "ビョウ", "kuns": "ねこ"} if c == "猫" else {})
        found = japanese.furigana(written, kana)
    assert "".join(base for base, _ in found) == written
    if any(reading for _, reading in found):
        assert core.to_hiragana("".join(reading or base for base, reading in found)) == core.to_hiragana(kana)


# --- what was heard ---
class Voices:
    """Somebody speaks all the time."""

    def spoken(self, a, b):
        return a, b

    def part(self, a, b):
        return np.array([[0.9, 0.0, 0.0]])


@given(times(st.text("猫今日はいねこえ、。！？ 2時\ufffd", min_size=1, max_size=4), 30))
def test_lines_say_what_was_heard_in_its_order(words):
    pytest.importorskip("budoux")
    found = lines.make_lines(words, Voices(), "ja")
    rest = "".join(w[2] for w in words)
    for line in found:
        assert line["start"] <= line["end"] and line["voice"] == 0
        for letter in re.sub(r"\W", "", line["text"]):
            assert letter in rest
            rest = rest[rest.index(letter) + 1 :]
    assert [x["start"] for x in found] == sorted(x["start"] for x in found)


@given(st.text(LETTERS, max_size=30))
def test_brackets_have_two_halves(text):
    found = lines.paired(text)
    assert lines.paired(found) == found


# --- the Hebrew voice ---
@given(st.integers(0, 999_999), st.booleans())
def test_all_numbers_have_sounds(n, masculine):
    pronounce = pytest.importorskip("yomi.pronounce")
    said = pronounce.number_sounds(n, masculine)
    assert said == " ".join(said.split()) != ""
    assert n < 1 or said != pronounce.number_sounds(n - 1, masculine)


@given(st.text("aeiouʃklm ˈ,.", min_size=1, max_size=30), st.data())
def test_even_speech_has_whole_frames(sounds, data):
    speech = pytest.importorskip("yomi.speech")
    count = 2 * len(sounds) + 2
    lengths = data.draw(st.lists(st.floats(0.1, 40), min_size=count, max_size=count))
    found = speech.even(sounds, np.array(lengths))
    assert len(found) == count and all(x >= 1 and math.isfinite(x) and x == round(x) for x in found)
