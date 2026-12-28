import os
import shutil
import subprocess
from pathlib import Path

import pytest
from yomi import subtitles

HEAD = "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"


def event(start, end, text, style="Default", name=""):
    return f"Dialogue: 0,{start},{end},{style},{name},0,0,0,,{text}\n"


def test_ass():
    text = (
        HEAD
        + event("0:00:01.00", "0:00:03.50", r"{\i1}今日は{\i0}\N雨ですね。")
        + event("0:00:01.00", "0:00:09.00", r"{\pos(1,2)}駅", "Sign")
        + event("0:00:04.00", "0:00:05.00", "♪")
        + event("0:00:06.00", "0:00:07.00", "はい、\\Nそう, です")
    )
    assert subtitles.parse_ass(text) == [(1.0, 3.5, "今日は 雨ですね。", None), (6.0, 7.0, "はい、 そう, です", None)]


def test_layers_of_one_line():
    text = HEAD + event("0:00:01.00", "0:00:02.00", "雨") + event("0:00:01.50", "0:00:03.00", "雨")
    text += event("0:00:01.60", "0:00:01.80", "雨")
    assert subtitles.parse_ass(text) == [(1.0, 3.0, "雨", None)]


def test_names_become_voices():
    assert subtitles.numbers(["Ken", "Yui", "Ken"]) == {"Ken": 0, "Yui": 1}
    assert subtitles.numbers(["Voice 3", "", ""]) == {"Voice 3": 2, "": None}
    assert subtitles.numbers(["Ken", "", ""]) == {"Ken": None, "": None}  # most lines have none


def test_written_and_read_again(tmp_path):
    lines = [
        {"start": 1.0, "end": 2.0, "text": "雨 {です}", "voice": 0},
        {"start": 2.5, "end": 4.0, "text": "そうですね", "voice": None},
        {"start": 5.0, "end": 6.0, "text": "はい", "voice": 5},
    ]
    subtitles.write_ass(tmp_path / "a.ass", lines, "ja")
    text = (tmp_path / "a.ass").read_text(encoding="utf-8")
    assert subtitles.MARK in text
    assert [(a, t, v) for a, _, t, v in subtitles.parse_ass(text)] == [
        (1.0, "雨 (です)", 0),
        (2.5, "そうですね", None),
        (5.0, "はい", 5),
    ]


def test_srt(tmp_path):
    subtitles.write_srt(tmp_path / "a.srt", [{"start": 3661.5, "end": 3663, "text": "שלום", "voice": 0}], "he")
    assert (tmp_path / "a.srt").read_text(encoding="utf-8") == "1\n01:01:01,500 --> 01:01:03,400\nשלום\n\n"


@pytest.mark.parametrize("t, right", [(59.996, "0:01:00.00"), (3661.5, "1:01:01.50"), (-1, "0:00:00.00")])
def test_times_round_over(t, right):
    assert subtitles.stamp(t, 2, ".") == right


@pytest.mark.parametrize(
    "codec, text",
    [
        ("cp1255", "שלום, מה שלומך?"),
        ("cp932", "こんにちは、お元気ですか"),
        ("euc_jp", "こんにちは、お元気ですか"),
        ("utf-16", "שלום לכולם"),
    ],
)
def test_older_encodings(tmp_path, codec, text):
    path = tmp_path / "old.srt"
    path.write_bytes(text.encode(codec))
    (tmp_path / "copy").mkdir()
    with open(subtitles.in_unicode(str(path), str(tmp_path / "copy")), encoding="utf-8") as f:
        assert f.read().lstrip("\ufeff") == text


def test_each_translation_goes_to_one_line():
    lines = [{"start": 1.0, "end": 2.0}, {"start": 2.1, "end": 4.0}, {"start": 9.0, "end": 10.0}]
    subtitles.pair(lines, [(1.0, 2.0, "One.", None), (2.0, 4.1, "Two.", None)], lines)
    assert [x["subtitle"] for x in lines] == ["One.", "Two.", ""]


def test_which_track_is_used():
    tracks = [
        {"id": 1, "type": "sub", "lang": "eng", "codec": "ass"},
        {"id": 2, "type": "sub", "lang": "jpn", "codec": "ass"},
        {"id": 3, "type": "sub", "lang": "jpn", "codec": "hdmv_pgs_subtitle"},
        {"id": 4, "type": "sub", "lang": "ger", "codec": "ass"},
        {"id": 5, "type": "sub", "lang": "eng", "codec": "ass", "title": "Signs & Songs"},
        {"id": 6, "type": "audio", "lang": "jpn"},
        {"id": 7, "type": "sub", "lang": "heb", "codec": "subrip"},
    ]
    assert [t["id"] for t in subtitles.wanted_tracks(tracks, "ja")] == [2, 1]
    assert [t["id"] for t in subtitles.wanted_tracks(tracks, None)] == [2, 7, 1]


@pytest.mark.parametrize(
    "said, lang", [("jpn", "ja"), ("he-IL", "he"), ("iw", "he"), ("und", None), (None, None), ("fre", "fre")]
)
def test_names_of_languages(said, lang):
    assert subtitles.said(said) == lang


def track(folder, name, text=None, **more):
    """A subtitle file beside a video, as mpv lists it."""
    if text is not None:
        (folder / name).write_text(HEAD + event("0:00:01.00", "0:00:02.00", text), encoding="utf-8")
    return {"type": "sub", "external": True, "external-filename": str(folder / name), **more}


def test_the_first_track_with_a_text_is_read(tmp_path, monkeypatch):
    # without ffmpeg
    monkeypatch.setattr(subtitles, "read_external", lambda name: Path(name).read_text(encoding="utf-8"))
    video = str(tmp_path / "video.mkv")
    empty = track(tmp_path, "empty.ass", "♪", lang="ja")
    first, second = track(tmp_path, "1.ass", "雨です。", lang="ja"), track(tmp_path, "2.ass", "雪です。", lang="ja")
    hebrew = track(tmp_path, "3.ass", "שלום לכולם")  # its language is not named
    english = track(tmp_path, "4.ass", "It rains.", lang="en")
    found = subtitles.read_subtitles([empty, english, first, second, hebrew], video, video)
    assert {k: (lang, lines[0][2]) for k, (lang, lines, _) in found.items()} == {
        "en": ("en", "It rains."),
        "text": ("ja", "雨です。"),
    }
    lang, lines, source = subtitles.read_subtitles([first, hebrew], video, video, "he")["text"]
    assert (lang, lines[0][2], source) == ("he", "שלום לכולם", hebrew)


def test_lyrics_in_another_language_are_left_out(tmp_path):
    (tmp_path / "song.lrc").write_text("[00:01.00]雨が降る夜に\n[00:05.00]歌を歌う\n", encoding="utf-8")
    song = track(tmp_path, "song.lrc")
    assert subtitles.read_subtitles([song], "song.flac", "song.flac")["text"][0] == "ja"
    assert subtitles.read_subtitles([song], "song.flac", "song.flac", "he") == {}


def test_tracks_inside_are_read_at_once(tmp_path, monkeypatch):
    asked = []

    def read_inside(path, numbers):
        asked.append(numbers)
        return {
            3: HEAD + event("0:00:01.00", "0:00:02.00", "雨です。"),
            4: HEAD + event("0:00:01.00", "0:00:02.00", "It rains."),
        }

    monkeypatch.setattr(subtitles, "read_inside", read_inside)
    tracks = [{"type": "sub", "ff-index": 3, "lang": "ja"}, {"type": "sub", "ff-index": 4, "lang": "en"}]
    assert set(subtitles.read_subtitles(tracks, "x.mkv", "x.mkv")) == {"text", "en"} and asked == [[3, 4]]


ENGLISH = "I don’t know what you mean.\nHe said it’s fine… at the café.\n"


@pytest.mark.parametrize(
    "data, text",
    [
        (ENGLISH.encode("cp1252"), ENGLISH),
        (("שלום, מה נשמע?\n" * 3).encode("cp1255"), "שלום, מה נשמע?\n" * 3),
        (("Style: Default,Arial\n" * 5 + "猫が好きです。\n" * 3).encode("cp932"), None),
        (("猫が好きです。\n" * 9).encode()[:-5], "猫が好きです。\n" * 8 + "猫が好きで\ufffd"),  # damaged
        ((ENGLISH * 3).encode()[:-1] + b"\x92", (ENGLISH * 3)[:-1] + "\ufffd"),
        (ENGLISH.encode(), ENGLISH),
        (ENGLISH.encode("utf-16"), ENGLISH),
    ],
)
def test_western_and_damaged_files(tmp_path, data, text):
    path = tmp_path / "x.srt"
    path.write_bytes(data)
    folder = tmp_path / "copy"
    folder.mkdir()
    with open(subtitles.in_unicode(str(path), str(folder)), encoding="utf-8") as f:
        got = f.read()
    assert got == (data.decode("cp932") if text is None else text)


def test_captions_that_all_have_a_place_are_read():
    """As in Japanese television. Elsewhere it is only what is written in the picture."""
    placed = event("0:00:01.00", "0:00:03.00", r"{\pos(1,2)}駅")
    said = event("0:00:04.00", "0:00:09.00", "雨ですね。")
    assert [x[2] for x in subtitles.parse_ass(HEAD + placed + said)] == ["雨ですね。"]
    assert [x[2] for x in subtitles.parse_ass(HEAD + placed)] == ["駅"]
    early = event("0:00:01.00", "0:00:01.10", "雨")
    assert [x[2] for x in subtitles.parse_ass(HEAD + placed * 3 + early)][-1] == "駅"  # hardly any are said


@pytest.mark.parametrize(
    "start, end, text",
    [
        ("0:00:02.00", "0:00:03.00", r"{\p1}m 0 0 l 100 0{\p0}"),  # a drawing
        ("0:00:02.00", "0:00:03.00", r"{\move(1,2,3,4)}駅"),
        ("0:00:03.00", "0:00:03.00", "雪"),  # for no time
        # damaged
        ("0:00:nan", "0:00:03.00", "雪"),
        ("0:00:02.00", "0:00:inf", "雪"),
        ("0:00:02.00", f"{'9' * 400}:00:00", "雪"),
        ("0:00:02.00", f"{'9' * 303}:00:00", "雪"),
        ("0:00:02.00", "0:00:03.00", "{" * 100_000 + "雪"),
    ],
)
def test_what_is_no_line(start, end, text):
    said = event("0:00:01.00", "0:00:02.00", "雨")
    assert [x[2] for x in subtitles.parse_ass(HEAD + said + event(start, end, text))] == ["雨"]


def test_there_are_no_more_than_eight_voices():
    """For more there are no colours. Those who say least go without."""
    names = [n for i, n in enumerate("ABCDEFGHIJ") for _ in range(20 - i)]
    assert subtitles.numbers(names) == {**{n: i for i, n in enumerate("ABCDEFGH")}, "I": None, "J": None}


def test_a_line_does_not_stay_when_the_next_one_comes(tmp_path):
    lines = [
        {"start": 1.0, "end": 2.0, "text": "とても長い一つの字幕ですね", "voice": 0},
        {"start": 2.1, "end": 3.0, "text": "はい", "voice": 0},
    ]
    assert [end for _, end in subtitles.with_ends(lines, "ja")] == [2.1, 3.4]


def test_each_voice_has_the_colour_that_it_has_over_the_video(tmp_path):
    subtitles.write_ass(tmp_path / "a.ass", [], "ja")
    styles = [
        x.split(",") for x in (tmp_path / "a.ass").read_text(encoding="utf-8").splitlines() if "Style: Voice" in x
    ]
    blue_green_red = [x[3].removeprefix("&H00") for x in styles]
    assert [x[4:] + x[2:4] + x[:2] for x in blue_green_red] == ["ffffff", *subtitles.COLOURS]
    assert [x[9] for x in styles] == ["0"] * 5 + ["-1"] * 4  # the second four are underlined


def test_a_translation_that_reaches_into_the_next_line_is_shown_once():
    lines = [{"start": 1.0, "end": 2.0}, {"start": 2.1, "end": 4.0}]
    subtitles.pair(lines, [(1.0, 2.4, "One.", None)], lines)
    assert [x["subtitle"] for x in lines] == ["One.", ""]


def test_tracks_that_do_not_help():
    def sub(id_, **more):
        return {"id": id_, "type": "sub", "lang": "ja", "codec": "ass", **more}

    automatic = "https://www.youtube.com/api/timedtext?v=x&kind=asr&lang=ja"
    tracks = [sub(1, forced=True), sub(2, **{"external-filename": automatic}), sub(3), sub(4, selected=True)]
    assert [t["id"] for t in subtitles.wanted_tracks(tracks, "ja")] == [4, 3]  # the one in use comes first


def test_the_newest_lyrics_come_first(tmp_path):
    paths = [tmp_path / name for name in ("song.ja.srt", "song.lrc")]
    tracks = [{"type": "sub", "lang": "ja", "selected": True}]
    for path in paths:
        path.write_text("[re:lrclib.net 0]\n[00:01.00]雨" if path.suffix == ".lrc" else "", encoding="utf-8")
        tracks.append({"type": "sub", "external": True, "external-filename": str(path)})
    for times, first in ((1, 2), tracks[2]), ((2, 1), tracks[0]):
        for path, time in zip(paths, times, strict=True):
            os.utime(path, (time, time))
        assert subtitles.wanted_tracks(tracks, "ja")[0] is first


@pytest.mark.parametrize("codec", ["utf-8", "cp932"])
def test_lyrics_with_a_translation(tmp_path, codec):
    text = "[00:01.00]雨が降る夜に\n[00:01.00]The rain is falling and the night is long\n"
    (tmp_path / "song.lrc").write_bytes(text.encode(codec))
    found = subtitles.read_subtitles([track(tmp_path, "song.lrc")], "song.flac", "song.flac")
    assert {k: x[1][0][2] for k, x in found.items()} == {
        "text": "雨が降る夜に",
        "en": "The rain is falling and the night is long",
    }


def test_the_address_of_subtitles_from_a_website(monkeypatch):
    asked = []
    monkeypatch.setattr(subtitles, "ffmpeg", lambda source, *_: asked.append(source) or "")
    subtitles.read_external("edl://!no_clip;!delay_open,media_type=sub;%24%https://example.com/a.vtt")
    subtitles.read_external("https://example.com/b.vtt")
    subtitles.read_external("memory://x")
    assert asked == ["https://example.com/a.vtt", "https://example.com/b.vtt"]


ffmpeg = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("setpriv")), reason="ffmpeg or setpriv is not installed"
)


@ffmpeg
@pytest.mark.parametrize("numbers", [[7, 0, 1], [0, 1, 7]])
def test_a_track_that_cannot_be_read_does_not_cost_the_others(tmp_path, numbers):
    for name, text in ("ja", "雨です。"), ("en", "It rains."):
        (tmp_path / f"{name}.srt").write_text(f"1\n00:00:01,000 --> 00:00:02,000\n{text}\n", encoding="utf-8")
    subprocess.run("ffmpeg -v error -i ja.srt -i en.srt -map 0 -map 1 x.mkv".split(), cwd=tmp_path, check=True)
    texts = subtitles.read_inside(str(tmp_path / "x.mkv"), numbers)
    assert {n: subtitles.parse_ass(x)[0][2] for n, x in texts.items()} == {0: "雨です。", 1: "It rains."}


def test_a_video_from_the_network_is_not_read_for_its_subtitles():
    assert subtitles.read_inside("https://example.com/x.mkv", [0]) == {}


@ffmpeg
def test_subtitles_that_take_too_long_are_told():
    with pytest.raises(TimeoutError, match="took longer than 0 seconds"):
        subtitles.ffmpeg("x.mkv", [], 0)


def test_a_translation_from_before_the_line_does_not_belong_to_it():
    (line,) = lines = [{"start": 10.0, "end": 12.0}]
    subtitles.pair(
        lines, [(5.0, 9.0, "Long before.", None), (9.0, 9.8, "Before.", None), (9.9, 12.0, "Now.", None)], lines
    )
    assert line["subtitle"] == "Now."
