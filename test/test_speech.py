"""The voices without their models: pitch, timing, loudness, and which sounds are asked for."""

import json
import os
import re
import sys
import types
import unicodedata
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
from yomi import pronounce, speech


# --- Japanese ---
def said(*moras):
    """What VOICEVOX has: each mora with its vowel; a capital one is not voiced."""
    return [{"text": text, "vowel": vowel} for text, vowel in moras]


def test_the_notation_of_voicevox():
    phrases = [(["キョ", "オ", "ワ"], 1), (["ア", "ツ", "イ"], 2), ([], 0), (["デ", "ス"], 0)]
    spoken = said(
        ("キョ", "o"), ("オ", "o"), ("ワ", "a"), ("ア", "a"), ("ツ", "u"), ("イ", "i"), ("デ", "e"), ("ス", "U")
    )
    assert speech.in_kana(phrases, spoken, "今日は暑い、です。") == "キョ'オワ/アツ'イ、デ_ス'"
    assert speech.in_kana(phrases[:1], spoken, "今日は？」") == "キョ'オワ？"


def shown(text, *words):
    return [{"text": text, "tokens": [{"s": s, "say": say} for s, say in words]}]


def test_the_reading_in_the_window_decides():
    phrases = [(list("サブカッタ"), 2)]
    assert speech.as_shown(phrases, list("サムカッタ"), "寒かった", shown("寒かった", ("寒かった", "さむかった")))
    assert "".join(phrases[0][0]) == "サムカッタ"
    phrases = [(list("サムカッタ"), 2)]
    speech.as_shown(phrases, list("サブカッタ"), "寒かった", shown("寒かった", ("寒かった", "さむかった")))
    assert "".join(phrases[0][0]) == "サムカッタ"  # Mecari's is the one shown
    phrases = [(list("アス"), 2)]  # of another length
    assert not speech.as_shown(phrases, list("アシタ"), "明日", shown("明日", ("明日", "あした")))


# --- Hebrew ---
class Voicevox:
    """What the engine answers, and what it was asked: a word with its pitch in the window, or a sentence by Mecari."""

    def __init__(self, server):
        self.server, self.refuses = server, False
        server.reply = self.reply

    def reply(self, what, data):
        match what.partition("?")[0]:
            case "audio_query":
                return 200, {"accent_phrases": [{"moras": said(("ネ", "e"), ("コ", "o")), "accent": 1}], "speed": 1}
            case "mora_data":
                return 200, data
            case "accent_phrases" if self.refuses:
                return 400, {"detail": "no such sound"}
            case "accent_phrases":
                return 200, [{"moras": [], "accent": 9}]
            case "synthesis":
                return 200, b"RIFF"
        return 200, "0.25"

    def spoken(self):
        """The accent phrases that were put into sound."""
        return next(data for what, data in self.server.asked if what.startswith("synthesis"))["accent_phrases"]


@pytest.fixture
def voicevox(server, monkeypatch):
    pytest.importorskip("requests")
    monkeypatch.setattr(speech, "VOICEVOX", server.address)
    monkeypatch.setattr(speech, "engine", speech.Voicevox())
    monkeypatch.setattr(speech, "phrases", lambda text: [(["ネ", "コ"], 0)])
    monkeypatch.setattr(speech, "save_speech", lambda path, sound: written.append((path, sound)))
    written = []
    found = Voicevox(server)
    found.written = written
    return found


@pytest.mark.parametrize("accent, there", [(0, 2), (1, 1)])
def test_a_word_alone_has_the_pitch_of_the_dictionary(voicevox, accent, there):
    speech.japanese_voice("ネコ", "x.wav", accent)
    (phrase,) = voicevox.spoken()
    assert phrase["accent"] == there and phrase["pause_mora"] is None  # 0, no fall, is a fall after the last mora
    assert voicevox.written == [("x.wav", b"RIFF")]


def test_a_sentence_has_the_pitch_of_mecari(voicevox, capsys):
    speech.japanese_voice("猫", "x.wav")
    assert voicevox.spoken() == [{"moras": [], "accent": 9}]
    assert "is_kana=True" in next(what for what, _ in voicevox.server.asked if what.startswith("accent_phrases"))
    voicevox.server.asked.clear()
    voicevox.refuses = True
    speech.japanese_voice("猫", "x.wav", who="male")
    assert voicevox.spoken()[0]["accent"] == 1 and "voicevox: HTTPError at" in capsys.readouterr().err  # its own


def test_an_inflected_word_needs_the_same_reading(voicevox, monkeypatch):
    speech.japanese_voice("ネコ", "x.wav", written="猫")
    assert voicevox.spoken()[0]["accent"] == 9
    voicevox.server.asked.clear()
    monkeypatch.setattr(speech, "phrases", lambda text: [(["ネ", "ゴ"], 0)])
    speech.japanese_voice("ネコ", "x.wav", written="猫")
    assert voicevox.spoken()[0]["accent"] == 1


def test_the_engine_starts_when_it_is_needed(server, programs, monkeypatch):
    pytest.importorskip("requests")
    monkeypatch.setattr(speech.time, "sleep", lambda _: up.append(1))
    up = []
    engine = speech.Voicevox()
    monkeypatch.setattr(speech, "VOICEVOX", "http://127.0.0.1:9")
    programs.put("systemctl", "exit 1")
    with pytest.raises(RuntimeError, match="does not start"):
        engine.start()
    programs.put("systemctl")
    answers = iter([False, False, True])
    monkeypatch.setattr(engine, "answers", lambda: next(answers))
    engine.start()
    engine.stop()
    assert len(up) == 1 and programs.calls("systemctl")[1:] == [
        "systemctl --user start voicevox-engine",
        "systemctl --user stop voicevox-engine",
    ]
    monkeypatch.setattr(speech, "VOICEVOX", server.address)
    another = speech.Voicevox()  # runs already: somebody else ends it
    another.start()
    another.stop()
    assert len(programs.calls("systemctl")) == 3


# --- Hebrew ---
class Node:
    def __init__(self, op_type, input, output):  # the name that ONNX has
        self.op_type, self.input, self.output = op_type, input, output


@pytest.fixture
def piper(monkeypatch, tmp_path):
    """onnx and onnxruntime with a voice whose sounds all last two frames. Notes what is asked of it."""
    graph = types.SimpleNamespace(
        node=[Node("Exp", ["x"], ["w"]), Node("Ceil", ["w"], ["w_ceil"]), Node("Clip", ["w_ceil", "one"], ["y"])],
        input=[],
        output=[],
    )
    asked = []

    class InferenceSession:
        def __init__(self, model, providers):
            assert model == b"changed" and providers == ["CPUExecutionProvider"]

        def get_inputs(self):
            return [types.SimpleNamespace(name="sid")]

        def run(self, wanted, request, options=None):
            asked.append((wanted, request))
            n = request["input"].shape[1]
            return [np.full((1, 1, n), 2.0)] if wanted == ["lengths"] else [np.full((1, 1, 1, 512 * n), 0.1)]

    helper = types.SimpleNamespace(
        make_node=Node, make_tensor_value_info=lambda name, kind, shape: types.SimpleNamespace(name=name)
    )
    model = types.SimpleNamespace(graph=graph, SerializeToString=lambda: b"changed")
    onnx = types.SimpleNamespace(load=lambda path: model, helper=helper, TensorProto=types.SimpleNamespace(FLOAT=1))
    runtime = types.SimpleNamespace(InferenceSession=InferenceSession, RunOptions=types.SimpleNamespace)
    monkeypatch.setitem(sys.modules, "onnx", onnx)
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    config = speech.HEBREW_VOICES["female"][2]
    (tmp_path / config).parent.mkdir(parents=True, exist_ok=True)
    table = {c: [i] for i, c in enumerate("^_$ alomʃˈ.")}
    (tmp_path / config).write_text(json.dumps({"phoneme_id_map": table}), encoding="utf-8")
    monkeypatch.setattr(speech, "snapshot", lambda repo: str(tmp_path))
    monkeypatch.setattr(speech, "hebrew_speaker", speech.hebrew_speaker.__wrapped__)
    written = []
    monkeypatch.setattr(speech, "save_speech", lambda *x: written.append(x))
    return types.SimpleNamespace(graph=graph, asked=asked, written=written)


def test_the_lengths_of_the_hebrew_voice_come_from_outside(piper):
    speech.hebrew_speaker("female")
    exp, more, clip = piper.graph.node  # its own rounding is gone
    assert (more.op_type, more.input, more.output) == ("Identity", ["w"], ["lengths"])
    assert exp.output == ["w"] and clip.input == ["use_lengths", "one"]
    assert [x.name for x in piper.graph.input + piper.graph.output] == ["use_lengths", "lengths"]


def test_hebrew_is_spoken_in_even_time(piper):
    speech.hebrew_voice("שלום", "x.wav", ipa=" ʃalˈom?")  # it does not know "?"
    (first, request), (second, again) = piper.asked
    assert (first, second) == (["lengths"], ["output"])
    assert request["sid"].tolist() == [0]
    assert request["input"].tolist() == [[0, 1, 8, 1, 4, 1, 5, 1, 9, 1, 6, 1, 7, 1, 2]]
    lengths = again["use_lengths"].squeeze()
    assert len(lengths) == 15 and np.array_equal(lengths, np.round(lengths)) and lengths.max() > 2  # slower
    ((path, sound, rate),) = piper.written
    assert path == "x.wav" and rate == 22050 and len(sound)


def test_all_words_have_about_the_same_speed():
    sounds = list("ʃalˈom ʔolˈam.")
    lengths = np.ones(2 * len(sounds) + 3)
    lengths[2:14] = 0.4  # the first word much faster
    frames = speech.even(sounds, lengths)
    assert (frames >= 1).all() and (frames == frames.round()).all()
    word = slice(2, 14)
    ms = 1000 * 256 / 22050
    assert lengths[word].sum() * ms < 0.5 * speech.HEBREW_SYLLABLE < 0.5 * frames[word].sum() * ms
    gap = frames[14:16].sum() * ms
    assert speech.HEBREW_GAP[0] - ms < gap < speech.HEBREW_GAP[1] + ms
    assert abs(frames[-3:-1].sum() * ms - speech.HEBREW_PAUSE[1]) < 2 * ms  # after the last word


def test_a_short_word_is_stretched_by_its_syllables():
    """Three syllables take longer than one, of as many sounds."""
    long = [speech.even(list(word), np.full(2 * len(word) + 3, 1.0))[2:-1].sum() for word in ("ʃalaʃa", "ʃalaʃt")]
    assert long[0] > 1.15 * long[1]


def test_breaths_go_and_words_stay():
    sounds, lengths = list("ba, ba"), np.full(15, 10.0)
    at = lambda i: int(lengths[:i].sum() * 256)  # noqa: E731
    speech_ = np.full(int(lengths.sum()) * 256, 0.002, np.float32)  # the noise of a breath
    for start, end in ((at(2), at(6)), (at(10), at(14))):
        speech_[start:end] = 0.3 * np.sin(np.arange(end - start) / 5)
    out = speech.without_breaths(speech_, sounds, lengths)
    pause, word = slice(at(7), at(9)), slice(at(3), at(5))
    assert abs(out[pause]).max() < 0.0001 and np.array_equal(out[word], speech_[word])


@pytest.mark.parametrize("level", [0.01, 0.5])
def test_all_voices_are_equally_loud(monkeypatch, level):
    written = {}
    monkeypatch.setitem(
        sys.modules,
        "soundfile",
        types.SimpleNamespace(write=lambda path, sound, rate: written.update(sound=sound, rate=rate)),
    )
    sound = np.concatenate([np.zeros(24000), level * np.sin(np.arange(24000) / 10)])  # half of it a pause
    speech.save_speech("x.wav", sound, 24000)
    loud = np.sqrt((written["sound"][24000:] ** 2).mean())
    assert 20 * np.log10(loud) == pytest.approx(speech.LOUDNESS, abs=0.3) and written["rate"] == 24000
    speech.save_speech("x.wav", 0.0001 * sound / level, 24000)  # "……": only noise
    assert abs(written["sound"]).max() < 0.0001


def test_only_the_newest_request_is_played(monkeypatch):
    started, ended = [], []

    class Process:
        def __init__(self, command):
            started.append(command[-1])

        def poll(self):
            return None

        def terminate(self):
            ended.append(started[-1])

    monkeypatch.setattr(speech.subprocess, "Popen", Process)
    player = speech.Player()
    first = player.stop()
    assert player.start("a.wav", first)
    second = player.stop()
    assert ended == ["a.wav"] and player.start("late.wav", first) is None
    assert player.start("b.wav", second) and started == ["a.wav", "b.wav"]


def test_a_voice_that_fails_is_told(monkeypatch):
    told = []
    monkeypatch.setattr(speech, "emit", lambda _, event, **d: told.append((event, d["state"], d.get("message"))))
    monkeypatch.setattr(speech, "player", speech.Player())

    def broken(*_):
        raise RuntimeError("VOICEVOX does not start")

    monkeypatch.setattr(speech, "japanese_voice", broken)
    speech.op_speak({"id": 1, "lang": "ja", "text": "猫。"}, speech.player.stop())
    assert told == [("speech", "error", "Speech failed: VOICEVOX does not start")]


def test_sentences_are_played_in_order(monkeypatch):
    told, played, there = [], [], []
    monkeypatch.setattr(speech, "emit", lambda _, event, **d: told.append(d["state"]))
    monkeypatch.setattr(speech, "player", speech.Player())

    def voice(text, path, _ipa, who):
        assert who == "female"
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def play(command):
        with open(command[-1], encoding="utf-8") as f:
            played.append(f.read())
        there.append(Path(command[-1]).parent)
        assert len(played) == 1 or not (there[-1] / "0.wav").exists()  # they are in memory: a long text would fill it
        return types.SimpleNamespace(poll=lambda: 0, wait=lambda: told.append("played"))

    monkeypatch.setattr(speech, "hebrew_voice", voice)
    monkeypatch.setattr(speech.subprocess, "Popen", play)
    speech.op_speak({"id": 1, "lang": "he", "text": "שלום. מה נשמע?"}, speech.player.stop())
    assert [p.strip() for p in played] == ["שלום.", "מה נשמע?"]
    assert told == ["playing", "played"] * 2 + ["done"] and not there[0].exists()


def test_a_voice_that_is_stopped_says_nothing_more(monkeypatch):
    told, played, voices = [], [], []
    monkeypatch.setattr(speech, "emit", lambda _, event, **d: told.append(d["state"]))
    monkeypatch.setattr(speech, "player", speech.Player())
    monkeypatch.setattr(speech, "hebrew_voice", lambda text, path, _, who: voices.append(who) or Path(path).touch())

    def play(command):
        played.append(command[-1])
        assert os.path.dirname(command[-1]) == speech.player.folder
        return types.SimpleNamespace(poll=lambda: 0, wait=speech.player.stop)

    monkeypatch.setattr(speech.subprocess, "Popen", play)
    old = speech.player.stop()
    speech.player.stop()
    speech.op_speak({"id": 1, "lang": "he", "text": "שלום."}, old)  # there is a newer one already
    assert not played and not told
    for count, text in enumerate(("שלום.", "שלום. מה נשמע?"), 1):
        speech.op_speak({"id": 2, "lang": "he", "text": text, "voice": "male"}, speech.player.stop())
        assert len(played) == len(told) == count and set(told) == {"playing"}
    assert set(voices) == {"male"}


def test_a_worker_that_ends_leaves_no_sound_behind(tmp_path):
    player, folder = speech.Player(), tmp_path / "sound"
    player.clean_up()  # it has said nothing yet
    folder.mkdir()
    (folder / "0.wav").touch()
    player.folder = str(folder)
    player.clean_up()
    assert not folder.exists()


# --- what a Hebrew text sounds like, as far as phonikud is not needed ---
def in_words(text):
    for pattern, to in pronounce.IN_WORDS:
        text = pattern.sub(to, text)
    return text


@pytest.fixture
def wordlist(monkeypatch):
    """{word: its readings}, each made of what is said of it."""
    words = {}

    def options(word):
        return tuple(
            types.SimpleNamespace(
                prefix="",
                morph_anchor=True,
                row={
                    "root": "",
                    "loazi_word": False,
                    "aramaic": False,
                    "lex_maleh": word,
                    "morph": types.SimpleNamespace(
                        **{**dict.fromkeys(("pos", "gender", "number", "tense", "binyan")), **morph}
                    ),
                },
            )
            for morph in words.get(word, [])
        )

    monkeypatch.setattr(pronounce, "word_options", options)
    return words


@pytest.mark.parametrize(
    "text, words",
    [
        ('ד"ר לוי', "דוקטור לוי"),
        ('לד"ר לוי', "לדוקטור לוי"),
        ('צה"ל', 'צה"ל'),  # read as a word
        ("ב-3.5.2024", "ב-3 במאי 2024"),
        ("1/2 שעה", "חצי שעה"),
        ("3 1/2 שעות", "3 וחצי שעות"),
        ("5,000 איש", "5000 איש"),
        ("₪50", "50  שקל"),
        ("$3 מיליון", "3 מיליון  דולר"),
        ("12.50 ₪", "12  שקל ו-50"),
        ("20%", "20 אחוז"),
        ("ניצחנו 2:1", "ניצחנו 2, 1"),
        ("בשעה 14:30", "בשעה 14:30"),  # phonikud knows the time
        ("מה-iPhone", "מה- iPhone"),
        ("של-iPhone", "של-iPhone"),
    ],
)
def test_signs_and_abbreviations_in_words(wordlist, text, words):
    assert re.sub(" +", " ", in_words(text)).strip() == re.sub(" +", " ", words)


def test_ordinals_take_the_gender_of_the_noun(wordlist):
    wordlist["מקום"] = [{"pos": "NOUN", "gender": "MASCULINE"}]
    wordlist["קומה"] = [{"pos": "NOUN", "gender": "FEMININE"}]
    assert in_words("המקום ה-1") == "המקום הראשון" and in_words("הקומה ה-5") == "הקומה החמישית"
    assert in_words("הקומה ה-2") == "הקומה השנייה" and in_words("הדבר ה-2") == "הדבר ה-2"


def test_phonikud_gets_only_what_it_can_read():
    before = "אמר[י]: בית־ספר; ב-2010"
    after = pronounce.for_phonikud(before)
    assert after == "אמר(י), בית-ספר, ב 2010" and len(after) == len(before)
    assert pronounce.plain_quotes("צה״ל ג׳ורג׳") == "צה\"ל ג'ורג'"


@pytest.mark.parametrize(
    "ipa, right",
    [
        ("ʃamajˈim", "ʃamˈajim"),
        ("χajˈim", "χajˈim"),  # life
        ("tapuˈaχ", "tapˈuaχ"),
        ("ʁˈuaχ", "ʁˈuaχ"),
        ("laχˈa", "leχˈa"),
        ("ʃavˈu ʁˈeɡa", "ʃvˈu ʁˈeɡa"),
    ],
)
def test_wrong_stress(ipa, right):
    assert pronounce.corrected(ipa) == right


def test_a_text_that_speaks_to_a_woman():
    his = "מַה שְׁלוֹמְךָ"
    hers = pronounce.as_to_a_woman(["אַתְּ כָּאן.", his])[1]
    assert hers == "מַה שְׁלוֹמֵךְ"
    assert pronounce.as_to_a_woman(["אתה כאן.", "אַתְּ כָּאן.", his])[2] == his  # to both
    assert pronounce.as_to_a_woman([his]) == [his]


def test_they_ran_or_they_wanted(wordlist):
    wordlist["לאכול"] = [{"tense": "TOINFINITIVE"}]
    match = lambda after: re.match("(ו?)רצו (.*)", f"ורצו {after}")  # noqa: E731
    assert pronounce.they_ran(match("לאכול")) == "veʁatsˈu" and pronounce.they_ran(match("לבית")) == "veʁˈatsu"


def test_english_words_as_an_israeli_says_them(monkeypatch):
    asked = []

    def espeak(command, **_):
        asked.append(command[-2:])
        return types.SimpleNamespace(stdout="θˈɹiː wˈɜːld\n")

    monkeypatch.setattr(pronounce.subprocess, "run", espeak)
    pronounce.english.cache_clear()
    assert pronounce.english("-three") == "tʁˈi wˈeld" and asked == [["--", "-three"]]  # never an option
    pronounce.english.cache_clear()
    monkeypatch.setattr(pronounce.subprocess, "run", lambda *_, **__: (_ for _ in ()).throw(FileNotFoundError()))
    assert pronounce.english("three") == ""
    pronounce.english.cache_clear()


def same(a, b):
    """The marks of a letter may stand in any order."""
    return unicodedata.normalize("NFC", a) == unicodedata.normalize("NFC", b)


@pytest.mark.parametrize(
    "marked, right",
    [
        ("סָבָבָה", "סַבַּבָּה"),  # slang that the models do not know
        ("אֵלֶייךָ", "אֵלַייִךְ"),
        ("חַיֶּיךָ", "חַיֶּיךָ"),
        ("לְךְ", "לָךְ"),
        ("שֶׁלְךְ", "שֶׁלָךְ"),
        ("שְׁלוֹמְךְ", "שְׁלוֹמֵךְ"),
        ("הִנֶּה הוּא", "הִנֵּה הוּא"),
        ("בּוֹא הִנֵּה", "בּוֹא הֵנָּה"),
        ("תִּרְאִי לִי", "תַּרְאִי לִי"),  # show me, not "you will see"
        ("תִּרְאִי אוֹתִי", "תִּרְאִי אוֹתִי"),
        ("שָׁלוֹם", "שָׁלוֹם"),
    ],
)
def test_what_both_models_for_nikud_get_wrong(wordlist, marked, right):
    assert same(pronounce.mended_nikud(marked), right)


def test_speak_as_a_request_or_as_the_past(wordlist):
    assert same(pronounce.mended_nikud("סִפְּרוּ"), "סִפְּרוּ")
    wordlist["ספרו"] = [{"tense": "IMPERATIVE", "binyan": "PIEL"}]
    assert same(pronounce.mended_nikud("סִפְּרוּ"), "סַפְּרוּ")
    wordlist["ספרו"] = [{"tense": "PAST", "binyan": "PIEL"}]
    assert same(pronounce.mended_nikud("סִפְּרוּ"), "סִפְּרוּ")


STRESS, SPOKEN = "\u05ab", "\u05bd"


@pytest.mark.parametrize(
    "marked, right",
    [
        ("בְּ|בַיִת", f"בְּ{SPOKEN}|בַיִת"),  # be-, not b-
        ("מִ|אַבָּא", "מֵ|אַבָּא"),  # me'aba
        ("מִ|בַּיִת", "מִ|בַּיִת"),
        (f"סוֹפֶרֶ{STRESS}ת", f"סוֹפֶ{STRESS}רֶת"),  # soféret
        (f"יַלְדָּ{STRESS}ה", f"יַלְדָּ{STRESS}ה"),
        ("נִסְגְּרָה", f"נִסְגְּ{SPOKEN}רָה"),  # nisgerá: of two shvas the second is spoken
        ("אַנְגְּלִית", "אַנְגְּלִית"),  # a loan has no root
    ],
)
def test_what_phonikud_leaves_out(monkeypatch, marked, right):
    monkeypatch.setattr(pronounce, "native", lambda word: word != "אנגלית")
    marked = re.sub("([\u05b0-\u05bb])\u05bc", "\u05bc\\1", marked)  # phonikud writes the dagesh first
    assert same(pronounce.WORD.sub(pronounce.as_spoken, marked), right)


@pytest.mark.parametrize(
    "his, hers",
    [
        ("אָמַרְתָּ", "אָמַרְתְּ"),
        ("עָלֶיךָ", "עָלַיִךְ"),
        ("כָּמוֹךָ", "כָּמוֹךְ"),
        ("שֶׁלְּךָ", "שֶׁלָּךְ"),
        ("בֵּיתְךָ", "בֵּיתֵךְ"),
        ("אַתָּה", "אַתָּה"),
        ("יֶלֶד", "יֶלֶד"),
    ],
)
def test_words_for_a_man_and_for_a_woman(his, hers):
    assert same(pronounce.as_to_a_woman(["אַתְּ כָּאן.", his])[1], hers)


@pytest.mark.parametrize(
    "text, right",
    [("חמודה, מה שלומך?", True), ("תגידי לי", True), ("בואי הנה", True), ("הילדה כאן", False), ("אתה חמודה", False)],
)
def test_who_is_spoken_to(wordlist, text, right):
    wordlist["תגידי"] = [{"tense": "FUTURE"}]
    his = "אָמַרְתָּ"
    assert (pronounce.as_to_a_woman([text, his])[1] != his) == right


def test_counting(wordlist):
    wordlist["ילדים"] = [{"pos": "NOUN", "gender": "MASCULINE", "number": "PLURAL"}]
    wordlist["ילדות"] = [{"pos": "NOUN", "gender": "FEMININE", "number": "PLURAL"}]
    wordlist["שנה"] = [{"pos": "NOUN", "gender": "FEMININE", "number": "SINGULAR"}]
    wordlist["שיעור"] = [{"pos": "NOUN", "gender": "MASCULINE", "number": "SINGULAR"}]
    wordlist["ילד"] = wordlist["שיעור"]
    he, she = pronounce.ONES[True], pronounce.ONES[False]
    assert (pronounce.counted(3, "ילדים"), pronounce.counted(3, "ילדות")) == (he[3], she[3])
    assert (pronounce.counted(2, "ילדים"), pronounce.counted(2, "ילדות")) == ("ʃnˈej", "ʃtˈej")
    assert pronounce.counted(20, "שנה") == "ʔesʁˈim" and pronounce.counted(9, "שיעור") == ""  # lesson 9
    assert pronounce.counted(1, "ילד") == "ʔeχˈad" and pronounce.counted(1, "ילדות") == ""
    assert pronounce.counted(3, "בינואר") == he[3] and pronounce.counted(1995, "ילדים") == ""


def test_prefixes_before_foreign_words():
    assert [pronounce.several(p) for p in ("מה", "ש", "וכש")] == ["meha", "ʃe", "vekʃe"]


def test_a_number_digit_by_digit():
    said = pronounce.digits(re.match(".*", "*24-5"))
    assert said == " [x](/koχavˈit ʃtˈajim ʔˈaʁba, χamˈeʃ/) "
