"""Which row of the wordlist a Hebrew word is: the one that fits what the models say of it here."""

import difflib
import re

from .dicta import usual_nikud
from .nikud import YOU_DID, dots, final_vowel, first_vowel, vowels
from .pronounce import LETTER
from .wordlist import word_options

UD_POS = {
    "NOUN": ("NOUN",),
    "VERB": ("VERB", "PARTICIPLE"),
    "ADJ": ("ADJECTIVE", "PARTICIPLE"),
    "ADV": ("ADVERB",),
    "PROPN": ("PROPERNAME",),
    "PRON": ("PRONOUN",),
    "ADP": ("PREPOSITION", "AT_PREP", "SHEL_PREP"),
    "NUM": ("NUMERAL", "QUANTIFIER"),
    "DET": ("QUANTIFIER", "PRONOUN"),
    "CCONJ": ("CONJUNCTION",),
    "SCONJ": ("CONJUNCTION",),
    "AUX": ("COPULA", "VERB", "EXISTENTIAL", "ADJECTIVE", "PARTICIPLE"),
    "INTJ": ("INTERJECTION",),
}
WL_FEATS = {
    "Masc": "MASCULINE",
    "Fem": "FEMININE",
    "Sing": "SINGULAR",
    "Plur": "PLURAL",
    "Dual": "DUAL",
    "Past": "PAST",
    "Fut": "FUTURE",
    "Pres": "PRESENT",
    "1": "1",
    "2": "2",
    "3": "3",
}
VERBS = "VERB", "PARTICIPLE"
# what everyday words are not
NEVER = [
    ("בן", "בי?ן", (*VERBS, "ADJECTIVE")),
    ("שרה", "שרה", VERBS),
    ("צריכה", "צריכה", ("NOUN",)),
    ("צריך", "צריכה", ("NOUN",)),
]
WANTED = {"Past": "PAST", "Fut": "FUTURE", "Imp": "IMPERATIVE"}
INDEFINITE = {"משהו", "מישהו", "מישהי"}
TENS = {"עשרים", "שלושים", "ארבעים", "חמישים", "שישים", "שבעים", "שמונים", "תשעים"}


def misfit(marked, prefix, form, mo, lemma):
    """Whether the vowel of the first letter excludes this binyan: פָּתְחָה is not pi'el."""
    if mo.pos not in VERBS or not mo.binyan:
        return False
    letters = LETTER.findall(marked.replace("|", ""))[len(prefix) :]
    vowel, binyan = first_vowel("".join(letters)), mo.binyan
    if not vowel:
        return False
    if mo.tense == "TOINFINITIVE":  # לַטִּיסָה, to the flight, is not to pilot
        return binyan == "PIEL" and first_vowel("".join(letters[1:])) in ("i", "u")
    if mo.tense == "FUTURE":
        return misfit_future(binyan, vowel, letters, form, lemma)
    participle = mo.pos == "PARTICIPLE"
    if binyan == "HUFAL" or (binyan == "PUAL" and not (participle and form[0] == "מ")):
        return vowel != "u"
    if mo.tense in ("IMPERATIVE", "BAREINFINITIVE") and binyan == "PIEL":
        return vowel not in "ai"
    # שֵׁב is of ישב, not of שב
    if mo.tense == "IMPERATIVE" and ((vowel == "i" and len(form) == 2) or form in ("שבו", "שבי")):
        return binyan == "PAAL" and lemma[0] not in "ינה"
    if mo.tense == "PAST":
        to_you = mo.person == "2" and mo.number == "SINGULAR" and not mo.suffix_person
        if to_you and not YOU_DID.search(marked):
            return True  # כַּתֶּבֶת, a reporter
        return (binyan == "PAAL" and vowel not in "a0") or (binyan == "PIEL" and vowel != "i")
    return binyan == "PAAL" and participle and vowel == "u"


def misfit_future(binyan, vowel, letters, form, lemma):
    if binyan == "NIFAL" and (vowel == "o" or re.search("[\u05b0\u05b1\u05b2]", "".join(letters[1:2]))):
        return True  # נֹאכַל and יִכְתְּבוּ are no passives: those are נֵאָכֵל and יִכָּתְבוּ
    if binyan == "PAAL" and vowel == "u":  # אוּכַל, "I can"
        return lemma != "יכול"
    if binyan == "HIFIL" and vowel == "i":  # תִּרְאֶה: see, not show
        return lemma != "היטיב"
    if binyan in ("PIEL", "PUAL"):
        return vowel != "0" and not (form[0] == "א" and vowel == "a")
    return vowel != "u" if binyan == "HUFAL" else vowel == "0"


def impossible(m, morph, marked):
    """Whether this row cannot be the word, whatever else speaks for it."""
    row, mo, pos = m.row, m.row["morph"], morph["pos"]
    return (
        row["poetry"]
        or row["pre_modern_form"]
        or row["aramaic"]
        # lekha "to you", not lekh "go!"
        or (pos in ("PRON", "ADP", "DET", "CCONJ", "SCONJ") and mo.pos in VERBS)
        # נועה, משהו
        or (pos == "PROPN" and mo.suffix_person)
        or (m.wordform in INDEFINITE and mo.pos != "PRONOUN")
        # the article is before no such verb
        or ("ה" in m.prefix and mo.tense in WANTED.values())
        # ליד has a row of its own
        or (mo.pos == "PREPOSITION" and row["lex_maleh"] == "יד")
        # sin, so not the prefix she-
        or ("ש" in m.prefix and "\u05c2" in marked[: marked.find(m.wordform[0], len(m.prefix)) + 1])
        or any(
            m.wordform == form and re.fullmatch(lemma, row["lex_maleh"]) and mo.pos in kinds
            for form, lemma, kinds in NEVER
        )
    )


def score(m, tok, prefix, feats, candidates, marked):
    """How well a row of the wordlist fits what the parser and the nikud say, None if not at all."""
    row, mo, morph = m.row, m.row["morph"], tok["morph"]
    if impossible(m, morph, marked):
        return None
    pos, tense, lemma = morph["pos"], morph["feats"].get("Tense"), row["lex_maleh"]
    noun, itself = mo.pos == "NOUN", lemma == m.wordform
    behind = 3 * candidates.index(lemma) / len(candidates) if lemma in candidates else 3
    here, usual = dots(marked), dots(row["lex"])
    points = (
        (4, m.prefix == prefix),
        (9 if pos == "NUM" else 6, mo.pos in UD_POS.get(pos, ())),
        (2, m.morph_anchor),
        (3, lemma == tok["lex"]),
        (3 - behind, True),
        (0.7, len(feats & {mo.gender, mo.number, mo.person, mo.tense})),
        (-3, (mo.pos == "PARTICIPLE" or mo.tense in ("IMPERATIVE", "BAREINFINITIVE")) and tense in ("Past", "Fut")),
        (-3, tense in WANTED and mo.pos in ("VERB", "ADJECTIVE") and mo.tense != WANTED[tense]),
        (-3, (tense == "Pres" and mo.tense in WANTED.values()) or (tense == "Imp" and mo.pos == "PARTICIPLE")),
        (3, mo.pos == "QUANTIFIER" and m.wordform in TENS),  # עשרים, not עשר
        # מַרְאֶה, מַרְאָה
        (
            -3,
            (noun or mo.pos == "ADJECTIVE" or mo.tense == "PAST")
            and itself
            and len({final_vowel(marked), final_vowel(row["lex"])} - {""}) == 2,
        ),
        # שָׂם, not שָׁם
        (-4, bool(here) and bool(usual) and "ש" not in m.prefix and here != usual),
        (-1.5, bool(row["tanakh"]) and noun),  # an adjective may be קָטָן
        (-0.4, bool(row["rabbinic_rare"])),  # also set for everyday words like קפה
        (-4, has_suffix(morph) and not mo.suffix_person),  # אמו: his mother
        (-4, noun and bool(mo.suffix_person) and not has_suffix(morph)),  # דַּקָּה: a minute, not her thin one
        (-1, not re.search("[\u05b0-\u05bb]", row["lex"])),
        (3, tense == "Past" and noun and m.wordform != "שרה" and itself and vowels(marked) == vowels(row["lex"])),
        (-8, misfit(marked, m.prefix, m.wordform, mo, lemma)),
    )
    return sum(weight * says for weight, says in points)


def has_suffix(morph):
    return bool(morph["suffix"] and morph.get("suffix_feats", {}).get("Person"))


def pick_entry(word, tok, candidates, marked, construct=False):
    """The wordlist row that fits the parser's reading of this word best.
    `marked`: the word with its nikud in this sentence."""
    *prefix, stem = tok["seg"]
    prefix, morph = "".join(prefix), tok["morph"]
    options = word_options(word)
    if stem.startswith("יי") and morph["feats"].get("Tense") == "Fut":  # ייצא: the list has it only as יצא
        options += tuple(m for m in word_options(prefix + stem[1:]) if m.row["morph"].tense == "FUTURE")
    feats = {WL_FEATS.get(v) for v in morph["feats"].values()} - {None}
    scored = [(s, m) for m in options if (s := score(m, tok, prefix, feats, candidates, marked)) is not None]
    top = max((s for s, _ in scored), default=0)
    if top < 6:
        return None
    # Lemmas spelled alike (sefer "book", sfar "frontier") score the same: take
    # the one whose vowels fit the sentence, then the commonest.
    tied = [(s, m) for s, m in scored if s > top - 0.5]  # the likeliest first
    if morph["feats"].get("Tense") == "Imp":  # מְשֹׁוךְ: pull, not pulled
        tied = [(s, m) for s, m in tied if m.row["morph"].tense == "IMPERATIVE"] or tied
    if len({m.row["lex"] for _, m in tied}) == 1:
        return max(tied, key=lambda x: x[0])[1]
    here = vowels("".join(LETTER.findall(marked)[len(tied[0][1].prefix) :]))

    def fit(scored):
        s, m = scored
        lemma, spelling = vowels(m.row["lex"]), m.row["lex_maleh"]
        alike = round(difflib.SequenceMatcher(None, here, lemma, autojunk=False).ratio(), 2)
        inflected = construct or spelling != m.wordform  # בִּקְצֵה: of קָצֶה
        # חֲבֵרוֹת: of חֲבֵרָה, not חֶבְרָה
        alike += 0.7 * (inflected and lemma.endswith("\u05b8ה") and here.startswith(lemma[:-2]))
        return alike + 0.3 * (spelling in candidates[:1]) + 0.6 * (inflected and lemma == usual_nikud(spelling)), s

    return max(tied, key=fit)[1]
