"""Japanese words with several readings: yomi/readings.py, which asks a language model, and the rules of yomi/homographs.py."""

import types

import pytest
from yomi import readings
from yomi.homographs import horn_or_corner, reading_starts


@pytest.fixture
def model(server, monkeypatch):
    """A stand-in for Ollama, that reads every sentence as いちば."""
    monkeypatch.setattr(readings, "READING_MODEL", "small")
    monkeypatch.setattr(readings, "OLLAMA", server.address)
    monkeypatch.setattr(readings, "_heard", {})
    monkeypatch.setattr(readings, "_asked", 0)
    monkeypatch.setattr(readings, "PAUSE", 0)
    server.reply = lambda what, data: (200, {"response": "いちば"})
    return server


def prompts(server):
    return [data.get("prompt") for _, data in server.asked]


def settled():
    """After everything that Ahead still had to do."""
    readings.Ahead.pause.join(10)
    readings.Ahead.pool.submit(int).result(10)


# --- laying the sentence in kana along the words ---
@pytest.mark.parametrize(
    "words, whole, parts",
    [
        (["あさ", "の", "しじょう"], "あさのいちば", ["アサ", "ノ", "イチバ"]),
        (["いちば", "を"], "いちばを", ["イチバ", "オ"]),  # を and お sound alike
        (["おとな", "に"], "おとなに", ["オトナ", "ニ"]),
    ],
)
def test_each_word_gets_its_part(words, whole, parts):
    assert [ways[0] for ways in readings.meant(words, whole)] == parts


def test_letters_between_two_words_can_belong_to_both():
    first, second = readings.meant(["か", "き"], "かんき")
    assert "カン" in first and "キ" in second and "ンキ" in second


def test_without_an_answer_no_word_has_a_part():
    assert readings.meant(["いちば", "を"], None) == [(), ()]


# --- asking ---
def test_a_sentence_is_asked_once(model):
    assert readings.ask("市場") == readings.ask("市場") == "いちば"
    (asked,) = model.asked
    assert asked[0] == "generate" and asked[1]["prompt"] == "市場<sep>" and asked[1]["raw"]


def test_sentences_without_kanji_and_endless_ones_are_not_asked(model):
    with readings.Ahead(["ねこ。", "市" * 201, "市場"]) as ahead:
        assert [ahead[n] for n in range(3)] == [None, None, "いちば"]
    settled()
    assert prompts(model) == ["市場<sep>"]


def test_after_one_failure_the_text_goes_on_without_it(model, capsys):
    model.reply = lambda what, data: (404, {"error": "model 'small' not found"})
    with readings.Ahead(["市場", "寒気"]) as ahead:
        assert [ahead[0], ahead[1]] == [None, None]
    settled()
    assert len(model.asked) == 1 and "readings: ValueError at" in capsys.readouterr().err


def test_nothing_is_asked_without_a_model(model, monkeypatch):
    monkeypatch.setattr(readings, "READING_MODEL", "")
    with readings.Ahead(["市場"]) as ahead:
        assert ahead[0] is None
    settled()
    assert model.asked == []


def test_a_text_that_is_not_wanted_any_more_is_not_asked(model):
    with readings.Ahead([]) as ahead:
        pass
    assert ahead.one("市場") is None and model.asked == []


def test_the_model_is_loaded_again_before_its_memory_grows(model, monkeypatch):
    monkeypatch.setattr(readings, "FULL", 3)
    for n in range(4):
        readings.ask(f"市{n}")
    assert [data["keep_alive"] == 0 for _, data in model.asked] == [False, False, False, True, False]


def test_a_long_text_leaves_it_ready_for_the_next(model, monkeypatch):
    monkeypatch.setattr(readings, "HALF_FULL", 2)
    with readings.Ahead(["市場", "寒気"]) as ahead:
        ahead[1]
    settled()
    assert prompts(model) == ["市場<sep>", "寒気<sep>", None, None]
    assert [data["keep_alive"] == 0 for _, data in model.asked[2:]] == [True, False]


def test_it_stays_loaded_while_line_after_line_is_asked(model, monkeypatch):
    monkeypatch.setattr(readings, "HALF_FULL", 1)
    monkeypatch.setattr(readings, "PAUSE", 0.5)
    for line in "市場", "寒気":
        with readings.Ahead([line]) as ahead:
            ahead[0]
    assert prompts(model) == ["市場<sep>", "寒気<sep>"]
    settled()
    assert prompts(model) == ["市場<sep>", "寒気<sep>", None, None]


# --- the rules ---
@pytest.mark.parametrize(
    "before, word, after, start",
    [
        ("仕事を", "止めた", "。", "や"),
        ("車を", "止めた", "。", None),
        ("もう", "止めて", "!", "や"),
        ("", "辛い", "思い出", "つら"),
        ("", "辛い", "料理", None),
        ("", "十分", "待った", "じゅっ"),
        ("これで", "十分", "だ", None),
        ("", "一寸", "待って", "ちょ"),
        ("", "一寸", "法師", "いっ"),
        ("", "一月", "ほど", "ひと"),
        ("", "一分", "待って", "いっぷ"),
        ("", "一分", "の隙もない", "いちぶ"),
        ("", "一月", "に会う", "いち"),
        ("この席は", "空いている", "", "あ"),
        ("おなかが", "空いた", "", "す"),
        ("", "臭いがする", "", None),
        ("二", "頭", "の牛", None),
        ("", "頭", "が痛い", "あたま"),
        ("", "猫", "がいる", None),
    ],
)
def test_the_neighbours_tell_the_reading(before, word, after, start):
    assert reading_starts(word, before, after) == start


def test_horns_and_corners():
    assert (horn_or_corner("鹿の", "は硬い"), horn_or_corner("次の", "を曲がる")) == ("つの", "かど")


# --- which readings are taken ---
@pytest.fixture
def as_meant(monkeypatch):
    japanese = pytest.importorskip("yomi.japanese")
    known = {
        "市場": [(1, "しじょう"), (2, "いちば")],
        "会社": [(3, "かいしゃ")],
        "五分": [(6, "ごふん"), (7, "ごぶ")],
        "一行": [(8, "いっこう"), (9, "いちぎょう")],
        "人気": [(4, "にんき"), (5, "ひとけ")],
    }
    monkeypatch.setattr(japanese, "entries", lambda text: known.get(text, []))
    monkeypatch.setattr(japanese, "seq_of", lambda w: known[w.text][0][0])
    monkeypatch.setattr(japanese, "kana_of", lambda w: known[w.text][0][1])

    def meant(sentence, word, *ways):
        w = types.SimpleNamespace(text=word, components=[], alternative=False)
        found = japanese.as_meant(w, sentence, sentence.index(word), ways)
        return found and found[1:]

    return meant


def test_a_reading_that_the_dictionary_knows_is_taken(as_meant):
    assert as_meant("朝の市場", "市場", "イチバ") == (2, "いちば")
    assert as_meant("朝の市場", "市場", "ノイチバ", "イチバ") == (2, "いちば")


def test_a_reading_that_it_does_not_know_is_not(as_meant):
    assert as_meant("朝の市場", "市場", "マーケット") is None and as_meant("朝の市場", "市場") is None


def test_the_second_part_of_a_word_may_be_voiced(as_meant):
    assert as_meant("株式会社", "会社", "ガイシャ") == (None, "がいしゃ")
    assert as_meant("、会社", "会社", "ガイシャ") is None


def test_numbers_keep_the_reading_of_their_counter(as_meant):
    assert as_meant("五分待つ", "五分", "ゴブ") is None
    assert as_meant("一行を読む", "一行", "イチギョウ") == (9, "いちぎょう")


def test_a_reading_that_is_confirmed_keeps_its_entry(as_meant):
    assert as_meant("海外市場", "市場", "シジョウ") == (None, "しじょう")


def test_ninki_and_hitoke_have_rules_of_their_own(as_meant):
    assert as_meant("人気の店", "人気", "ヒトケ") is None
