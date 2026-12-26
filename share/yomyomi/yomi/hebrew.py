"""Hebrew text: its words, their dictionary forms, nikud, sounds and grammar.

Four models read each sentence (dicta.py). The wordlist has the roots and binyanim;
rows.py finds the row that fits what the models say, grammar.py puts it in words."""

import itertools
import re
import unicodedata
from itertools import count

from .core import HE, split_sentences
from .dicta import lemmas, parsed, with_nikud, with_stress
from .grammar import PARSERS, WITH_US, describe, is_with, mended, request
from .nikud import full_spelling, per_letter, romanize
from .pronounce import (
    ALONE,
    IN_FULL,
    LETTER,
    MARKS,
    SEVERAL,
    SHORT,
    as_to_a_woman,
    bare,
    corrected,
    counted,
    for_phonikud,
    hebrew_sounds,
    number_sounds,
    plain_quotes,
    several,
    spelled,
)
from .rows import pick_entry
from .wordlist import word_options

PREFIXES = {
    "ו": "and",
    "ה": "the",
    "ב": "in, at, with",
    "ל": "to, for",
    "מ": "from, than",
    "כ": "like, about",
    "ש": "that, which, who",
    "כש": "when",
    "לכש": "once",
    "מש": "since",
    "בש": "in that",
    "לש": "to that",
}
ROOTS = {"כין": "כון"}  # as dictionaries have it


def segments(prefix):
    """וכש: ו and כש."""
    return re.findall("|".join(sorted(PREFIXES, key=len, reverse=True)) + "|.", prefix)


def join_geresh(parsed, candidates, sentence):
    """The parser cuts ג'ירפה in two at the geresh, though not ג'ורג'. Returns its tokens and
    the candidates with such words in one piece, the inflection taken from the last one,
    and the new number of each token."""
    if len(candidates) != len(parsed):
        candidates = [[] for _ in parsed]
    words, place = [], []
    spans = [m.span() for m in re.finditer("[א-ת]+(?:(?<=[גזצתדט])'[א-ת]+)+", sentence)]
    spans += [m.span() for m in SHORT.finditer(sentence) if m[0][-1] == "'"]  # קב'
    spans += [
        m.span()
        for m in re.finditer(
            r"(?<![א-ת])(?:ה?חבר'ה|בוא'נה)(?![א-ת])|(?<![\d.,])\d{1,3}(?:,\d{3})+(?![\d.,]*\d)", sentence
        )
    ]
    for t, forms in zip(parsed, candidates, strict=True):
        a, b = t["offsets"]["start"], t["offsets"]["end"]
        start = words[-1][0]["offsets"]["start"] if words else None
        if words and any(x < a < y and x <= start for x, y in spans):
            first = words[-1][0]
            prefix = first["seg"][:-1]
            base = sentence[start:b][len("".join(prefix)) :]
            words[-1] = (
                {
                    **t,
                    "offsets": {"start": start, "end": b},
                    "seg": [*prefix, base],
                    "lex": IN_FULL.get(base, base),
                    "morph": {
                        **t["morph"],
                        "prefixes": first["morph"]["prefixes"],
                        "pos": t["morph"]["pos"] if t["morph"]["pos"] in ("ADJ", "VERB", "PROPN") else "NOUN",
                    },
                },
                [],
            )
        else:
            words.append((t, forms))
        place.append(len(words) - 1)
    return words, place


def in_construct(parsed, words, place):
    """The numbers of the nouns on which another one hangs (smikhut)."""
    heads = (
        (place[t["syntax"]["dep_head_idx"]], t) for t in parsed if t["syntax"]["dep_func"].startswith("compound:smixut")
    )
    return {head for head, t in heads if words[head][0]["offsets"]["end"] <= t["offsets"]["start"]}


def exception(word, tok, here, lemma, lookup, row):
    """What dictionary_form returns, for words that the wordlist does not know or has wrongly."""
    stem, pos = tok["seg"][-1], tok["morph"]["pos"]
    if is_with(stem, "".join(here)) and pos == "ADP":
        return "עִם", "עם", {}
    if "עורר" in stem and lookup == "התעוור":  # to wake up, not to go blind
        return "הִתְעוֹרֵר", "התעורר", row
    if stem == "הנה" and here:
        return "".join(here), "הנה", {}
    if word == "בבקשה":
        return "בְּבַקָּשָׁה", "בבקשה", {}
    if stem in ("נשוי", "נשואה", "נשואים", "נשואות") and pos != "NOUN":  # married
        return "נָשׂוּי", "נשוי", {"root": "נשא"}
    if stem == "שבו" and lookup != "ישב" and tok["morph"]["feats"].get("Tense") == "Imp":  # sit, not return
        return "יָשַׁב", "ישב", {**row, "root": "ישב"}
    if stem == "רבותי":  # gentlemen
        return "רַבּוֹתַי", "רבותיי", {}
    if re.fullmatch("הורי(י|ך|ו|ה|ם|ן|נו|כם|כן|הם|הן)?", stem) and lookup == "הורה":
        return "הוֹרִים", "הורים", row
    if re.fullmatch("סבת(י|ך|ו|ה|נו|כם|כן|ם|ן)", stem) and pos == "NOUN":
        return "סָבְתָא", "סבתא", {}
    return lemma, lookup, row


def dictionary_form(word, tok, row, here):
    """(with nikud, as to look it up, the row). `here`: the letters of the word with their nikud in the sentence."""
    stem, pos, lex = tok["seg"][-1], tok["morph"]["pos"], tok["lex"]
    as_read = full_spelling("".join(here[-len(stem) :])).replace("|", "") if here and stem else stem
    lemma = (row.get("lex") or "").replace("\u05bd", "")
    for right, usual, feminine, letters in (("שְׁנַיִם", "שניים", "שתיים", "שני"), ("אֶחָד", "אחד", "אחת", "אחד")):
        if row.get("lex_maleh") == feminine and letters in word:
            lemma, row = right, {**row, "lex_maleh": usual}
    whole = len(tok["seg"]) == 1 or (row and row.get("lex_maleh") != stem)
    if pos == "PROPN" and whole and here and stem.isalpha() and (not row or MARKS.sub("", lemma) == stem):
        lemma, lex = as_read, stem  # a name as it is read here
    if lemma == "היי" and row.get("root") == "היי":
        # "to be" as copula and "there is": the wordlist names the root
        lemma, row = "הָיָה", {**row, "lex_maleh": "היה"}
    lemma = lemma or (stem if lex.startswith(("[BLANK]", "##")) else lex)
    lookup = row.get("lex_maleh") or MARKS.sub("", lemma)
    if lex == MARKS.sub("", lemma):
        lookup = lex  # the usual spelling, e.g. bayit without a second yod
    if stem and (pos == "PRON" or (pos == "ADP" and WITH_US.fullmatch(word))):  # else all of them lead to "he"
        lemma, lookup = as_read, stem
    return exception(word, tok, here, lemma, lookup, row)


def sounds_of(word, spoken):
    """`spoken`: the word with phonikud's marks in this sentence."""
    from phonikud import phonemize

    if word in ALONE:
        return ALONE[word]
    if SHORT.fullmatch(word) or re.fullmatch("[א-ת]'", word):
        return hebrew_sounds(word)
    return spelled(spoken) or corrected(phonemize(spoken)) if spoken else ""


NO_WORD = re.compile("[^aeiouˈ ]{3}$(?<!kst)")  # ספייר as "spyr": the nikud of a loan was not known


def as_asked(marked, tok, binyan):
    """An imperative with the vowels of the past, or as it stands in the wordlist: עִזְבוּ, מְשׁוֹךְ, פְּנֵה."""
    f = tok["morph"]["feats"]
    letters = LETTER.findall(marked)[len("".join(tok["seg"][:-1])) :] if f.get("Tense") == "Imp" else []
    if len(letters) < 2:
        return marked
    front, first = marked[: len(marked) - len("".join(letters))], letters[0]
    a = re.search("[\u05b7\u05b8]", first)
    if letters[-1][0] == "ה" and (vowel := re.search("[\u05b6\u05b8]", letters[-2])):
        letters[-2] = letters[-2].replace(vowel[0], "\u05b5")
        if binyan == "PAAL" and a:  # בָּנָה as in the past
            letters[0] = first.replace(a[0], "\u05b2" if first[0] in "אהחע" else "\u05b0").replace("\u05ab", "")
    if tok["seg"][-1] in ("שבו", "שבי"):  # sit
        letters = ["ש\u05c1\u05b0", "ב", "ו\u05bc"] if tok["seg"][-1] == "שבו" else ["ש\u05c1\u05b0", "ב\u05b4", "י"]
    elif binyan in ("PIEL", "HIFIL"):  # הַרְאִי
        letters[0] = re.sub("[\u05b4\u05b6]", "\u05b7", first)
    elif binyan != "PAAL":
        pass
    elif a and len(letters) == 3 and "\u05b7" in letters[1] and letters[2][0] not in "וי":  # פְּתַח
        letters[0] = first.replace(a[0], "\u05b2" if first[0] in "אהחע" else "\u05b0").replace("\u05ab", "")
        letters[1] = letters[1][0] + "\u05ab" * ("\u05ab" in marked) + letters[1][1:].replace("\u05ab", "")
    elif a and letters[-1][0] in "וי" and len(letters) == 4:
        if "\u05b0" in letters[1]:
            letters[0] = first.replace(a[0], "\u05b4")
        elif "\u05b2" in letters[1]:
            letters[0] = first.replace(a[0], "\u05b7")
    elif "\u05b8" in first and len(letters) == 4 and letters[2][0] == "ו":
        letters[0] = first.replace("\u05b8", "\u05b2" if first[0] in "אהחע" else "\u05b0").replace("\u05ab", "")
        letters[1] = (
            letters[1][0] + "\u05ab" * ("\u05ab" in marked) + re.sub("[\u05ab\u05b0-\u05bb]", "", letters[1][1:])
        )
        letters[2] = "ו\u05b9"
    return front + "".join(letters)


def stressed(ipa, tok, root):
    """The past of short verbs: בָּאָה bá'a and רָצוּ rátsu "they ran", but רָצוּ ratsú "they wanted"."""
    f, stem = tok["morph"]["feats"], tok["seg"][-1]
    # uzrók
    if (
        ipa.startswith("ˈu")
        and tok["seg"][0] == "ו"
        and len(at := [m.start() for m in re.finditer("[aeiou]", ipa)]) > 1
    ):
        return ipa[1 : at[-1]] + "ˈ" + ipa[at[-1] :]
    if f.get("Tense") == "Imp" and stem in ("שבו", "שבי"):
        return ipa.replace("ʃav", "ʃv").replace("ʃˈav", "ʃv").replace("ʃvu", "ʃvˈu").replace("ʃvi", "ʃvˈi")
    if (
        tok["morph"]["pos"] != "VERB"
        or f.get("Tense") != "Past"
        or len(stem) != 3
        or stem[-1] not in "הו"
        or len(root) != 3
        or (f.get("Gender") == "Masc" and stem[-1] == "ה")
    ):
        return ipa
    # from the end
    syllable = 2 if root[1] in "וי" and root[2] not in "הי" else 1 if stem[-1] == "ו" and root[2] in "הי" else 0
    at = [m.start() for m in re.finditer("[aeiou]", ipa)]
    if not syllable or len(at) < syllable:
        return ipa
    at = at[-syllable] - ipa[: at[-syllable]].count("ˈ")
    ipa = ipa.replace("ˈ", "")
    return ipa[:at] + "ˈ" + ipa[at:]


def number(digits, sentence, end):
    """A card for digits, with how they are read before the next word."""
    n, noun = int(digits.replace(",", "")), re.match(" ([א-ת]{2,})", sentence[end:])
    ipa = noun and counted(n, noun[1])
    masculine = ipa and ipa == number_sounds(n, True) != number_sounds(n, False)
    ipa = ipa or number_sounds(n, False)
    return {
        "s": digits,
        "n": 0,
        "show": digits,
        "roman": " ".join(map(romanize, ipa.split())),
        "ipa": ipa,
        "say": digits,
        "lemma": digits,
        "lookup": digits,
        "prefix": [],
        "root": "",
        "form": ["number" + ", masculine" * bool(masculine)],
        "gloss": [],
    }


INTERJECTIONS = {"ביי", "נו", "היי", "אוקיי", "יאללה", "בבקשה", "בוא'נה"}


def as_noun(tok, mo):
    """The parser's past of a verb where the wordlist has a noun."""
    feats = {"Gender": PARSERS.get(mo.gender, ""), "Number": PARSERS.get(mo.number, "")}
    return {**tok, "morph": {**tok["morph"], "pos": "NOUN", "feats": feats}}


def token(word, tok, candidates, here, spoken, construct, only_prefixes=False):
    """The word as the window shows it. `only_prefixes`: מה before -iPhone."""
    marked = "".join(here) or word
    entry = pick_entry(word, tok, candidates, marked, construct)
    mo = entry.row["morph"] if entry else None
    if here and mo and mo.tense == "IMPERATIVE":
        marked, spoken = as_asked(marked, tok, mo.binyan), as_asked(spoken, tok, mo.binyan)
        here = LETTER.findall(marked)
    if mo and mo.pos == "NOUN" and tok["morph"]["pos"] == "VERB" and tok["morph"]["feats"].get("Tense") == "Past":
        tok = as_noun(tok, mo)
    lemma, lookup, row = dictionary_form(word, tok, entry.row if entry else {}, here)
    prefix = entry.prefix if entry else "".join(tok["seg"][:-1])
    parts = segments(prefix)
    if "DET" in tok["morph"]["prefixes"] and "ה" not in prefix and prefix:
        parts.append("(ה)")  # the article hides in the vowel of ב, כ, ל
    if word in PREFIXES:  # before a number: ב-2010
        lemma, lookup, parts = word, word, [word]
    ipa = stressed(sounds_of(word, spoken), tok, bare(row.get("root") or ""))
    if word == "בבקשה" or (WITH_US.fullmatch(word) and tok["morph"]["pos"] in ("PRON", "ADP")):
        parts = []
    form = ["interjection" if word in INTERJECTIONS else describe(word, tok, entry, construct, marked)]
    if only_prefixes:
        marked, ipa, form, parts = word, several(word), ["prefixes"], segments(word)
        lemma, lookup, row = word, parts[-1], {}
    root = re.sub("י$", "ה", bare(row["root"])) if row.get("root") else ""  # ראי as dictionaries have it: ר־א־ה
    return {
        "s": word,
        "n": 0,
        "show": full_spelling(marked).replace("|", ""),
        "roman": "" if NO_WORD.search(ipa) else romanize(ipa),
        "ipa": ipa,
        "say": word,
        "lemma": lemma,
        "lookup": lookup,
        "prefix": [[p, PREFIXES.get(p.strip("()"), "")] for p in parts],
        "root": "־".join(ROOTS.get(root, root)),
        "form": form,
        "gloss": [],
    }


# of days, or parts of places
NO_NAMES = set("שבת ראשון שני שלישי רביעי חמישי שישי ים מלח באר שבע תל הר עיר נחל בית כפר רמת גן".split())


def names_in(lines):
    """The people and places in these lines that are words, too: ארז is a cedar."""
    names = [t["seg"][-1] for t in itertools.chain(*parsed(lines)()) if t["morph"]["pos"] == "PROPN"]
    return [
        name
        for name in dict.fromkeys(names)
        if len(name) > 1
        and name not in NO_NAMES
        and any(m.row["morph"].pos == "PROPERNAME" and not m.prefix for m in word_options(name))
    ]


def is_number(sentence, start, end):
    """Whether the digits there are a number to read, not part of a date, a time or an amount."""
    return (
        re.fullmatch(r"\d{1,3}(,\d{3})+|\d{1,6}", sentence[start:end])
        and not re.search(r"\d[.,:/-]$|ה[-\u05be]$|\*$", sentence[:start])
        and not re.match(r"[.,:/-]\d|%", sentence[end:])
    )


def analyze_sentence(sentence, tree, candidates, nikud, stress, numbers):
    """Its tokens, from what the four models say of it. `numbers`: for its words."""
    shown, spoken = per_letter(sentence, nikud) or [], per_letter(for_phonikud(sentence), stress) or []
    words, place = join_geresh(tree, candidates, sentence)
    construct = in_construct(tree, words, place)
    subjects = [place[t["syntax"]["dep_head_idx"]] for t in tree if t["syntax"]["dep_func"].startswith("nsubj")]
    tokens, end, subject, to_a_man = [], 0, None, False
    for i, (tok, forms) in enumerate(words):
        start, before = tok["offsets"]["start"], end
        end = tok["offsets"]["end"]
        word = sentence[start:end]
        if start > before:
            tokens.append({"s": sentence[before:start]})
        if is_number(sentence, start, end):
            tokens.append({**number(word, sentence, end), "n": next(numbers)})
            continue
        here = shown[start:end]
        tok = mended(tok, subject, sentence[end:], "".join(here), any(at <= i for at in subjects), to_a_man)
        f = tok["morph"]["feats"]
        to_a_man = to_a_man or (f.get("Person"), f.get("Gender"), f.get("Number")) == ("2", "Masc", "Sing")
        if word not in ("לא", "גם", "כבר", "רק", "עוד"):
            subject = tok
        if not HE.search(word):
            tokens.append({"s": word})
            continue
        prefixes = SEVERAL.match(sentence, start)
        only_prefixes = bool(prefixes) and prefixes.end(1) == end
        card = token(word, tok, forms, here, "".join(spoken[start:end]), i in construct, only_prefixes)
        tokens.append({**card, "n": next(numbers)})
    if end < len(sentence):
        tokens.append({"s": sentence[end:]})
    if tokens:
        request(tokens)
    return tokens


def analyze_he(text):
    text = MARKS.sub("", unicodedata.normalize("NFKD", text))  # the models read plain letters
    texts = split_sentences(plain_quotes(text).replace("|", " "), "he")
    trees, forms, *marked = [wait() for wait in [read(texts) for read in (parsed, lemmas, with_nikud, with_stress)]]
    numbers, marked = count(1), [as_to_a_woman(m) for m in marked]
    return [
        {"text": sentence.strip(), "tokens": analyze_sentence(sentence, tree, candidates, nikud, stress, numbers)}
        for sentence, tree, candidates, nikud, stress in zip(texts, trees, forms, *marked, strict=True)
    ]
