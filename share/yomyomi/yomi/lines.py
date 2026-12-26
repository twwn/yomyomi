"""From timed words to the lines of a strip: one voice, about one sentence each. For listener.py."""

import functools
import itertools
import re

import numpy as np

from .languages import KNOWN, letter

PAUSE = 0.9  # seconds without a word that end a line
BREATH = 0.4  # they end a line that is not short, unless the last word leans on the next one
LEANS = re.compile("([のはがをにへともでてばや]|から|けど)[、,]?$")
FASTEST = 20  # letters in a second: more is no speech in Japanese, or another language without blanks, but invented
TORN = 2  # seconds around a single letter: nobody speaks like that, it was heard in music
JA_SPOKEN = re.compile("[ぁ-ゖァ-ヺ一-鿿々](?<![っッ])")
MARKS = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")  # of the writing direction, learned from subtitles
# nor a Japanese one with these
JA_TO_NEXT = re.compile(".*(この|その|あの|どの|こんな|そんな|あんな|どんな|彼の|彼女の|僕の|俺の|私の|今の)")
# nobody stops speaking with them, but with 俺の, "mine"
JA_NOT_LAST = re.compile(".*(この|その|どの|こんな|そんな|あんな|どんな)")
COUNTED = re.compile(
    "[0-9０-９〇一二三四五六七八九十百千万億数何](?=[分時秒年月日週人回円歳個本枚冊匹台階番度段局手目つ])"
)
BRACKETS = [("「", "」"), ("『", "』"), ("《", "》"), ("（", "）"), ("(", ")")]
HE_TO_NEXT = re.compile("של|את|כדי|איך|כי|אם|או|עם|על|אל|לא|יותר|ש?ה?כל|חברת")  # no line ends with them
TO_NEXT = {"ja": JA_TO_NEXT, "he": HE_TO_NEXT}
# over music the models can fall into one
LOOP = re.compile(r"(?P<a>.{1,20}?)(?P=a){4,}|(?P<b>.{4,20}?)(?:.{0,2}(?P=b)){4,}", re.DOTALL)
ENDS, COMMAS = "。！？!?.…", "、，,;:"


def voice_of(voices, a, b):
    """The voice that speaks from a to b; None if none clearly does."""
    share = voices.part(a, b).mean(0)
    first, second = np.sort(share)[::-1][:2]
    return int(share.argmax()) if first > 0.35 and first - second > 0.1 else None


def clean(text):
    """Without a subtitle's dash before "-שלום", and "יואווו…" with three letters instead of 200."""
    text = re.sub(r"([、。])[、。]+", r"\1", text)
    return re.sub(r"([^\W\d])\1{3,}", r"\1\1\1", re.sub(r"^\s+-(?=[^\W\d])", " ", MARKS.sub("", text)))


@functools.cache
def phrase_parser():
    import budoux

    return budoux.load_default_japanese_parser()


def without_loops(words):
    """What is said five times or more in a row stays twice."""
    words = [(a, b, text.replace("\ufffd", "")) for a, b, text in words]  # half a character, as the model breaks off
    starts = np.cumsum([0, *(len(w[2]) for w in words)])
    text = "".join(w[2] for w in words)
    loops = [
        (m.start() + 2 * len(m["a"] or m["b"]), m.end()) for m in LOOP.finditer(text) if (m["a"] or m["b"]).strip()
    ]
    return [w for w, at in zip(words, starts, strict=False) if not any(a <= at < b for a, b in loops)]


def phrases(words):
    """Japanese words are timed by the letter or two: put together, so that no line ends inside of 殴|った or 虹|の."""
    letters = [
        (a + (b - a) * i / len(text), a + (b - a) * (i + 1) / len(text))
        for a, b, text in words
        for i in range(len(text))
    ]
    out, at, parsed = [], 0, []
    for text in phrase_parser().parse("".join(w[2] for w in words)):
        if parsed and COUNTED.search(parsed[-1][-1] + text[0]):  # 二十|分
            parsed[-1] += text
        else:
            parsed.append(text)
    for text in parsed:
        times = letters[at : at + len(text)]
        at += len(text)
        starts = [
            0,
            *(
                i
                for i in range(2, len(text) - 1)
                if times[i][0] - times[i - 1][1] > PAUSE
                and text[i - 1] not in "っッ"
                and text[i] not in "ーぁぃぅぇぉゃゅょゎっァィゥェォャュョヮッ"
                and not COUNTED.match(text[i - 1 : i + 1])
            ),
            len(text),
        ]
        out += [(times[a][0], times[b - 1][1], text[a:b]) for a, b in itertools.pairwise(starts)]
    return [w for w in out if w[1] - w[0] < TORN * max(1, len(w[2]) - 1)]


def make_lines(words, voices, lang):
    """`words`: [(start, end, text), ...]"""
    spaced = KNOWN[lang].spaced
    words = [(*(voices.spoken(a, b) if spaced else (a, b)), clean(text)) for a, b, text in words]
    words = [w for w in words if voices.part(w[0] - 0.3, w[1] + 0.3).max() > 0.2]  # invented where nobody speaks
    for i in range(len(words) - 1, 0, -1):  # חבר|'ה
        if words[i][2].startswith("'"):
            words[i - 1 : i + 1] = [(words[i - 1][0], words[i][1], words[i - 1][2] + words[i][2])]
    words = without_loops(words)
    if lang == "ja" and words:
        words = phrases(words)
    lines = []
    for run, voice in runs(words, voices):
        line = []
        for w, after in itertools.zip_longest(run, run[1:]):
            line.append(w)
            if not after or line_ends(line, after, lang):
                lines += [(part, voice) for part in split(line, lang)]
                line = []
    return [
        {"start": round(x[0][0], 2), "end": round(x[-1][1], 2), "text": paired(text_of(x)), "voice": voice}
        for x, voice in lines
        if is_speech(x, lang)
    ]


def line_ends(line, after, lang):
    """Whether these words are a line, or `after` belongs to them too."""
    word, long = line[-1], len(text_of(line)) > KNOWN[lang].short
    gap = after[0] - word[1]
    if gap > PAUSE or (ends(word) and (long or gap > 0.5)):
        return True
    leans = LEANS.search(word[2]) or JA_TO_NEXT.fullmatch(word[2])
    return gap > BREATH and long and not KNOWN[lang].spaced and not leans


def is_speech(line, lang):
    """Not too fast to be spoken, and in letters of the language, or numbers."""
    text = text_of(line)
    if not KNOWN[lang].spaced and len(text) > 3 and len(text) >= FASTEST * max(line[-1][1] - line[0][0], 0.05):
        return False
    said = JA_SPOKEN if lang == "ja" else letter(lang)
    return bool(said.search(text) or (re.search(r"\d", text) and not re.search("[A-Za-z]", text)))


def text_of(words):
    return "".join(w[2] for w in words).strip()


def paired(text):
    """Without the brackets of which the other half is in another line."""
    alone = set()
    for left, right in BRACKETS:
        begun = []
        for i, c in enumerate(text):
            if c == left:
                begun.append(i)
            elif c == right and begun:
                begun.pop()
            elif c == right:
                alone.add(i)
        alone.update(begun)
    return "".join(c for i, c in enumerate(text) if i not in alone).strip()


def is_answer(words, voices):
    """A short "うん。" of its own: a whole sentence, and clearly another voice."""
    share = np.sort(voices.part(words[0][0], words[-1][1]).mean(0))
    return ends(words[-1]) and share[-1] > 0.8 and share[-2] < 0.2


def runs(words, voices):
    """[(words, voice), ...]: words in a row with the same voice."""
    who = [voice_of(voices, a, max(b, a + 0.1)) for a, b, _ in words]
    out = [[[w], voice] for w, voice in zip(words, who, strict=True)]
    join_same(out)
    while join_moment(out, voices):
        join_same(out)
    for (before, _), (after, _) in itertools.pairwise(out):
        if after[0][0] - before[-1][1] < 0.3:
            exchange(before, after)
    return [run for run in out if run[0]]


def join_same(out):
    for i in range(len(out) - 1, 0, -1):
        if out[i][1] == out[i - 1][1]:
            out[i - 1][0] += out[i][0]
            del out[i]


def join_moment(out, voices):
    """A voice for less than a moment, or none, in the middle of another one: the times are not that exact.
    Gives the first such run to its nearer neighbour; returns whether there was one."""
    if len(out) < 2:
        return False
    for i, (words, voice) in enumerate(out):
        if voice is not None and (words[-1][1] - words[0][0] >= 0.35 or is_answer(words, voices)):
            continue
        gaps = {}
        if i > 0 and out[i - 1][1] is not None:
            gaps[i - 1] = words[0][0] - out[i - 1][0][-1][1]
        if i + 1 < len(out) and out[i + 1][1] is not None:
            gaps[i + 1] = out[i + 1][0][0][0] - words[-1][1]
        if gaps:
            nearer = min(gaps, key=lambda j: gaps[j])
            out[nearer][0] = out[nearer][0] + words if nearer < i else words + out[nearer][0]
            del out[i]
            return True
    return False


def exchange(before, after):
    """A voice that takes over one word too late or too early: … למה? הוא | יצטרף"""

    def short(word):
        return word[1] - word[0] < 1

    last, first = before[-1], after[0]
    if len(before) > 1:
        # この | 人は
        late = JA_NOT_LAST.fullmatch(last[2]) or (ends(before[-2]) and not ends(last) and short(last))
    else:
        late = re.search("[א-ת]$", last[2]) and short(last)  # מה | קורה?
    if late:
        after.insert(0, before.pop())
    elif len(after) > 1 and ends(first) and not ends(last) and short(first):
        before.append(after.pop(0))


def ends(word):
    """Whether a sentence ends with it."""
    return word[2].rstrip()[-1:] in tuple(ENDS)


def split(line, lang):
    """A line that is too long: at the best of commas and pauses near its middle."""
    if len(text_of(line)) <= KNOWN[lang].line or len(line) < 2:
        return [line]
    sizes = np.cumsum([len(w[2]) for w in line])

    def good(i):  # after word i
        near = 1 - abs(sizes[i] / sizes[-1] - 0.5) * 2
        near -= 0.8 * bool(lang in TO_NEXT and TO_NEXT[lang].fullmatch(line[i][2].strip()))
        return near + (line[i][2].rstrip()[-1:] in COMMAS + ENDS) * 0.8 + min(line[i + 1][0] - line[i][1], 0.6) * 1.5

    i = max(range(len(line) - 1), key=good) + 1
    return split(line[:i], lang) + split(line[i:], lang)
