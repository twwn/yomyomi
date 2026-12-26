"""Hebrew without its models: the answers of the parser and the rows of the wordlist are made up."""

import unicodedata
from types import SimpleNamespace

import pytest
from yomi import grammar, hebrew, nikud, pronounce, rows


def said(seg, pos, lex="", prefixes=(), suffix=None, **feats):
    """What the parser says of a word. `seg`: its parts, joined with +."""
    morph = {"pos": pos, "feats": feats, "prefixes": list(prefixes), "suffix": bool(suffix), "suffix_feats": suffix}
    return {"seg": seg.split("+"), "lex": lex, "morph": morph}


def row(pos, lemma="", tense=None, binyan=None, person=None, gender=None, number=None, passive=False):
    morph = SimpleNamespace(
        pos=pos, tense=tense, binyan=binyan, person=person, gender=gender, number=number, suffix_person=None
    )
    return {"morph": morph, "lex_maleh": lemma, "lex": lemma, "aramaic": False, "passive": passive}


def entry(*args, **more):
    return SimpleNamespace(row=row(*args, **more), prefix="", wordform="")


@pytest.fixture(autouse=True)
def wordlist(monkeypatch):
    """A wordlist with these rows: {word: [row, ...]}"""
    words = {}
    for module in (grammar, pronounce):
        monkeypatch.setattr(
            module,
            "word_options",
            lambda word: [SimpleNamespace(prefix="", morph_anchor=True, row=r) for r in words.get(word, ())],
        )
    return words


# --- nikud and sounds ---
@pytest.mark.parametrize(
    "marked, first, last",
    [
        ("שׁוּלְחָן", "u", ""),
        ("שָׁלוֹם", "a", ""),
        ("יוֹם", "o", ""),
        ("מַרְאֶה", "a", "\u05b6"),
        ("כְּתֹבֶת", "0", ""),
        ("עוּגָה", "u", "\u05b8"),
    ],
)
def test_first_and_final_vowel(marked, first, last):
    assert (nikud.first_vowel(marked), nikud.final_vowel(marked)) == (first, last)


def test_letters_with_their_marks():
    assert nikud.per_letter("אבא בא", "אַבָּא בָּא") == ["אַ", "בָּ", "א", " ", "בָּ", "א"]
    assert nikud.per_letter("אב", "אַ") is None


def test_the_vowel_on_the_vav_that_spells_it():
    assert nikud.full_spelling("בֹּוקֶר") == "בּוֹקֶר"
    assert nikud.full_spelling("שֻׁולְחָן") == "שׁוּלְחָן"


@pytest.mark.parametrize("ipa, roman", [("ʃalˈom", "shalóm"), ("χˈam", "kham"), ("ʔelˈaj", "elái"), ("dʒˈuk", "juk")])
def test_latin_letters(ipa, roman):
    assert nikud.romanize(ipa) == roman


@pytest.mark.parametrize(
    "n, masculine, feminine",
    [
        (0, "ʔˈefes", "ʔˈefes"),
        (3, "ʃloʃˈa", "ʃalˈoʃ"),
        (12, "ʃnˈejm ʔasˈaʁ", "ʃtˈem ʔesʁˈe"),
        (25, "ʔesʁˈim veχamiʃˈa", "ʔesʁˈim veχamˈeʃ"),
        (1948, "ʔˈelef tʃˈa meʔˈot ʔaʁbaʔˈim uʃmonˈa", "ʔˈelef tʃˈa meʔˈot ʔaʁbaʔˈim veʃmˈone"),
        (120, "mˈeʔa veʔesʁˈim", "mˈeʔa veʔesʁˈim"),
    ],
)
def test_numbers(n, masculine, feminine):
    assert (pronounce.number_sounds(n, True), pronounce.number_sounds(n, False)) == (masculine, feminine)


def test_a_number_takes_the_gender_of_what_is_counted(wordlist):
    wordlist["ילדים"] = [row("NOUN", "ילד", gender="MASCULINE", number="PLURAL")]
    wordlist["ילדות"] = [row("NOUN", "ילדה", gender="FEMININE", number="PLURAL")]
    assert pronounce.counted(3, "ילדים") == "ʃloʃˈa" and pronounce.counted(3, "ילדות") == "ʃalˈoʃ"
    assert pronounce.counted(2, "ילדים") == "ʃnˈej" and pronounce.counted(1948, "ילדים") == ""


# --- grammar in words ---
@pytest.mark.parametrize(
    "word, tok, row_, marked, words",
    [
        ("לי", said("לי", "PRON"), None, "לִי", "preposition + “me”"),
        ("את", said("את", "ADP", "את"), None, "אֶת", "direct-object marker"),
        ("יש", said("יש", "VERB"), None, "יֵשׁ", "existential"),
        ("שלוש", said("שלוש", "NUM", Gender="Fem"), None, "שָׁלוֹשׁ", "number, feminine"),
        ("זאת", said("זאת", "PRON", Gender="Fem", Number="Sing"), None, "זֹאת", "demonstrative, feminine singular"),
        (
            "כתבת",
            said("כתבת", "VERB", Tense="Past", Person="2", Gender="Masc", Number="Sing"),
            entry("VERB", "כתב", "PAST", "PAAL", "2"),
            "כָּתַבְתְּ",
            "pa'al past, 2nd person feminine singular",
        ),
        (
            "כתבו",
            said("כתבו", "VERB", Tense="Past", Person="3", Gender="Masc", Number="Plur"),
            entry("VERB", "כתב", "PAST", "PAAL", "3"),
            "כָּתְבוּ",
            "pa'al past, 3rd person plural",
        ),
        (
            "כתוב",
            said("כתוב", "VERB", Gender="Masc", Number="Sing"),
            entry("PARTICIPLE", "כתוב", binyan="PAAL", passive=True),
            "כָּתוּב",
            "pa'al passive participle, masculine singular",
        ),
        (
            "נמצא",
            said("נמצא", "VERB", Tense="Past", Person="3", Gender="Masc", Number="Sing"),
            entry("VERB", "נמצא", "PAST", "NIFAL", "3"),
            "נִמְצָא",
            "nif'al present or past, masculine singular",
        ),
        (
            "ספרי",
            said("ספרי", "NOUN", Gender="Masc", Number="Sing", suffix={"Person": "1", "Number": "Sing"}),
            entry("NOUN", "ספר", gender="MASCULINE"),
            "סִפְרִי",
            "noun, masculine singular + “my”",
        ),
    ],
)
def test_grammar_in_words(word, tok, row_, marked, words):
    assert grammar.describe(word, tok, row_, False, marked) == words


def feats(tok):
    return "/".join(tok["morph"]["feats"].get(k, "") for k in ("Tense", "Person", "Gender", "Number"))


def test_what_the_words_around_say(wordlist):
    def mended(tok, marked, before=None, after="", has_subject=False, to_a_man=False):
        return grammar.mended(tok, before, after, marked, has_subject, to_a_man)

    wordlist["סגרי"] = [row("VERB", "סגר", "IMPERATIVE", "PAAL")]
    close = said("סגרי", "VERB", Tense="Past", Person="1", Number="Sing")
    assert feats(mended(close, "סִגְרִי")) == "Imp/2/Fem/Sing"
    offer = said("תציע", "VERB", Tense="Fut", Person="3", Gender="Fem", Number="Sing")
    assert feats(mended(offer, "תַּצִּיעַ")) == "Fut/2/Masc/Sing"
    assert feats(mended(offer, "תַּצִּיעַ", has_subject=True)) == "Fut/3/Fem/Sing"
    came = said("באה", "VERB", Tense="Past", Person="3", Gender="Fem", Number="Sing")
    assert feats(mended(came, "בָּאָה", before=said("את", "PRON"))) == "Pres//Fem/Sing"
    ran = said("רצו", "VERB", "רצה", Tense="Past", Person="3", Number="Plur")
    assert mended(ran, "רָצוּ", after=" הביתה")["lex"] == "רץ" and mended(ran, "רָצוּ", after=" לאכול")["lex"] == "רצה"
    glad = said("שמחתי", "VERB", "שימח", suffix={"Person": "1", "Number": "Sing"}, Tense="Past", Person="2")
    assert feats(mended(glad, "שָׂמַחְתִּי")).startswith("Past/1/")  # not "you made me glad"
    assert not mended(glad, "שָׂמַחְתִּי")["morph"]["suffix"]
    second = said("שנייה", "ADJ", "שני")
    assert mended(second, "שְׁנִיָּה")["morph"]["pos"] == "NOUN"
    assert mended(second, "שְׁנִיָּה", before=said("פעם", "NOUN"))["morph"]["pos"] == "ADJ"


# --- the row of the wordlist ---
@pytest.mark.parametrize(
    "marked, form, tense, binyan, excluded",
    [
        ("פָּתְחָה", "פתחה", "PAST", "PIEL", True),
        ("פָּתְחָה", "פתחה", "PAST", "PAAL", False),
        ("דִּבֵּר", "דיבר", "PAST", "PAAL", True),
        ("נֹאכַל", "נאכל", "FUTURE", "NIFAL", True),
        ("תִּרְאֶה", "תראה", "FUTURE", "HIFIL", True),
        ("תַּרְאֶה", "תראה", "FUTURE", "HIFIL", False),
        ("לַטִּיסָה", "טיסה", "TOINFINITIVE", "PIEL", True),
    ],
)
def test_a_vowel_excludes_a_binyan(marked, form, tense, binyan, excluded):
    morph = row("VERB", tense=tense, binyan=binyan, person="3")["morph"]
    assert rows.misfit(marked, "", form, morph, form) is excluded


# --- the words of a sentence ---
def parsed(sentence, *words):
    """The parser's tokens: (where it stands, part of speech, the word it hangs on, how)."""
    return [
        {
            **said(sentence[a:b], pos, sentence[a:b]),
            "offsets": {"start": a, "end": b},
            "syntax": {"dep_head_idx": head, "dep_func": func},
        }
        for (a, b), pos, head, func in words
    ]


def test_a_geresh_does_not_part_a_word():
    text = "ראיתי ג'ירפה"
    tokens = parsed(text, ((0, 5), "VERB", 0, "root"), ((6, 7), "PROPN", 2, "x"), ((8, 12), "NOUN", 0, "obj"))
    words, place = hebrew.join_geresh(tokens, [["a"], ["b"], ["c"]], text)
    assert [w["seg"] for w, _ in words] == [["ראיתי"], ["ג'ירפה"]] and place == [0, 1, 1]
    assert words[1][0]["morph"]["pos"] == "NOUN" and words[1][1] == [] and words[0][1] == ["a"]


def test_a_large_number_is_one_word():
    text = "עלה 1,250 שקל"
    tokens = parsed(
        text, ((0, 3), "VERB", 0, "root"), ((4, 5), "NUM", 2, "x"), ((5, 6), "PUNCT", 1, "x"),
        ((6, 9), "NUM", 4, "x"), ((10, 13), "NOUN", 0, "obj"),
    )  # fmt: skip
    words, place = hebrew.join_geresh(tokens, [], text)
    assert [text[w["offsets"]["start"] : w["offsets"]["end"]] for w, _ in words] == ["עלה", "1,250", "שקל"]
    assert place == [0, 1, 1, 1, 2]


def test_which_noun_another_one_hangs_on():
    text = "בית ספר"
    tokens = parsed(text, ((0, 3), "NOUN", 0, "root"), ((4, 7), "NOUN", 0, "compound:smixut"))
    assert hebrew.in_construct(tokens, [(t, []) for t in tokens], [0, 1]) == {0}


@pytest.mark.parametrize(
    "sentence, digits, reads",
    [
        ("יש 20 ילדים", "20", True),
        ("עלה 1,250 שקל", "1,250", True),
        ("בשעה 14:30", "14", False),
        ("בשעה 14:30", "30", False),
        ("המקום ה-5", "5", False),
        ("חייגו *2407", "2407", False),
        ("ירד ב 20%", "20", False),
        ("קוד 1234567", "1234567", False),
    ],
)
def test_which_digits_are_a_number(sentence, digits, reads):
    start = sentence.index(digits)
    assert bool(hebrew.is_number(sentence, start, start + len(digits))) == reads


def test_the_card_of_a_number(monkeypatch):
    monkeypatch.setattr(hebrew, "counted", lambda n, noun: pronounce.number_sounds(n, noun == "ילדים"))
    boys, girls = "יש 3 ילדים", "יש 3 ילדות"
    assert hebrew.number("3", boys, 4)["form"] == ["number, masculine"]
    assert hebrew.number("3", girls, 4)["form"] == ["number"]
    assert hebrew.number("3", boys, 4)["roman"] != hebrew.number("3", girls, 4)["roman"]


@pytest.mark.parametrize(
    "ipa, seg, tense, gender, root, right",
    [
        ("baʔˈa", "באה", "Past", "Fem", "בוא", "bˈaʔa"),
        ("ʁatsˈu", "רצו", "Past", None, "רוץ", "ʁˈatsu"),  # they ran
        ("ʁatsˈu", "רצו", "Past", None, "רצי", "ʁatsˈu"),  # they wanted
        ("ʁatsˈu", "רצו", "Fut", None, "רוץ", "ʁatsˈu"),
        ("ˈuzʁok", "ו+זרוק", "Imp", None, "זרק", "uzʁˈok"),
        ("ʃavˈu", "שבו", "Imp", None, "ישב", "ʃvˈu"),
    ],
)
def test_the_stress_of_short_verbs(ipa, seg, tense, gender, root, right):
    word = said(seg, "VERB", Tense=tense, **({"Gender": gender} if gender else {}))
    assert hebrew.stressed(ipa, word, root) == right


@pytest.mark.parametrize(
    "marked, seg, binyan, right",
    [
        ("עָזְבוּ", "עזבו", "PAAL", "עִזְבוּ"),
        ("פָּתַח", "פתח", "PAAL", "פְּתַח"),
        ("עָצַר", "עצר", "PAAL", "עֲצַר"),
        ("שָׁבוּ", "שבו", "PAAL", "שְׁבוּ"),
        ("הִרְאִי", "הראי", "HIFIL", "הַרְאִי"),
        ("דַּבֵּר", "דבר", "PIEL", "דַּבֵּר"),
        ("נִסָּה", "נסה", "PIEL", "נַסֵּה"),
        ("בָּנָה", "בנה", "PAAL", "בְּנֵה"),  # the vowels of the past
        ("עָשָׂה", "עשה", "PAAL", "עֲשֵׂה"),
        ("פְּנֶה", "פנה", "PAAL", "פְּנֵה"),
    ],
)
def test_the_vowels_of_an_imperative(marked, seg, binyan, right):
    asked = hebrew.as_asked(marked, said(seg, "VERB", Tense="Imp"), binyan)
    assert unicodedata.normalize("NFC", asked) == unicodedata.normalize("NFC", right)  # marks in any order
    assert hebrew.as_asked(marked, said(seg, "VERB", Tense="Past"), binyan) == marked


def test_the_pieces_of_a_prefix():
    assert hebrew.segments("וכשה") == ["ו", "כש", "ה"] and hebrew.segments("לכש") == ["לכש"]


@pytest.mark.parametrize(
    "word, seg, pos, here, found, form",
    [
        ("אחד", "אחד", "NUM", "אֶחָד", {"lex": "אַחַת", "lex_maleh": "אחת"}, ("אֶחָד", "אחד")),
        ("ארז", "ארז", "PROPN", "אָרָז", {}, ("אָרָז", "ארז")),  # a name as it is read here
        ("היה", "היה", "VERB", "הָיָה", {"lex": "היי", "root": "היי"}, ("הָיָה", "היה")),
        ("עליו", "עליו", "PRON", "עָלָיו", {"lex": "הוּא", "lex_maleh": "הוא"}, ("עָלָיו", "עליו")),
        ("הבית", "ה+בית", "NOUN", "הַבַּיִת", {"lex": "בַּיִת", "lex_maleh": "ביית"}, ("בַּיִת", "בית")),
        ("הוריי", "הורי", "NOUN", "הוֹרַי", {"lex": "הוֹרֶה", "lex_maleh": "הורה"}, ("הוֹרִים", "הורים")),
    ],
)
def test_the_dictionary_form(word, seg, pos, here, found, form):
    token = said(seg, pos, seg.split("+")[-1])
    letters = pronounce.LETTER.findall(here)
    assert hebrew.dictionary_form(word, token, found, letters)[:2] == form
