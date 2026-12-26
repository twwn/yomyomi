"""Japanese text: its words, readings, forms and pitch.

himotoki (JMdict) cuts the text and knows the forms; Mecari hears how the sentence is read.
Where they differ, the rules below, in cuts.py and in recut.py say which of them is right."""

import re
import unicodedata

from . import mecari, readings
from .core import JA, KANA, KANJI, split_sentences, to_hiragana, turn
from .cuts import END, cut_small, is_name, merged, spoken
from .dictionaries import (
    ALL_KANJI,
    MORA,
    NUMBER,
    Entry,
    chinese,
    entries,
    entry_with,
    is_written_in_kana,
    jmdict,
    kanjidic,
    pitch,
    root_of,
    senses_of,
    tags,
    usual_spelling,
)
from .forms import copula, is_gap, kana_of, meaning, seq_of
from .homographs import horn_or_corner, reading_starts
from .homophones import settled
from .mecari import DIGIT_COMMA, PARTICLE_SOUNDS, sound
from .recut import recut

POS = {
    "n": "noun",
    "pn": "pronoun",
    "adv": "adverb",
    "adv-to": "adverb with と",
    "prt": "particle",
    "conj": "conjunction",
    "int": "interjection",
    "exp": "expression",
    "ctr": "counter",
    "num": "number",
    "pref": "prefix",
    "suf": "suffix",
    "n-suf": "suffix",
    "n-pref": "prefix",
    "cop": "copula",
    "aux-v": "auxiliary verb",
    "adj-i": "i-adjective",
    "adj-ix": "i-adjective",
    "adj-na": "na-adjective",
    "adj-no": "の-adjective",
    "adj-pn": "pre-noun adjective",
    "v1": "ichidan verb",
    "v5": "godan verb",
    "vk": "irregular verb",
    "vs": "suru verb",
    "vs-i": "suru verb",
    "vi": "intransitive",
    "vt": "transitive",
    "v2": "classical verb",
    "v4": "classical verb",
    "vr": "irregular verb",
    "vn": "irregular verb",
    "vz": "ichidan verb",
    "v-unspec": "verb",
    "aux": "auxiliary",
    "aux-adj": "auxiliary adjective",
    "adj-f": "used before a noun",
    "adj-t": "adjective with たる",
    "adj-ku": "classical adjective",
    "adj-shiku": "classical adjective",
    "adj-nari": "classical adjective",
}

SOFT_COMMAND = "soft command: do …"  # 帰りな
MECARI_READS = {"鶏", "二十歳", "人気", "十分", "市", "一"}

ALONE = {
    "妖": (Entry.APPARITION, "あやかし", "supernatural being; spirit; yokai")
}  # JMdict's first sense: a ghost at sea

ADDRESS = re.compile("さん|くん|君|氏|様|さま|ちゃん|先生")  # after a name

AFTER_KANJI = {"中": "ちゅう", "後": "ご"}

# Whatever the sentence, their more ordinary reading is never wrong: あした, not あす
BOTH_RIGHT = set("明日 大丈夫 花弁 紅葉 後々 読本 初春 白髪 礼拝".split())

VOICED = dict(zip("かきくけこさしすせそたちつてとはひふへほ", "がぎぐげござじずぜぞだぢづでどばびぶべぼ", strict=True))

PARTICLES = {
    "な": "form of だ before a noun, の or ん",
    "ん": "short for の: explains, or asks for an explanation",
    "では": "で and は: as for in, at or with",
}

SHORT = {  # for the line with all particles of a text
    "は": "topic",
    "が": "subject",
    "を": "object",
    "に": "to, at, by",
    "へ": "towards",
    "で": "at, by means of",
    "と": "and, with; quote; when, if",
    "の": "of",
    "も": "also, even",
    "や": "and (among others)",
    "か": "question; or",
    "ね": "isn't it?",
    "よ": "emphasis",
    "から": "from; because",
    "まで": "until, as far as",
    "より": "than, from",
    "だけ": "only",
    "しか": "only (with negative)",
    "ん": "explanation; emphasis",
    "では": "at, in; as for",
    "ので": "because",
    "のに": "although",
    "ば": "if",
    "って": "quote; topic",
    "な": "emphasis; don't",
    "ぞ": "emphasis",
    "なあ": "feeling, said to oneself",
    "なぁ": "feeling, said to oneself",
    "よね": "right?",
    "のか": "is it that …?",
    "とか": "or the like",
    "なんです": "it is that …: explains",
    "さ": "emphasis",
    "までに": "by, not later than",
    "でも": "even; or something",
    "けど": "but",
    "とは": "と and は: as for what is called; with a negative, stressed",
    "とも": "certainly; even if",
}

PLACE = re.compile(f"(?!{NUMBER.pattern}[ヶケ])[{KANJI}]+[ヶケ][{KANJI}]+")  # 市ヶ谷, but not 一ヶ月


def furigana(text, kana):
    """[[base, reading or ""], ...]: readings only over the kanji."""
    # じゃねえ, whatever it is short for
    if not kana or re.fullmatch("[ぁ-ヺー]+", text) or to_hiragana(text) == to_hiragana(kana):
        return [[text, ""]]
    found = divisions(split_kana(text), to_hiragana(kana))
    if len(found) > 1:  # 吾輩は猫: わがはい|は|ねこ, not わが|は|いはねこ
        found.sort(key=lambda d: -sum(fit_of(p, r) for p, r in d if r))
    return found[0] if found else [[text, kana]]


def split_kana(text):
    return re.findall(r"[\u3040-\u30ff]+|[^\u3040-\u30ff]+", text)


def divisions(parts, kana):
    """All ways to divide a reading among the parts of a word, those with short ones for the first parts first."""
    if not parts or not kana:
        return [] if parts or kana else [[]]
    first, *rest = parts
    if KANA.match(first):
        return (
            [[[first, ""], *d] for d in divisions(rest, kana[len(first) :])]
            if kana.startswith(to_hiragana(first))
            else []
        )
    return [[[first, kana[:n]], *d] for n in range(1, len(kana) + 1) for d in divisions(rest, kana[n:])]


def fit_of(written, reading):
    """0 to 2: whether a reading begins like the first kanji and ends like the last."""

    def readings(c):
        k = kanjidic(c)
        return tuple(
            to_hiragana(r.strip("-").partition(".")[0]) for r in f"{k.get('ons', '')} {k.get('kuns', '')}".split()
        ) or ("?",)

    return reading.startswith(readings(written[0])) + reading.endswith(readings(written[-1]))


def name_reading(name, kana):
    """さとー for 佐藤 as さとう; おーさか for 大阪 as おおさか."""
    out = ""
    for i, c in enumerate(to_hiragana(kana)):
        if c == "ー" and out:
            vowel = to_hiragana(mecari.VOWEL.get(chr(ord(out[-1]) + 0x60), "ー"))
            out += {"お": "お" if i == 1 and name[0] in "大多遠太" else "う", "え": "い"}.get(vowel, vowel)
        else:
            out += c
    return out


class Heard:
    """What Mecari hears in a sentence: its words by their places."""

    def __init__(self, sentence, words):
        self.starts, self.ends, self.parts, end = {}, set(), {}, 0
        for word, parts in words or []:
            start = sentence.find(word, end) if word else -1
            if start >= 0:
                end = start + len(word)
                self.starts[start] = start, end, "".join(p[0] for p in parts)
                self.parts[start] = parts
                self.ends.add(end)

    def reading(self, a, b):
        """Of this part of the sentence, None if Mecari cuts it differently."""
        if a in self.starts and b in self.ends:
            return "".join(kana for x, y, kana in self.starts.values() if a <= x and y <= b)
        return None

    def crossed(self, part, words):
        """How many of these words lie across those of Mecari, or are none."""
        end = count = 0
        for w in words:
            a = part.find(w.text, end)
            end = b = a + len(w.text)
            count += any(x < a < y < b or a < x < b < y for x, y, _ in self.starts.values())
            count += len(JA.findall(w.text)) if is_gap(w) else 0
        return count


def without_doubles(gloss):
    """JMdict gives British and American spellings: "unsavoury; unsavory"."""
    seen = {}
    for g in gloss.split("; "):
        key = re.sub(
            r"ae|oe", "e", re.sub(r"ll", "l", re.sub(r"is(e|ing|ation)\b", r"iz\1", g.lower().replace("our", "or")))
        )
        key = key.replace("yse", "yze").replace("tre", "ter").replace("ogue", "og").replace("grey", "gray")
        seen.setdefault(key, g)
    return "; ".join(seen.values())


def spelled_as(entry, seq, written):
    """速い, not 早い 【はやい】, where the text has 速く."""
    kanji = ALL_KANJI.search(written)
    if not kanji or "【" not in entry or entry.startswith(kanji[0]):
        return entry
    for (other,) in jmdict("SELECT text FROM kanji_text WHERE seq = :value ORDER BY ord", seq):
        if other.startswith(kanji[0]):
            return re.sub("^[^ 【]*", other, entry)
    return entry


def name_at(sentence, a, b, gap, before, heard, ends, own):
    """(start, end, reading) of a name around a:b. 田中 is one word for Mecari, two with other
    readings for himotoki, which knows few names. `before`: the token in front; `ends`: of
    himotoki's words, `own`: its reading."""
    name = heard.starts.get(a)
    while name and not NUMBER.match(sentence[a]) and name[1] not in ends and name[1] in heard.starts:
        _, end, more = heard.starts[name[1]]  # 佐|藤花|子: 佐藤花子
        if not ALL_KANJI.fullmatch(sentence, a, end):
            break
        name = a, end, name[2] + more
    if gap and b - a > 1 and (kana := heard.reading(a, b)):  # 拓哉
        name = a, b, kana
    elif gap and re.fullmatch(f"[{KANJI}]{{2}}", before + sentence[a:b]) and (kana := heard.reading(a - 1, b)):  # 美|咲
        name = a - 1, b, kana
    elif name and PLACE.fullmatch(sentence, a, name[1]):
        return name if name[1] in ends else None
    elif (
        name
        and name[1] == b
        and b - a > 1
        and (ADDRESS.match(sentence, b) or sentence[a:b] == "上野")
        and sound(own) != sound(name[2])
    ):
        pass  # 神田さん: かんだ, not the noun しんでん; うえの, not the old province
    elif not name or name[1] <= b:
        return None
    return name if name[2] and name[1] in ends and ALL_KANJI.fullmatch(sentence, *name[:2]) else None


def choose_reading(w, sentence, a, heard_as):
    """空: から and そら are equal for himotoki. Mecari knows better, but for a kanji that stands
    alone it prefers the Chinese reading: 中 as ちゅう. Returns the meant one of the
    alternatives, its reading, and whether Mecari hears it wrongly."""
    text, readings = w.text, [kana_of(c) for c in w.components]
    at = next((k for k, r in enumerate(readings) if sound(r) == sound(heard_as)), 0)
    alone = len(text) == 1 and not (a and re.match(f"[{KANJI}]", sentence[a - 1]))
    overruled = at and alone and chinese(text, readings[at]) and not chinese(text, readings[0])
    if overruled:
        at = 0
    kana = readings[at] if at else kana_of(w)
    return w.components[at] if at else w, kana, bool(overruled and sound(kana) != sound(heard_as))


def other_entry(w, sentence, a, kana, heard_as):
    """(entry, reading) where himotoki has the wrong one of several, else (None, kana)."""
    text, number = w.text, NUMBER.match(w.text)
    if number and text[number.end() :] == "月" and kana.endswith("がつ"):  # not つき, the moon
        return entry_with("月", "がつ", None), kana
    if number and heard_as and "万" in text[1:]:  # 五千万円: himotoki has "man-gosen-en"
        return None, to_hiragana(name_reading(text, heard_as))
    if (
        text[0] == "空"
        and kana.startswith("す")
        and reading_starts(text, sentence[:a], sentence[a + len(text) :]) == "あ"
    ):
        return Entry.OPEN, "あ" + kana[1:]
    if text in AFTER_KANJI and a and re.match(f"[{KANJI}]", sentence[a - 1]):  # 出張中, 到着後
        return entry_with(text, AFTER_KANJI[text], None), AFTER_KANJI[text]
    # フォッグ氏, 交渉者, ボーイング社: the word as an ending
    if (
        len(text) == 1
        and not number
        and heard_as
        and not re.search(f"{NUMBER.pattern}[回日時分年月週]$", sentence[:a])
        and sound(heard_as) != sound(kana)
        and re.match(f"[{KANJI}]", text)
        and (re.search(f"[{KANJI}ァ-ヺー]$", sentence[:a]))
    ):
        reading = name_reading(text, heard_as)
        return entry_with(text, reading, None), reading
    if (
        not w.alternative
        and seq_of(w) != Entry.PRESENCE
        and heard_as
        and sound(heard_as) != sound(kana)
        and ((re.search("[ぁ-ゖ]", text) and not heard_as.endswith("のち")) or text in MECARI_READS)
    ):
        # 生れた: なれた, 辛い: つらい. For kanji alone Mecari errs more often: 夜 as よ
        return next(
            ((seq, reading) for seq, reading in entries(text) if sound(reading) == sound(heard_as)), (None, kana)
        )
    return None, kana


def as_meant(w, sentence, a, meant):
    """(part of it that carries the meaning, its entry if that is another one, reading) of a word as the rules for its
    neighbours or the language model want it read, or None if neither gives a reading that JMdict knows."""
    text, before = w.text, sentence[:a]
    if not re.search(f"[{KANJI}]", text) or text in AFTER_KANJI or text.startswith("人気"):  # cuts.is_deserted() knows
        return None
    if text in BOTH_RIGHT or (NUMBER.match(text) and not re.fullmatch("何|[一何].", text)):  # 五分 is ごふん, not ごぶ
        meant = ()
    parts = w.components
    if w.alternative:
        known = [(c, None, kana_of(c)) for c in parts]
    elif parts:  # 汚れて|しまった
        first, rest = parts[0], kana_of(w).removeprefix(kana_of(parts[0]))
        known = [(w, seq, reading + rest) for seq, reading in [(None, kana_of(first)), *entries(first.text)]]
    else:
        known = [(w, None, kana_of(w))]
    known += [(w, seq, reading) for seq, reading in entries(text)]
    said = [k for way in meant for k in known if readings.letters(k[2]) == way]
    start = reading_starts(text, before, sentence[a + len(text) :])
    if not (start or meant) and text == "角":
        start = horn_or_corner(before, sentence[a + 1 :])
    if start and (fitting := [k for k in said + known if k[2].startswith(start)]):
        return fitting[0]
    if not said and a and JA.match(sentence[a - 1]):  # 自動車会社: がいしゃ
        voiced = [(part, seq, VOICED[k[0]] + k[1:]) for part, seq, k in known if k[:1] in VOICED]
        said = [k for way in meant for k in voiced if readings.letters(k[2]) == way]
    return said[0] if said else None


def as_particle(gloss):
    return None, [{"pos": "[prt]", "gloss": gloss}], []


def as_interjection(gloss):
    return None, [{"pos": "[int]", "gloss": gloss}], []


def by_neighbours(text, before, after, previous, form):
    """(entry or None, its senses, form) of a word whose sense only the words around it tell, else None."""
    first = not before or bool(END.match(before[-1])) or (bool(previous) and previous["pos"].startswith("interjection"))
    if text == "おかず":
        return Entry.SIDE_DISH, None, []
    if text == "おやすみ" and not re.match("[のをはがもにですだ]", after):  # not the day off
        return Entry.GOODNIGHT, None, []
    if text == "そりゃ":
        return Entry.THAT_IS, [{"pos": "[exp]", "gloss": "that is (short for それは); of course"}], []
    if text == "までに":
        return Entry.BY, [{**s, "pos": "[prt]"} for s in senses_of(Entry.BY)], []
    # 時間がかかる, not to fall ill
    if re.match("かか[らりるれろっ]", text) and not re.search("(病気|風邪|かぜ|病)に$", before):
        return Entry.TAKE, None, form
    if re.match("でき|出来", text) and (form is not None):
        return Entry.CAN, None, [f for f in form if not f.startswith(("Potential", "Continuative", "きる"))]
    return (
        by_place(text, before, after, first)
        or (by_word_before(text, before, previous) if previous or text in ("みたい", "そう") else None)
        or obligation(text, before, form)
    )


def by_place(text, before, after, first):
    """Words that mean something else at the start of a sentence, or before a pause."""
    if text == "いや" and first and not re.match("だ|な|に|で|が|と|よ|ん|じゃ|らし", after):
        return Entry.NO, None, []
    if text == "いえ" and (first or before.endswith("ああ")) and END.match(after):
        return Entry.NOT_AT_ALL, None, []
    if text == "おい" and first:
        return Entry.HEY, None, []
    if text == "ああ" and first and not re.match("いう|いっ|言|し[たてな]|する|なる|なっ|なら|や[っる]", after):
        return Entry.AH, None, []
    if text == "くん" and before and not first:
        return Entry.KUN, None, []
    # 居場所なんて, not "how …!"
    if text == "なんて" and not first and not re.match("言|い[いうっわ]|書|読|呼|こと", after):
        return as_particle("things like; such a thing as; to think that")
    if text in ("なあ", "なぁ"):
        return as_interjection("hey; say; look") if first else as_particle("(feeling, said to oneself)")
    if text == "あの" and re.match("[、,…ー。]|$", after):
        return as_interjection("um; well; excuse me")
    return None


def by_word_before(text, before, previous):
    """降るそうだ, 元気そう, 行くなら, 雨だが, …"""
    # 会議: also a "suru verb"
    kind = previous["pos"] if previous and (previous["form"] or not previous["pos"].startswith("noun")) else ""
    plain = bool(previous) and (previous["lemma"] == "だ" or is_plain(kind, before, previous["form"]))
    if text == "なら" and plain and previous["lemma"] != "だ":  # 行くなら: not 我, "I"
        return Entry.IF, None, []
    # 降るみたい: not 見たい
    if text == "みたい" and (previous or re.search("[ァ-ヺー]$", before)) and not re.search("[をが]$", before):
        return Entry.LIKE, None, []
    if text == "でも":  # after a noun; "But …" at the start
        return as_particle("even; or something; no matter (who, what, …)")
    if text in ("が", "から") and plain:  # 雨だが, 行くから
        return as_particle("but; and" if text == "が" else "because; since; so")
    if text == "とおり":  # 言ったとおり, 説明書のとおり
        return Entry.WAY, senses_of(Entry.WAY)[6:7], []
    if text == "そう":
        if plain:  # 降るそうだ
            return None, [{"pos": "[aux]", "gloss": "I hear that; they say that (after a plain form)"}], []
        # 私はそう思う, not 元気そう
        if not previous or "particle" in kind or not re.search("adjective|noun", previous["pos"]):
            return entries("然う")[0][0], None, []
    return None


def is_plain(kind, before, form):
    """行く, 行った, 高い; not 行き."""
    return (
        "adverb" not in kind
        and bool(re.search("verb|i-adjective", kind))
        and bool(re.search("[うくぐすつぬぶむるただいん]$", before))
        and not (form and form[-1].startswith(("Continuative", "かた")))
    )


def obligation(text, before, form):
    """行かなければならない, 行ってはいけない"""
    if not re.match("いけな|いけません|なりません|なら(な|ぬ|ん)", text):
        return None
    past = bool(re.search("かった|でした", text))
    if re.search("(なければ|なきゃ|ないと|なくては|なくちゃ|ねば)$", before):
        sense = ("had to" if past else "must, have to") + " (literally: it will not do if not)"
    elif re.search("(ては|では|ちゃ|じゃ)$", before):
        sense = "was not allowed to" if past else "must not, may not"
    else:
        return None
    return None, [{"pos": "[exp]", "gloss": sense}], form


def as_verb(w, sentence, a, previous):
    """ようやく晴れ、…: the verb, not the noun, before a comma."""
    text = w.text
    if not re.search("[いきぎしちにびみりえけげせぜてでねべめれ]$", text):
        return w
    if not re.search("[をがにへ]$", sentence[:a]) and not (previous and previous["pos"].startswith("adverb")):
        return w
    if not {"n", "prt"} & set(tags(senses_of(seq_of(w)))):
        return w
    verb = cut_small(text + "ます")
    if len(verb) == 1 and verb[0].conjugations and (root := root_of(seq_of(verb[0]))) and root != Entry.DO:
        return merged(text, kana_of(verb[0]).removesuffix("ます"), root, ["Continuative (~i): and"])
    return w


def mended_reading(text, kana, after=""):
    """Slips of himotoki."""
    if NUMBER.match(text):
        kana = kana.replace("さんせん", "さんぜん").replace("はちせん", "はっせん")  # 三千円, 八千円
    if text == "何" and re.match("だ|です|でしょ|なの|なん", after):
        kana = "なん"
    if re.search("[てで]き", text) and not re.search("[てで]いき", text):
        kana = re.sub("(?<=[てで])い(?=き)", "", kana, count=1)  # 行ってきます
    if re.fullmatch(f"{NUMBER.pattern}時半", text):  # よじはん
        kana = kana.replace("ななじ", "しちじ").replace("きゅうじ", "くじ").replace("よんじ", "よじ")
    if kana.startswith("おなかが") and "が" not in text:  # お腹空いてる
        kana = "おなか" + kana[4:]
    if text.startswith("じゃ") and kana.startswith("では"):
        kana = "じゃ" + kana[2:]
    if "すぎ" in kana and not re.search("い(すぎ|過ぎ)", text):
        kana = kana.replace("いすぎ", "すぎ", 1)  # 早すぎた
    if "たが" in text and "たいが" not in text:
        kana = kana.replace("たいが", "たが", 1)  # and in 行きたがる
    return kana


def as_spoken(kana):
    return sound(kana).translate(PARTICLE_SOUNDS)  # 実は


def is_misheard(text, kana, heard_as):
    """Whether Mecari has a word wrong that has no alternatives: なにだって for 何だって."""
    if not heard_as or heard_as.endswith("っ") or not divisions(split_kana(text), to_hiragana(kana)):  # 数十|回
        return False
    if "空" in text:  # Mecari and VOICEVOX say あ, also in お腹空いた; reading_starts() knows better
        return "す" in kana
    if text == "人気":
        return as_spoken(kana) != as_spoken(heard_as)
    known = {as_spoken(reading) for _, reading in entries(text)}
    return as_spoken(kana) in known and as_spoken(heard_as) not in known


def say_as_shown(heard, a, b, right, entry, kana):
    """The voice reads what Mecari heard: where that is wrong, let it say what is shown."""
    at, before = a, ""
    while True:  # お腹|空い|た: the word that is wrong, between those that are not
        _, end, said = heard.starts[at]
        ending = heard.reading(end, b) or ""
        if not right.startswith(before):
            return
        if right.endswith(ending) and len(right) > len(before + ending):
            break
        if end >= b:
            return
        at, before = end, before + said
    stem = right[len(before) :].removesuffix(ending)
    fall = heard.parts[at][0][1]
    if at == a:
        accents = (pitch(entry, kana) or {"accents": [fall]})["accents"]
        fall = 0 if 0 in accents else accents[0]
    heard.parts[at][:] = [[stem, fall if fall <= len(MORA.findall(stem)) else 0, heard.parts[at][0][2]]]


def short_na(after, previous, usual):
    """What な does here."""
    if not previous:
        return usual
    verb = "verb" in previous["pos"]
    if re.match("(よ|って)?(?![ぁ-ゖ])", after) and previous["form"][:1] == ["Continuative (~i): stem"]:
        return SOFT_COMMAND
    if END.match(after) and (previous["pos"].startswith("i-adj") or re.search("(ない|たい|[ただ])$", previous["s"])):
        return "feeling, said to oneself"
    if re.match("よ|って", after) and verb and re.search("[うくぐすつぬぶむる]$", previous["s"]):
        return "don't …!"
    return "emphasis" if usual == SHORT["な"] and not verb else usual


def short_no(after, previous, usual):
    """What の does here: 褒められたの, 好きなの, 電話したの; 多くの人."""
    if not previous:
        return usual
    said = previous["s"]
    if said in ("っていう", "という"):
        return "makes a noun of what is before it"
    if re.search("[多近遠]く$", said):
        return "of"
    if (
        re.match("(godan|ichidan|irregular|suru|auxiliary|expression, .*) ?verb|i-adj", previous["pos"])
        or said in ("な", "ん")
        or said.endswith("する")
        or ("verb" in previous["pos"] and previous["form"] and not previous["form"][-1].startswith("Continuative"))
    ):
        ends = END.match(after.lstrip("ねよさか"))
        return "ends a question or explanation" if ends else "makes a noun of what is before it"
    return usual


def short_of(text, lemma, form, gloss, after, previous):
    """A few words for a small word: what it does here. None: nothing better than its senses."""
    if lemma == "だ":
        usual = copula(form)
    else:
        usual = SHORT.get(text) if gloss != PARTICLES.get(text) else gloss
    if text == "が" and gloss.startswith("but"):
        return "but"
    if text == "か" and END.match(after):
        return "question"
    if text == "な":
        return short_na(after, previous, usual)
    if text == "の":
        return short_no(after, previous, usual)
    if text == "とは" and re.match("[。！!？?」]|$", after):
        return "to think that …!"
    if text == "じゃん":
        return "isn't it?, short for じゃないか"
    if text == "じゃない" and previous and re.search("(i-adj|verb)", previous["pos"]):
        return "isn't it?" if re.match("[。！!？?」]|$", after) else usual
    if text == "で" and previous and re.match("(ある|あった|あり|あろう|あって|あれば)(?![人日時])", after):
        return "with ある: is (written style)"
    return usual


def likelier_first(senses, text, sentence, usual, kana):
    """`sentence` ends with the word."""
    if NUMBER.match(text) and not NUMBER.match(usual):  # 3台: the counter, not the stand
        return sorted(senses, key=lambda s: "ctr" not in s["pos"])
    if len(text) == 1 and re.search(f"[{KANJI}]{text}$", sentence) and chinese(text, kana):
        # 失業中, 出席数: the ending
        return sorted(
            senses, key=lambda s: 0 if "suf" in s["pos"] and "ctr" not in s["pos"] else 2 if s["pos"] == "[pref]" else 1
        )
    return senses


def token(w, sentence, a, b, heard, meant, previous):
    """The word at a:b as the window shows it. `meant`: its reading by the language model; `previous`: the token in
    front if it is a word."""
    text, after = w.text, sentence[b:]
    heard_as = heard.reading(a, b)
    if after.startswith("、"):
        w = as_verb(w, sentence, a, previous)
    known = as_meant(w, sentence, a, meant)
    main, kana, misheard = (
        (known[0], known[2], bool(heard_as and as_spoken(heard_as) != as_spoken(known[2].replace(" ", ""))))
        if known
        else choose_reading(w, sentence, a, heard_as)
        if w.alternative and heard_as
        else (w, kana_of(w), False)
    )
    right = kana
    while main.components:  # alternatives and compounds: first part carries the meaning
        main = main.components[0]
    kana = kana.replace(" ", "")
    seq, kana = (known[1], kana) if known else other_entry(w, sentence, a, kana, heard_as)
    if text == "こと":
        seq = Entry.THING
    seq, root, senses, form = meaning(w, main, seq or seq_of(main), after)
    if better := by_neighbours(text, sentence[:a], after, previous, form):
        entry, sense, form = better
        seq, root = (entry, None) if entry else (seq, root)
        senses = sense or senses_of(seq)
    usual = usual_spelling(root or seq)
    senses = likelier_first(senses, text, sentence[:b], usual, kana)
    pos = tags(senses)
    kana = mended_reading(text, kana, after)
    entry = lemma = spelled_as(usual, root or seq, text)
    if not ALL_KANJI.search(text):  # a word written in kana: JMdict's kanji for it, often rare, only on request
        lemma = re.sub(r"^.*【(.*)】$", r"\1", lemma)
    if "pn" in pos:  # おれ is no command of おる
        form = [f for f in form if not f.startswith("Imperative")]
    # 行くんだ, not ん？; not 触るな
    if text in PARTICLES and previous and not (text == "な" and not re.match(f"(?![よねか])[ぁ-ヺ{KANJI}]", after)):
        pos, senses = ["prt"], [{"gloss": PARTICLES[text]}]
    if misheard:
        say_as_shown(heard, a, b, right, entry, kana)
    elif is_misheard(text, kana, heard_as):
        say_as_shown(heard, a, b, kana, entry, kana)
    if lemma in ("だ", "でしょう", "だろう"):
        form = [f.replace("let's/will", "probably") for f in form]
    short = short_of(text, lemma, form, senses[0]["gloss"] if senses else "", after, previous)
    if short == SOFT_COMMAND:
        senses = [{"gloss": "soft command, short for なさい"}]
    particle = bool({"prt", "aux", "aux-v", "cop"} & set(pos)) or lemma == "だ"
    inflects = bool(pos and re.match("v|adj-i", pos[0]))
    # the accents are those of the word alone: not of 二本 or of お
    accents = None
    if not particle and "pref" not in pos and not (NUMBER.match(text) and "ctr" in pos):
        accents = pitch(entry, kana, inflects) or pitch(usual, kana, inflects)
    return {
        "s": text,
        "n": 0,
        "ruby": furigana(text, kana),
        "say": kana,
        "lemma": lemma,
        "lookup": re.split(r"[ 【]", lemma)[0] or text,
        "pos": ", ".join(dict.fromkeys(POS.get(p) or POS.get(p[:2]) or p for p in pos)),
        "form": [] if "prt" in pos else form,
        "gloss": [without_doubles(s["gloss"]) for s in senses[:4]],
        "minor": particle,
        **({"short": short} if particle and short else {}),
        **(
            {"kanji": entry.split(" 【")[0], "rare": is_written_in_kana(root or seq)}
            if lemma != entry and not particle and "pref" not in pos
            else {}
        ),
        "pitch": accents,
    }


def name_token(name, kana):
    kana = name_reading(name, kana)
    entry = f"{name} 【{kana}】"
    return {
        "s": name,
        "n": 0,
        "ruby": furigana(name, kana),
        "say": kana,
        "lemma": entry,
        "lookup": name,
        "pos": "name",
        "form": [],
        "gloss": [],
        "minor": False,
        "pitch": pitch(entry, kana),
    }


def lone_kanji(kanji, kana):
    """One that JMdict has only within words, such as 彰: what the kanji itself means has to do."""
    today = []
    if kanji in ALONE:
        entry, kana, *today = ALONE[kanji]
    else:
        kana = to_hiragana(name_reading(kanji, kana)) if kana else ""
        entry = entry_with(kanji, kana, None)
        if not (entry or (kana and fit_of(kanji, kana))):
            kana = ""  # guessed
    return {
        "s": kanji,
        "n": 0,
        "ruby": furigana(kanji, kana),
        "say": kana or kanji,
        "lemma": f"{kanji} 【{kana}】" if kana else kanji,
        "lookup": kanji,
        "pos": POS.get(next(iter(tags(senses_of(entry))), ""), "kanji") if entry else "kanji",
        "form": [],
        "gloss": [*today, *(without_doubles(s["gloss"]) for s in senses_of(entry)[: 4 - len(today)])] if entry else [],
        "minor": False,
        "pitch": (pitch(f"{kanji} 【{kana}】", kana) or pitch(kana, kana)) if entry else None,
    }


def analyze_sentence(sentence, heard, whole=None):
    """`whole`: the sentence in kana, as the language model reads it."""
    words = settled(recut(spoken(sentence, heard)), sentence)
    if not words:  # nothing in it is a word
        alone = re.fullmatch(f"([{KANJI}])([。！？!?…]*)", sentence)
        if not alone or not kanjidic(alone[1]):
            return [{"s": sentence}]
        return [lone_kanji(alone[1], heard.reading(0, 1)), *([{"s": alone[2]}] if alone[2] else [])]
    places, end = [], 0
    for w in words:
        start = sentence.find(w.text, end)
        end = start + len(w.text)
        places.append((start, end))
    tokens, done, ends = [], 0, {b for _, b in places}
    said = readings.meant([w.text if is_gap(w) else kana_of(w) for w in words], whole)
    for w, (a, b), meant in zip(words, places, said, strict=True):
        if b <= done:
            continue
        gap = is_gap(w)
        if is_name(w):  # ゆいちゃん
            tokens.append(name_token(w.text, w.text))
        elif name := name_at(sentence, a, b, gap, tokens[-1]["s"] if tokens else "", heard, ends, kana_of(w)):
            start, done, kana = name
            if start < a:
                tokens.pop()
            tokens.append(name_token(sentence[start:done], kana))
        elif gap and re.fullmatch(f"[{KANJI}]", w.text) and kanjidic(w.text):
            tokens.append(lone_kanji(w.text, heard.reading(a, b)))
        elif gap or not w.seq:
            tokens.append({"s": w.text})
        else:
            previous = tokens[-1] if tokens and "n" in tokens[-1] else None
            tokens.append(token(w, sentence, a, b, heard, meant, previous))
            if (
                previous
                and w.text in ("ちゃん", "くん")
                and re.fullmatch("[ぁ-ヺー]{2,}", previous["s"])
                and previous["gloss"]
                and not previous["form"]
            ):
                previous["form"] = [f"can be a name before {w.text}"]  # はな
    return tokens


def put_back(tokens, written):
    """The text as it was before mecari.plain()."""
    commas = {m.start() for m in DIGIT_COMMA.finditer(written)}
    place = [i for i in range(len(written)) if i not in commas] + [len(written)]
    at = 0
    for t in tokens:
        here = written[place[at] : place[at + len(t["s"])]]
        at += len(t["s"])
        if "n" in t and here != t["s"]:
            t["ruby"] = furigana(here, t["say"])
        t["s"] = here


def analyze_ja(text):
    sentences, n = [], 0
    texts = split_sentences(unicodedata.normalize("NFC", text), "ja")  # が from a Mac may be two characters
    plain = [mecari.plain(t) for t in texts]
    with readings.Ahead(plain) as ahead:
        for k, (written, sentence, words) in enumerate(zip(texts, plain, mecari.ask(plain), strict=True)):
            turn.check()
            tokens = analyze_sentence(sentence, Heard(sentence, words), ahead[k])
            for t in tokens:
                if "n" in t:
                    n += 1
                    t["n"] = n
            if written != sentence:
                put_back(tokens, written)
            sentences.append({"text": written, "tokens": tokens})
    return sentences
