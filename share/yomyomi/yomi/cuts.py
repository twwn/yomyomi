"""Cuts Japanese sentences into words with himotoki, and knows slang that it does not."""

import copy
import functools
import re

from .dictionaries import Entry, entry_with, himotoki_db, is_common, jmdict, joined, root_of, senses_of
from .forms import seq_of

# What spoken Japanese makes of adjectives. JMdict has some as words of their own: やべえ, ひでえ
SLANG = {
    "すげ": "すごい",
    "うめ": "うまい",
    "たけ": "たかい",
    "こえ": "こわい",
    "つえ": "つよい",
    "くせ": "くさい",
    "かっけ": "かっこいい",
    "でけ": "でかい",
    "きたね": "きたない",
    "あぶね": "あぶない",
    "おもしれ": "おもしろい",
    "なげ": "ながい",
    "おせ": "おそい",
    "はえ": "はやい",
    "めんどくせ": "めんどくさい",
}

MEANT = {"おそい": "遅い", "いたい": "痛い"}  # where himotoki takes the kana for something else

NAMES = "|".join(
    "ひな もも さき めい はな ゆい あい そら りん ゆき まい みお ゆう なな えみ まき みき あき はる なつ ゆな さくら みく りお りこ あや まゆ ゆり みか えり れい あかり ひかり ひまり しょう けん たかし ひろし たけし さとし けんじ こうじ しんじ たろう けいこ ようこ ゆうこ ともこ みゆき めぐみ かおり あゆみ のぞみ ななみ まこと あきら なおき たくや だいき しょうた ゆうた はると そうた かいと つばさ れん".split()
)

AFTER = "(?=[、。！？!?…\\s」]|$|[にでのはがへもとや]|から|まで|って|だ|じゃ|行)"

# 本っ当, 絶っっ対
STRESSED = {
    "本当": "ほんとう",
    "絶対": "ぜったい",
    "最高": "さいこう",
    "最低": "さいてい",
    "最悪": "さいあく",
    "全然": "ぜんぜん",
}

# Words that himotoki cuts wrongly, so that they are taken out of the sentence first
SPOKEN = re.compile(
    "|".join(
        (
            f"(?:(?<![ぁ-ゖ])|(?<=[がはものなあれえう]))(?P<slang>(?:{'|'.join(SLANG)})(?:え+|ぇ+|ー+))(?!て)",
            "(?:(?<![ぁ-ゖ])|(?<=が))(?P<ouch>いて[えぇ]+)",
            f"(?:(?<![ぁ-ゖ])|(?<=[はもとでがのねらえ]))(?P<name>{NAMES})(?=ちゃん|くん|さん(?!ざ))",
            f"(?:(?<=\\wさん)|(?<=\\wゃん)|(?<=\\wくん)|(?<=\\w君))(?P<home>ち){AFTER}",
            "(?P<alone>雨(?=降)|寒気(?=[がは]))",  # not 寒|気がする
            "(?P<known>(?<![ぁ-ゖ])(?:おじさん|おせえて|けんか(?=[しすをにがはも、。！？!?…]|$)|おいで(?=よ|ね|おいで|[、。！？!?…\\s」]|$))|(?<=と)けんか(?=[しすをにがはも、。！？!?…]|$)|(?:(?<=く)|(?<=おいで))おいで(?=よ|ね|[、。！？!?…\\s」]|$))",
            "(?P<so>(?<![ぁ-ゖ])っ?つーわけ)",
            "(?P<deserted>人気(?!者))",
            f"(?P<stressed>{'|'.join(f'{w[0]}[っッ]+{w[1]}' for w in STRESSED)})",
            "(?:^|(?<=[、。！？!?…\\s「]))(?P<eh>へ[えぇー]+)(?=[、。！？!?…\\s」]|$)",
        )
    )
)

KNOWN = {
    "おじさん": (2261490, []),
    "けんか": (1257040, []),
    "おいで": (1270400, []),
    "おせえて": (1236900, ["おせえて, for おしえて", "Conjunctive (~te) (て)"]),
}

# signs of its dialects, where ええ is いい
WEST = re.compile("や(なあ?|で|ん|ろ|けど|ねん)?ー?[、。！!？?]|や(なあ?|で|ん|ろ|けど|ねん)?ー?$|ねん|へん")

END = re.compile("[、。，．,.!?！？…」』）)\\s]|$")


# 人気 is ひとけ, a sign of people, where it is missing from a place: 人気のない道, but 人気のない歌手
PLACE = (
    "[道街村里森林山谷川岸浜島野庭奥寺辺堂室橋隅坑廊港駅墓軒亭]|路(?!線)|海(?!外)|町|校[舎庭]|神社|公園|広場|場[所内]|車場|会場|屋敷|部屋|座敷"
    "|旅館|病院|館内|ところ|所|とこ(?=[ろへにでが])|(?:ほう|方)(?=[へに])|(?<![一-龯])家(?=[はにのへで])|屋内|建物|二階"
    "|通り|ホール|ホーム|トンネル|ビル|倉庫|工場|城内|往還|戸口|土間|店(?=[にの内])|どこにも|あたり|そこ|ここ|席(?=[をに])"
)
STILL = (
    "[寂淋闇凄]|暗[いくがさやい]|静[かまけ寂]|[夜朝晩](?![ァ-ヺ])|ひっそり|ヒッソリ|森閑|[がガ][らラ][んン]|[しシ][ーいイ]?[んン]と"
    "|不気味|日曜|荒涼|足音|幸い|さいわい"
)
LIKED = "さん|さま|様|君|くん|ちゃん|選手|氏|先生|歌手|監督|[俳女]優|芸人|アイドル|番組|漫画|映画|作[家品]|曲|商品|ゲーム|チーム|候補|弁当?|料理|ドラマ|(?<!気)味"
AROUND = re.compile(f"(?:{PLACE})(?=[にのへをも、内中]|から|まで|って|人気)|{STILL}")
BEHIND = re.compile(f"{PLACE}|{STILL}")
MISSING = re.compile(
    "(?:の|が|は|も|さえ|など|とて)?(?:まったく|全く|ほとんど|殆ど|まるで|もう|まだ)?"
    f"(?:な[いくかきけさしげ]|無[いくかきけさし]|少な|少い)(?!い?[^、をがはでにへの]{{0,6}}(?:{LIKED}))"
)
FELT = re.compile("[のがはも]?(?:途?絶え(?![なまる])|する|し[なた])|さえし|[をが]?感じ|を避け")
OF_PEOPLE = re.compile(f"(?:者|人|子|客|達|たち|生|女|男|ファン|層)にも?は?$|(?:{LIKED})(?:に?は|が|も|って|、)*$")


def is_deserted(sentence, a):
    """Whether 人気 at this place is ひとけ."""
    before, after = re.split("[。！？!?]", sentence[:a])[-1][-22:], re.split("[。！？!?]", sentence[a + 2 :])[0][:22]
    if FELT.match(after):
        return True
    return bool(
        MISSING.match(after)
        and not OF_PEOPLE.search(before)
        and (AROUND.search(before + "人気") or BEHIND.search(after.replace("で", "")))
    )


def cut(part, heard=None):
    """himotoki's best cut; of its first five the one with the fewest words that lie across
    Mecari's: 時間|が|ない, not 時|間がない."""
    from himotoki.output import fill_segment_path
    from himotoki.segment import segment_text

    compare = heard and heard.starts and len(part) < 150
    joined.clear()
    best, fewest = [], None
    for path, _ in segment_text(himotoki_db(), part, limit=5 if compare else 1):
        words = fill_segment_path(himotoki_db(), part, path)
        crossed = heard.crossed(part, words) if compare else 0
        if fewest is None or crossed < fewest:
            best, fewest = words, crossed
        if not crossed:
            break
    return best


@functools.lru_cache(1000)
def cut_small(part):
    return cut(part)


IN_KANA = {"ごはん": "ご飯", "きのう": "昨日"}  # himotoki prefers 誤判 and 機能, which nobody writes in kana


def spoken(sentence, heard):
    """The words of a sentence, すげえ and the like as one."""
    words, at = [], 0
    for m in SPOKEN.finditer(sentence):
        what, text = m.lastgroup, m[0]
        # 今日は|ええ天気
        if text.startswith("はえ") and (
            WEST.search(sentence) or re.search("(今日|明日|[私俺僕君]|これ|それ|ここ)$", sentence[: m.start()])
        ):
            continue
        if what == "deserted" and not is_deserted(sentence, m.start()):
            continue
        words += cut(sentence[at : m.start()]) if m.start() > at else []
        if what in ("slang", "ouch"):
            full = "いたい" if what == "ouch" else next(full for short, full in SLANG.items() if text.startswith(short))
            words.append(merged(text, text, seq_of(cut_small(MEANT.get(full, full))[0]), [f"{text}, for {full}"]))
        elif what == "name":
            words.append(merged(text, text, None, ["name"]))
        elif what == "home":
            words.append(merged(text, text, Entry.HOME, []))
        elif what == "eh":
            words.append(merged(text, "へえ", Entry.OH, []))
        elif what == "so":
            words.append(merged(text, text, Entry.THIS_IS_WHY, [f"{text}, for というわけ"]))
        elif what == "stressed":
            plain = text[0] + text[-1]
            kana = STRESSED[plain]
            words.append(
                merged(
                    text,
                    kana[:2] + text[1:-1].replace("ッ", "っ") + kana[2:],
                    entry_with(plain, kana, None),
                    [f"{text}, for {plain}"],
                )
            )
        elif what == "deserted":
            words.append(merged(text, "ひとけ", Entry.PRESENCE, []))
        elif what == "known":
            words.append(merged(text, text, *KNOWN[text]))
        else:
            words += cut_small(text)
        at = m.end()
    return words + (cut(sentence[at:], None if at else heard) if at < len(sentence) else [])


def common_word(w):
    """たくさん: 沢山, where himotoki has a form of the rare 託する."""
    if w.text in IN_KANA:
        return merged(w.text, w.text, entry_with(IN_KANA[w.text], w.text, None), [])
    if w.seq and re.fullmatch("[ぁ-ゖ]{3,}", w.text):
        seq = seq_of(w)
        inflected = (w.conjugations and w.conjugations != "root") or not senses_of(seq)
        if not is_common((inflected and root_of(seq)) or seq):
            found = jmdict(
                "SELECT seq FROM kana_text WHERE text = :value AND common >= 0 ORDER BY common = 0, common", w.text
            )
            return next((merged(w.text, w.text, seq, []) for (seq,) in found if senses_of(seq)), w)
    return w


def merged(text, kana, entry, form):
    """One word with this dictionary form where himotoki has several."""
    w = copy.copy(cut_small("だ")[0])
    w.text, w.kana, w.seq, w.meant = text, kana, entry, (entry, form)
    return w


def is_name(w):
    return getattr(w, "meant", None) == (None, ["name"])
