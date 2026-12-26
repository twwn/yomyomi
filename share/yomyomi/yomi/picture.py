"""What the OCR of both languages needs: boxes, the ink of a picture, the joining of lines."""

import re
from itertools import pairwise

import cv2
import numpy as np

SENTENCE_END = re.compile(r"[。！？!?…」』.:׃]$")
# What ends a sentence also without a full stop; not ますます, 励ます, 覚ました
POLITE = re.compile(
    r"(です|(?<!ます)(?<![励済冷覚悩澄醒騙])ます|(?<![励済冷覚悩澄醒騙])ました|ません|でした|なさい|ください)(わ|よ|ね|よね|な)?$"
)
# After it on the next line, the sentence goes on: ですが, から, でしたら, なさいませ, ませんでした; not しかし, わたし, とても, がんばって
GOES_ON = re.compile(
    r"""が(?!んば|っこう|くせい)|の[でにはをがかだ]|けど|けれど|ら(?!い|く)|っ[けて]|ま[せし]|で(した|しょ|す(?!から|が))
    |か(?=ら(?!だ)|も|どうか|[なね]?[、。！？!?…」』]|[なね]?$)|と(?=、|い[いうえっ]|[言思聞答話書伝申考])
    |よ(?=[ね…]|うに)|[しねわよ](?=[、。！？!?…」』]|$)|わ[ねよ]|な(?=[らあ、。！？!?…]|$)""",
    re.VERBOSE,
)
BUSY = 0.45  # share of the picture that is not background


def ink(img):
    """(mask, picture): the mask of the text strokes, that is what differs clearly
    from the commonest colour, and the picture with only them, both without the
    outlines of speech bubbles and the dots of screen tone. (None, None) when the
    background is too busy to tell."""
    b, g, r = cv2.split(img >> 4)
    colour = b.astype(np.uint16) << 8 | g << 4 | r
    back = np.round(cv2.mean(img, (colour == np.bincount(colour.ravel()).argmax()).astype(np.uint8))[:3], 6)
    mask = 1 - cv2.inRange(img, np.ceil(back - 70), np.floor(back + 70)) // 255
    if not mask.any() or mask.mean() > BUSY:
        return None, None
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    x, y, w, h, area = stats[1:].T
    size, fill = np.maximum(w, h), area / (w * h)
    edge = (x == 0) | (y == 0) | (x + w == mask.shape[1]) | (y + h == mask.shape[0])
    stroke = (fill > 0.1) & ~(edge & (fill < 0.3))  # an outline is thin and long
    if not stroke.any():
        return None, None
    order = np.argsort(size[stroke])
    weight = np.cumsum(size[stroke][order].astype(float) ** 3)  # so that dots do not count
    char = size[stroke][order][np.searchsorted(weight, 0.5 * weight[-1])]
    keep = np.concatenate([[False], stroke & (size < 3 * char) & (size > 0.2 * char)])
    mask = keep[labels]
    # Dakuten and dots belong to the text when they are close to it
    reach = 2 * (int(char) // 5) + 1
    near = np.unique(labels[cv2.dilate(mask.astype(np.uint8), np.ones((reach, reach), np.uint8)) > 0])
    keep[near] |= np.concatenate([[False], stroke])[near]
    edges = cv2.dilate(keep[labels].astype(np.uint8), np.ones((5, 5), np.uint8))  # their soft edges
    return mask, cv2.copyTo(img, edges, np.full_like(img, back.astype(np.uint8)))


def runs(profile, join=0):
    """[start, end] of each stretch of True, stretches up to `join` apart as one."""
    edges = np.flatnonzero(np.diff(np.concatenate([[0], profile.astype(int), [0]])))
    out = []
    for a, b in zip(edges[::2].tolist(), edges[1::2].tolist()):
        if out and a - out[-1][1] <= join:
            out[-1][1] = b
        else:
            out.append([a, b])
    return out


def over(a, b, axis):
    """Length that two boxes share along x (0) or y (1)."""
    return max(0, min(a[axis + 2], b[axis + 2]) - max(a[axis], b[axis]))


def gap(a, b, axis):
    return max(a[axis], b[axis]) - min(a[axis + 2], b[axis + 2])


def shape(line):
    x1, y1, x2, y2 = line["box"]
    return x2 - x1, y2 - y1


def in_line(a, b):
    """Whether two lines share an edge or the middle. A paragraph may begin with an indented line."""
    height = max(a[3] - a[1], b[3] - b[1])
    left, right = abs(a[0] - b[0]), abs(a[2] - b[2])
    return min(left, right) < 2 * height or abs(a[0] + a[2] - b[0] - b[2]) < 2 * height


def centred(boxes):
    """Whether these are the lines of centred text, as in the speech bubbles of a comic."""
    middles, lefts = ([f(b) for b in boxes] for f in (lambda b: (b[0] + b[2]) / 2, lambda b: b[0]))
    height = max((b[3] - b[1] for b in boxes), default=0)
    return len(boxes) > 2 and max(middles) - min(middles) < 0.6 * height < max(lefts) - min(lefts)


def join_lines(lines, sep):
    """Undo line wrapping: a line that ends short, or with a full stop, ends
    its paragraph, and so does one that is not in line with the next, such as a
    name in a film above a subtitle. In centred text the length of a line tells
    nothing, nor after a comma. `lines` is a list of (text, its box)."""
    longest = 0 if centred([box for _, box in lines]) else max((box[2] - box[0] for _, box in lines), default=0)
    out = lines[0][0] if lines else ""
    for (text, box), (after, below) in pairwise(lines):
        short = box[2] - box[0] < 0.75 * longest and not text.endswith(("、", "，", ","))
        polite = POLITE.search(text) and not GOES_ON.match(after)
        ends = SENTENCE_END.search(text) or polite or short or not in_line(box, below)
        out += ("\n" if ends else sep) + after
    return out
