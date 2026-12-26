"""Accents, kanji and forms of Japanese words, with small dictionaries of their own."""

import sqlite3
from types import SimpleNamespace

import pytest
from yomi import cuts, dictionaries, forms


@pytest.fixture
def japanese(monkeypatch):
    """japanese.db with these accents and kanji."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE accent (word TEXT, kana TEXT, accents TEXT, source TEXT);
        CREATE TABLE kanji (kanji TEXT PRIMARY KEY, meanings TEXT, ons TEXT, kuns TEXT, grade INT, strokes INT);
        INSERT INTO accent VALUES ('天気', 'てんき', '1', ''), ('静か', 'しずか', '1', ''), ('', 'ねこ', '1', ''),
            ('開ける', 'あける', '3,0', ''), ('橋', 'はし', '2', ''), ('箸', 'はし', '1', ''), ('桜', 'さくら', '0', '');
        INSERT INTO kanji VALUES ('猫', 'cat; feline; puss; tom; kitty', 'ビョウ', 'ねこ', 8, 11),
            ('天', 'heavens; sky', 'テン', 'あまつ、あめ、あま', 1, 4);""")
    monkeypatch.setattr(dictionaries, "japanese_db", lambda: db)
    monkeypatch.setattr(dictionaries, "own_meanings", lambda: {"天": ["sky", "My course"], "鷹": ["hawk"]})
    dictionaries.kanjidic.cache_clear()
    yield
    db.close()
    dictionaries.kanjidic.cache_clear()


@pytest.mark.parametrize(
    "entry, kana, inflects, accents, accent",
    [
        ("天気 【てんき】", "テンキ", False, [1], 1),
        ("天気 【てんき】", "てんきよ", False, [1], None),  # not in this form
        ("静かに 【しずかに】", "しずかに", False, [1], 1),  # as 静か
        ("猫 【ねこ】", "ねこ", False, [1], 1),  # an entry of the user for all words with this reading
        ("開ける 【あける】", "あける", True, [0], 0),
        ("開ける 【あける】", "あける", False, [3, 0], 3),
        ("さくら", "さくら", False, [0], 0),  # all that sound like this have the same
        ("ハシ", "はし", False, None, None),  # 橋 or 箸
        ("CD", "しーでぃー", False, None, None),
    ],
)
def test_pitch(japanese, entry, kana, inflects, accents, accent):
    got = dictionaries.pitch(entry, kana, inflects)
    assert (got and (got["accents"], got["accent"])) == (accents and (accents, accent))


def test_morae(japanese):
    assert dictionaries.pitch("天気 【てんき】", "てんき")["morae"] == ["て", "ん", "き"]


def test_meanings_of_kanji(japanese):
    found = dictionaries.kanji_meanings("猫と天と鷹と鰯と猫")
    assert list(found) == ["猫", "天", "鷹"]
    assert found["猫"]["meanings"] == "cat, feline, puss, tom" and "source" not in found["猫"]
    assert (found["天"]["meanings"], found["天"]["source"], found["天"]["strokes"]) == ("sky", "My course", 4)
    assert found["鷹"] == {"meanings": "hawk", "source": ""}  # the user's list alone


def test_the_list_of_the_user(monkeypatch, tmp_path):
    monkeypatch.setattr(dictionaries, "FILE", str(tmp_path / "settings.toml"))
    read = dictionaries.own_meanings.__wrapped__
    assert read() == {}
    (tmp_path / "kanji.tsv").write_text("漢\tChinese\tMy course\n\n字\tletter\n語\n", encoding="utf-8")
    assert read() == {"漢": ["Chinese", "My course"], "字": ["letter"]}


def test_chinese_readings(japanese):
    assert dictionaries.chinese("猫", "びょう") and not dictionaries.chinese("猫", "ねこ")
    assert not dictionaries.chinese("鰯", "いわし")


# --- the form of a word ---
def word(text, components=(), conjugations="root", alternative=False):
    return SimpleNamespace(text=text, seq=1, components=components, conjugations=conjugations, alternative=alternative)


@pytest.mark.parametrize(
    "text, pos, steps, after, words",
    [
        ("帰れる", ["v5r"], ["Potential/Passive (れる): can do / is done (to)"], "", ["Potential (れる): can do"]),
        ("食べられる", ["v1"], [forms.VOICE[5]], "", ["Potential/Passive (られる): can do / is done (to)"]),
        ("食べ", ["v1"], ["Continuative (~i): and (stem)"], "、寝た", ["Continuative (~i): and"]),
        ("食べ", ["v1"], ["Continuative (~i): and (stem)"], "方", ["Continuative (~i): stem"]),
        ("買ってきた", ["v5u"], ["いく (is becoming)"], "", [forms.CAME]),
        ("買っていく", ["v5u"], ["いく (is becoming)"], "", ["いく: away from here; or from now on"]),
        ("食べとく", ["v1"], ["とく (for now)"], "", ["とく, for ておく: in advance, or leaves it so"]),
        ("行かん", ["v5k-s"], ["ん"], "", ["ん, for ない"]),
        ("行くな", ["v5k-s"], ["Negative (な): not"], "", ["な: don't …!"]),
        # polite and a request are one, not two steps
        ("行きなさい", ["v5k-s"], ["Polite (~masu)", "Imperative (なさい): do!"], "",
         ["Imperative (なさい): do! (a firm order, to a child or pupil)"]),
        ("行けます", ["v5k-s"], ["Polite (~masu)", "Potential (る): can do"], "", ["Potential: can do", "Polite (~masu)"]),
    ],
)  # fmt: skip
def test_the_steps_to_a_form(text, pos, steps, after, words):
    assert forms.mended(steps, word(text), pos, after) == words


@pytest.mark.parametrize(
    "form, words",
    [
        (["Non-past"], "is"),  # だ
        (["Past"], "was"),
        (["Negative (~nai): not"], "is not"),
        (["Negative (~nai): not", "Past (~ta): did/was"], "was not"),
        (["Conjunctive"], "is, and"),
        (["Negative", "Conjunctive"], "is not, and"),
        (["Provisional"], "if it is; as for"),  # なら
        (["Conditional"], "if it is; as for"),
        (["Negative", "Conditional"], "if it is not"),
        (["Volitional"], "probably (is)"),
    ],
)
def test_the_forms_of_da(form, words):
    assert forms.copula(form) == words


def test_the_voice_that_himotoki_leaves_out(monkeypatch):
    monkeypatch.setattr(forms, "last_voice", lambda seq, conjugations: forms.VOICE[5])
    steps = ["Polite (~masu)", "Negative (~nai): not"]
    assert forms.in_order(steps, word("行けません", conjugations=[7])) == [forms.VOICE[5], *steps]
    assert forms.in_order(steps, word("行きません")) == steps


# --- spoken words that are taken out first ---
@pytest.fixture
def cut(monkeypatch):
    """What spoken() makes of a sentence; what is between those words stays in one piece."""

    def merged(text, kana, entry, form):
        return SimpleNamespace(text=text, kana=kana, seq=entry, form=form)

    monkeypatch.setattr(cuts, "merged", merged)
    monkeypatch.setattr(cuts, "cut", lambda part, heard=None: [merged(part, part, 1, [])])
    monkeypatch.setattr(cuts, "cut_small", lambda part: [merged(part, part, f"entry of {part}", [])])
    monkeypatch.setattr(cuts, "entry_with", lambda spelling, reading, other: f"entry of {spelling}")
    return lambda sentence: [(w.text, w.seq) for w in cuts.spoken(sentence, None)]


@pytest.mark.parametrize(
    "sentence, words",
    [
        ("すげえ！", [("すげえ", "entry of すごい"), ("！", 1)]),
        ("俺がすげー", [("俺が", 1), ("すげー", "entry of すごい")]),
        ("いてえ", [("いてえ", "entry of 痛い")]),
        ("今日はええ天気や。", [("今日はええ天気や。", 1)]),  # not はええ for 早い
        ("はええな", [("はええ", "entry of はやい"), ("な", 1)]),
        ("はなちゃんは", [("はな", None), ("ちゃんは", 1)]),
        ("はなさんざ", [("はなさんざ", 1)]),
        ("健太くんちに", [("健太くん", 1), ("ち", cuts.Entry.HOME), ("に", 1)]),
        ("本っ当に", [("本っ当", "entry of 本当"), ("に", 1)]),
        ("へえー、そう", [("へえー", cuts.Entry.OH), ("、そう", 1)]),
        ("おじさんが", [("おじさん", 2261490), ("が", 1)]),
        ("猫がいる", [("猫がいる", 1)]),
    ],
)
def test_spoken_words(cut, sentence, words):
    assert cut(sentence) == words


def test_a_stressed_word_keeps_its_length(cut):
    assert cuts.spoken("絶っっ対", None)[0].kana == "ぜっっったい"
