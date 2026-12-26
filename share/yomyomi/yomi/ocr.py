"""OCR: finds out the language and the direction of the text, and reads it."""

import re

import cv2

from .core import KANJI, emit, share
from .languages import KNOWN, letter, names
from .ocr_hebrew import ocr_he
from .ocr_japanese import clear, confidence, ja_direction, ja_lines, ocr_ja
from .picture import ink
from .settings import LANGUAGES

KANJI_HIRA = re.compile(f"[\u3040-\u309f{KANJI}]")


def op_ocr(req, warm_up=lambda lang: None):
    """`warm_up` is told the language as soon as it is known or likely."""
    img = cv2.imread(req["path"])
    if img is None:
        raise RuntimeError("the captured image could not be read")
    if min(img.shape[:2]) < 5:
        raise RuntimeError("The selection is too small")
    lang, direction = LANGUAGES[0] if len(LANGUAGES) < 2 else req.get("lang"), None
    if lang:
        warm_up(lang)
    others = [x for x in LANGUAGES if x in readers() and lang in (None, x)]
    if lang == "ja" or (not lang and "ja" in LANGUAGES):
        lines, (mask, clean) = quick_look(img), ink(img)
        direction = ja_direction(lines, mask)
        if not lang:
            certain, likely = japanese_or_not(lines, direction)
            lang = "ja" if certain or not others else None
            warm_up("ja" if likely or lang else others[0])
    if lang != "ja":
        if not others:
            raise RuntimeError(f"yomyomi cannot read {KNOWN[lang or LANGUAGES[0]].name} from pictures yet")
        texts = {x: readers()[x](img) for x in others}
        best = lang or max(texts, key=lambda x: share(letter(x), texts[x]))
        text = texts[best]
        lang = lang or (best if "ja" not in LANGUAGES or share(letter(best), text) > 0.5 else "ja")
    if lang == "ja":
        text = re.sub(r"[．.・]{2,}", "…", ocr_ja(img, lines, mask, clean, direction, req.get("direction")))
    if not text.strip():
        raise RuntimeError(f"No {names(' or ')} text found in the selection")
    emit(req["id"], "text", lang=lang, text=text, direction=direction if lang == "ja" else None)  # as detected
    return lang, text


def readers():
    """For each language but Japanese, which has a direction too: picture -> text."""
    return {"he": ocr_he}


def quick_look(img):
    """What meikiocr finds. Letters can be too large for it: then in half the size."""
    lines = ja_lines(img)
    if any(map(clear, lines)) or max(img.shape) <= 300:
        return lines
    half = [{**l, "box": [2 * v for v in l["box"]]} for l in ja_lines(cv2.resize(img, None, fx=0.5, fy=0.5))]
    return half if any(map(clear, half)) else lines


def japanese_or_not(lines, direction):
    """Whether it certainly is, and whether that is likelier. meikiocr takes Hebrew for a few katakana, and is not sure
    of them."""
    sure = [l for l in lines if l["sure"]]
    conf, usual = confidence(sure), share(KANJI_HIRA, "".join(l["text"] for l in sure)) > 0.3
    return direction == "v" or conf > 0.8 or (conf > 0.65 and usual), usual
