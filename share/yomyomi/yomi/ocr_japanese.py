"""OCR of Japanese: meikiocr finds the lines and reads those that run horizontally,
manga-ocr-charspot reads the vertical ones, and the ink helps where both are unsure."""

import re
import statistics
from itertools import pairwise

import cv2
import numpy as np

from .core import KANJI, once, snapshot
from .picture import gap, join_lines, over, runs, shape
from .settings import THREADS


@once
def meiki():
    from meikiocr import MeikiOCR

    class Meiki(MeikiOCR):
        def look(self, img):
            """(boxes that are certain, all boxes, what they say), with one detection for all."""
            raw = self._run_detection_inference(*self._preprocess_for_detection(img))
            sure, self.found = (self._postprocess_detection_results(raw, img, least) for least in (0.5, 0.3))
            return [d["bbox"] for d in sure], [d["bbox"] for d in self.found], self.run_ocr(img)

        def run_detection(self, *_):  # run_ocr's own
            return self.found

    return Meiki(provider="CPUExecutionProvider")


@once
def manga():
    from manga_ocr_charspot import MangaOcrCharspot

    return MangaOcrCharspot(
        "base", backend="onnx", model_dir=snapshot("muscgab/manga-ocr-charspot-base"), threads=THREADS, quiet=True
    )


# --- lines and their direction -------------------------------------------------
def ja_lines(img):
    """The lines and columns of text that meikiocr sees, also over drawings:
    [{"text", "conf", "sure", "box"}, ...]. `sure`: it is certain that this is text."""
    # It misses short words that fill the picture, so there is always some margin
    h, w = img.shape[:2]
    top, left = max(0, 544 - h) // 2, max(0, 960 - w) // 2
    img = cv2.copyMakeBorder(img, top, top, left, left, cv2.BORDER_REPLICATE)
    lines = []
    for _ in range(3):  # it may miss a line among others: paint over what it found and look again
        sure, boxes, read = meiki().look(img)
        new = []
        found = [
            (box in sure, statistics.mean(c["conf"] for c in r["chars"]), box, r)
            for box, r in zip(boxes, read, strict=True)
            if r["chars"]
        ]
        for certain, conf, place, r in sorted(found, key=lambda f: (f[0], f[1]), reverse=True):
            x1, y1, x2, y2 = (int(v) for v in place)
            box = [max(0, x1 - left), max(0, y1 - top), min(w, x2 - left), min(h, y2 - top)]
            area = (box[2] - box[0]) * (box[3] - box[1])
            known = sum(over(box, l["box"], 0) * over(box, l["box"], 1) for l in lines + new)
            if known > (0.2 if lines else 0.5) * area:
                continue  # part of a line it has already, or several of them in one
            line = {"text": r["text"], "box": box, "sure": certain, "conf": conf}
            if not lines or (certain and line["conf"] > 0.5):
                new.append(line)
            m = min(x2 - x1, y2 - y1) // 8
            img[max(0, y1 - m) : y2 + m, max(0, x1 - m) : x2 + m] = np.median(img[y1:y2, x1:x2].reshape(-1, 3), 0)
        lines += new
        if not any(clear(l) for l in new):
            break
    return lines


def clear(line):
    return line["conf"] > (0.35 if line["sure"] else 0.5)


def confidence(lines):
    total = sum(len(l["text"]) for l in lines)
    return sum(l["conf"] * len(l["text"]) for l in lines) / total if total else 0.0


def slant(lines):
    """-1 to 1: how clearly the shapes of the lines are those of rows or of columns."""
    tall = [h - w for w, h in map(shape, lines)]
    return sum(tall) / max(10, sum(abs(t) for t in tall))


def trusted(lines, direction=None):
    """Whether most of what meikiocr read is clear, and a good part of it lies in that direction."""

    def count(some):
        return sum(len(l["text"]) for l in some)

    good = [l for l in lines if clear(l)]
    along = [l for l in good if not direction or slant([l]) * (1 if direction == "v" else -1) > -0.2]
    return count(good) > 0.5 * count(lines) and count(along) > 0.3 * count(good)


def gap_direction(mask):
    """ "v", "h" or None: lines of text lie further apart than the characters in
    them (KanjiTomo compares the two directions in the same way)."""
    ys, xs = np.where(mask)
    mask = mask[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    h, w = mask.shape
    cols, rows = runs(mask.any(0)), runs(mask.any(1))
    if len(rows) == 1 and w > 1.5 * h:
        return "h"
    if len(cols) == 1 and h > 1.5 * w:
        return "v"
    char = min(max(b - a for a, b in cols), max(b - a for a, b in rows))
    if max(h, w) < 1.5 * char:
        return None  # one character
    if h < 1.6 * char:
        return "h"
    if w < 1.6 * char:
        return "v"
    gap_x, gap_y = (np.percentile([b[0] - a[1] for a, b in pairwise(r)] or [0], 75) for r in (cols, rows))
    return "v" if gap_x > gap_y else "h"


def ja_direction(lines, mask):
    """ "v", "h" or None: by the shapes of the lines when they were read clearly,
    else by the gaps in the ink."""
    by_shape = "v" if slant(lines) > 0.5 else "h" if slant(lines) < -0.5 else None
    if not by_shape and len(lines) > 3 and trusted(lines):  # both in one picture: where there are more characters
        by_shape = "v" if sum(len(l["text"]) * (1 if slant([l]) > 0 else -1) for l in lines if clear(l)) > 0 else "h"
    if by_shape and trusted(lines, by_shape):
        return {"v": "h", "h": "v"}[by_shape] if spaced_out(lines, by_shape) else by_shape
    return (gap_direction(mask) if mask is not None else None) or by_shape


def spaced_out(lines, direction):
    """Widely spaced columns look like rows: then the characters of a "row" are
    further apart than the rows are."""
    a = 0 if direction == "v" else 1
    small = furigana(lines, direction)
    lines = [l for l in lines if clear(l) and l["box"] not in small]
    boxes = sorted((l["box"] for l in lines), key=lambda b: b[a])
    between = [gap(p, q, a) for p, q in pairwise(boxes) if over(p, q, 1 - a) and p[a + 2] < (q[a] + q[a + 2]) / 2]
    within = [thick(l["box"], 1 - a) / len(l["text"]) - thick(l["box"], a) for l in lines if len(l["text"]) > 1]
    return bool(between and within) and statistics.median(between) < statistics.median(within)


# --- blocks ---------------------------------------------------------------------
def thick(box, axis):
    """Its size along this axis: 0 is x, 1 is y."""
    return box[axis + 2] - box[axis]


def furigana(lines, direction):
    """The boxes of thin lines right beside a thick one: to the right of a column, above a row.
    Furigana have half the size of the text. Up to 0.62 of it the line is one if it has no kanji;
    below half always, as あお can be misread as あ走."""
    a = 0 if direction == "v" else 1
    side = 1 if direction == "v" else -1
    boxes = [l["box"] for l in lines]
    return [
        b
        for b, most in ((l["box"], 0.5 if re.search(f"[{KANJI}々]", l["text"]) else 0.62) for l in lines)
        if any(
            thick(b, a) < most * thick(o, a)
            and side * (b[a] - o[a]) > 0
            and gap(b, o, a) < 0.7 * thick(o, a)
            and over(b, o, 1 - a) > 0.6 * thick(b, 1 - a)
            for o in boxes
        )
    ]


def ja_blocks(lines, direction):
    """Paragraphs and speech bubbles, that is groups of neighbouring lines, in
    reading order and without furigana: [[box, ...], ...]."""
    across = 0 if direction == "v" else 1
    lines = with_full_stops([{**l, "box": list(l["box"])} for l in lines], across)
    small = furigana(lines, direction)
    lines = [l for l in lines if l["box"] not in small]
    group = list(range(len(lines)))
    for i, p in enumerate(l["box"] for l in lines):
        for j, q in enumerate(l["box"] for l in lines[:i]):
            thin, fat = sorted((thick(p, across), thick(q, across)))
            if (
                apart(p, q, small, across) < fat
                and thin > 0.6 * fat
                and over(p, q, 1 - across) > 0.3 * min(thick(p, 1 - across), thick(q, 1 - across))
            ):
                old, new = group[i], group[j]
                group = [new if g == old else g for g in group]
    blocks = [[l for l, g in zip(lines, group) if g == n] for n in dict.fromkeys(group)]
    for b in blocks:
        b.sort(key=lambda l: -(l["box"][0] + l["box"][2]) if direction == "v" else l["box"][1] + l["box"][3])
    return reading_order(blocks, direction)


def with_full_stops(lines, across):
    """The full stop at the end of a line can be found on its own: it goes to its line. Changes the lines."""
    for dot in sorted(lines, key=lambda l: max(shape(l))):
        for l in lines:
            d, o = dot["box"], l["box"]
            if (
                max(shape(dot)) < 0.65 * thick(o, across)
                and over(d, o, across) > 0.8 * thick(d, across)
                and gap(d, o, 1 - across) < 1.2 * thick(o, across)
            ):
                if d[1 - across] + d[3 - across] > o[1 - across] + o[3 - across]:
                    l["text"] += dot["text"]
                o[1 - across], o[3 - across] = min(o[1 - across], d[1 - across]), max(o[3 - across], d[3 - across])
                lines = [k for k in lines if k is not dot]
                break
    return lines


def apart(p, q, small, across):
    """The gap between two lines, without the furigana (`small`) in it."""
    low, high = min(p[across + 2], q[across + 2]), max(p[across], q[across])
    between = (
        thick(f, across)
        for f in small
        if low - 0.3 * thick(f, across) < f[across]
        and f[across + 2] < high + 0.3 * thick(f, across)
        and max(over(f, p, 1 - across), over(f, q, 1 - across)) > 0
    )
    return gap(p, q, across) - max(between, default=0)


def around(block):
    boxes = [l["box"] for l in block]
    return [f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max))]


def reading_order(blocks, direction):
    """Upper before lower where a horizontal cut separates the blocks, else right
    before left (left before right for horizontal text)."""
    if len(blocks) < 2:
        return blocks
    boxes = [around(b) for b in blocks]
    slack = 0.3 * statistics.median(
        min(l["box"][2] - l["box"][0], l["box"][3] - l["box"][1]) for b in blocks for l in b
    )
    for axis in (1, 0):
        at = sorted(range(len(blocks)), key=lambda i: boxes[i][axis])
        end = boxes[at[0]][axis + 2]
        for n, i in enumerate(at[1:], 1):
            if boxes[i][axis] > end - slack:
                parts = [blocks[k] for k in at[:n]], [blocks[k] for k in at[n:]]
                if axis == 0 and direction == "v":
                    parts = parts[::-1]
                return reading_order(parts[0], direction) + reading_order(parts[1], direction)
            end = max(end, boxes[i][axis + 2])
    return sorted(blocks, key=lambda b: -around(b)[2] if direction == "v" else around(b)[1])


# --- reading --------------------------------------------------------------------
def spot(img, box=None):
    """The characters in a part of the picture, in reading order and without
    furigana: [{"char", "box", "score"}, ...]."""
    from PIL import Image

    height, width = img.shape[:2]
    x1, y1, x2, y2 = box or (0, 0, width, height)
    x1, y1 = max(0, x1), max(0, y1)
    chars = manga().read(Image.fromarray(img[y1:y2, x1:x2, ::-1].copy()))["chars"]
    for c in chars:
        c["box"] = [v + d for v, d in zip(c["box"], (x1, y1, x1, y1))]
    return chars


def side_by_side(chars):
    """Digits and letters next to each other in a column, as in 12月, made one."""
    out = []
    for c in sorted(chars, key=lambda c: c["box"][0]):
        near = c["char"].isascii() and next(
            (
                o
                for o in out
                if o["char"].isascii()
                and over(o["box"], c["box"], 1) > 0.6 * shape(c)[1]
                and gap(o["box"], c["box"], 0) < 0.3 * shape(c)[1]
            ),
            None,
        )
        if near:
            near["char"] += c["char"]
            near["box"] = [f(p) for f, p in zip((min, min, max, max), zip(near["box"], c["box"]))]
        else:
            out.append({**c})
    return out


def in_lines(chars, direction):
    """The characters in the order of columns (or rows), whatever the model made of it."""
    a = 0 if direction == "v" else 1

    def middle(c, axis):
        return (c["box"][axis] + c["box"][axis + 2]) / 2

    size = statistics.median(c["box"][a + 2] - c["box"][a] for c in chars)
    if direction == "v":
        chars = side_by_side(chars)
    lines = []
    for c in sorted(chars, key=lambda c: middle(c, a), reverse=direction == "v"):
        if lines and abs(middle(lines[-1][-1], a) - middle(c, a)) < 0.4 * size:
            lines[-1].append(c)
        else:
            lines.append([c])
    return [c for line in lines for c in sorted(line, key=lambda c: middle(c, 1 - a))]


def ink_lines(mask, direction):
    """Columns (or rows) found by the ink alone, for clean pictures."""
    if direction == "h":  # rows are the columns of the transposed picture
        mask = mask.T
    cols = runs(mask.any(0), 2)
    wide = max(b - a for a, b in cols)
    lines = []
    for a, b in cols:
        if b - a > 0.55 * wide:  # the thin ones are furigana
            ys = mask[:, a:b].any(1).nonzero()[0]
            box = [a, int(ys[0]), b, int(ys[-1]) + 1]
            lines.append({"text": "", "box": box if direction == "v" else [box[1], box[0], box[3], box[2]]})
    return lines[::-1] if direction == "v" else lines


def read_block(img, block, direction):
    """Text of one paragraph or speech bubble. The model shrinks every picture to
    about 256 x 256, so it gets about 60 characters at a time."""
    size = statistics.median(min(shape(l)) for l in block)
    parts, n = [[]], 0
    for l in block:
        count = max(len(l["text"]), round(max(shape(l)) / size))
        if parts[-1] and n + count > 60:
            parts.append([])
            n = 0
        parts[-1].append(l)
        n += count
    text, m = "", int(0.3 * size)
    for part in parts:
        x1, y1, x2, y2 = around(part)
        chars = []
        for c in spot(img, (x1 - m, y1 - m, x2 + m, y2 + m)):
            x, y = (c["box"][0] + c["box"][2]) / 2, (c["box"][1] + c["box"][3]) / 2
            # not those of the neighbouring blocks
            if any(b[0] - m < x < b[2] + m and b[1] - m < y < b[3] + m for b in (l["box"] for l in part)):
                chars.append(c)
        # the model may name the ends of long columns last, and see a comma where there is none
        chars = [c for c in chars if c["score"] > 0.3 or c["char"] not in "、。，．"]
        text += "".join(c["char"] for c in in_lines(chars, direction)) if chars else ""
    return text


def ocr_ja(img, lines, mask, clean, direction, forced):
    """`direction`: "v", "h" or None (one character, or not clear), as detected;
    `forced`: "v", "h" or None, the user's choice."""
    if forced and forced != direction and mask is not None:
        return read_block(clean, ink_lines(mask, forced), forced)
    direction = forced or direction
    if not lines and mask is None:
        return ""
    if not direction:
        return "".join(c["char"] for c in spot(img))
    if mask is not None and not trusted(lines, direction):  # the ink tells more than meikiocr
        return read_block(clean, ink_lines(mask, direction), direction)
    turned = "h" if direction == "v" else "v"
    other = [l for l in lines if runs_across(l, direction)]
    blocks = [(b, direction) for b in ja_blocks([l for l in lines if l not in other], direction)]
    blocks += [(b, turned) for b in ja_blocks(other, turned)]
    ways = {id(b): d for b, d in blocks}
    texts = (block_text(img, b, ways[id(b)]) for b in reading_order([b for b, _ in blocks], direction))
    return "\n".join(t for t in texts if any(c.isalnum() for c in t))


def runs_across(line, direction):
    """A caption or title may run the other way than the rest."""
    across = slant([line]) * (1 if direction == "v" else -1) < 0
    return clear(line) and len(line["text"]) > 2 and across and max(shape(line)) > 2 * min(shape(line))


def block_text(img, block, way):
    # Hatching and hair look like text to the detector, but give no clear characters
    if confidence(block) < 0.4 and not any(l["sure"] for l in block):
        return ""
    if way == "v":
        return read_block(img, block, way)
    # meikiocr's strength
    return join_lines([(l["text"] if l["conf"] >= 0.8 else read_block(img, [l], "h"), l["box"]) for l in block], "")
