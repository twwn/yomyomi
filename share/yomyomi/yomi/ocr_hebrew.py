"""OCR of Hebrew: paddleocr-hebrew, with its numbers read a second time and the
columns of a page in the right order."""

import copy
import difflib
import re
import statistics
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import pairwise

import cv2
import numpy as np

from .core import HE, once, snapshot
from .picture import join_lines, runs

_readers = ThreadPoolExecutor(3)
PLAIN = re.compile(r"[^0-9A-Za-z]*[א-ת][^0-9A-Za-z]*")  # no number and nothing foreign


@once
def hebrew_ocr():
    from paddleocr_hebrew import HebrewOCR, pipeline
    from paddleocr_hebrew.plan_e_rec import PlanECascade, join_halves, split_column

    class Reader(PlanECascade):
        def rec_crops(self, crops, mode="cascade"):
            """Several lines at the same time."""
            return list(
                _readers.map(lambda crop: self.checked(crop, super(Reader, self).rec_crops([crop], mode)[0]), crops)
            )

        def checked(self, crop, quick, level=0):
            """`quick` is the reading of the fast model, which doubles letters. The slow one does not, but
            may leave out a word: then the line is read in halves."""
            if not PLAIN.fullmatch(quick):  # numbers have their own way
                return quick
            slow = self._nrtr_infer(self._tensor(crop))
            if letters(quick) - letters(slow) <= 2 or level == 3:
                return slow if letters(slow) else quick
            at = split_column(crop)
            halves = crop[:, :at], crop[:, at:]
            return join_halves(*(self.checked(half, self._ctc_text(self._tensor(half)), level + 1) for half in halves))

        def _nrtr_read(self, crop, tensor, quick, level=0):
            """In lines with several numbers it repeats one or leaves one out: such lines are cut into shorter pieces."""
            if level == 0 and self.split_long > 20 and sum(c.isdigit() for c in quick) >= 7:
                shorter = copy.copy(self)
                shorter.split_long = 20
                return shorter._nrtr_read(crop, tensor, quick)
            return super()._nrtr_read(crop, tensor, quick, level)

    found = pipeline.detect_words
    pipeline.PlanECascade = Reader
    pipeline.detect_words = lambda img, *a, **k: with_margin(found(img, *a, **k), *img.shape[:2])
    return HebrewOCR.line(snapshot("Rivok/paddleocr-hebrew"), providers=["CPUExecutionProvider"])


def with_margin(boxes, height, width):
    """The detected boxes end at the letters and cut off the full stop, comma or
    colon after them: widen each by half its height, as far as its neighbours in
    the same line allow."""
    out = []
    for box in boxes:
        x1, y1, x2, y2 = box
        h = y2 - y1
        row = [b for b in boxes if b is not box and min(y2, b[3]) - max(y1, b[1]) > 0.4 * min(h, b[3] - b[1])]
        left = max([b[2] for b in row if b[2] <= x1 + h // 4], default=0)
        right = min([b[0] for b in row if b[0] >= x2 - h // 4], default=width)
        out.append(
            (
                max(x1 - h // 2, min(x1, left + 1), 0),
                max(y1 - h // 20, 0),
                min(x2 + h // 2, max(x2, right - 1), width),
                min(y2 + h // 10, height),
            )
        )
    return out


# --- numbers --------------------------------------------------------------------
NUMBERS = re.compile(r"[^\sא-ת]*\d(?:[^א-ת]*[^\sא-ת])?")  # in a line: "8: 17: 17: 00."
NUMBER = re.compile(r"[(*#+]?\d+(?:(?:[:./,-]+|, (?=0))\d+)*[%)]?[.,:;]?")  # a proper one
TORN = re.compile(r"[:/-] +\d|\d +[:/-]")
HOURS = re.compile(r"\d\d?:\d\d-\d\d?:\d\d[.,]?")


def letters(text):
    return len(HE.findall(text))


def digits(text):
    return re.findall(r"\d", text)


def tidy_number(text):
    """The reader puts the mark after a number before it (",8:30") and blanks into it ("19: 00")."""
    text = re.sub(r"\s+", "", text).strip("-")
    text = re.sub(r"(\d:\d\d)\d(?!\d)", r"\1", text)  # no time has three digits for the minutes
    return re.sub(r"^([,.;:]+)(.*\d.*?)[,.;:]*$", r"\2\1", text)


@dataclass
class Group:
    """Neighbouring pieces of a line: a number, or a piece with letters."""

    number: bool
    start: int
    end: int
    letters: str = ""
    said: str = ""  # what a number is, read on its own


def line_reader(img):
    """Reads parts of this line, given as (start, end), each only once."""
    seen = {}

    def read(parts):
        new = [part for part in parts if part not in seen]
        crops = [cv2.copyMakeBorder(img[:, max(0, a - 6) : b + 6], 4, 4, 8, 8, cv2.BORDER_REPLICATE) for a, b in new]
        seen.update(zip(new, hebrew_ocr().rec.rec_crops(crops), strict=True))
        return [seen[part] for part in parts]

    return read


def in_groups(img):
    """The line from right to left, its numbers read once more."""
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(int)
    strokes = np.abs(grey - np.median(grey)) > 50
    rows = np.flatnonzero(strokes.any(1))
    if not len(rows):
        return []
    height, read = rows[-1] - rows[0] + 1, line_reader(img)
    pieces = [(a, b) for a, b in reversed(runs(strokes.any(0), join=0.17 * height))]
    groups = []
    for (a, b), said in zip(pieces, read(pieces), strict=True):
        number = len(digits(said)) > (2 if HE.search(said) else 0) * letters(said)
        mark = not number and not any(c.isalnum() for c in said)
        if groups and groups[-1].number and (number or mark) and groups[-1].start - b < 0.55 * height:
            groups[-1].start = a  # a number may be in several pieces
        else:
            groups.append(Group(number, a, b, "" if number else "".join(HE.findall(said))))
    numbers = [g for g in groups if g.number]
    for g, said in zip(numbers, read([(g.start, g.end) for g in numbers]), strict=True):
        said = tidy_number(re.sub("^[א-ת] ?-", "", said))  # מ-5:30
        # two phone numbers side by side: the right one comes first
        g.said = re.sub(r"^(0[\d-]{8,11}),(0[\d-]{8,11})$", r"\2, \1", said)
    return groups


def placed(groups, text):
    """{number of letters before it: the number}, by the letters around it in `text`."""
    match = difflib.SequenceMatcher(
        None, "".join(g.letters for g in groups), "".join(HE.findall(text)), autojunk=False
    ).get_matching_blocks()
    here = {letters(text[: m.start()]) for m in NUMBERS.finditer(text)}
    at, found = 0, {}
    for g in groups:
        at += len(g.letters)
        if not NUMBER.fullmatch(g.said):
            continue
        # after or before a letter that only one of the two readings has
        places = {b + at - a for a, b, n in match if a <= at <= a + n and n} or {
            b + n for (a, b, n), (c, d, _) in pairwise(match) if a + n < at <= c and b + n == d
        }
        if len(places) == 1:
            place = places.pop()  # a letter more or less is a misread mark
            found[next((p for p in (place, place - 1, place + 1) if p in here), place)] = g.said
    return found


def is_better(old, new):
    """Only where the old number is no proper one, or lost some digits."""
    before, after = digits(old), digits(new)
    if old.strip(",.;").isdigit() and old.strip(",.;") in new:
        return False  # 0.3 for "3." and 31 for 3 are slips of the second reading
    if len(after) >= max(7, len(before)):
        return True  # of two phone numbers in a line the reader likes to read one twice
    if TORN.search(old) and len(after) >= (0.5 if HOURS.fullmatch(new) else 0.75) * len(before):
        return True
    rest = iter(after)
    return len(after) > len(before) and all(d in rest for d in before)  # in this order: not 17 for 5


def better(old, new):
    minus = "-" if old[0] == "-" else ""
    turned = re.fullmatch(r"-?(\d\d): (\d)", old)
    if turned and new.startswith(turned[2] + ":"):  # 4:10 read as "10: 4"
        return f"{minus}{turned[2]}:{turned[1]}"
    if not is_better(old, new):
        return old
    return minus + new + (old[-1] if old[-1] in ",.;" and new[-1].isdigit() else "")


def numbers_again(img, text):
    """`text`, the reading of this line, with its numbers read once more, each on its own:
    inside a Hebrew line the reader mixes up those like 8:30-17:00."""
    found = placed(in_groups(img), text)

    def again(m):
        new = found.get(letters(text[: m.start()]))
        return better(m[0], new) if new else m[0]

    return NUMBERS.sub(again, text)


# --- blocks ---------------------------------------------------------------------
FAR = 1e6


def spaces_in(row):
    """The spaces of a row that are wider than those between words, its margins included."""
    edges = [-FAR, *(x for b in sorted(row, key=lambda b: b["bbox"][0]) for x in (b["bbox"][0], b["bbox"][2])), FAR]
    height = statistics.median(b["bbox"][3] - b["bbox"][1] for b in row)
    return [(a, b) for a, b in zip(edges[::2], edges[1::2], strict=True) if b - a > 1.5 * height]


def shared(p, q):
    return [(max(a, c), min(b, d)) for a, b in p for c, d in q if min(b, d) - max(a, c) > 5]


def inner(spaces):
    """Without the margins."""
    return [x for x in spaces if x[0] > -FAR and x[1] < FAR]


def width(cell):
    return max(b["bbox"][2] for b in cell) - min(b["bbox"][0] for b in cell) if cell else 0


def running_text(columns):
    """In running text all columns have several words in most rows, or narrow rows of about
    the same width, and in the right one no questions or labels."""

    def full(column):
        count = [sum(letters(b["text"]) for b in cell) for cell in column]
        wide = [width(cell) for cell in column]
        return sum(n > 12 for n in count) > 0.6 * len(column) or (
            statistics.median(count) > 10 and statistics.median(wide) > 0.8 * max(wide)
        )

    labels = sum(any(re.search("[?:]$", b["text"].strip()) for b in cell) for cell in columns[0])
    return len(columns[0]) > 2 and all(map(full, columns)) and labels < 0.5 * len(columns[0])


def he_blocks(rows):
    """[rows, is a table]: in a menu each row stays together, columns of running text are
    read one after the other, the right one first."""
    blocks = []  # [rows, the spaces they have in common]
    for row in rows:
        spaces = spaces_in(row)
        if blocks:
            before = inner(blocks[-1][1])
            both = shared(blocks[-1][1], spaces) if before else blocks[-1][1]
            if len(inner(both)) == len(before) if before else not inner(spaces):
                blocks[-1][0].append(row)
                blocks[-1][1] = both
                continue
        blocks.append([[row], spaces])
    out = []
    for block, spaces in blocks:
        middles = sorted((sum(x) / 2 for x in inner(spaces)), reverse=True)
        columns = [
            [[b for b in row if low < b["bbox"][0] <= high] for row in block]
            for high, low in pairwise([FAR, *middles, -FAR])
        ]
        if middles and running_text(columns):
            out += [([cell for cell in column if cell], False) for column in columns]
        else:
            out.append((block, bool(middles)))
    return out


# --- the text -------------------------------------------------------------------
# *2407
SPACING: list = [
    (r"(?<=[א-ת]) '(?=[\s.,:;)-]|$)", "'"),  # א ' for א'
    (r"(?<=[א-ת]') ?- ?(?=[א-ת]')", "-"),
    (r"(?<![א-ת])((?!של|הוא)[ולהבכמש]{0,2}[א-ת]) -(?=\d)", r"\1-"),  # א'-ה', ב-24
    (r"(?<![א-ת])([ולהבכמש]?(?:רח|עמ|מס|גב|פרופ|שד|טל|דק)) '\s?(?=[א-ת\d])", r"\1' "),
    (r"(?<![א-ת])([ולהבכמש]?(?:רח|עמ|מס|גב|פרופ|שד|טל|דק)')(?=[א-ת\d])", r"\1 "),
    (r"(?<=\s)([,.;:]) (?=\d[\d:.,-]*\1(?!\S))", ""),  # the mark after a number, named before it as well
    # ₪ 32 ₪ 45, not 32 ₪ 45 ₪
    (r"(?<!\S)(?<!\d )(?:₪ \d[\d.,]*(?: (?=₪ \d)|(?!\S)))+", lambda m: re.sub(r"₪ (\S+)", r"\1 ₪", m[0])),
    (r"(?:(?<![\d:-])(?<![\d:-] )|(?<=[א-ת]-))(\d\d?): (\d\d)(?![\d:-]| ?[:-])", r"\1:\2"),
    (r"(?<!\S)% (\d[\d.]*)(?!\S)", r"\1%"),
    (r"(?<!\S)(\d{4}) ?\*(?!\S| ?(?:₪|שקל|ש\"ח))|(?<!\S)\* (\d{3,5})(?!\S)", r"*\1\2"),
]


def ocr_he(img):
    # Text that touches the edge of the selection is misread without a margin
    return he_text(cv2.copyMakeBorder(img, 40, 40, 40, 40, cv2.BORDER_REPLICATE))


def he_text(img, wanted=lambda boxes: boxes):
    """`wanted`: tells which of the boxes are read."""
    from paddleocr_hebrew.heb_postprocess import cluster_rows, fix_geresh_yod_text, order_row, row_directions

    boxes = wanted(hebrew_ocr().read_array(img)["words"])  # whole lines, or their parts in columns
    for b in boxes:
        if HE.search(b["text"]) and re.search(r"\d", b["text"]):
            x1, y1, x2, y2 = map(int, b["bbox"])
            b["text"] = numbers_again(img[y1:y2, x1:x2], b["text"])
        else:  # only a number: "8: 30-17: 00"
            b["text"] = re.sub(r"(?<=\d) ?: ?(?=\d\d(?!\d))", ":", b["text"])
    parts = []
    for block, table in he_blocks(cluster_rows(boxes)):
        lines = []
        for row, direction in zip(block, row_directions(block)):
            text = fix_geresh_yod_text(" ".join(b["text"] for b in order_row(row, direction)).strip())
            left, top, right, bottom = zip(*(b["bbox"] for b in row), strict=True)
            lines.append((text, (min(left), min(top), max(right), max(bottom))))
        parts.append("\n".join(t for t, _ in lines) if table else join_lines(lines, " "))
    text = "\n".join(parts)
    text = re.sub(r"(?<!\S)([,.;:])(\d[\d:.,]*)(?!\S)", r"\2\1", text)
    for wrong, correct in SPACING:
        text = re.sub(wrong, correct, text)
    return text
