"""Japanese or Hebrew subtitles that are part of the picture, as text. For listener.py.

Their letters are bright with a dark rim or ground, and stand still until the next subtitle comes: of two
pictures an eighth of a second apart only such strokes are kept. While they stay the same, the darkest
of all pictures is taken: the letters remain, what moves behind them goes. The OCR of yomyomi then reads it.
"""

import difflib
import json
import re
import statistics
import subprocess
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from .core import HE, share
from .languages import KNOWN, letter, own_letter
from .ocr_hebrew import he_text, hebrew_ocr
from .ocr_japanese import ja_lines, read_block
from .settings import LANGUAGES

RATE = 8  # pictures per second
WIDTH = 1024  # of the pictures; subtitles then have letters of 25 to 50 pixels
LOWEST = 0.45  # the part of the picture in which they are looked for
THIN = 0.5  # the part of a letter that has something dark on both sides, unlike the edge of a white shirt
BRIGHT, DARKER, RIM = 190, 100, 9  # the letters at least, their rim at least that much less, within so many pixels
SAMPLES = 40  # pictures from the whole video, to find out whether there are any
STROKES = 250  # pixels that a short word has at least
LONGEST = 10  # seconds that one stands at most
EDGE = 5  # what is kept of the letters' surroundings, less than the rim: beyond it is black too
ROWS = 3  # of a subtitle at most
READS = "he", "ja"  # the languages that BurnedIn.text can read


def brightness(transfer):
    """For the pictures of an HDR video: what each value is in an ordinary one, in which white has 255. None: it is one."""
    v = np.arange(256) / 255
    if transfer == "smpte2084":  # PQ; white has 203 nits (ITU-R BT.2408)
        x = v ** (1 / 78.84375)
        light = (np.maximum(x - 0.8359375, 0) / (18.8515625 - 18.6875 * x)) ** (1 / 0.1593017578125) * 10000 / 203
    elif transfer == "arib-std-b67":  # HLG; white has 0.75
        light = np.where(v <= 0.5, v * v / 3, (np.exp((v - 0.55991073) / 0.17883277) + 0.28466892) / 12) / 0.265
    else:
        return None
    return np.round(255 * np.minimum(light, 1) ** (1 / 2.4)).astype(np.uint8)


class Frames:
    """Pictures of the lower part of a video."""

    def __init__(self, path, size, transfer=None):
        w, h = size
        self.path = path
        self.table = brightness(transfer)
        self.height = max(2, round(WIDTH * h * LOWEST / w))
        self.filter = f"crop=iw:ih*{LOWEST}:0:ih*{1 - LOWEST},scale={WIDTH}:{self.height}:flags=bicubic"

    def read(self, start, seconds=None):
        """From `start` on, or only the one there."""
        many = ["-t", f"{seconds:.3f}"] if seconds else []
        process = subprocess.Popen(
            [
                "setpriv",
                "--pdeathsig",
                "KILL",
                "ffmpeg",
                "-v",
                "fatal",
                "-nostdin",
                "-ss",
                f"{max(0, start):.3f}",
                *many,
                "-i",
                self.path,
                "-map",
                "0:V:0",
                *(["-vf", f"{self.filter},fps={RATE}"] if seconds else ["-vf", self.filter, "-frames:v", "1"]),
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr24",
                "-",
            ],
            stdout=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
        )
        size = WIDTH * self.height * 3
        try:
            while len(data := process.stdout.read(size)) == size:
                picture = np.frombuffer(data, np.uint8).reshape(self.height, WIDTH, 3)
                yield picture if self.table is None else cv2.LUT(picture, self.table)
        finally:
            process.stdout.close()
            process.kill()
            process.wait()


def strokes(picture, bright=BRIGHT, darker=DARKER):
    """The bright pixels that have something dark near them."""
    value = picture.max(2)
    return (value >= bright) & (value - cv2.erode(value, np.ones((RIM, RIM), np.uint8)) >= darker)


def thin(picture, darker=DARKER):
    """The pixels that have something dark on both sides, unlike the edge of a white shirt."""
    value = picture.max(2)
    return value - cv2.morphologyEx(value, cv2.MORPH_OPEN, np.ones((RIM, RIM), np.uint8)) >= darker


def reach(there, space):
    """How far something goes on from the beginning of a line, without a gap of `space`."""
    at = np.flatnonzero(there)
    gaps = np.flatnonzero(np.diff(at, prepend=0) > space)
    at = at[: gaps[0]] if len(gaps) else at
    return at[-1] if len(at) else 0


def with_ellipsis(text, bright, box):
    """The Hebrew OCR takes three small dots for one, or leaves them out: counts what stands at the left end."""
    x1, y1, x2, y2 = box
    height, dots = y2 - y1, 0
    parts = cv2.connectedComponentsWithStats(bright[y1:y2, max(0, x1 - height) : x2])[2][1:]
    for _, y, w, h, _ in sorted(map(tuple, parts)):
        if max(w, h) > 0.2 * height or y < 0.5 * height:
            break
        dots += 1
    return text.rstrip(". ") + "..." if dots == 3 or (dots == 2 and text.endswith(".")) else text


def hue(picture):
    """The colours without their brightness."""
    return picture / np.maximum(picture.max(-1, keepdims=True), 1).astype(np.float32)


def around(mask, size=RIM):
    """The strokes with their rim, as a mask for cv2.copyTo."""
    return cv2.dilate(mask.view(np.uint8), np.ones((size, size), np.uint8))


def pixels(mask):
    return 0 if mask is None else cv2.countNonZero(mask.view(np.uint8))


def rows_of(boxes):
    """Boxes side by side as one: [(x1, y1, x2, y2), ...] from top to bottom."""
    rows = []
    for box in sorted(map(tuple, boxes), key=lambda b: b[1] + b[3]):
        x1, y1, x2, y2 = box
        space = 1.5 * (y2 - y1)
        beside = [r for r in rows if (y1 + y2) / 2 < r[3] and x1 - r[2] < space and r[0] - x2 < space]
        left, top, right, bottom = zip(*beside, box, strict=True)
        rows = [r for r in rows if r not in beside] + [(min(left), min(top), max(right), max(bottom))]
    return sorted(rows, key=lambda r: r[1] + r[3])


def centred(box, height=None):
    """Whether it can be a row of a subtitle; `height`: that of the others."""
    x1, y1, x2, y2 = box
    least, most = (0.45 * height, 2 * height) if height else (14, 90)
    return abs(x1 + x2 - WIDTH) < 0.12 * WIDTH and least < y2 - y1 < most and x2 - x1 > 0.8 * (y2 - y1)


def shape_of(path):
    """(width, height), seconds, how the brightness is stored; None without a moving picture."""
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "V:0",
            "-show_entries",
            "stream=width,height,sample_aspect_ratio,color_transfer:stream_side_data=rotation:format=duration",
            "-of",
            "json",
            path,
        ],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=30,
    )
    d = json.loads(r.stdout or "{}")
    if not d.get("streams") or not float(d.get("format", {}).get("duration") or 0):
        return None
    s = d["streams"][0]
    wide, high = (int(n) or 1 for n in (s.get("sample_aspect_ratio") or "1:1").split(":"))
    size = s["width"] * wide / high, s["height"]
    # ffmpeg turns the pictures of a phone
    turned = any(round(x.get("rotation", 0)) % 180 for x in s.get("side_data_list", []))
    return size[::-1] if turned else size, float(d["format"]["duration"]), s.get("color_transfer")


def samples(frames, seconds, at_once):
    """[(picture, rows of text), ...] of moments all over the video; none as soon as it looks as if it had no subtitles."""
    times = [seconds * (0.04 + 0.92 * i / SAMPLES) for i in range(SAMPLES)]
    found = []
    with ThreadPoolExecutor(at_once) as pool:
        pictures = pool.map(lambda t: standing(frames, t), [t for k in range(4) for t in times[k::4]])
        for n, (picture, rows) in enumerate(pictures, 1):
            if rows:
                found.append((picture, rows))
            if n in (16, 28) and len(place(found)[0]) < n / 8:
                pool.shutdown(cancel_futures=True)
                return []
    return found


def are_in(lang, texts):
    """Whether most of these are in this language, and not always the same, such as the name of a station."""
    if sum(share(letter(lang), t) > 0.5 for t in texts) < max(6, 0.7 * len(texts)):
        return False
    if len(set(texts)) <= len(texts) / 2:
        return False
    return not KNOWN[lang].own or share(own_letter(lang), "".join(texts)) > 0.15


class BurnedIn:
    def __init__(self, frames, lang, lowest, height, colour, light):
        """`lowest`: where the lowest row of a subtitle ends in the pictures; `height`: of a row; `colour` (see hue) and `light`: of the letters."""
        self.frames, self.lang, self.height, self.colour, self.light = frames, lang, height, colour, light
        self.bottom = min(frames.height, int(lowest + 0.4 * height))
        self.top = max(0, int(lowest - ROWS * 1.5 * height))
        self.row = slice(max(0, int(lowest - 1.2 * height)), self.bottom)
        # of two rows, as a part of the whole picture
        self.highest = 1 - LOWEST + LOWEST * max(0, lowest - 2.7 * height) / frames.height

    @classmethod
    def find(cls, path, wanted=None):
        """None if a video has none that yomyomi can read. `wanted`: only this language."""
        shape = shape_of(path)
        if not shape or shape[1] < 60:
            return None
        size, seconds, transfer = shape
        frames = Frames(path, size, transfer)
        found = samples(frames, seconds, 5 if size[0] * size[1] < 5e6 else 3)  # in 4K each needs 0.8 GB
        if not found:
            return None
        there, lowest, height = place(found)
        if len(there) < max(SAMPLES / 5, len(found) / 2):
            return None
        # In the middle of a row there are always letters, whatever is bright beside it
        middles = [p[r[1] : r[3], WIDTH // 2 - 50 : WIDTH // 2 + 50] for p, r in there]
        letters = np.concatenate([m[strokes(m)] for m in middles])
        if not len(letters):
            return None
        colour, light = np.median(hue(letters), 0), np.median(letters.max(-1))
        for lang in [x for x in READS if (x == wanted if wanted else x in LANGUAGES)]:
            some = cls(frames, lang, lowest, height, colour, light)
            texts = [t for t in readers.map(some.text, [p for p, _ in there[:12]]) if any(c.isalpha() for c in t)]
            if are_in(lang, texts):
                return some
        return None

    def text(self, picture):
        """What stands in centred rows of the picture."""
        part = picture[self.top : self.bottom]
        letters = self.only_letters(part)
        clean = letters.any()  # else they cannot be told from what is behind them
        if clean:
            part = cv2.copyTo(part, around(letters, EDGE))
        edge = int(self.height)
        part, letters = (
            cv2.copyMakeBorder(p, edge, edge, 0, 0, cv2.BORDER_CONSTANT) for p in (part, letters.view(np.uint8))
        )
        if self.lang == "he":

            def its_words(words):
                words = [w for w in words if w["bbox"][3] - w["bbox"][1] > 0.45 * self.height]
                words = [w for w in words if HE.search(w["text"])] or words
                if not clean:
                    words = self.in_rows(words, lambda w: w["bbox"])[0]
                for w in words:
                    w["text"] = with_ellipsis(re.sub(r"\bI\b", "ו", w["text"]), letters, map(int, w["bbox"]))
                return words

            return he_text(part, its_words)
        lines, rows = self.in_rows([l for l in ja_lines(part.copy()) if l["conf"] > 0.7], lambda l: l["box"])
        return " ".join(
            "".join(
                l["text"] if l["conf"] >= 0.8 else read_block(part, [l], "h")
                for l in sorted(lines, key=lambda l: l["box"][0])
                if inside(l["box"], r)
            )
            for r in rows
        )

    def in_rows(self, lines, box):
        """The lines that belong to centred rows, and these rows."""
        rows = [r for r in rows_of(map(box, lines)) if centred(r, self.height)]
        return [l for l in lines if any(inside(box(l), r) for r in rows)], rows

    def only_letters(self, part):
        """The strokes that have the colour of the letters and stand in rows around the middle of the picture."""
        bright = strokes(part, 150, 70) & (np.abs(hue(part) - self.colour).max(-1) < 0.5)
        return self.around_middle(part, bright)

    def around_middle(self, part, bright):
        """Those of these strokes that stand in rows of text around the middle of the picture."""
        _, places, sizes, _ = cv2.connectedComponentsWithStats(bright.view(np.uint8))
        x, y, w, h, _ = sizes.T
        lightest = np.zeros(len(sizes), np.uint8)
        np.maximum.at(lightest, places[bright], part.max(2)[bright])
        letters = np.zeros(len(sizes), bool)
        edge = int(self.height)
        for x1, y1, x2, y2 in look(
            cv2.copyMakeBorder(cv2.copyTo(part, around(bright, EDGE)), edge, edge, 0, 0, cv2.BORDER_CONSTANT)
        ):
            high, y1, y2 = y2 - y1, y1 - edge, y2 - edge
            if 0.45 * self.height < high < 2 * self.height and x1 < WIDTH / 2 + high and x2 > WIDTH / 2 - high:
                row = (y + h / 2 > y1 - high / 8) & (y + h / 2 < y2 + high / 4) & (h < 1.2 * self.height)
                there = np.zeros(WIDTH, bool)
                for a, b in zip(x[row], w[row], strict=True):
                    there[a : a + b] = True
                space = high * (1 if KNOWN[self.lang].spaced else 2)  # wider than one between words
                # As far as it reaches to both sides: beside it there may be other bright things
                half = (
                    min(reach(there[WIDTH // 2 :], space), reach(there[: WIDTH // 2][::-1], space))
                    + 0.3 * high
                    + 0.01 * WIDTH
                )
                letters |= row & (np.abs(x + w / 2 - WIDTH / 2) < half)
        letters &= lightest > 0.8 * self.light
        if self.lang == "he":  # the strokes of Japanese stand so close that they become one
            letters &= np.bincount(places[bright & thin(part, 70)], minlength=len(sizes)) > THIN * sizes[:, 4]
        letters[0] = False  # the ground
        return letters[places]

    def read(self, a, b):
        """[(start, end, text), ...] of the subtitles that begin between a and b, and the one that stands there at a."""
        begin = max(0, a - LONGEST)
        # less: where one follows another without a gap
        jobs = [
            (start, end, readers.submit(self.text, picture))
            for start, end, picture in self.standing(begin, b - begin + LONGEST)
            if start < b and end > a and end - start > 2.5 / RATE
        ]
        found = []
        for start, end, job in jobs:
            text = re.sub(r"(?<!\S)[ךםןףץ][,.]?(?!\S)", "", job.result())  # the end of a word read twice
            text = re.sub(r"\s+", " ", text).strip()
            if share(letter(self.lang), text) < 0.4:
                continue
            old = found[-1] if found else (0, 0, "")
            if start - old[1] < 0.6 and alike(old[2], text, min(end - start, old[1] - old[0])):
                found[-1] = old[0], end, text if end - start > old[1] - old[0] else old[2]
            else:
                found.append((start, end, text))
        return found

    def standing(self, begin, seconds):
        """(start, end, the darkest of the pictures) of each stretch in which the lowest row stays the same."""
        least = 0.1 * self.height**2  # pixels that a short word has
        last = known = previous = row = (
            None  # known: what stood there when it was last looked at; row: the strokes of the text that is there now
        )
        start = looked = size = i = 0
        darkest = None
        for i, picture in enumerate(self.frames.read(begin, seconds)):
            now = strokes(picture[self.row])
            still = now if last is None else now & last
            if row is not None and pixels(still & row) < 0.6 * pixels(row):
                yield begin + start / RATE, begin + i / RATE, darkest
                known = row = None
            if last is None:
                pass
            elif row is None:
                # Where something new stands, and now and then, as the text may not have been found behind something else
                if pixels(still) >= least and (
                    known is None or i - looked >= RATE // 2 or pixels(still & ~known) >= least
                ):
                    row = self.find_row(np.minimum(picture, previous), still)
                    start, looked, size, darkest, known = i - 1, i, pixels(row), previous, still
            elif i - start in (2, 3, 5) and pixels(still) > 1.2 * size:
                # It was not quite there yet, or only what it has in common with the one before
                new = self.find_row(np.minimum(picture, previous), still)
                if i - start == 2 or pixels(new) > 1.2 * size:
                    row, size, darkest = new, pixels(new), previous
            if row is not None:
                darkest = np.minimum(darkest, picture)
                row &= still  # what moved behind the letters goes
            last, previous = now, picture
        if row is not None:
            yield begin + start / RATE, begin + (i + 1) / RATE, darkest

    def find_row(self, picture, still):
        """The strokes of the lowest row of text in the picture, if there is one."""
        row = self.around_middle(picture[self.row], still)
        return row if pixels(row) >= 0.1 * self.height**2 else None


readers = ThreadPoolExecutor(3)


def standing(frames, t):
    """The darkest of four pictures from half a second, only where something bright stands, and the centred rows of text in it."""
    some = [*frames.read(t, 0.5)]
    kept = np.logical_and.reduce([strokes(p) for p in some]) if len(some) > 1 else np.zeros((1, 1), bool)
    if pixels(kept) < STROKES // 2:
        return None, []
    picture = cv2.copyTo(np.minimum.reduce(some), around(kept))
    return picture, [r for r in rows_of(look(picture)) if centred(r)]


def place(found):
    """Where most of the pictures have a row, as subtitles grow upwards from their lowest one:
    [(picture, row), ...], the lower end and the height of the rows."""
    best = [], 0, 0
    for _, y1, _, y2 in (r for _, rows in found for r in rows):
        there = [(p, r) for p, rows in found for r in rows if abs(r[3] - y2) < 0.4 * (y2 - y1) and centred(r, y2 - y1)]
        if (len(there), y2) > (len(best[0]), best[1]):
            best = there, statistics.median(r[3] for _, r in there), statistics.median(r[3] - r[1] for _, r in there)
    return best


def look(picture):
    """The boxes of what looks like text."""
    from paddleocr_hebrew.detect import detect_words

    ocr = hebrew_ocr()
    boxes = detect_words(
        picture,
        ocr.det_sess,
        ocr.det_inp,
        thresh=ocr.det_thresh,
        unclip_ratio=ocr.det_unclip,
        max_side=ocr.det_max_side,
    )
    return [tuple(map(int, b)) for b in boxes]


def inside(box, row):
    return row[0] <= (box[0] + box[2]) / 2 <= row[2] and row[1] <= (box[1] + box[3]) / 2 <= row[3]


def alike(a, b, seconds):
    """Whether two texts are the same but for a few letters. `seconds`: how long the shorter one stood. If it was
    brief, while the text appeared or went or something bright passed by, one may also be a part of the other. Two
    that stood long may differ in one word only."""
    a, b = ("".join(filter(str.isalnum, x)) for x in (a, b))
    equal = sum(m.size for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks())
    return equal > (0.9 if seconds > 1 else 0.75) * (min(len(a), len(b)) if seconds < 0.7 else (len(a) + len(b)) / 2)
