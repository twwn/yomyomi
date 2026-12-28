"""The text subtitles of a video: reads them, and writes those of yomyomi-subs. For strip.py, which runs in the
system's Python without the models, and prepare.py."""

import bisect
import collections
import contextlib
import itertools
import os
import re
import subprocess
import tempfile

from .languages import KNOWN
from .lyrics import guess, parse_lrc, written_here
from .settings import LANGUAGES

# only those that yomyomi is to know
CODES = {"en": "en", "eng": "en", "enu": "en", "english": "en"} | {
    code: lang for lang in LANGUAGES for code in (lang, *KNOWN[lang].codes, KNOWN[lang].name.lower())
}
SUFFIXES = {".ass", ".ssa", ".srt", ".vtt", ".lrc"}
PICTURES = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "dvb_teletext", "xsub", "eia_608"}
# tracks that leave most of the speech out
PARTIAL = re.compile(r"\b(signs?|songs?|forced|karaoke|commentary)\b", re.IGNORECASE)
# styles of texts that nobody says
DECORATION = re.compile(r"sign|(?<!sub)title|note|karaoke|typeset|^ts\b|^rub[iy]", re.IGNORECASE)
AUTOMATIC = re.compile(r"[?&](kind=asr|tlang=)")  # by YouTube: what it hears, or its translation
MARK = "; made by yomyomi-subs"  # in the files that write_ass writes
FOUR = "ffe45c", "5fe3ea", "ff8a6a", "93a0ff"  # differ from each other and from white for colour-blind eyes too
COLOURS = FOUR * 2  # of the voices; the second four are underlined
PER_LETTER = {"en": 0.06} | {lang: known.pace for lang, known in KNOWN.items()}  # seconds that a line stays at least
WIDEST = 20_000  # letters of a line in a file, with its tags: what has more is damaged, and would take minutes
MARKS = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")


def wanted_tracks(tracks, spoken):
    """The text tracks that may help, the best first: lyrics that the user has asked for (Alt+l), unless a newer
    file is there; the one in use; those in the languages that yomyomi is to know; English."""

    def rank(track):
        lang = language(track)
        if track is lyrics:
            return -1
        if track.get("selected") and lang != "en":
            return 0
        if lang in LANGUAGES:
            return 1 if lang == spoken or not spoken else 9
        return 2 if not lang else 3 if track.get("selected") else 4

    texts = [
        t
        for t in tracks
        if t["type"] == "sub"
        and t.get("codec") not in PICTURES
        and (language(t) in (*LANGUAGES, "en") or not t.get("lang"))
        and not (
            t.get("forced")
            or PARTIAL.search(t.get("title") or "")
            or AUTOMATIC.search(t.get("external-filename") or "")
        )
    ]
    files = [
        t
        for t in texts
        if t.get("external") and language(t) != "en" and os.path.isfile(t.get("external-filename") or "")
    ]
    newest = max(files, key=lambda t: os.path.getmtime(t["external-filename"]), default=None)
    lyrics = newest if newest and written_here(newest["external-filename"]) else None
    return [t for t in sorted(texts, key=rank) if rank(t) < 9]


def said(lang):
    """The language that a track is said to have, in two letters if we know it; None if it does not say."""
    lang = (lang or "und").lower().split("-")[0]
    return None if lang in ("und", "unk", "mis", "mul", "zxx") else CODES.get(lang, lang)


def language(track):
    return CODES.get((track.get("lang") or "").lower().split("-")[0])


def read_subtitles(tracks, opened, path, chosen=None):
    """The first of the tracks in Japanese or Hebrew (`chosen`: only in this one), and the first in English, that have
    a text: {"text": (language, [(start, end, text, voice), ...], track), "en": ...}. `opened`: what mpv plays for `path`.
    The tracks inside a file are read at once, as ffmpeg goes through the whole file for them."""
    inside = [t for t in tracks if not t.get("external")]
    texts, found = None, {}
    for track in tracks:
        if ("en" if language(track) == "en" else "text") in found:
            continue
        name = track.get("external-filename") or ""
        if track.get("external") and name.lower().endswith(".lrc") and os.path.isfile(name):
            for lang, lines in read_lyrics(name).items():
                if lang in ("en", chosen or lang):
                    found.setdefault("en" if lang == "en" else "text", (lang, lines, track))
            continue
        if track.get("external"):
            text = read_external(name)
        else:
            if texts is None:
                texts = read_inside(path if os.path.exists(path) else opened, [t.get("ff-index", 0) for t in inside])
            text = texts.get(track.get("ff-index", 0), "")
        lines = parse_ass(text)
        lang = language(track) or guess("".join(x[2] for x in lines))
        if lang and lines and lang in ("en", chosen or lang):
            found["en" if lang == "en" else "text"] = lang, lines, track
    return found


def read_lyrics(path):
    """{language: lines} of the lyrics in an LRC file and of a translation in it. ffmpeg leaves the lyrics out if they have one."""
    with (
        tempfile.TemporaryDirectory(dir=os.environ.get("XDG_RUNTIME_DIR")) as folder,
        open(in_unicode(path, folder), encoding="utf-8-sig", errors="replace") as f,
    ):
        return {lang: [(*line, None) for line in lines] for lang, lines in parse_lrc(f.read()).items()}


def read_external(source):
    if source.startswith("edl://"):  # from yt-dlp, which may delay the opening
        source = next(iter(re.findall(r"https?://[^;]+", source)), "")
    if not source or source.startswith(("edl://", "memory://", "-")):
        return ""
    with tempfile.TemporaryDirectory(dir=os.environ.get("XDG_RUNTIME_DIR")) as folder:
        if os.path.isfile(source):
            source = in_unicode(source, folder)
        return ffmpeg(source, ["-map", "0:s:0", "-c:s", "ass", "-f", "ass", "-"], 90)


def read_inside(source, numbers):
    if not source or "://" in source or source.startswith("-"):
        return {}  # from the network that would read the whole video
    seconds = 90 + os.path.getsize(source) / 30e6
    with tempfile.TemporaryDirectory(dir=os.environ.get("XDG_RUNTIME_DIR")) as folder:

        def read(wanted):
            ffmpeg(
                source,
                [x for n in wanted for x in ("-map", f"0:{n}", "-c:s", "ass", "-f", "ass", f"{folder}/{n}")],
                seconds,
            )
            for n in wanted:
                with contextlib.suppress(OSError), open(f"{folder}/{n}", encoding="utf-8", errors="replace") as f:
                    if text := f.read():
                        yield n, text

        found = dict(read(numbers))
        if not found and len(numbers) > 1:  # one that ffmpeg cannot read spoils them all
            for n in numbers:
                found.update(read([n]))
        return found


def ffmpeg(source, output, seconds):
    try:
        return subprocess.run(
            ["setpriv", "--pdeathsig", "KILL", "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", source, *output],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=seconds,
        ).stdout
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"reading the subtitles took longer than {seconds:.0f} seconds") from None


def in_unicode(path, folder):
    """The file itself, or a copy of it in UTF-8. Older files come in an encoding that they do not name:
    it is the one that gives the most kana or Hebrew letters."""
    with open(path, "rb") as f:
        data = f.read(10_000_000)
    codec, text = "utf-16", data.decode("utf-8", "replace")
    broken = text.count("\ufffd")
    if not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        if not broken:
            return path
        found = {}
        for codec in "cp1255", "cp932", "euc_jp", "gb18030":
            with contextlib.suppress(UnicodeDecodeError):
                found[codec] = len(re.findall("[\u3040-\u30ff\u05d0-\u05ea]", data.decode(codec)))
        codec = max(found, key=found.get, default="cp1252")
        if len(re.findall("[^\0-\x7f\ufffd]", text)) > broken:  # a damaged file: only here and there no UTF-8
            codec = "utf-8"
        elif found.get(codec, 0) < 0.05 * len(re.findall(b"[A-Za-z]", data)):  # English: ’ and é
            codec = "cp1252"
    copy = os.path.join(folder, "subtitles" + os.path.splitext(path)[1])
    with open(copy, "w", encoding="utf-8") as f:
        f.write(data.decode(codec, "replace"))
    return copy


def seconds(clock):
    h, m, s = map(float, clock.split(":"))
    if not abs(t := h * 3600 + m * 60 + s) < 1e6:  # eleven days; and "nan" is not less than anything
        raise ValueError
    return t


def numbers(names):
    """A voice, 0 to 7, for each name of a speaker: "Voice 1" is 0; those of other files get one by how much they say."""
    if sum(map(bool, names)) < len(names) / 2 and not any(re.fullmatch("Voice [1-8]", n) for n in names):
        return dict.fromkeys(names)
    common = [n for n, _ in collections.Counter(filter(None, names)).most_common(8)]
    return {
        n: int(n[6:]) - 1 if re.fullmatch("Voice [1-8]", n) else common.index(n) if n in common else None for n in names
    }


def parse_ass(text):
    found, signs = [], []
    for line in text.split("\n"):  # splitlines() would also cut at signs inside a text
        fields = line[9:].split(",", 9)
        if not line.startswith("Dialogue:") or len(fields) < 10 or len(line) > WIDEST:
            continue
        _, start, end, style, name, _, _, _, _, said = fields
        if re.search(r"\\p[1-9]|\\move\(", said) or DECORATION.search(style):
            continue
        placed = r"\pos(" in said
        said = re.sub(r"\{[^}]*\}", "", said).replace(r"\h", " ")
        said = re.sub(r"\s+", " ", MARKS.sub("", re.sub(r"\\[Nn]", " ", said))).strip()
        try:
            start, end = seconds(start), seconds(end)
        except ValueError:  # a damaged line
            continue
        if not any(c.isalnum() for c in said) or end <= start:
            continue
        (signs if placed else found).append((start, end, said, name.strip()))
    if sum(x[1] - x[0] for x in found) < 0.1 * max((x[1] for x in found + signs), default=0):
        found += signs  # in captions of Japanese television everything has its place, elsewhere only what is written in the picture
    voice = numbers([x[3] for x in found])
    lines, last = [], {}  # last: number of the last line with a text and name
    for start, end, said, name in sorted(found):
        i = last.get((said, name))
        if i is not None and start < lines[i][1]:  # an effect made of several layers
            lines[i] = lines[i][0], max(end, lines[i][1]), said, voice[name]
        else:
            last[said, name] = len(lines)
            lines.append((start, end, said, voice[name]))
    return lines


def stamp(t, digits, comma):
    """1:02:03.45 for ASS, 01:02:03,450 for SRT."""
    whole, part = divmod(round(max(0, t) * 10**digits), 10**digits)
    return f"{whole // 3600:0{digits - 1}}:{whole // 60 % 60:02}:{whole % 60:02}{comma}{part:0{digits}}"


def write_ass(path, lines, lang):
    """The voices as styles, in the colours of strip.html, and as names."""
    font = KNOWN[lang].font if lang in KNOWN else "Noto Sans"
    styles = [("Voice ?", "ffffff"), *((f"Voice {i}", colour) for i, colour in enumerate(COLOURS, 1))]
    second = {f"Voice {i}" for i in range(len(FOUR) + 1, len(COLOURS) + 1)}
    with open(path, "w", encoding="utf-8") as f:
        f.write(
            "[Script Info]\n"
            f"{MARK}\n"
            "ScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, "
            "StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        )
        f.writelines(
            f"Style: {name},{font},60,&H00{colour[4:]}{colour[2:4]}{colour[:2]},&H00FFFFFF,&H00202020,&H80000000,0,0,{-(name in second)},0,100,100,0,0,1,3,1,2,60,60,50,-1\n"
            for name, colour in styles
        )
        f.write("\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
        for line, end in with_ends(lines, lang):
            name = "Voice ?" if line["voice"] is None else f"Voice {line['voice'] + 1}"
            text = line["text"].replace("\\", "＼").replace("{", "(").replace("}", ")")
            f.write(
                f"Dialogue: 0,{stamp(line['start'], 2, '.')},{stamp(end, 2, '.')},{name},{name.replace('Voice ?', '')},0,0,0,,{text}\n"
            )


def write_srt(path, lines, lang):
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(
            f"{i}\n{stamp(line['start'], 3, ',')} --> {stamp(end, 3, ',')}\n{line['text']}\n\n"
            for i, (line, end) in enumerate(with_ends(lines, lang), 1)
        )


def with_ends(lines, lang):
    """Each line with the time until which it can be read: a little longer than it is heard, until the next one comes."""
    for line, after in itertools.zip_longest(lines, lines[1:]):
        end = max(line["end"] + 0.4, line["start"] + len(line["text"]) * PER_LETTER.get(lang, 0.06))
        yield line, max(line["end"], min(end, after["start"])) if after else end


def pair(lines, english, now):
    """Gives the lines in `now` their English `subtitle`: each subtitle once, to the line whose time is most like its own."""
    starts = [x["start"] for x in lines]
    reach = max((x[1] - x[0] for x in english), default=0)  # how long before a line one can begin that is still there

    def shared(line, start, end):
        """The common part of their whole time: a short line may lie inside a long one of another voice."""
        return (min(line["end"], end) - max(line["start"], start)) / (max(line["end"], end) - min(line["start"], start))

    for line in now:
        mine = []
        for start, end, text, _ in english[bisect.bisect_left(english, (line["start"] - reach,)) :]:
            if start > line["end"]:
                break
            if shared(line, start, end) <= 0:
                continue
            near = [line, *lines[max(0, bisect.bisect_left(starts, start - 12)) : bisect.bisect_right(starts, end)]]
            if max(near, key=lambda x: shared(x, start, end)) is line:
                mine.append(text)
        line["subtitle"] = " ".join(mine)
