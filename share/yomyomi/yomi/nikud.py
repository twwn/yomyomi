"""Hebrew vowel signs, and the sounds in Latin letters."""

import re
import unicodedata

from .pronounce import LETTER, MARKS

YOU_DID = re.compile("ת[^א-ת]*([\u05b0\u05b8])[^א-ת]*$")  # the end of כָּתַבְתְּ, כָּתַבְתָּ


def per_letter(plain, marked):
    """Slices of `marked` (letters plus marks) for each character of `plain`."""
    out, j = [], 0
    for c in plain:
        k = marked.find(c, j)
        if k < 0:
            return None
        j = k + 1
        while j < len(marked) and (MARKS.match(marked[j]) or marked[j] == "|") and marked[j] != c:
            j += 1
        out.append(marked[k:j])
    return out


def vowels(marked):
    """Letters with their vowels only: no dagesh, stress or prefix marks."""
    return re.sub(r"[\u05bc\u05bd\u05ab|]", "", marked)


def dots(marked):
    """Of shin or sin."""
    return re.findall("[\u05c1\u05c2]", marked)[:1]


VOWELS = [
    ("u", "\u05bb", "ו\u05bc"),
    ("o", "\u05b9", "ו\u05b9"),
    ("a", "[\u05b7\u05b8\u05b2]", None),
    ("i", "[\u05b4\u05b5]", None),
    ("e", "[\u05b6\u05b1]", None),
    ("0", "\u05b0", None),
]


def first_vowel(marked):
    """Of a word with nikud: its sound, 0 for a shva, "" for none."""
    first, second, *_ = [*LETTER.findall(marked), "", ""]
    # shuruk is all that its letter has, a holam may be followed by other marks
    return next(
        (
            sound
            for sound, sign, vav in VOWELS
            if re.search(sign, first) or (vav and (second == vav if sound == "u" else second.startswith(vav)))
        ),
        "",
    )


def final_vowel(marked):
    """That before a final ה, "" without one."""
    m = re.search("([\u05b6\u05b8])[^א-ת]*ה$", marked.replace("|", ""))
    return m[1] if m else ""


def full_spelling(marked):
    """בֹּוקֶר as בּוֹקֶר: the vowel on the vav that spells it. And no dagesh where a word cannot begin with one."""
    marked = re.sub(
        "([\u05b9\u05bb])([\u05bc\u05c1\u05c2]*\\|?)ו(?![\u0591-\u05c7])",
        lambda m: f"{m[2]}ו" + (m[1] if m[1] == "\u05b9" else "\u05bc"),
        marked,
    )
    return re.sub("^([^בגדכפתו][^א-ת|]*?)\u05bc", r"\1", marked)


ROMAN = {"tʃ": "ch", "dʒ": "j", "ʃ": "sh", "ʒ": "zh", "χ": "kh", "ʁ": "r", "ʔ": "'", "ɡ": "g", "j": "y"}


def romanize(ipa):
    ipa = re.sub("|".join(ROMAN), lambda m: ROMAN[m[0]], ipa)
    accent = "\u0301" if len(re.findall("[aeiou]", ipa)) > 1 else ""
    ipa = re.sub(r"ˈ([^aeiou]*)([aeiou])", rf"\1\2{accent}", ipa).replace("ˈ", "")
    ipa = re.sub(f"(a{accent}?)y(?![a-z])", r"\1i", ipa)  # dai, elái
    return unicodedata.normalize("NFC", ipa.lstrip("'"))
