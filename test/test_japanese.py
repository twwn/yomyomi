"""Japanese without the dictionaries: readings over kanji, what small words do, and some of the rules for wrong cuts.
Each of those rules has a sentence in share/yomyomi/selftest/cuts-ja.txt, for which the dictionaries are needed."""

import re
from types import SimpleNamespace

import pytest
from conftest import SHARE

pytest.importorskip("numpy")
from yomi import japanese, recut
from yomi.dictionaries import Entry
from yomi.forms import copula


@pytest.mark.parametrize(
    "text, kana, ruby",
    [
        ("食べる", "たべる", [["食", "た"], ["べる", ""]]),
        ("ごはん", "ごはん", [["ごはん", ""]]),
        ("お見舞い", "おみまい", [["お", ""], ["見舞", "みま"], ["い", ""]]),
    ],
)
def test_furigana_stand_over_the_kanji_only(text, kana, ruby):
    assert [list(r) for r in japanese.furigana(text, kana)] == ruby


@pytest.mark.parametrize(
    "text, kana, right",
    [
        ("行ってきます", "いっていきます", "いってきます"),
        ("四時半", "よんじはん", "よじはん"),
        ("七時半", "ななじはん", "しちじはん"),
        ("お腹空いてる", "おなかがすいてる", "おなかすいてる"),
        ("じゃない", "ではない", "じゃない"),
        ("早すぎた", "はやいすぎた", "はやすぎた"),
        ("行きたがる", "いきたいがる", "いきたがる"),
        ("行きたいが", "いきたいが", "いきたいが"),
    ],
)
def test_slips_in_readings(text, kana, right):
    assert japanese.mended_reading(text, kana) == right


def word(s, pos, *form):
    return {"s": s, "pos": pos, "form": list(form)}


@pytest.mark.parametrize(
    "text, after, previous, does",
    [
        ("の", "本", word("私", "pronoun"), "of"),
        ("の", "？", word("行く", "godan verb"), "ends a question or explanation"),
        ("の", "が好き", word("泳ぐ", "godan verb"), "makes a noun of what is before it"),
        ("の", "人", word("多く", "i-adjective"), "of"),
        ("な", "。", word("帰り", "godan verb", "Continuative (~i): stem"), japanese.SOFT_COMMAND),
        ("な", "よ。", word("する", "suru verb"), "don't …!"),
        ("な", "。", word("高い", "i-adjective"), "feeling, said to oneself"),
        ("か", "。", word("行く", "godan verb"), "question"),
        ("とは", "。", None, "to think that …!"),
        ("で", "あった", word("猫", "noun"), "with ある: is (written style)"),
    ],
)
def test_what_a_small_word_does(text, after, previous, does):
    got = japanese.short_of(text, text, [], japanese.PARTICLES.get(text, ""), after, previous)
    assert got.startswith(does)


@pytest.mark.parametrize(
    "form, says",
    [
        ([], "is"),
        (["Past (~ta) (だった): did/was"], "was"),
        (["Negative (じゃない): not"], "is not"),
        (["Negative (じゃない): not", "Past (~ta) (かった): did/was"], "was not"),
        (["Conjunctive (~te) (で)"], "is, and"),
        (["Conditional (~tara) (だったら): if/when"], "if it is; as for"),
    ],
)
def test_the_copula_in_words(form, says):
    assert copula(form) == says


# --- wrong cuts ---
def piece(text, seq=1):
    nothing = dict.fromkeys(("conjugations", "alternative", "components", "meant"))
    return SimpleNamespace(text=text, kana=text, seq=seq, **nothing)


@pytest.fixture
def cuts(monkeypatch):
    """What recut() makes of these words: [(text, entry), ...]. No dictionary: each word is one, and stays as it is."""

    def merged(text, kana, entry, form):
        return SimpleNamespace(**{**vars(piece(text, entry)), "kana": kana, "meant": (entry, form)})

    for name, value in {
        "merged": merged,
        "cut_small": lambda text: [piece(text)],
        "common_word": lambda w: w,
        "could_be_name": lambda w: False,
        "is_common": lambda *_: True,
        "senses_of": lambda *_: [],
        "tags": lambda *_: [],
        "entries": lambda *_: [],
        "entry_with": lambda *_: 7,
        "root_of": lambda *_: None,
    }.items():
        monkeypatch.setattr(recut, name, value)
    return lambda *texts: [(w.text, w.seq) for w in recut.recut([piece(t) for t in texts])]


@pytest.mark.parametrize(
    "texts, right",
    [
        (["電車", "きた", "。"], [("電車", 1), ("きた", Entry.COME), ("。", 1)]),
        (["駅", "の", "きた", "。"], [("駅", 1), ("の", 1), ("きた", 1), ("。", 1)]),  # the north
        (["お", "代わり", "！"], [("お代わり", Entry.AGAIN), ("！", 1)]),
        (["もう", "や", "だ"], [("もう", 1), ("や", Entry.NO), ("だ", 1)]),
        (["東京", "生", "まれ"], [("東京", 1), ("生まれ", 7)]),
        (["俺", "ももう", "行く"], [("俺", 1), ("も", 1), ("もう", 1), ("行く", 1)]),
        (["それ", "で", "ももう", "いい"], [("それ", 1), ("でも", 1), ("もう", 1), ("いい", 1)]),
        (["猫", "が", "いる"], [("猫", 1), ("が", 1), ("いる", 1)]),
    ],
)
def test_wrong_cuts(cuts, texts, right):
    assert cuts(*texts) == right


def test_every_rule_is_asked():
    written = re.findall(r"^@rule\ndef (\w+)", (SHARE / "yomi/recut.py").read_text(encoding="utf-8"), re.MULTILINE)
    assert [mend.__name__ for mend in recut.RULES] == written and len(written) > 40
