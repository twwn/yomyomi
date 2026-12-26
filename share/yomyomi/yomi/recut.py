"""Mends wrong cuts of himotoki: one rule for each kind, asked in this order for each place in a sentence."""

import copy
import re

from .core import JA, KANJI
from .cuts import END, WEST, common_word, cut_small, is_name, merged
from .dictionaries import Entry, entries, entry_with, is_common, root_of, senses_of, tags, usual_spelling
from .forms import kana_of, meaning, seq_of

# だ and this
AFTER_NOUN = {"だから": "から", "だけど": "けど", "だけれど": "けれど", "だけれども": "けれども", "だが": "が"}


def as_command(w):
    """帰り before な: 帰る, not "the return"; None if it is no verb, as いい and それ, or に."""
    if (
        {"adj-i", "adj-ix", "adj-na", "pn", "prt", "cop", "int", "aux", "aux-v", "aux-adj"}
        & set(tags(senses_of(seq_of(w))))
        or w.text in ("うち", "ない")
        or re.fullmatch("[ぁ-ゖ]", w.text)
    ):
        return None
    verb = (
        cut_small(w.text + "ます") if re.search("[いきぎしちにびみりえけげせぜてでねべめれ寝見着出来]$", w.text) else []
    )
    if len(verb) == 1 and verb[0].conjugations and (root := root_of(seq_of(verb[0]))):
        return merged(w.text, kana_of(verb[0]).removesuffix("ます"), root, ["Continuative (~i): stem"])
    return None


# what one does with somebody
TOGETHER = re.compile(
    "ちゃんと(?:[^、。]{1,6}[にへで](?=行|い[くっき]|帰|会|遊|あそ|話))?(言[いう]|いいま|一緒|いっしょ|遊|あそ|話|はな[しす]|行|い[くっき]|帰|会|あ[うっい]|けんか|喧嘩|約束|仲|出かけ|同じ|おなじ|二人|ふたり|付き合|結婚)"
)


def could_be_name(w):
    """はな and マリ, but not これ, きのう, みんな or テレビ: for what stands before ちゃんと."""
    kinds = set(tags(senses_of(seq_of(w))))
    return (
        bool(re.fullmatch("[ぁ-ゖ]{2,3}|[ァ-ヺー]{2,}", w.text))
        and "n" in kinds
        and not kinds & {"adv", "pn", "prt", "exp", "aux", "int", "conj"}
        and (
            w.text not in ("みんな", "みな", "ひと", "こと", "もの", "とき", "ところ", "あと", "まえ", "あさ", "よる")
            and not re.match("[ァ-ヺ]", usual_spelling(seq_of(w)))
        )
    )


def with_o(stem, after):
    """お送り before ください, いただく, する or になる: the verb, not the noun 送り."""
    if stem in ("まえ", "わり"):  # not 舞う, 割る
        return None
    form = next(
        (
            form
            for start, form in (
                ("くださ|下さ", "お + stem + ください: polite request"),
                ("いただ|頂", "お + stem + いただく: you do it for me (humble)"),
                ("にな", "お + stem + になる: respectful, someone else does it"),
                ("し(ます|まし|ませ|て|た)|する|いたし|致し|申し", "お + stem + する: humble, I do it for you"),
                ("です|だ", "お + stem + です: respectful, someone else does it"),
            )
            if re.match(start, after)
        ),
        None,
    )
    verb = cut_small(stem + "ます") if form and re.search("[いきぎしちにびみりえけげせぜてでねべめれ]$", stem) else []
    if len(verb) == 1 and verb[0].conjugations and (root := root_of(seq_of(verb[0]))) and root != Entry.DO:
        return merged("お" + stem, "お" + kana_of(verb[0]).removesuffix("ます"), root, [form])
    return None


FULL = {
    "っと": "って",
    "んど": "んで",
    "と": "て",
    "ど": "で",  # 降っとる: in the west for 降っている
    "らん": "いない",
    "らんかった": "いなかった",
    "る": "いる",
    "った": "いた",
    "ります": "います",
    "りました": "いました",
}

OTTE = re.compile("(.+?)(っと|んど|と|ど)(らんかった|らん|りました|ります|った|る)")


def standard(stem, joint, ending, short):
    """The one word that this is short or dialect for, with a note that says so; None if there is none."""
    full = cut_small(stem + joint + ending)
    if len(full) != 1 or not full[0].seq:
        return None
    kana, seq = kana_of(full[0]), seq_of(full[0])
    if stem == "入" and isinstance(full[0].kana, list):  # はいる, not いる
        kana, seq = next(
            ((k, s) for k, s in zip(full[0].kana, full[0].seq, strict=False) if k.startswith("はい")), (kana, seq)
        )
    _, root, _, form = meaning(full[0], full[0], seq, "")
    if not root or not form or not kana.endswith(joint + ending):
        return None
    return merged(
        stem + short, kana.removesuffix(joint + ending) + short, root, [f"{short}, for {joint}{ending}", *form]
    )


def cannot(stem, ending):
    """信じらんない, 見てらんない: for られない, ていられない."""
    for full, kana in ((stem + "られ", "られ"), (stem + "いられ", "いられ")):
        verb = cut_small(full + ending)
        if len(verb) == 1 and verb[0].conjugations and (root := root_of(seq_of(verb[0]))):
            reading = kana_of(verb[0]).replace(kana + ending, "らん" + ending)
            return merged(f"{stem}らん{ending}", reading, root, [f"らん{ending}, for {kana}{ending}: can't"])
    return None


COMMAND = re.compile(f"な(?:よ|って)?(?!ー|{JA.pattern})")  # 帰りな, 帰りなよ


class Place:
    """Where recut() stands: the word `w`, and what is around it."""

    def __init__(self, pieces, i, out):
        self.pieces, self.i, self.out = pieces, i, out
        self.w = pieces[i]
        self.text = self.w.text
        self.after = pieces[i + 1].text if i + 1 < len(pieces) else ""
        self.rest = "".join(p.text for p in pieces[i + 1 : i + 4])
        self.before = out[-1] if out and (out[-1].seq or is_name(out[-1])) else None
        self.skip = 0  # how many of the next words are part of what a rule gives

    def follows(self, *texts):
        """Whether the word before this one is one of these."""
        return bool(self.before) and self.before.text in texts

    def follows_end(self, pattern):
        """Whether the word before this one ends so."""
        return bool(self.before) and bool(re.search(f"(?:{pattern})$", self.before.text))


RULES = []


def rule(mend):
    """A rule gives the words that take the place of this one, or None if it has nothing to say."""
    RULES.append(mend)
    return mend


@rule
def western_te_iru(at):
    """入|っと|らん, 降|っと|る, 死|ん|どるぞ"""
    if not (m := OTTE.match(at.text + at.rest)) or not (size := whole_pieces(at.pieces[at.i :], m.end())):
        return None
    pieces = at.pieces[at.i : at.i + size]
    if not any(not p.seq or p.text in ("っと", "ん", "し", "来") for p in pieces):
        return None
    if not (full := standard(m[1], FULL[m[2]], FULL[m[3]], m[2] + m[3])):
        return None
    at.skip = size - 1
    if more := "".join(p.text for p in pieces)[m.end() :]:
        at.pieces[at.i + size : at.i + size] = cut_small(more)
    return [full]


@rule
def chan_and(at):
    """はな|ちゃんと"""
    if at.text != "ちゃんと" or not at.before:
        return None
    together = TOGETHER.match(at.text + "".join(p.text for p in at.pieces[at.i + 1 :]))
    if is_name(at.before) or (could_be_name(at.before) and together):
        return cut_small("ちゃん") + cut_small("と")
    return None


@rule
def try_or_do(at):
    """食べて|みな, 早く|しな, もう遅い|しな"""
    if at.text not in ("みな", "しな") or not END.match(at.after):
        return None
    if not at.follows_end("[てで]" if at.text == "みな" else "[くにとをいだ]"):
        return None
    if at.text == "しな" and at.follows_end("[いだ]"):
        return cut_small("し") + cut_small("な")
    verb = Entry.DO if at.text == "しな" else root_of(seq_of(cut_small("見ます")[0]))
    return [merged(at.text[0], at.text[0], verb, ["Continuative (~i): stem"]), *cut_small("な")]


@rule
def firm_command(at):
    """帰り|なよ, やめ|なって"""
    if at.text not in ("なよ", "なって") or not at.out:
        return None
    if not re.search("[いきぎしちにびみりえけげせてねべめれ]$", at.out[-1].text):
        return None
    if not (verb := as_command(at.out[-1])):
        return None
    at.out.pop()
    return [verb, *cut_small("な"), *cut_small(at.text[1:])]


@rule
def firm_ban(at):
    """やる|なよ"""
    if at.text in ("なよ", "なって") and not at.follows("に", "と") and at.follows_end("[うくぐすつぬぶむる]"):
        return cut_small("な") + cut_small(at.text[1:])
    return None


@rule
def western_good(at):
    """今日は|ええ|天気や"""
    if at.text != "ええ" or not at.before or at.after == "、":
        return None
    if at.follows("は", "が", "も", "て", "で", "ても", "でも") or WEST.search(at.rest):
        return [merged("ええ", "ええ", Entry.GOOD, ["ええ, for いい (Kansai)"])]
    return None


@rule
def came(at):
    """電車|きた: not the north"""
    if at.text != "きた" or not at.before or at.follows("の", "、"):
        return None
    if END.match(at.after) or at.after[:1] in tuple("よねぞんか"):
        return [merged("きた", "きた", Entry.COME, ["Past (~ta) (た): did/was"])]
    return None


@rule
def another_helping(at):
    """お|代わり"""
    if at.text != "お" or at.after not in ("代わり", "かわり"):
        return None
    at.skip = 1
    return [merged(at.text + at.after, "おかわり", Entry.AGAIN, [])]


@rule
def dislike(at):
    """もう|や|だ: 嫌だ"""
    if at.text == "や" and at.after.startswith("だ"):
        return [merged("や", "や", Entry.NO, ["や, for いや"])]
    return None


@rule
def short_suru(at):
    """何|すん|の"""
    if at.text == "すん" and re.match("の|だ|な|じゃ", at.after):
        return [merged("すん", "すん", Entry.DO, ["すん, for する"])]
    return None


@rule
def short_rarenai(at):
    """信じ|らん|ない"""
    if at.after != "らん" or not at.rest.startswith("らんな") or not at.w.seq:
        return None
    if not (full := cannot(at.text, at.pieces[at.i + 2].text)):
        return None
    at.skip = 2
    return [full]


@rule
def born(at):
    """東京|生|まれ"""
    if at.text != "生" or at.after != "まれ":
        return None
    at.skip = 1
    return [merged("生まれ", "うまれ", entry_with("生まれ", "うまれ", None), [])]


@rule
def also_already(at):
    """俺|も|もう, but それ|でも|もう and not 桃 + う"""
    if at.text != "ももう" or not at.before or at.follows("を"):
        return None
    if at.follows("で"):
        at.out.pop()
        return cut_small("でも") + cut_small("もう")
    return cut_small("も") + cut_small("もう")


@rule
def short_nano(at):
    """どう|なん？"""
    if at.text == "なん" and at.follows("どう", "そう", "こう") and END.match(at.after):
        return [merged("な", "な", seq_of(cut_small("だ")[0]), []), *cut_small("ん")]
    return None


@rule
def please_do_not(at):
    """行かないで; 忘れる, not 忘る"""
    m = re.fullmatch("(.+な)いで", at.text)
    if not m or m[1] == "な":
        return None
    full = cut_small(m[1] + "い")
    if len(full) != 1 or not full[0].conjugations:
        return None
    ichidan = next((seq for seq, _ in entries(m[1][:-1] + "る") if "v1" in tags(senses_of(seq))), None)
    if not (root := ichidan or root_of(seq_of(full[0]))):
        return None
    return [merged(at.text, kana_of(full[0]) + "で", root, ["ないで: don't …!; or without doing"])]


@rule
def short_teiru(at):
    """言って|ん|の"""
    if not re.search("[てで]$", at.text) or at.after != "ん" or not re.match("んの|んだ|んじゃ", at.rest):
        return None
    if not (full := standard(at.text[:-1], at.text[-1], "いる", at.text[-1] + "ん")):
        return None
    at.skip = 1
    return [full]


@rule
def short_teiru_apart(at):
    """見|てん|の"""
    if at.after not in ("てん", "でん") or not re.match(".んの|.んだ|.んじゃ", at.rest) or not at.w.seq:
        return None
    if not (full := standard(at.text, at.after[0], "いる", at.after)):
        return None
    at.skip = 1
    return [full]


@rule
def look_here(at):
    """あの|さ"""
    if at.text != "あの" or at.after != "さ" or not re.match("さ(さ|ー|あ|ぁ|$)*(?![ぁ-ゖ])", at.rest):
        return None
    at.skip = 1
    return [merged("あのさ", "あのさ", Entry.LOOK_HERE, [])]


@rule
def is_it_not_ours(at):
    """すごいでしょ、うちの"""
    if at.text != "で" or at.after != "しょうち" or not at.before or not at.rest.startswith("しょうちの"):
        return None
    at.skip = 1
    return cut_small("でしょ") + cut_small("うち")


@rule
def command(at):
    """もう帰りな"""
    if at.after == "な" and COMMAND.match(at.rest) and at.w.seq and (verb := as_command(at.w)):
        return [verb]
    return None


@rule
def short_teiru_inside(at):
    """何|してん|の: not 支店"""
    m = re.fullmatch("(.*[いきしちにびみりっんえけせてねべめれげ来見])([てで])ん", at.text)
    if m and re.match("の|だ|です|じゃ", at.after) and (full := standard(m[1], m[2], "いる", m[2] + "ん")):
        return [full]
    return None


@rule
def although(at):
    """夜中だっていうのに"""
    if at.text == "だって" and re.match("いう|いっ|言", at.after):
        return cut_small("だ") + cut_small("って")
    return None


@rule
def nothing_but(at):
    """話し|か"""
    if not at.text.endswith("し") or len(at.text) < 2 or at.after != "か":
        return None
    if not re.search("な[いかくけ]|ません|[こらかさたわ]ん|ず", at.rest):
        return None
    noun = cut_small(at.text[:-1])
    if len(noun) != 1 or not noun[0].seq or not any("n" in s["pos"] for s in senses_of(seq_of(noun[0]))):
        return None
    at.skip = 1
    return noun + cut_small("しか")


@rule
def feeling(at):
    """暑い|な|あ, な|あ、聞いて"""
    if at.text != "な" or at.after not in ("あ", "ぁ"):
        return None
    at.skip = 1
    return [merged("な" + at.after, "なあ", seq_of(cut_small("なあ")[0]), [])]


@rule
def likes_people(at):
    """人が好き: not 人がいい in the language of old"""
    return cut_small("人") + cut_small("が") + cut_small("好き") if at.text == "人が好き" else None


@rule
def leave_alone(at):
    """ほっと|く: not "dig" or "relief" """
    apart = at.text == "ほっと" and bool(re.fullmatch("[くけい]", at.after))
    if not apart and not re.fullmatch("ほっと(く|け|い(て|た))", at.text):
        return None
    text = at.text + at.after * apart
    at.skip = int(apart)
    note = ["Imperative (け): do!"] * text.endswith("け")
    return [merged(text, text, Entry.LEAVE_ALONE, ["for ほうっておく", *note])]


@rule
def surely(at):
    """オレは|か|ならず"""
    if at.text != "か" or at.after != "ならず" or not at.follows("は", "が", "も", "を", "に", "と", "で"):
        return None
    at.skip = 1
    *words, last = cut_small("必ず")
    return [*words, merged("かならず", "かならず", seq_of(last), [])]


@rule
def people_in_it(at):
    """出張中の人: nobody in a costume"""
    if at.text == "中の人" and at.out and re.search(f"[{KANJI}]$", at.out[-1].text):
        return cut_small("中") + cut_small("の") + cut_small("人")
    return None


@rule
def two_words(at):
    """彼|の, not あの; それ|は, not its entry's "very; extremely"; 会えるとは|ね, not to jump"""
    if at.text in ("彼の", "それは") or (at.text == "はね" and at.before):
        return cut_small(at.text[:-1]) + cut_small(at.text[-1])
    return None


@rule
def na_and_o(at):
    """綺麗|なお|花"""
    if at.text != "なお" or not at.before or not at.after:
        return None
    if any("adj-na" in s["pos"] for s in senses_of(seq_of(at.before))):
        return cut_small("な") + cut_small("お")
    return None


@rule
def not_being(at):
    """の|な|いよう, where Mecari is missing"""
    if at.text != "な" or not at.after.startswith("いよう"):
        return None
    at.skip = 1
    return cut_small("ない") + cut_small(at.after[1:])


@rule
def nothing_but_not(at):
    """しか|なかった: not しく, to spread"""
    if re.fullmatch("しかな(かった|くて|ければ)", at.text):
        return cut_small("しか") + cut_small(at.text[2:])
    return None


@rule
def polite_verb_apart(at):
    """お|送り|ください"""
    if at.text != "お" or not at.after:
        return None
    if not (verb := with_o(at.after, "".join(p.text for p in at.pieces[at.i + 2 : at.i + 4]))):
        return None
    at.skip = 1
    return [verb]


@rule
def polite_verb(at):
    """お帰り|に|なる"""
    if not re.fullmatch("お.+", at.text) or at.text in ("お越し", "お願い", "おかわり", "お代わり"):
        return None
    return [verb] if (verb := with_o(at.text[1:], at.rest)) else None


@rule
def polite_verb_inside(at):
    """お手伝いします"""
    m = re.fullmatch("(お.+)((?:し|いたし|致し)(?:ます|ました|ましょう))", at.text)
    if not at.w.conjugations or not m or m[1] == "お願い" or not (verb := with_o(m[1][1:], m[2])):
        return None
    return [verb, *cut_small(m[2])]


@rule
def good_night(at):
    """お|休みなさい"""
    if at.text != "お" or at.after != "休みなさい":
        return None
    at.skip = 1
    return [merged("お休みなさい", "おやすみなさい", Entry.GOODNIGHT, [])]


@rule
def as_said(at):
    """言った|と|おり"""
    if at.text != "と" or at.after != "おり" or (at.before and not at.follows_end("[ただるうくすつぬぶむぐい]")):
        return None
    at.skip = 1
    return [merged("とおり", "とおり", Entry.WAY, [])]


@rule
def not_later_than(at):
    """まで|に"""
    if at.text != "まで" or at.after != "に":
        return None
    at.skip = 1
    return [merged("までに", "までに", Entry.BY, [])]


@rule
def no_reason(at):
    """そんなわけない: not "easy" """
    if at.text == "わけない" and at.follows_end("[なたるうくすつぬぶむぐい]"):
        return [merged("わけ", "わけ", Entry.REASON, []), *cut_small("ない")]
    return None


@rule
def want_to(at):
    """してみた|いと, where Mecari is missing"""
    if at.text != "いと" or not at.follows_end("(て|で)み?た|[いきしちにびみりえけせてねべめれ]た"):
        return None
    if len(want := cut_small(at.before.text + "い")) > 2:
        return None
    at.out.pop()
    return want + cut_small("と")


@rule
def somebodys_name(at):
    """しゅんさん: not 春蚕"""
    m = re.fullmatch("([ぁ-ゖー]{2,})(さん|くん|ちゃん|さま)", at.text)
    if not m or at.w.conjugations or not at.w.seq:
        return None
    if re.search("(さん|くん|ちゃん|さま|様|君)】?$", usual_spelling(seq_of(at.w)).split(" ")[0]):
        return None
    if is_common(seq_of(common_word(at.w))):
        return None
    return [merged(m[1], m[1], None, []), *cut_small(m[2])]


@rule
def is_not_here(at):
    """いらっしゃいませ|ん|でした"""
    if at.text != "いらっしゃいませ" or at.after != "ん":
        return None
    past = at.rest.startswith("んでした")
    at.skip = 1 + past
    text = "いらっしゃいません" + "でした" * past
    form = ["Polite (ます)", "Negative (せん): not", *["Past (~ta) (でした): did/was"] * past]
    return [merged(text, text, root_of(seq_of(cut_small("いらっしゃいます")[0])), form)]


@rule
def they_say(at):
    """きれいだ|そうだ: I hear"""
    if at.text == "そうだ" and at.follows_end("[だただるうくすつぬぶむぐい]"):
        return cut_small("そう") + cut_small("だ")
    return None


@rule
def after_noun(at):
    """学生だから: not "Therefore, …" """
    if at.text in AFTER_NOUN and at.before:
        return cut_small("だ") + cut_small(AFTER_NOUN[at.text])
    return None


@rule
def did(at):
    """しました: not 揣摩, conjecture"""
    if at.w.alternative and at.text.startswith("しまし"):
        return [next((c for c in at.w.components if root_of(seq_of(c)) == Entry.DO), at.w)]
    return None


def with_unknown_cut(words):
    """ "、佐" and "ぞ。" are one unknown word for himotoki: letters and signs apart."""
    out = []
    letter = f"(?:(?!・){JA.pattern})"
    for w in words:
        parts = re.findall(f"{letter}+|(?:(?!{letter}).)+", w.text, re.DOTALL) if not w.seq else []
        if len(parts) < 2:
            out.append(w)
            continue
        for part in parts:
            known = cut_small(part) if re.fullmatch("[ぁ-ゖ]+", part) else []
            if len(known) == 1 and known[0].seq:
                out += known
            else:
                out.append(copy.copy(w))
                out[-1].text = part
    return out


def recut(words):
    """himotoki's words with some wrong cuts mended."""
    out, pieces, i = [], with_unknown_cut(words), 0
    while i < len(pieces):
        at = Place(pieces, i, out)
        out += next(filter(None, (mend(at) for mend in RULES)), None) or [common_word(at.w)]
        i += 1 + at.skip
    return out


def whole_pieces(pieces, length):
    """How many of them have this length together, 0 if a known word would be cut."""
    for i, w in enumerate(pieces, 1):
        length -= len(w.text)
        if length <= 0:
            return i if not length or not w.seq else 0
    return 0
