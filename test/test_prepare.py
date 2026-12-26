"""yomyomi-subs: which files it takes and writes. Nothing is heard and nothing translated."""

import json
import os
import shutil
import subprocess
import sys
import types

import pytest
from conftest import SHARE, load

pytest.importorskip("requests")
from yomi import translate

prepare = load(SHARE / "prepare.py")
HEARD = [{"start": 1.0, "end": 2.0, "text": "猫がいる。", "voice": 0}]
OTHERS = "[Script Info]\n"


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Prepares a video in a folder with these files; returns what was written: {name: text}."""
    monkeypatch.setattr(
        prepare,
        "streams",
        lambda _: (
            60.0,
            [{"type": "audio", "lang": "ja", "selected": True}, *prepare.files_beside(str(tmp_path / "video.mkv"))],
        ),
    )
    monkeypatch.setattr(prepare, "hear", lambda video, number, lang, duration, lines=None: ("ja", HEARD))
    monkeypatch.setattr(prepare, "in_english", lambda *_: [{**HEARD[0], "text": "There is a cat."}])
    monkeypatch.setattr(prepare, "unreachable", lambda: None)
    monkeypatch.setattr(prepare.shutil, "which", lambda name: f"/usr/bin/{name}")

    def go(files=(), **options):
        (tmp_path / "video.mkv").touch()
        for name, text in dict(files).items():
            (tmp_path / name).write_text(text, encoding="utf-8")
        args = {"lang": None, "mkv": False, "srt": False, "force": False, "no_translation": False, **options}
        prepare.prepare(str(tmp_path / "video.mkv"), types.SimpleNamespace(**args))
        return {p.name: p.read_text(encoding="utf-8") for p in tmp_path.iterdir() if p.name != "video.mkv"}

    return go


def test_both_files_are_written(run):
    files = run()
    assert (
        set(files) == {"video.ja.ass", "video.en.ass"}
        and "猫がいる。" in files["video.ja.ass"]
        and "There is a cat." in files["video.en.ass"]
    )
    assert all(prepare.MARK in text[:300] for text in files.values())


def test_without_a_translation(run):
    assert set(run(no_translation=True)) == {"video.ja.ass"}


@pytest.mark.parametrize("force", [False, True])
def test_a_file_of_somebody_else_stays(run, force):
    with pytest.raises(prepare.Failed, match="move it away"):
        run({"video.ja.ass": OTHERS}, force=force)
    assert run({"video.en.ass": OTHERS, "video.ja.ass": prepare.MARK}, force=True)["video.en.ass"] == OTHERS


OWN = f"""[Script Info]
{prepare.MARK}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,犬がいる。
"""


def test_what_is_there_already_stays_as_it_is(run, capsys):
    assert run({"video.ja.ass": OWN}, no_translation=True) == {"video.ja.ass": OWN}
    assert "there already (-f makes them again)" in capsys.readouterr().out


def test_own_files_are_made_again_if_wanted(run):
    files = run({"video.ja.ass": OWN, "video.en.ass": OWN}, force=True)
    assert "猫がいる。" in files["video.ja.ass"] and "There is a cat." in files["video.en.ass"]


def test_only_the_translation_is_missing(run):
    files = run({"video.ja.ass": OWN})
    assert "There is a cat." in files["video.en.ass"] and "猫" not in files["video.ja.ass"]


def test_the_copy_with_subtitles(run, monkeypatch):
    merged = []
    monkeypatch.setattr(prepare, "merge", lambda video, copy, files: merged.append((copy, sorted(files))))
    assert run(mkv=True) == {}
    assert merged[0][0].endswith("/video.subs.mkv") and merged[0][1] == ["en", "ja"]


def test_a_copy_of_somebody_else_stays(run):
    assert run({"video.subs.mkv": ""}, mkv=True) == {"video.subs.mkv": ""}  # not asked for with -f
    with pytest.raises(prepare.Failed, match="was not made by"):
        run({"video.subs.mkv": ""}, mkv=True, force=True)


def test_without_the_language_model_nothing_is_begun(run, monkeypatch, tmp_path):
    monkeypatch.setattr(prepare, "unreachable", lambda: "Ollama does not answer")
    with pytest.raises(prepare.Failed, match="Ollama"):
        run()
    assert [p.name for p in tmp_path.iterdir()] == ["video.mkv"]


def test_an_own_file_without_a_text_is_written_again(run):
    assert "猫がいる。" in run({"video.ja.ass": prepare.MARK})["video.ja.ass"]


def test_the_files_that_belong_to_a_video(tmp_path):
    names = "video.ass video.ja.srt video.pt-BR.srt video.en.sdh.srt video.signs.ass video.ja.txt video2.ass other.ja.ass".split()
    for name in names:
        (tmp_path / name).touch()
    (tmp_path / "video.he.ass").write_text(prepare.MARK, encoding="utf-8")
    found = [
        (t["external-filename"].rsplit("/", 1)[1], t["lang"], t["own"])
        for t in prepare.files_beside(f"{tmp_path}/video.mkv")
    ]
    assert found[0] == ("video.he.ass", "he", True)  # its own first
    assert {x[:2] for x in found[1:]} >= {("video.ass", None), ("video.ja.srt", "ja"), ("video.en.sdh.srt", "en")}
    assert not {x[0] for x in found} & {"video.signs.ass", "video.ja.txt", "video2.ass", "other.ja.ass"}


@pytest.mark.parametrize("force", [False, True])
def test_an_own_translation_is_not_used_for_the_text_of_somebody_else(run, force):
    theirs = OWN.replace(prepare.MARK, "; theirs").replace("犬がいる。", "鳥がいる。")
    english = OWN.replace("犬がいる。", "There is a dog.")
    files = run({"video.ja.ass": theirs, "video.en.ass": english}, force=force)
    assert "There is a cat." in files["video.en.ass"] and files["video.ja.ass"] == theirs


def test_a_failed_translation_does_not_cost_the_copy(run, monkeypatch):
    copies = []
    monkeypatch.setattr(prepare, "merge", lambda video, copy, files: copies.append(set(files)))

    def broken(*_):
        raise prepare.Failed("Ollama ended")

    monkeypatch.setattr(prepare, "in_english", broken)
    with pytest.raises(prepare.Failed, match="The copy has no translation"):
        run(mkv=True)
    assert copies == [{"ja"}]


def test_without_mkvmerge_nothing_is_begun(run, monkeypatch):
    monkeypatch.setattr(prepare.shutil, "which", lambda _: None)
    monkeypatch.setattr(prepare, "hear", lambda *_: pytest.fail("it listens"))
    with pytest.raises(prepare.Failed, match="mkvmerge is missing"):
        run(mkv=True)


def test_nobody_was_heard(run, monkeypatch, tmp_path):
    monkeypatch.setattr(prepare, "hear", lambda *_: ("ja", []))
    with pytest.raises(prepare.Failed, match="nobody was heard"):
        run()
    assert [p.name for p in tmp_path.iterdir()] == ["video.mkv"]


def test_the_text_is_kept_if_the_translation_fails(run, monkeypatch, tmp_path):
    def in_english(*_):
        raise prepare.Failed("Ollama does not answer")

    monkeypatch.setattr(prepare, "in_english", in_english)
    with pytest.raises(prepare.Failed, match="Ollama"):
        run()
    assert "猫がいる。" in (tmp_path / "video.ja.ass").read_text(encoding="utf-8")


SRT = "1\n00:00:01,000 --> 00:00:02,000\n{}\n"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_the_voices_are_heard_for_subtitles_that_name_none(run, monkeypatch):
    def hear(video, number, lang, duration, lines=None):
        return lang, [{**x, "voice": 3} for x in lines]

    monkeypatch.setattr(prepare, "hear", hear)
    files = run({"video.ja.srt": SRT.format("鳥がいる。")}, no_translation=True)
    assert "Voice 4,0,0,0,,鳥がいる。" in files["video.ja.ass"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_the_copy_gets_english_subtitles_that_are_beside_the_video(run, monkeypatch):
    merged = {}
    monkeypatch.setattr(prepare, "write_copy", lambda video, copy, texts, *_: merged.update(texts))
    run({"video.en.srt": SRT.format("There is a bird.")}, mkv=True)
    assert merged["ja"] == HEARD and [x["text"] for x in merged["en"]] == ["There is a bird."]


def test_a_copy_is_not_copied_again(tmp_path, capsys):
    prepare.prepare(str(tmp_path / "video.subs.mkv"), None)  # it is not even looked for
    assert "left out" in capsys.readouterr().out


def test_a_place_that_does_not_work_is_told_before_anything_is_heard(tmp_path):
    prepare.check_place(f"{tmp_path}/video", False)
    with pytest.raises(prepare.Failed, match="too long"):
        prepare.check_place(f"{tmp_path}/{'猫' * 82}", False)
    with pytest.raises(prepare.Failed, match="nothing can be written"):
        prepare.check_place(f"{tmp_path}/elsewhere/video", False)


def test_a_file_that_cannot_be_written_completely_stays_as_it_was(tmp_path):
    path = tmp_path / "video.ja.ass"
    path.write_text("before", encoding="utf-8")

    def write(path, *_):
        with open(path, "w", encoding="utf-8") as f:
            f.write("half")
        raise OSError("No space left on device")

    with pytest.raises(OSError, match="space"):
        prepare.save(str(path), write, HEARD, "ja")
    assert path.read_text(encoding="utf-8") == "before" and os.listdir(tmp_path) == ["video.ja.ass"]


# --- the video ---
def sound(lang, selected=False):
    return {"type": "audio", "lang": lang, "selected": selected}


@pytest.mark.parametrize(
    "tracks, wanted, right",
    [
        ([sound("eng", True), sound("jpn")], None, (2, "ja")),  # not what mpv would play
        ([sound("jpn"), sound("heb", True)], None, (2, "he")),
        ([sound("jpn", True), sound("heb")], "he", (2, "he")),
        ([{"type": "sub", "lang": "jpn"}, sound(None, True)], None, (1, None)),
        ([sound("fre", True)], "ja", (1, "ja")),
    ],
)
def test_which_sound_is_heard(tracks, wanted, right):
    assert prepare.sound_of(tracks, wanted) == right


def test_a_video_in_another_language_is_not_heard():
    with pytest.raises(prepare.Failed, match='"fre"'):
        prepare.sound_of([sound("fre", True)], None)
    with pytest.raises(prepare.Failed, match="no sound"):
        prepare.sound_of([{"type": "video"}], None)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_the_tracks_of_a_video(tmp_path):
    (tmp_path / "x.srt").write_text(SRT.format("Sign"), encoding="utf-8")
    command = "ffmpeg -v error -f lavfi -t 2 -i anullsrc -i x.srt -map 0 -map 1 -metadata:s:a language=jpn"
    command += " -disposition:a default -metadata:s:s language=eng -disposition:s forced video.mkv"
    subprocess.run(command.split(), cwd=tmp_path, check=True)
    seconds, (heard, written) = prepare.streams(f"{tmp_path}/video.mkv")
    assert round(seconds) == 2 and (heard["type"], heard["lang"], heard["selected"]) == ("audio", "jpn", 1)
    assert (written["type"], written["lang"], written["forced"], written["ff-index"]) == ("sub", "eng", 1, 1)


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="ffmpeg is not installed")
def test_a_file_that_is_no_video(tmp_path):
    (tmp_path / "video.mkv").write_text("text", encoding="utf-8")
    with pytest.raises(prepare.Failed, match="Invalid data"):
        prepare.streams(f"{tmp_path}/video.mkv")


# --- what is heard ---
@pytest.fixture
def hear(tmp_path, monkeypatch):
    """Listens with a stand-in for listener.py that says this and ends with this status."""
    monkeypatch.setattr(prepare, "LOG", f"{tmp_path}/subs.log")

    def go(*events, status=0, **more):
        say = f"import sys; sys.stdin.readline(); print({chr(10).join(map(json.dumps, events))!r}); sys.exit({status})"
        monkeypatch.setattr(prepare, "LISTENER", [sys.executable, "-c", say])
        return prepare.hear("video.mkv", 1, None, 60.0, **more)

    return go


def line(start, end, voice, text="猫"):
    return {"start": start, "end": end, "text": text, "voice": voice}


def test_the_lines_come_in_their_order_and_the_main_voice_is_the_first(hear):
    later, first = line(10, 19, 5), [line(1, 2, 0), line(3, 4, None), line(5, 6, 5)]
    lang, lines = hear(
        {"event": "language", "lang": "ja"}, {"event": "lines", "lines": [later]}, {"event": "lines", "lines": first}
    )
    assert lang == "ja" and [(x["start"], x["voice"]) for x in lines] == [(1, 1), (3, None), (5, 0), (10, 0)]


def test_subtitles_get_their_voices(hear):
    lines = [line(1, 2, None, "猫"), line(3, 9, None, "犬"), line(10, 11, None, "鳥")]
    _, lines = hear({"event": "voices", "voices": [4, 2, None]}, lines=lines)
    assert [(x["text"], x["voice"]) for x in lines] == [("猫", 1), ("犬", 0), ("鳥", None)]


@pytest.mark.parametrize(
    "status, note, says", [(0, True, "cannot be read"), (3, True, "cannot be read"), (1, False, "ended unexpectedly")]
)
def test_what_could_not_be_heard_completely_is_not_written(hear, status, note, says):
    events = [{"event": "lines", "lines": [line(1, 2, 0)]}]
    events += [{"event": "note", "message": "The sound of this video cannot be read", "error": True}] * note
    with pytest.raises(prepare.Failed, match=says):
        hear(*events, status=status)


# --- the translation ---
@pytest.fixture
def in_english(ollama, monkeypatch):
    """Translates 30 lines, "1" to "30"; `answers`: what the model says to each question, None for a failure."""
    monkeypatch.setattr(translate, "OLLAMA", ollama.address)

    def go(*answers):
        answers = iter(answers)

        def answer(question):
            lines = question.split("Translate these lines")[1].split("\n\n")[0].splitlines()[1:]
            said = next(answers, "all")
            return (
                500
                if said is None
                else "\n".join(x.replace("A: ", "No. ") for x in lines if said == "all" or said not in x)
            )

        ollama.answer = answer
        return [x["text"] for x in prepare.in_english("ja", [line(i, i + 1, 0, f"{i}。") for i in range(1, 31)], "")]

    return go


ALL = [f"No. {i}。" for i in range(1, 31)]


def test_a_part_that_fails_once_is_asked_for_again(in_english):
    assert in_english(None, "all", None) == ALL


def test_a_part_that_fails_does_not_cost_the_rest(in_english, capsys):
    assert in_english("all", None, None, "all") == ALL[:12] + ALL[24:]
    assert "18 lines, 12 without an answer" in capsys.readouterr().out


def test_nothing_goes_on_if_the_language_model_fails_altogether(in_english, ollama):
    with pytest.raises(prepare.Failed, match="500"):
        in_english(None, None)
    assert [what for what, _ in ollama.asked].count("chat") == 2


def test_a_line_without_an_answer_is_left_out(in_english):
    assert in_english("5。") == [x for x in ALL if x != "No. 5。"]


def test_the_lines_around_help_the_translation(in_english, ollama):
    in_english()
    second = [data["messages"][0]["content"] for what, data in ollama.asked if what == "chat"][1]
    assert all(f"A: {i}。" in second for i in range(5, 31)) and "A: 4。" not in second


def test_the_graphics_card_is_free_after_the_translation(in_english, ollama):
    in_english()
    assert ollama.asked[-1][0] == "generate" and ollama.asked[-1][1]["keep_alive"] == 0
    with pytest.raises(prepare.Failed):
        in_english(None, None)
    assert ollama.asked[-1][0] == "generate" and ollama.asked[-1][1]["keep_alive"] == 0


def test_whether_the_language_model_can_be_reached(ollama, monkeypatch):
    monkeypatch.setattr(prepare, "OLLAMA", ollama.address)
    assert prepare.unreachable() is None
    monkeypatch.setattr(prepare, "OLLAMA", "http://127.0.0.1:9")
    assert "does not answer" in prepare.unreachable()


# --- the copy with subtitles ---
def merge(tmp_path):
    (tmp_path / "video.mkv").touch()
    prepare.merge(f"{tmp_path}/video.mkv", f"{tmp_path}/video.subs.mkv", {"ja": "ja.ass"})


def test_a_copy_that_is_merged_with_warnings_is_taken(programs, tmp_path):
    programs.put("mkvmerge", 'touch "$3"; exit 1')
    merge(tmp_path)
    assert (tmp_path / "video.subs.mkv").exists() and "0:jpn" in programs.calls("mkvmerge")[0]


def test_half_a_copy_is_not_left(programs, tmp_path):
    programs.put("mkvmerge", 'touch "$3"; echo "Error: No space left"; exit 2')
    with pytest.raises(prepare.Failed, match="No space left"):
        merge(tmp_path)
    assert not list(tmp_path.glob("video.subs*"))


# --- several videos ---
def test_a_video_that_fails_does_not_stop_the_next_ones(monkeypatch, capsys, tmp_path):
    def prepare_one(video, args):
        if video == "1.mkv":
            raise prepare.Failed("not a video")
        if video == "2.mkv":
            raise ValueError("something else")
        print("  done")

    monkeypatch.setattr(prepare, "prepare", prepare_one)
    monkeypatch.setattr(prepare, "LOG", f"{tmp_path}/subs.log")
    monkeypatch.setattr(sys, "argv", ["yomyomi-subs", "1.mkv", "2.mkv", "3.mkv"])
    with pytest.raises(SystemExit) as end:
        prepare.main()
    told = capsys.readouterr().out
    assert "Failed: not a video" in told and "ValueError" in told and told.endswith("[3/3] 3.mkv\n  done\n")
    assert end.value.code == 1
