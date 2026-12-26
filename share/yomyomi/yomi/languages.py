"""What yomyomi has to know of each language, beside the code that is for it alone. docs/development.md, "Another
language", says what else one needs. Only the standard library, as the windows run in the system's Python."""

import dataclasses
import functools
import re

from .settings import LANGUAGES


@dataclasses.dataclass(frozen=True, kw_only=True)
class Language:
    """The presets are for a language about which nothing else is known."""

    name: str
    codes: tuple  # in files and videos, beside the two letters that yomyomi uses; first the one of three letters
    letters: str  # for use in [...]
    own: str = ""  # if it shares some with another language: those without which a longer text is not in it
    sample: str = ""  # a sentence, with which the models are loaded early

    # How it is written
    rtl: bool = False
    spaced: bool = True  # with blanks between the words
    vertical: bool = False  # may run from top to bottom
    font: str = "Noto Sans"  # in the files of yomyomi-subs
    ends: str = ".!?"  # what ends a sentence

    # The analysis of its words
    longest: int = 600  # characters of a sentence that are analysed at once
    glosses: bool = False  # a dictionary gives the words their meanings; else the language model does

    # What is said in it
    line: int = 64  # letters in a line over a video
    short: int = 14  # up to here, a sentence shares its line with the next one
    pace: float = 0.09  # seconds that a line stays at least for each letter
    sparse: int = 3  # letters per second of speech: with fewer something was not heard

    # For the language model
    exactly: str = ""  # its name, if the one above is not exact
    example: str = '- PHRASE | the words | what they mean together: "in English"'  # lines as it shall write them
    caution: str = ""  # what it often gets wrong
    writing: str = ""  # how it shall write words of the language in an English answer


KNOWN = {
    "ja": Language(
        name="Japanese",
        codes=("jpn", "jp", "jap"),
        letters="\u3040-\u30ff\u3400-\u9fff\U00020000-\U0003ffff々〆ヶ",
        own="\u3040-\u30ff",  # kana; without any it is Chinese
        sample="本を読んだ。",
        spaced=False,
        vertical=True,
        font="Noto Sans CJK JP",
        ends="。！？!?",
        longest=200,
        glosses=True,
        line=34,
        short=8,
        pace=0.25,
        sparse=2,  # usual are 6
        example='- PHRASE | 行ったことがある | the past form + ことがある speaks of experience, not of one event: "have been there before"\n'
        '- PHRASE | 帰るしかない | verb + しかない: nothing else is left: "have no choice but to go home"\n'
        '- SHORT | 食べとく | for 食べておく: "I\'ll eat beforehand"\n'
        '- SHORT | 来とらん | dialect for 来ていない: "hasn\'t come"',
        writing="Write Japanese in its own script and never in Latin letters; words with kanji once with their reading, as in 箸【はし】.",
    ),
    "he": Language(
        name="Hebrew",
        codes=("heb", "iw"),
        letters="\u05d0-\u05ea",
        sample="שלום לכם.",
        rtl=True,
        font="Noto Sans Hebrew",
        ends=".!?׃",
        sparse=3,  # usual are 12
        exactly="Modern Hebrew",
        example='- PHRASE | אין לי זמן | possession is "there is not + to me": "I have no time"\n'
        '- USE | תגיד לי | the future serves as a request: "tell me", not "you will tell me"',
        caution=" The words ה, ש and את never change their form. The gender of a possessive ending is that of the owner. \
A participle such as יודע or רוצה shows no person: the situation tells who is meant. Nif'al such as נגמר or נשאר is often not passive. \
A thing is הוא or היא after the gender of its noun. לי or לך after a verb can be the person affected.",
        writing="Write Hebrew in its own script and never in Latin letters.",
    ),
}


@functools.cache
def letter(lang):
    """A pattern for one letter of it."""
    return re.compile(f"[{KNOWN[lang].letters}]")


@functools.cache
def own_letter(lang):
    """For one that only this language has."""
    return re.compile(f"[{KNOWN[lang].own or KNOWN[lang].letters}]")


def detect(text):
    """The language of a text, one of those that yomyomi is to know: of the likeliest the first."""
    return max(LANGUAGES, key=lambda lang: len(letter(lang).findall(text)))


def names(join):
    """Of those that yomyomi is to know."""
    return join.join(KNOWN[lang].name for lang in LANGUAGES)


def following(lang):
    """The one after it, for the key that takes another language."""
    at = LANGUAGES.index(lang) + 1 if lang in LANGUAGES else 0
    return LANGUAGES[at % len(LANGUAGES)]
