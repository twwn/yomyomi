import pytest
from yomi import lyrics

LRC = """[ti:Test]
[offset:+500]
[00:01.00]雨が降っている
[00:01.00]The rain is falling and the street is empty
[00:04.50]傘を持って出かけよう
[00:04.50]Take an umbrella and go out
[00:08.00]
"""


def test_two_languages_with_an_offset():
    found = lyrics.parse_lrc(LRC)
    assert found["ja"] == [(0.5, 4.0, "雨が降っている"), (4.0, 7.5, "傘を持って出かけよう")]
    assert [x[2] for x in found["en"]] == ["The rain is falling and the street is empty", "Take an umbrella and go out"]


def test_times_of_words_and_credits():
    found = lyrics.parse_lrc("[00:00.10]作曲：山田\n[00:01.00]<00:01.00>雨<00:01.50>が<00:02.00>降る\n[00:02.50]\n")
    assert found == {"ja": [(1.0, 2.5, "雨が降る")]}


@pytest.mark.parametrize("digits", [400, 5000])  # more than a float, more than int() takes
def test_damaged_numbers(digits):
    many = "9" * digits
    text = f"[offset:{many}]\n[{many}:01.00]風が吹く\n[00:01.00]雨が降る\n[00:02.50]\n"
    assert lyrics.parse_lrc(text) == {"ja": [(1.0, 2.5, "雨が降る")]}


def test_a_line_of_a_hundredth_does_not_lose_its_time():
    lines = lyrics.parse_lrc("[offset:5]\n[00:02.00]雨が降る\n[00:02.01]夜に\n[00:03.00]\n")["ja"]
    assert [x[2] for x in lines] == ["夜に"]


def test_a_wrong_offset_leaves_no_language_without_lines():
    assert lyrics.parse_lrc("[offset:99999]\n[00:01.00]雨が降る\n") == {}


def test_damaged_lines_take_no_time_and_no_memory():
    much = "".join(f"[{i // 60:02}:{i % 60:02}]" for i in range(5000)) + "雨" * 20_000
    assert lyrics.parse_lrc(f"{much}\n[00:01.00]{'[' * 100_000}\n[00:01.00]雨が降る\n[00:02.00]\n") == {
        "ja": [(1.0, 2.0, "雨が降る")]
    }


def test_a_line_that_is_sung_twice():
    assert lyrics.parse_lrc("[00:01.00][00:09.00]ララララと歌う")["ja"] == [
        (1.0, 9.0, "ララララと歌う"),
        (9.0, 9.0 + lyrics.LONGEST, "ララララと歌う"),
    ]


def test_no_lyrics():
    assert lyrics.parse_lrc("") == {} and lyrics.parse_lrc("<html>404</html>") == {}


@pytest.mark.parametrize(
    "text, lang",
    [("雨が降る", "ja"), ("גשם יורד", "he"), ("the rain and the wind", "en"), ("kimi to boku", None), ("", None)],
)
def test_guess(text, lang):
    assert lyrics.guess(text) == lang


def test_written_and_read_again(tmp_path):
    path = tmp_path / "song.lrc"
    ja, en = (
        [(1.0, 3.0, "雨が降っている"), (3.0, 5.0, "傘を持って")],
        [(1.0, 3.0, "It is raining and the street is wet")],
    )
    lyrics.write_lrc(path, ja, en, "雨", "Test")
    found = lyrics.parse_lrc(path.read_text(encoding="utf-8"))
    assert found["ja"] == ja and found["en"][0][2] == en[0][2] and lyrics.written_here(path)
    lyrics.write_lrc(path, ja[:1], [], "雨", "Test")  # its own file may be replaced
    path.write_text(path.read_text(encoding="utf-8").replace("雨が", "雪が"), encoding="utf-8")
    with pytest.raises(FileExistsError):  # one that somebody has changed may not
        lyrics.write_lrc(path, ja, en, "雨", "Test")


def test_the_file_beside_a_song():
    assert lyrics.beside("/music/a.b/song.flac") == "/music/a.b/song.lrc"


def test_a_file_of_somebody_else_stays(tmp_path):
    path = tmp_path / "song.lrc"
    path.write_text(LRC, encoding="utf-8")
    with pytest.raises(FileExistsError):
        lyrics.write_lrc(path, [(1.0, 2.0, "雨")], [], "", "")
    assert path.read_text(encoding="utf-8") == LRC


def test_moved():
    assert lyrics.moved([(1.0, 2.0, "a"), (3.0, 5.0, "b")], -2.5) == [(0.5, 2.5, "b")]


def test_a_full_disk_leaves_nothing_behind(tmp_path, monkeypatch):
    path = tmp_path / "song.lrc"

    def full(*_):
        raise OSError(28, "No space left on device")

    lines = [(1.0, 2.0, "猫")]
    monkeypatch.setattr(lyrics.os, "replace", full)
    with pytest.raises(OSError, match="No space"):
        lyrics.write_lrc(str(path), lines, [], "Title", "Singer")
    assert list(tmp_path.iterdir()) == []
    monkeypatch.undo()
    lyrics.write_lrc(str(path), lines, [], "Title", "Singer")
    assert "猫" in path.read_text(encoding="utf-8") and [p.name for p in tmp_path.iterdir()] == ["song.lrc"]


def test_two_voices_at_once():
    found = lyrics.parse_lrc("[00:01.00]雨が降る\n[00:02.00]夜に\n[00:02.00]夜の町に\n[00:03.00]一人で\n")
    assert [x[2] for x in found["ja"]] == ["雨が降る", "夜に 夜の町に", "一人で"]


# --- the names of a song ---
@pytest.mark.parametrize(
    "title, right",
    [
        ("03 - 雨の歌", ["雨の歌"]),
        ("3. 雨の歌", ["雨の歌"]),
        ("03 Rain", ["Rain"]),
        ("山田花子 - 雨の歌 (Official Music Video)", ["山田花子", "雨の歌"]),
        ("山田花子「雨の歌」 feat. 鈴木", ["山田花子", "雨の歌"]),
        ("נועה לוי - גשם (קליפ רשמי)", ["נועה לוי", "גשם"]),
        ("Yamada Hanako 山田花子 / 雨の歌", ["山田花子", "Yamada Hanako", "雨の歌"]),
    ],
)
def test_names_in_a_title(title, right):
    of_video, in_brackets = lyrics.names(title)
    assert [x for some in of_video for x in some] == right and not in_brackets


def test_what_is_asked_for_first():
    asked = list(lyrics.questions("雨の歌", "山田花子", "山田花子 - 雨の歌", "Yamada - Topic"))
    assert asked[:2] == [{"track_name": "雨の歌", "artist_name": "山田花子"}, {"q": "山田花子 雨の歌"}]
    assert list(lyrics.questions("", "", "雨の歌", "")) == [{"q": "雨の歌"}]  # the singer is not known


# --- lrclib.net ---
def song(name="雨の歌", seconds=200, first="雨が降っている"):
    lines = first, "傘を持って出かけよう", "駅で待っている", "歌を歌う"
    text = "".join(f"[00:0{i}.00]{x}\n" for i, x in enumerate(lines, 1))
    return {"trackName": name, "artistName": "山田花子", "duration": seconds, "syncedLyrics": text}


@pytest.fixture
def search(monkeypatch):
    """Looks for a song of 200 seconds, with these answers of lrclib.net; returns what was found and what was asked."""

    def go(*answers, title="山田花子 - 雨の歌", channel="鈴木太郎"):
        asked, answers = [], iter(answers)

        def ask(question):
            asked.append(question)
            songs = next(answers, [])
            if isinstance(songs, Exception):
                raise songs
            return songs

        monkeypatch.setattr(lyrics, "ask", ask)
        return lyrics.search("", "", title, channel, 200), asked

    return go


def test_the_song_of_the_most_similar_length_comes_first(search):
    longer, shorter = song(seconds=260, first="長い雨が降っている"), song(seconds=190)
    found, _ = search([longer, shorter])
    assert [(x["seconds"], x["lang"], x["lines"][0][2]) for x in found] == [
        (190, "ja", "雨が降っている"),
        (260, "ja", "長い雨が降っている"),
    ]


def test_songs_that_do_not_help(search):
    english = {**song(), "syncedLyrics": "[00:01.00]the rain is falling and the street is empty"}
    found, _ = search([song("別の歌"), {**song(), "syncedLyrics": None}, english, song(seconds=230), song(seconds=231)])
    assert [x["seconds"] for x in found] == [230]  # the last one has the same words


def test_no_more_is_asked_than_needed(search):
    assert len(search([song()])[1]) == 1  # found
    _, asked = search([song(seconds=250)], title="山田花子 - 雨の歌 - 夏の夜", channel="山田花子")
    assert len(asked) > 1 and all(asked.count(x) == 1 for x in asked)
    assert len(search(title=" / ".join("赤 青い 白い 黒い 春の 夏の 秋の 冬の 雨の歌".split()))[1]) == lyrics.REQUESTS


def test_what_was_found_stays_if_the_network_fails_later(search):
    assert len(search([song(seconds=250)], OSError("offline"))[0]) == 1
    with pytest.raises(OSError, match="offline"):
        search(OSError("offline"))


def test_the_answers_of_the_service(server, monkeypatch):
    monkeypatch.setattr(lyrics, "API", f"{server.address}/api/search?")
    answers = iter([(200, [song()]), (404, {}), (429, {}), (200, b'[{"trackName": "'), (200, {"code": 1})])
    server.reply = lambda *_: next(answers)
    assert lyrics.ask({"q": "雨 歌"}) == [song()] and server.asked == [("search?q=%E9%9B%A8+%E6%AD%8C", {})]
    assert lyrics.ask({"q": "x"}) == []
    with pytest.raises(OSError, match="answered 429"):
        lyrics.ask({"q": "x"})
    for _ in range(2):
        with pytest.raises(OSError, match="makes sense"):
            lyrics.ask({"q": "x"})


# --- the comparison with the singing ---
SONG = [(10, 12, "雨が降る夜に"), (14, 16, "傘を持って行こう"), (18, 20, "歌を歌いながら"), (22, 24, "ラララ")]


def test_where_the_song_begins_in_the_video():
    sung = [(15, 17, "雨が降る夜に"), (19, 21, "傘をもって行こう"), (23, 25, "うたを歌いながら"), (30, 32, "別の言葉")]
    move, share, letters = lyrics.fit(SONG, sung)
    assert abs(move - 5) < 0.5 and share == 0.75 and letters == 6 + 8 + 7


def test_another_song_does_not_fit():
    assert lyrics.fit(SONG, [(15, 17, "全く別の話をしている")])[1] == 0


def test_the_tags_are_asked_for_only_together():
    assert not any("artist_name" in q for q in lyrics.questions("雨の歌", "", "", ""))
    assert not any("artist_name" in q for q in lyrics.questions("", "山田花子", "雨の歌", ""))
    assert next(lyrics.questions("雨の歌", "山田花子", "", "")) == {"track_name": "雨の歌", "artist_name": "山田花子"}


def test_a_name_may_say_more_or_less(search):
    nameless = {**song("雨の歌 (Live)"), "artistName": None}
    assert [(x["title"], x["artist"]) for x in search([nameless])[0]] == [("雨の歌 (Live)", "")]
    assert len(search([song("雨の歌")], title="山田花子 - 雨の歌 2")[0]) == 1
