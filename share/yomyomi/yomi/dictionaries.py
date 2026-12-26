"""The dictionaries for Japanese: JMdict as himotoki has it, and japanese.db with the pitch accents and the kanji."""

import functools
import os
import re
import sqlite3

from .core import BASE, KANJI, once, to_hiragana
from .settings import FILE

MORA = re.compile(".[ャュョァィゥェォヮゃゅょぁぃぅぇぉゎ]?")

ALL_KANJI = re.compile(f"[{KANJI}々]+")

NUMBER = re.compile("[0-9０-９〇一二三四五六七八九十百千万億数何]+")


class Entry:
    """Entries of JMdict by their numbers, most of them such that himotoki takes for others."""

    AGAIN = 1612800  # おかわり
    AH = 1565440  # ああ, not that in ああいう
    APPARITION = 2143630  # あやかし, for JMdict only in kana
    BESIDES = 1208840  # 且つ
    BY = 1012170  # までに
    CAN = 1340450  # できる
    COME = 1547720  # 来る
    DO = 1157170  # する
    ENTER = 1465580  # 入る as いる
    GOOD = 2820690  # いい
    GOODNIGHT = 1001780  # おやすみなさい
    HEY = 1001200  # おい, not 老い
    HAVING = 1155020  # 以て
    HOME = 2220300  # ち as in 俺んち, ん家
    IF = 1009470  # なら, not な, "I", with ら
    IS = 2089020  # だ
    KUN = 1247260  # くん, not 訓
    LEAVE_ALONE = 1516480  # ほっとく
    LIKE = 2016410  # みたい
    LOOK_HERE = 1612640  # あのさ, あのね
    NO = 2857380  # いや, not 家
    NOT_AT_ALL = 1583250  # いえ
    OH = 2019590  # へえ
    OPEN = 1586270  # 空く as あく
    PRESENCE = 1367020  # 人気 as ひとけ
    REASON = 1538330  # わけ, not 分ける
    SIDE_DISH = 1588930  # おかず, not 置く
    TAKE = 1207590  # かかる, not 罹る
    THAT_IS = 2134680  # そりゃ, not 反る
    THING = 1313580  # こと, for himotoki a command
    THIS_IS_WHY = 1008840  # というわけ
    TO_DO_ALL = 2827357  # まう, short for しまう
    WAY = 1432920  # とおり


@once
def himotoki_db():
    import himotoki
    from himotoki import segment
    from himotoki.db.connection import get_session
    from himotoki.grammar import suffix_handlers

    if not os.path.exists(f"{BASE}/dictionaries/ready"):
        raise RuntimeError("The Japanese dictionary database is not built: run yomyomi-update --dictionaries")
    himotoki.warm_up()
    join = segment.get_segment_splits

    def join_once(left, right):
        """Its search joins the same two neighbours again and again, half of its time."""
        pair = id(left), id(right)
        if pair not in joined:
            joined[pair] = join(left, right), left, right  # keeps them: ids of what is gone are used again
        return joined[pair][0]

    segment.get_segment_splits = join_once
    # himotoki 0.3.2 calls this for そ + がる, as in たそがれ, but does not have it
    if not hasattr(suffix_handlers, "find_word_with_suffix"):
        suffix_handlers.find_word_with_suffix = lambda *_: []
    return get_session()


joined = {}


@functools.lru_cache(5000)
def senses_of(seq):
    from himotoki.output.meanings import get_senses

    return get_senses(himotoki_db(), seq)


@functools.lru_cache(5000)
def root_of(seq):
    """The dictionary form of an inflected one."""
    from himotoki.output.meanings import get_root_seq

    return get_root_seq(himotoki_db(), seq)


@functools.lru_cache(5000)
def usual_spelling(seq):
    """As in "天気 【てんき】"."""
    from himotoki.output.meanings import get_entry_reading

    return get_entry_reading(himotoki_db(), seq)


@functools.lru_cache(5000)
def jmdict(query, value):
    from sqlalchemy import text

    return himotoki_db().execute(text(query), {"value": value}).all()


def entries(spelling):
    """[(entry, reading), ...] of all words that can be written like this."""
    return jmdict(
        "SELECT k.seq, r.text FROM kanji_text k JOIN kana_text r ON r.seq = k.seq WHERE k.text = :value ORDER BY r.ord",
        spelling,
    )


def entry_with(spelling, reading, other):
    return next((seq for seq, kana in entries(spelling) if kana == reading), other)


@once
def japanese_db():
    path = f"{BASE}/dictionaries/japanese.db"
    if not os.path.exists(path):
        raise RuntimeError("The accents and kanji meanings are missing: run yomyomi-update --dictionaries")
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    db.row_factory = sqlite3.Row
    return db


@functools.lru_cache(5000)
def kanjidic(kanji):
    row = japanese_db().execute("SELECT * FROM kanji WHERE kanji = ?", (kanji,)).fetchone()
    return dict(row) if row else {}


@once
def own_meanings():
    """{kanji: [meanings, source]} from the user's list, for example of a course: docs/settings.md."""
    path = os.path.join(os.path.dirname(FILE), "kanji.tsv")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return {kanji: rest for kanji, *rest in (line.rstrip("\n").split("\t") for line in f) if rest}


def kanji_meanings(text):
    """Meanings and readings of all kanji in the text: the user's own where there are any, else KANJIDIC's."""
    found = {}
    for c in dict.fromkeys(re.findall(f"[{KANJI}]", text)):
        row, own = kanjidic(c), own_meanings().get(c)
        if own:
            found[c] = {**row, "meanings": own[0], "source": own[1] if len(own) > 1 else ""}
        elif row:
            found[c] = {**row, "meanings": ", ".join(row["meanings"].split("; ")[:4])}
    return found


def chinese(kanji, kana):
    """Whether this is an on reading of the kanji."""
    return (
        to_hiragana(kana) in re.split(r"[^\u3041-\u3096]+", to_hiragana(kanjidic(kanji)["ons"] or ""))
        if kanjidic(kanji)
        else False
    )


def pitch(entry, kana, inflects=False):
    """Accents of a word in dictionary form, `entry` as in "天気 【てんき】": [1] means that
    the pitch falls after the first mora, 0 that it does not fall. The usual one first."""
    word = re.split("[ 【]", entry)[0]
    shown = entry.rpartition("【")[2].removesuffix("】") if "【" in entry else word
    reading = to_hiragana(shown)
    if not re.fullmatch(r"[\u3041-\u3096ー]+", reading):
        return None

    def find(word, kana=reading):
        row = japanese_db().execute("SELECT accents FROM accent WHERE word = ? AND kana = ?", (word, kana)).fetchone()
        return row and row[0]

    found = find(word) or find("")
    if not found and word.endswith(("に", "と", "な")) and len(word) > 2:  # 静かに: as 静か
        found = find(word[:-1], reading[:-1])
    if not found:  # another spelling, if all words that sound like this have the same accent
        same = {row[0] for row in japanese_db().execute("SELECT accents FROM accent WHERE kana = ?", (reading,))}
        found = same.pop() if len(same) == 1 else None
    if not found:
        return None
    accents = [int(a) for a in found.split(",")]
    if inflects and len(accents) > 1:  # no verb falls after its last mora: 開ける is 0, not 3
        accents = [a for a in accents if a != len(MORA.findall(shown))]
    # `accent`: for the voice, when the text has the word in this form
    return {
        "morae": MORA.findall(shown),
        "accents": accents,
        "accent": accents[0] if to_hiragana(kana) == reading else None,
    }


@functools.lru_cache(5000)
def is_common(seq):
    return bool(
        jmdict(
            "SELECT 1 FROM kana_text WHERE seq = :value AND common >= 0 UNION SELECT 1 FROM kanji_text WHERE seq = :value AND common >= 0",
            seq,
        )
    )


@functools.lru_cache(5000)
def is_written_in_kana(seq):
    """Whether JMdict says "usually written using kana alone" of the first meaning. 猫 has a later one in kana."""
    query = """SELECT 1 FROM sense_prop JOIN sense ON sense.id = sense_id
        WHERE sense.seq = :value AND sense.ord = 0 AND tag = 'misc' AND sense_prop.text = 'uk'"""
    return bool(jmdict(query, seq))


def tags(senses):
    return senses[0]["pos"].strip("[]").split(",") if senses else []
