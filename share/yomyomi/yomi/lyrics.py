"""The words of songs with their times: LRC files, and those of lrclib.net. For strip.py, prepare.py and listener.py."""

import bisect
import collections
import contextlib
import http.client
import itertools
import json
import os
import re
import statistics
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib

from .languages import KNOWN, own_letter
from .settings import LANGUAGES

API = "https://lrclib.net/api/search?"
MARK = "[re:lrclib.net"  # in the files that write_lrc writes, with a checksum
MOST = 900  # seconds; what is longer is not one song
LONGEST = 10  # seconds that a line stays at most, where nothing says that it has ended
WIDEST = 5000  # letters of a line in a file: what has more is damaged, and would take minutes and the whole memory
REQUESTS = 8  # for one song at most: the service has a limit
# No more digits: a damaged file can have more than a number can hold
STAMP = re.compile(r"\[(\d{1,4}):(\d\d(?:[.:]\d+)?)\]")
NOISE = re.compile(
    r"\b(official|music|video|clip|audio|lyrics?|lyric video|mv|m/v|pv|hd|hq|4k|full|ver(sion)?|short|live|remaster(ed)?|prod|op|ed)\b"
    r"|歌詞(付き|あり)?|公式|קליפ|רשמי|הקליפ|הערוץ|מילים|מילולי",
    re.IGNORECASE,
)
WITH = re.compile(r"\b(feat|ft|featuring|with|prod)\b.*", re.IGNORECASE)
CREDITS = re.compile(r"\s*(作词|作詞|作曲|编曲|編曲|词|詞|曲|歌|制作人|lyrics by|composed by)\s*[:：]", re.IGNORECASE)
JAPANESE = "\u3005-\u30ff\u3400-\u9fff\uff66-\uff9f"
NATIVE = f"\u0590-\u05ff{JAPANESE}"


def parse_lrc(text):
    """{"ja": [(start, end, text), ...], "en": ...}: the lyrics, and often a translation that has the same times.
    The language of each is told by all of its lines together."""
    offset = re.search(r"\[offset:\s*([+-]?\d{1,9})(?!\d)", text)
    said = collections.defaultdict(list)
    for line in text.lstrip("\ufeff").splitlines():
        if len(line) > WIDEST:
            continue
        stamps, words = re.match(r"((?:\s*\[[^\]]*\])*)(.*)", line).groups()
        # times inside of a line are those of its words; the last may be its end
        after = STAMP.search(words, max(0, words.rfind("[")))
        if after and not words[after.end() :].strip():
            said[in_seconds(after)].append("")
        words = re.sub(r"\s+", " ", re.sub(r"<\d+:[\d.:]+>|\[[^\]]*\]", "", words)).strip()
        for t in {in_seconds(m) for m in STAMP.finditer(stamps)}:
            said[t].append(words)
    columns, times = collections.defaultdict(list), sorted(said)
    for start, after in itertools.zip_longest(times, times[1:]):
        end = start + LONGEST if after is None else min(after, start + LONGEST)
        # an empty one only ends the line before
        texts = [x for x in said[start] if any(c.isalnum() for c in x) and not CREDITS.match(x)]
        for i, words in enumerate(texts):
            columns[i].append((start, end, words))
    found = collections.defaultdict(dict)
    for lines in columns.values():
        lang = guess(" ".join(dict.fromkeys(x[2] for x in lines)))  # once what is sung a hundred times
        for start, end, words in lines if lang else ():
            before = found[lang].get(start)
            found[lang][start] = start, end, f"{before[2]} {words}" if before else words  # two voices at once
    earlier = int(offset[1]) / 1000 if offset else 0
    in_time = ((lang, moved(sorted(lines.values()), -earlier)) for lang, lines in found.items())
    return {lang: lines for lang, lines in in_time if lines}  # a wrong offset can leave none


def in_seconds(m):
    return round(int(m[1]) * 60 + float(m[2].replace(":", ".")), 2)


def guess(text):
    """The language of a text: "en", one of those that yomyomi is to know, or None."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return None
    count = {lang: sum(map(bool, map(own_letter(lang).match, letters))) for lang in KNOWN}
    lang = max(count, key=count.get)
    if count[lang] > len(letters) * 0.15:
        return lang if lang in LANGUAGES else None
    english = re.findall(r"\b(the|and|you|is|to)\b", text.lower())  # "to" and "you" are also Japanese in Latin letters
    return "en" if len(english) > len(text) / 150 and {"the", "and", "is"} & {*english} else None


def moved(lines, by):
    """The lines that much later, without those that would end before the beginning."""
    then = ((max(0, round(a + by, 2)), round(b + by, 2), *rest) for a, b, *rest in lines if b + by > 0.01)
    return [x for x in then if x[0] < x[1]]  # one of a hundredth can be rounded to nothing


def write_lrc(path, lines, english, title, artist):
    """Replaces only a file that this has written and nobody has changed since; otherwise FileExistsError."""
    with contextlib.suppress(FileNotFoundError), open(path, encoding="utf-8", errors="replace") as f:
        ours = re.search(rf"{re.escape(MARK)} (\w+)\]\n(.*)", f.read(), re.DOTALL)
        if not ours or ours[1] != checksum(ours[2]):
            raise FileExistsError(path)
    of_time, body = {x[0]: x[2] for x in english}, ""
    for (start, end, words), after in itertools.zip_longest(lines, lines[1:]):
        body += f"{stamp(start)}{words}\n" + (f"{stamp(start)}{of_time[start]}\n" if start in of_time else "")
        if not after or after[0] > end + 0.05:
            body += f"{stamp(end)}\n"
    with whole(path) as part, open(part, "w", encoding="utf-8") as f:
        f.write(f"[ti:{title}]\n[ar:{artist}]\n{MARK} {checksum(body)}]\n{body}")


def checksum(text):
    return f"{zlib.crc32(text.encode()):08x}"


@contextlib.contextmanager
def whole(path):
    """Where to write a file that then takes the place of `path`: on a full disk nothing is left of it."""
    part = f"{path}.part"
    try:
        yield part
        os.replace(part, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(part)


def written_here(path, mark=MARK):
    """Whether this program has written the file, or the one with that mark."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return mark in f.read(1000)
    except OSError:
        return False


def stamp(t):
    minutes, hundredths = divmod(round(t * 100), 6000)
    return f"[{minutes:02}:{hundredths // 100:02}.{hundredths % 100:02}]"


# --- lrclib.net ---
def plain(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def names(title):
    """The names in the title of a video, as they may stand in a list of songs: [[in Japanese or Hebrew, in Latin
    letters], ...], and the same of what is in brackets. Only a space parts the two: Official髭男dism is one name."""
    title = re.sub(r"^\s*(0\d|\d+\.(?!\d))\s*(-\s+)?", "", title)  # the number of a track
    bracket = r"[（(［\[【]([^（(）)］\]】]*)[）)］\]】]"
    return names_in(re.sub(bracket, " | ", title)), names_in(" | ".join(re.findall(bracket, title)))


def names_in(title):
    parts = re.split(
        r"""\s+[-–—~]\s+|[|｜/／:「」『』“”]|(?<![א-ת])"|"(?![א-ת])|-(?=\W|$)"""
        rf"|(?<=[{JAPANESE}])-|-(?=[{JAPANESE}])",
        title,
    )
    found = []
    for part in parts:
        native, latin = [], []
        into = latin
        for word in NOISE.sub(" ", WITH.sub("", part)).split():
            if any(c.isalpha() for c in word):  # digits and signs belong to what is before them
                into = native if re.search(f"[{NATIVE}]", word) else latin
            into.append(word)
        if some := [x for x in (" ".join(native), " ".join(latin)) if len(plain(x)) > 1 and not plain(x).isdigit()]:
            found.append(some)
    return found


def questions(title, artist, video, channel):
    """What to ask for, the most promising first. `title`, `artist`: from the tags of the file; `video`: the title of the video."""
    if title and artist:
        yield {"track_name": title, "artist_name": artist}
    of_video, in_brackets = names(video)
    alone = len(of_video) < 2
    if alone:
        of_video += in_brackets
    of_channel = names(re.sub(r" - Topic$", "", channel))[0]
    pairs = [(a, b) for i, a in enumerate(of_video) for b in of_video[i + 1 :]] + [
        (a, b) for a in of_channel for b in of_video
    ]
    singer = {plain(x) for a in of_channel for x in a}
    pairs = [
        (x, y)
        for a, b in pairs
        for x in a
        for y in b
        if not {plain(x), plain(y)} <= singer and plain(x) not in plain(y) and plain(y) not in plain(x)
    ]
    for x, y in sorted(pairs, key=lambda p: -sum(bool(re.search(f"[{NATIVE}]", x)) for x in p)):
        yield {"q": f"{x} {y}"}
    # nothing tells the singer; the comparison with the singing finds the right song
    if alone and not (title and artist):
        for x in [title, *(x for some in of_video for x in some)]:
            if len(plain(x)) > 1:
                yield {"q": x}


def search(title, artist, video, channel, seconds):
    """Timed lyrics in Japanese or Hebrew, those of the most similar length first:
    [{"title", "artist", "seconds", "lang", "lines", "english"}, ...]"""
    asked, found = [], []
    known = [plain(x) for some in [[title], *itertools.chain(*names(video))] for x in some if x]
    for question in questions(title, artist, video, channel):
        if question in asked:
            continue
        if len(asked) == REQUESTS or any(abs(x["seconds"] - seconds) < 3 for x in found):
            break
        asked.append(question)
        try:
            songs = ask(question)
        except OSError:
            if found:
                break
            raise
        for song in songs:
            texts = parse_lrc(song.get("syncedLyrics") or "")
            lang = next((x for x in LANGUAGES if len(texts.get(x, ())) > 3), None)
            name = plain(song.get("trackName") or "")
            if (
                lang
                and name
                and any(x in name or name in x for x in known)
                and texts[lang] not in [x["lines"] for x in found]
            ):
                found.append(
                    {
                        "title": song["trackName"],
                        "artist": song.get("artistName") or "",
                        "seconds": song.get("duration") or 0,
                        "lang": lang,
                        "lines": texts[lang],
                        "english": texts.get("en", []),
                    }
                )
    return sorted(found, key=lambda x: abs(x["seconds"] - seconds))


def ask(question):
    request = urllib.request.Request(API + urllib.parse.urlencode(question), headers={"User-Agent": "yomyomi"})  # noqa: S310  # https
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:  # noqa: S310
            songs = json.load(answer)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 404:
            return []
        raise OSError(f"lrclib.net answered {e.code} {e.reason}") from None
    except http.client.HTTPException, ValueError:  # cut off
        songs = None
    if not isinstance(songs, list):
        raise OSError("lrclib.net gave no answer that makes sense")
    return songs


# --- lyrics and what is sung ---
def fit(lines, words):
    """How many seconds the lines have to be moved to fit what the speech recognition has heard, for which part of
    them that is confirmed, and how many letters these have. `words`: [(start, end, text), ...]. It mishears much
    of a song, but where three letters are the same, the difference of the times is too."""
    words = [(start, end, plain(text)) for start, end, text in words]
    letters = [(start + (end - start) * i / len(text), c) for start, end, text in words for i, c in enumerate(text)]
    heard = collections.defaultdict(list)
    for i in range(len(letters) - 2):
        heard["".join(c for _, c in letters[i : i + 3])].append(letters[i][0])
    moves = []  # (difference, number of the line)
    for n, (start, end, text) in enumerate(lines):
        text = plain(text)
        for i in range(min(6, len(text) - 2)):  # the beginning, as nobody knows when the end is sung
            moves += [
                (t - start - (end - start) * i / max(len(text), 1) / 1.5, n) for t in heard.get(text[i : i + 3], ())
            ]
    moves.sort()
    best = 0, 0.0, []
    for i, (a, _) in enumerate(moves):
        near = moves[i : bisect.bisect_right(moves, (a + 1.5, len(lines)))]
        same = {n for _, n in near}
        best = max(best, (len(same), statistics.median(m for m, _ in near), sorted(same)))
    return (
        best[1],
        best[0] / max(1, sum(1 for x in lines if len(plain(x[2])) > 2)),
        sum(len(plain(lines[n][2])) for n in best[2]),
    )


def beside(path):
    """The name of the LRC file for a song."""
    return os.path.splitext(path)[0] + ".lrc"
