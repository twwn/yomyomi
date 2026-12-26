"""Google's Mecari: how whole Japanese sentences are read, and their pitch."""

import json
import os
import re
import shutil
import subprocess
import threading

from .core import BASE, JA
from .log import wrong

LONG = {
    "ア": "アカサタナハマヤラワガザダバパャァヮ",
    "イ": "イキシチニヒミリギジヂビピィ",
    "ウ": "ウクスツヌフムユルグズヅブプュゥヴ",
    "エ": "エケセテネヘメレゲゼデベペェ",
    "オ": "オコソトノホモヨロヲゴゾドボポョォ",
}
PARTICLE_SOUNDS = str.maketrans("ハヘヲ", "ワエオ")
VOWEL = {kana: vowel for vowel, row in LONG.items() for kana in row}
DIGIT_COMMA = re.compile(r"(?<=\d)[,，](?=\d{3}(?!\d))")
_program, _lock, _heard = None, threading.Lock(), {}


def ask(lines):
    """For each line of text its words with their pronunciation (see mecari.js), or None if
    Mecari cannot be asked. The program keeps running: its start takes 0.13 s, an answer
    3 ms. Answers are kept, because the voice has to say what the analysis has corrected."""
    global _program
    with _lock:
        if len(_heard) > 1000:
            _heard.clear()
        for line in lines:
            if line in _heard:
                continue
            if _program is None or _program.poll() is not None:
                if not os.path.exists(f"{BASE}/mecari") or not shutil.which("node"):
                    break
                _program = subprocess.Popen(
                    [
                        "node",
                        "--permission",
                        *(f"--allow-fs-read={os.path.realpath(p)}" for p in (BASE, f"{BASE}/mecari")),
                        f"{BASE}/mecari.js",
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                )
            too_long = threading.Timer(5, _program.kill)
            too_long.start()
            try:
                print(re.sub(r"\s", " ", line), file=_program.stdin)
                _heard[line] = json.loads(_program.stdout.readline())
            except (OSError, ValueError) as e:  # it has ended; it says why itself
                wrong("mecari", e)
                _program.kill()
                _program.wait()
                break
            finally:
                too_long.cancel()
        return [_heard.get(line) for line in lines]


def plain(text):
    """The sentence as Mecari and himotoki get it: himotoki fails with ① and reads
    5,000円 as 5 and ぜろえん."""
    return DIGIT_COMMA.sub(
        "", "".join("・" if c.isnumeric() and not c.isdecimal() and not JA.match(c) else c for c in text)
    )


def phrases(text):
    """[(["ハ", "シ", "ガ"], 1), ([], 0), ...]: accent phrases with the mora after which the
    pitch falls (0 = never); an empty one is a pause. None if Mecari cannot be asked."""
    words = ask([plain(text)])[0]
    if words is None:
        return None
    out = []
    for word, parts in words:
        if not parts and out and out[-1][0] and re.search("[、，,…‥―—─：；:;。！？!?]", word):
            out.append(([], 0))
        for kana, fall, start in parts:
            if start or not out or not out[-1][0]:
                out.append(([], 0))
            before, falls = out[-1]
            out[-1] = before + morae(kana, before), len(before) + fall if fall else falls
    return out


_katakana = {c: c + 0x60 for c in range(ord("ぁ"), ord("ゔ") + 1)}


def morae(kana, before=()):
    """トーキョー: ト オ キョ オ, as VOICEVOX writes them. `before`: those in front of it."""
    out, last = [], before[-1] if before else ""
    for m in re.findall("[ァ-ヴ][ャュョァィゥェォヮ]?|ー", kana.translate(_katakana)):
        if m == "ー" and last:
            m = VOWEL.get(last[-1], "ー")
        last = {"ヲ": "オ", "ヂ": "ジ", "ヅ": "ズ"}.get(m, m)
        out.append(last)
    return out


def sound(kana):
    """For comparing readings: long vowels alike, however written (トーキョー, とうきょう)."""
    kana = "".join(morae(kana) if isinstance(kana, str) else kana)
    # 言う
    return re.sub(
        "(?<=[エケセテネヘメレゲゼデベペェ])イ",
        "エ",
        re.sub("(?<=[オコソトノホモヨロゴゾドボポョォ])ウ", "オ", kana.replace("ユウ", "イウ")),
    )
