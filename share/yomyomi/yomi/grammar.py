"""The grammar of a Hebrew word in words, and what the parser says wrongly of it."""

import re

from .nikud import YOU_DID, final_vowel
from .pronounce import LETTER
from .rows import INDEFINITE, TENS, WANTED, WL_FEATS, has_suffix
from .wordlist import word_options

POS_NAME = {
    "ADJ": "adjective",
    "ADV": "adverb",
    "PROPN": "name",
    "ADP": "preposition",
    "CCONJ": "conjunction",
    "SCONJ": "conjunction",
    "DET": "determiner",
    "NUM": "number",
    "PRON": "pronoun",
    "AUX": "auxiliary",
    "INTJ": "interjection",
}
BINYAN = {
    "PAAL": "pa'al",
    "PIEL": "pi'el",
    "PUAL": "pu'al",
    "HIFIL": "hif'il",
    "HUFAL": "huf'al",
    "HITPAEL": "hitpa'el",
    "NIFAL": "nif'al",
}
TENSE = {
    "Past": "past",
    "Fut": "future",
    "Pres": "present",
    "Imp": "imperative",
    "TOINFINITIVE": "infinitive",
    "BAREINFINITIVE": "infinitive",
}
VERB_ELSE = {"ADJECTIVE": "adjective", "ADVERB": "adverb", "NOUN": "noun", "PARTICIPLE": "present"}
PERSON = {"1": "1st person", "2": "2nd person", "3": "3rd person"}
GENDER = {"Masc": "masculine", "Fem": "feminine"}
NUMERUS = {"Sing": "singular", "Plur": "plural", "Dual": "dual"}
SUFFIX = {
    ("1", "Sing"): ("me", "my"),
    ("1", "Plur"): ("us", "our"),
    ("2", "Sing"): ("you", "your"),
    ("2", "Plur"): ("you", "your"),
    ("3", "Plur"): ("them", "their"),
    "Fem": ("her", "her"),
    "Masc": ("him", "his"),
}
SUFFIX_LETTERS = {
    letters: dict(zip(("Person", "Gender", "Number"), says, strict=True))
    for letters, says in {
        "י": ("1", "", "Sing"),
        "נו": ("1", "", "Plur"),
        "ך": ("2", "", "Sing"),
        "כם": ("2", "", "Plur"),
        "כן": ("2", "", "Plur"),
        "ו": ("3", "Masc", "Sing"),
        "ה": ("3", "Fem", "Sing"),
        **dict.fromkeys(("הם", "הן", "ם", "ן"), ("3", "", "Plur")),
    }.items()
}
PRONOUN = {
    "אני": ("1", "", "Sing"),
    "אנחנו": ("1", "", "Plur"),
    "אנו": ("1", "", "Plur"),
    "אתה": ("2", "Masc", "Sing"),
    "את": ("2", "Fem", "Sing"),
    "אתם": ("2", "Masc", "Plur"),
    "אתן": ("2", "Fem", "Plur"),
    "הוא": ("3", "Masc", "Sing"),
    "היא": ("3", "Fem", "Sing"),
    "הם": ("3", "Masc", "Plur"),
    "הן": ("3", "Fem", "Plur"),
}
THIS = {"זה", "זאת", "זו", "אלה", "אלו"}
MODAL = {"צריך", "חייב", "יכול", "אסור", "מותר", "אמור", "עשוי", "עלול", "מוכרח"}
# לי and בו: the parser calls them pronouns, but להם a preposition with one
WITH_PREFIX = {
    "י": "me",
    "ך": "you",
    "ו": "him",
    "ה": "her",
    "נו": "us",
    "כם": "you",
    "כן": "you",
    "הם": "them",
    "הן": "them",
}
WITH_US = re.compile("[בל](" + "|".join(WITH_PREFIX) + ")")
WITH = re.compile("אי?ת(י|ך|ו|ה|נו|כם|כן|ם|ן)")
PARSERS = {v: k for k, v in WL_FEATS.items()}  # the words of the wordlist as the parser says them
# שְׁתוֹק
LIKE_SHTOK = re.compile(
    "[א-ת][^א-ת]*[\u05b0\u05b2\u05b8][^א-ת]*[א-ת][^א-ת]*(?:ו\u05b9|\u05b9[^א-ת]*ו)[^א-ת]*[א-ת][^א-ת]*$"
)


def is_with(stem, marked):
    """איתך, or אתך if read so: "with you", not a form of את."""
    return bool(WITH.fullmatch(stem)) and (stem.startswith("אית") or bool(re.search("א[^א-ת]*\u05b4[^א-ת]*ת", marked)))


def agreement(word, tok, entry, marked):
    """(person, gender, number), as the wordlist has them where the parser says what this form cannot be."""
    morph, f = tok["morph"], tok["morph"]["feats"]
    said = f.get("Person", ""), f.get("Gender", ""), f.get("Number", "")
    if morph["pos"] == "PRON":
        return PRONOUN.get(tok["seg"][-1], said)
    if f.get("Tense") == "Past" and said[0] == "2" and (m := YOU_DID.search(marked)):
        return "2", "Fem" if m[1] == "\u05b0" else "Masc", said[2]  # כָּתַבְתְּ, כָּתַבְתָּ
    mo = entry.row["morph"] if entry else None
    if f.get("Tense") == "Pres" or (mo and mo.pos in ("PARTICIPLE", "ADJECTIVE") and f.get("Tense") not in WANTED):
        vowel = final_vowel(marked) if said[2] != "Plur" and not has_suffix(morph) else ""
        # עוֹשֶׂה, עוֹשָׂה. Hebrew has no person there
        return ("", {"\u05b6": "Masc", "\u05b8": "Fem"}.get(vowel, said[1]), said[2])
    # מַרְאֶה, מַרְאָה, but also לַיְלָה
    if mo and mo.pos == "NOUN" and (vowel := final_vowel(marked)) and not has_suffix(morph):
        usual = "MASCULINE" if vowel == "\u05b6" else "FEMININE"
        return "", PARSERS[usual] if mo.gender == usual else said[1], said[2]
    if mo and mo.pos == "VERB" and mo.person and mo.tense == "FUTURE":
        return future_agreement(word, entry, said)
    return said


def future_agreement(word, entry, said):
    """What the parser says if the wordlist has such a form, else the nearest that it has."""
    mo = entry.row["morph"]
    rows = [m.row["morph"] for m in word_options(word) if m.row["lex"] == entry.row["lex"]]
    possible = [
        (r.person, r.gender, r.number)
        for r in rows
        if (r.binyan, r.tense, r.suffix_person) == (mo.binyan, mo.tense, mo.suffix_person)
    ]

    def allowed(p):
        return all(a in (None, "ANY") or not b or a == WL_FEATS.get(b) for a, b in zip(p, said, strict=True))

    if not possible or any(map(allowed, possible)):
        return said
    nearest = max(possible, key=lambda p: (p[1] == WL_FEATS.get(said[1]), p[0] == said[0]))
    return tuple(PARSERS.get(p, "") for p in nearest)


def suffix_of(tok):
    """The pronoun at the end of the word: ("me", "my"), None without one."""
    if not has_suffix(tok["morph"]):
        return None
    says = tok["morph"]["suffix_feats"]
    if m := re.search("(נו|כם|כן|הם|הן|ך|י|ו|ה|ם|ן)$", tok["seg"][-1]):  # its letters are certain
        says = SUFFIX_LETTERS[m[1]]
    return SUFFIX.get((says["Person"], says.get("Number"))) or SUFFIX["Fem" if says.get("Gender") == "Fem" else "Masc"]


def small_word(word, tok, marked, construct, suffix):
    """What a word is that is no noun, adjective or verb, None for those."""
    morph, stem = tok["morph"], tok["seg"][-1]
    pos = morph["pos"]
    if pos in ("PRON", "ADP") and (m := WITH_US.fullmatch(word)):
        return f"preposition + “{WITH_PREFIX[m[1]]}”"
    if pos == "ADP" and tok["lex"] == "את" and not is_with(stem, marked):
        return f"object marker + “{suffix[0]}”" if suffix else "direct-object marker"
    if stem in ("יש", "אין") and pos in ("VERB", "AUX"):
        return "existential"
    if stem in INDEFINITE:
        return "indefinite pronoun"
    if pos == "NUM":  # שלושה and שלוש are not singular; the tens have no gender
        gender = GENDER.get(morph["feats"].get("Gender"))
        return "number" + " construct" * construct + (f", {gender}" if gender and stem not in TENS else "")
    return None


def tense_of(tok, row, person):
    """What form of a verb this is, and its person: None where the form leaves that open."""
    said, stem, mo = tok["morph"]["feats"].get("Tense"), tok["seg"][-1], row.get("morph")
    if said == "Imp" and stem[0] == "ת" and mo and mo.tense == "FUTURE":
        return "future", person  # תרשמי: the imperative is רשמי
    tense = TENSE.get(said) or (mo and mo.tense and TENSE.get(mo.tense, mo.tense.lower()))
    if tense == "past" and mo and mo.binyan == "NIFAL" and stem[-1] == "א" and person == PERSON["3"]:
        return "present or past", None  # נמצא: the same for both
    # כתוב, תלויה
    passive = mo and row.get("passive") and mo.pos in ("PARTICIPLE", "ADJECTIVE") and "ו" in row["lex_maleh"][1:-1]
    if passive and tense in (None, "present"):
        return "passive participle", person
    return tense or VERB_ELSE.get(mo and mo.pos, "verb"), person


def describe(word, tok, entry, construct, marked):
    """Morphology in words, e.g. "pi'el past, 3rd person plural"."""
    morph, stem, suffix = tok["morph"], tok["seg"][-1], suffix_of(tok)
    if small := small_word(word, tok, marked, construct, suffix):
        return small
    pos, tense = morph["pos"], morph["feats"].get("Tense")
    row = entry.row if entry else {}
    mo = row.get("morph")
    person, gender, number = agreement(word, tok, entry, marked)
    person, gender, number = PERSON.get(person), GENDER.get(gender), NUMERUS.get(number)
    if pos == "PRON" and stem in THIS:
        return ", ".join(filter(None, ("demonstrative", " ".join(filter(None, (gender, number))))))
    bits = [BINYAN[mo.binyan]] if mo and mo.binyan and pos in ("VERB", "AUX", "ADJ") else []
    if pos == "VERB":
        form, person = tense_of(tok, row, person)
        bits.append(form)
    elif pos == "AUX":
        bits += ["modal"] if row.get("lex_maleh") in MODAL else [TENSE.get(tense), "auxiliary"]
    else:
        bits.append(POS_NAME.get(pos, pos.lower()))  # כתוב too: as a word of its own it is an adjective
    if construct and pos in ("NOUN", "ADJ", "PROPN"):
        bits.append("construct")
    they = number == "plural" and person
    if (
        person == "1st person"
        or (they == "3rd person" and tense == "Past")
        or (they and tense == "Fut" and word.endswith("ו"))
    ):
        gender = None  # the same for both
    said = " ".join(filter(None, bits))
    if agree := " ".join(filter(None, (person, gender, number))):
        said += f", {agree}"
    if suffix:
        me, my = suffix
        said += f" + “{my if pos == 'NOUN' or stem.startswith('של') else me}”"
    return said


def request(tokens):
    """תרשמי and תבדוק: the future is the usual way to ask for something."""
    words = [t for t in tokens if t.get("n")]
    if "?" in tokens[-1]["s"]:
        return
    for before, t in zip([None, *words], words, strict=False):
        if re.search("future, 2nd person", t["form"][0]) and not t["prefix"]:
            if before and before["s"] == "אל":
                t["form"][0] += "; אל + future: don't …!"
            elif not before or before["s"] not in ("אתה", "את", "אתם", "אתן", "אם", "לא", "כאשר", "אולי", "בטח"):
                t["form"][0] += "; often a request: do …!"


# after רצו: they ran, else they wanted
RUN = re.compile(" (?:מהר|הביתה|אחרי(?:ו|ה|הם|הן|י|נו|ך|כם)?|אל|לכיוון|החוצה|לשם|לפה)(?![א-ת])")
SHE_IS = {
    "זו",
    "זאת",
    "אני",
    "היא",
    "את",
    "הייתה",
    "תהיה",
    "להיות",
    "הגיעה",
    "יצאה",
    "סיימה",
    "באה",
    "הגעתי",
    "יצאתי",
    "סיימתי",
}


def with_feats(tok, feats):
    return {**tok, "morph": {**tok["morph"], "feats": feats}}


def a_moment(tok, before, after):
    """שנייה: whether it is "just a second", not "the second one"."""
    if "ה" in "".join(tok["seg"][:-1]) or "DET" in tok["morph"]["prefixes"]:
        return bool(re.match(" (?:הזאת|הזו|האחרונה)(?![א-ת])", after))
    return not before or (before["morph"]["pos"] != "NOUN" and before["seg"][-1] not in SHE_IS)


def imperative(tok, marked):
    """The grammar of a verb that asks for something though the parser does not say so, else None."""
    f, stem = tok["morph"]["feats"], tok["seg"][-1]
    rows = [m.row for m in word_options(stem) if not m.prefix and m.row["morph"].tense == "IMPERATIVE"]
    if not rows:
        return None
    tense, to_you = f.get("Tense"), {"Tense": "Imp", "Person": "2", "Number": "Sing"}
    ends_so = stem[-1] == "י" and not stem.endswith("תי") and len(stem) > 2 and not has_suffix(tok["morph"])
    if tense != "Fut" and ends_so and any(not row["aramaic"] for row in rows):  # סגרי
        return {**to_you, "Gender": "Fem"}
    own = "".join(LETTER.findall(marked)[len("".join(tok["seg"][:-1])) :])
    if tense in (None, "Pres", "Past") and LIKE_SHTOK.match(own):
        return {**to_you, "Gender": "Masc"}
    if tense == "Past" and f.get("Person") == "2" and not re.search("ת[םן]?$", stem) and not has_suffix(tok["morph"]):
        return {**f, "Tense": "Imp"}  # ופתח את הדלת, פנה ימינה: "you opened" ends in ת
    if tense == "Fut" and stem[0] not in "אניתה":  # וזרוק
        return {**f, "Tense": "Imp", "Person": "2"}
    return None


def mended(tok, before, after, marked, has_subject, to_a_man):
    """What the parser says, unless the words around it say otherwise. `before`: the word before it, without לא and the like;
    `after`: the text behind it; `has_subject`: whether it or a word before it has one; `to_a_man`: whether a word before it asks one."""
    f, stem = tok["morph"]["feats"], tok["seg"][-1]
    if stem == "שנייה":
        moment = a_moment(tok, before, after)
        return {**tok, "lex": stem, "morph": {**tok["morph"], "pos": "NOUN"}} if moment else tok
    if tok["morph"]["pos"] != "VERB":
        return tok
    if asks := imperative(tok, marked):
        return with_feats(tok, asks)
    if f.get("Tense") == "Past" and stem.endswith("תי") and has_suffix(tok["morph"]):  # שמחתי: not "you … me", תני
        mine = {"Tense": "Past", "Person": "1", "Number": "Sing"}
        return {**tok, "morph": {**tok["morph"], "feats": mine, "suffix": False}}
    if stem == "רצו" and RUN.match(after):
        return {**tok, "lex": "רץ"}
    tense, no_person = f.get("Tense"), {k: v for k, v in f.items() if k != "Person"}
    if tense == "Pres" and YOU_DID.search(marked):  # נִסְחַפְתָּ
        return with_feats(tok, {"Tense": "Past", "Person": "2", "Gender": "Masc", "Number": "Sing"})
    if tense == "Past" and final_vowel(marked) == "\u05b6" and not has_suffix(tok["morph"]):  # נִרְאֶה
        return with_feats(tok, {**no_person, "Tense": "Pres"})
    who = f.get("Person"), f.get("Gender"), f.get("Number")
    you_or_she = tense == "Fut" and stem[0] == "ת"
    if you_or_she and stem[-1] != "י" and who == ("2", "Fem", "Sing"):
        f = {**f, "Person": "3"}  # to a woman it would end in י
    if f.get("Person") != "3":
        return tok
    to_you = len(tok["seg"]) == 1 or (to_a_man and "".join(tok["seg"][:-1]) in ("ש", "כש"))
    if tense == "Past" and before and PRONOUN.get(before["seg"][-1], "3")[0] != "3":
        # את חינכת, את באה
        f = {**f, "Person": "2"} if YOU_DID.search(marked) else {**no_person, "Tense": "Pres"}
    elif you_or_she and f.get("Number") == "Sing" and not has_subject and to_you:
        # תציע לו: offer him; כשתגיע: when you are there
        f = {**f, "Person": "2", "Gender": "Masc"}
    return with_feats(tok, f)
