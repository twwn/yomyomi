"""yomyomi-subs: writes down what is said in Japanese or Hebrew videos, before they are watched.

  yomyomi-subs VIDEO...           VIDEO.ja.ass (or .he.ass) with a colour for each voice, and VIDEO.en.ass,
                                   its translation, beside each video; mpv finds both by their names
  yomyomi-subs --mkv VIDEO...     instead a copy of each video that contains them: VIDEO.subs.mkv
  yomyomi-subs --srt VIDEO...     plain SRT files, without voices
      -l ja|he                     the language that is spoken; otherwise as the file says, or heard
      -n                           no translation
      -f                           again, over the files from the last time (not SRT: they do not tell who made them)
      --version                    the version of yomyomi

Ctrl+u in mpv then uses these files: nothing has to be heard or translated while watching, and the
speech recognition needs no graphics memory. The translation knows the lines before and after each one, which it cannot
always know during a video.

If a video has Japanese or Hebrew subtitles, or a song an LRC file, they stay the text, and only the voices
are heard; those that are part of the picture are read from it. If it has English ones, nothing is translated. The videos
themselves are never changed, nor are subtitle files that somebody else has made.
"""

import argparse
import collections
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import requests

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
from yomi import log
from yomi.desktop import LISTENER, STATE
from yomi.languages import KNOWN
from yomi.lyrics import whole, written_here
from yomi.settings import DEBUG, LANGUAGES, LLM_KEEP_ALIVE, OLLAMA
from yomi.subtitles import CODES, MARK, SUFFIXES, read_subtitles, said, wanted_tracks, write_ass, write_srt
from yomi.translate import load, translate
from yomi.version import VERSION

NAMES = {"en": "English"} | {lang: known.name for lang, known in KNOWN.items()}
CODES_3 = {"en": "eng"} | {lang: known.codes[0] for lang, known in KNOWN.items()}
LOG = os.path.join(STATE, "subs.log")
TOGETHER, BEFORE, AFTER = 12, 8, 6  # lines in one translation request, and around them
PATIENCE = 600  # seconds for the answer to one; a slow processor needs minutes


class Failed(Exception):
    pass


def clock(s):
    return (
        f"{int(s) // 3600}:{int(s) // 60 % 60:02}:{int(s) % 60:02}" if s >= 3600 else f"{int(s) // 60}:{int(s) % 60:02}"
    )


class Step:
    """One line on the terminal: what is being done, how far it is, how long it has taken."""

    def __init__(self, what):
        self.what, self.began = what, time.monotonic()
        self.show("")

    def show(self, how, end=""):
        if sys.stdout.isatty() or end:
            print(
                f"\r\033[K  {self.what}  {how}" if sys.stdout.isatty() else f"  {self.what}  {how}", end=end, flush=True
            )

    def part(self, share, detail=""):
        took = time.monotonic() - self.began
        left = f", {clock(took / share - took)} left" if share > 0.05 and took > 3 else ""
        self.show(f"{'█' * int(20 * share):░<20} {share:4.0%}{left}  {detail}")

    def done(self, how):
        self.show(f"{how}  ({time.monotonic() - self.began:.0f} s)", "\n")


def streams(video):
    """Length, and the tracks as mpv names them: those in the file and the subtitle files beside it."""
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", video],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if r.returncode:
        raise Failed(r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "not a video")
    d = json.loads(r.stdout)
    tracks = [
        {
            "type": {"subtitle": "sub"}.get(s["codec_type"], s["codec_type"]),
            "codec": s.get("codec_name"),
            "ff-index": s["index"],
            "lang": s.get("tags", {}).get("language"),
            "title": s.get("tags", {}).get("title"),
            "forced": s["disposition"].get("forced"),
            "selected": s["disposition"].get("default") and s["codec_type"] == "audio",
        }
        for s in d["streams"]
        if "codec_type" in s
    ]
    return float(d["format"].get("duration") or 0), files_beside(video) + tracks


def files_beside(video):
    """Its subtitle files, by mpv's rule sub-auto=exact: VIDEO.ass, VIDEO.ja.ass, VIDEO.en.sdh.srt; its own first."""
    folder, name = os.path.split(os.path.splitext(video)[0])
    found = []
    for file in sorted(os.listdir(folder)):
        stem, suffix = os.path.splitext(file)
        if suffix.lower() in SUFFIXES and f"{stem}.".startswith(f"{name}."):
            rest = [x for x in stem[len(name) + 1 :].lower().split(".") if x and x not in ("sdh", "cc", "hi")]
            if not rest or (len(rest) == 1 and rest[0].split("-")[0] in CODES):
                path = os.path.join(folder, file)
                found.append(
                    {
                        "type": "sub",
                        "external": True,
                        "external-filename": path,
                        "own": made_here(path),
                        "lang": rest[0] if rest else None,
                    }
                )
    return sorted(found, key=lambda t: not t["own"])


def made_here(path):
    return written_here(path, MARK)


def hear(video, track, lang, duration, lines=None):
    """The language and [{"start", "end", "text", "voice"}, ...]; with `lines` only their voices."""
    step = Step("Listening  " if lines is None else "Voices     ")
    with open(LOG, "a", encoding="utf-8") as file:
        listener = subprocess.Popen(
            LISTENER, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=file, text=True, encoding="utf-8"
        )
    request = {
        "op": "open",
        "path": video,
        "track": track,
        "track_lang": None,
        "video": video,
        "lang": lang,
        "time": None,
        "live": None,
        "known": [],
        "lines": lines and [[x["start"], x["end"]] for x in lines],
    }
    heard, error, source = [], None, ""
    with listener as p:
        print(json.dumps(request), file=p.stdin, flush=True)
        for d in map(json.loads, p.stdout):
            match d["event"]:
                case "language":
                    lang = d["lang"]
                case "picture":
                    step.what, source = "Reading    ", " from the subtitles in the picture"
                case "lines":
                    heard += d["lines"]
                case "voices":
                    for line, voice in zip(lines, d["voices"], strict=True):
                        line["voice"] = voice
                case "until" if duration:
                    step.part(min(1, d["time"] / duration), heard[-1]["text"][:30] if heard else "")
                case "note" if d.get("error"):
                    error = d["message"]
    if p.returncode or error:
        step.done("failed")
        raise Failed(error or f"the speech recognition ended unexpectedly, see {LOG}")
    lines = sorted(heard, key=lambda x: x["start"]) if lines is None else lines
    spoken = collections.Counter()
    for x in lines:
        spoken[x["voice"]] += x["end"] - x["start"]
    del spoken[None]
    order = {voice: i for i, (voice, _) in enumerate(spoken.most_common())}  # the main voices get the first colours
    for x in lines:
        x["voice"] = order.get(x["voice"])
    step.done(
        f"{len(lines)} lines in {NAMES.get(lang, 'an unknown language')}{source}, {len(order)} voice{'s' * (len(order) != 1)}"
    )
    return lang, lines


def in_english(lang, lines, title):
    step, told = Step("Translating"), [(x["voice"], x["text"]) for x in lines]
    english, failed = [], 0
    try:
        with contextlib.suppress(requests.RequestException):  # the first question tells what is wrong
            load(lang, LLM_KEEP_ALIVE, PATIENCE)
        for i in range(0, len(lines), TOGETHER):
            for _ in range(2):  # a second time if something went wrong
                answer, error = translate(
                    lang,
                    told[i : i + TOGETHER],
                    told[max(0, i - BEFORE) : i],
                    told[i + TOGETHER : i + TOGETHER + AFTER],
                    title,
                    wait=PATIENCE,
                )
                if not error:
                    break
            failed = failed + 1 if error else 0
            if error and (failed == 2 or not english):  # one part alone must not cost the rest
                step.done("failed")
                raise Failed(error)
            english += [
                {**line, "text": text} for line, text in zip(lines[i : i + TOGETHER], answer, strict=True) if text
            ]
            step.part(min(1, (i + TOGETHER) / len(lines)), answer[-1][:40])
    finally:  # makes room for the speech recognition of the next one
        with contextlib.suppress(requests.RequestException):
            load(lang, 0)
    missing = len(lines) - len(english)
    step.done(f"{len(english)} lines" + f", {missing} without an answer" * bool(missing))
    return english


def text_of_tracks(video, tracks, spoken):
    """What subtitles say already: {"text": (lang, lines, track), "en": ...}"""
    return {
        kind: (lang, [{"start": a, "end": b, "text": text, "voice": voice} for a, b, text, voice in lines], track)
        for kind, (lang, lines, track) in read_subtitles(wanted_tracks(tracks, spoken), video, video).items()
    }


def sound_of(tracks, wanted):
    """The sound track to listen to: its number and its language, None if it does not say."""
    sounds = [t for t in tracks if t["type"] == "audio"]
    if not sounds:
        raise Failed("it has no sound")

    track = min(sounds, key=lambda t: (said(t["lang"]) not in ([wanted] if wanted else LANGUAGES), not t["selected"]))
    lang = wanted or said(track["lang"])
    if lang not in (None, *LANGUAGES):
        raise Failed(
            f'its sound is said to be "{track["lang"]}" ({" or ".join(f"-l {x}" for x in LANGUAGES)} listens all the same)'
        )
    return 1 + sounds.index(track), lang


def save(path, write, lines, lang):
    with whole(path) as part:
        write(part, lines, lang)
    print(f"  {os.path.basename(path)}")


def check_place(name, mkv):
    if not os.access(os.path.dirname(name), os.W_OK):
        raise Failed("nothing can be written to its folder")
    longest = os.path.basename(f"{name}.subs.mkv.part" if mkv else f"{name}.ja.ass.part")
    if len(os.fsencode(longest)) > 255:
        raise Failed("its name is too long to be continued with .ja.ass")


def may_replace(copy, force):
    """Whether the copy with subtitles may be written, over an earlier one only if that is wanted."""
    if not os.path.exists(copy):
        return True
    if not force:
        print(f"  {os.path.basename(copy)} is there already (-f replaces it)")
        return False
    if not any("(yomyomi)" in (t.get("title") or "") for t in streams(copy)[1]):
        raise Failed(f"{os.path.basename(copy)} is there and was not made by yomyomi-subs")
    return True


def is_free(path, known, args):
    """Whether this file may be written: never over one that somebody else has made. `known`: whether its text is."""
    return args.mkv or not os.path.exists(path) or (made_here(path) and (args.force or not known))


def is_worth_keeping(source, path, args):
    """Whether an English text that is there already is written: into the copy if it has a file of its own,
    into a file if yomyomi-subs made it."""
    return source.get("external") if args.mkv else source.get("own") and is_free(path, True, args)


def prepare(video, args):
    video = os.path.abspath(video)
    if video.endswith(".subs.mkv"):
        return print("  A copy made by yomyomi-subs: left out")
    name = os.path.splitext(video)[0]
    title, copy = os.path.basename(name), f"{name}.subs.mkv"
    check_place(name, args.mkv)
    if args.mkv and not shutil.which("mkvmerge"):
        raise Failed("mkvmerge is missing (docs/install.md names its package)")
    duration, tracks = streams(video)
    if args.mkv and not may_replace(copy, args.force):
        return None
    if args.force:
        tracks = [t for t in tracks if not t.get("own")]
    number, spoken = sound_of(tracks, args.lang)
    have = text_of_tracks(video, tracks, spoken)
    lang, lines, source = have.get("text", (spoken, None, {}))
    _, english, english_source = have.get("en", (None, None, {}))
    if english_source.get("own") and not source.get("own"):
        english = None  # the translation of another text

    suffix, write = (".srt", write_srt) if args.srt else (".ass", write_ass)
    files = {code: f"{name}.{code}{suffix}" for code in (*LANGUAGES, "en")}
    for code in () if lines else [lang] if lang else LANGUAGES:
        if not is_free(files[code], False, args):
            raise Failed(f"{title}.{code}{suffix} is there, but no text can be read from it: move it away first")
    write_text = not lines or is_free(files[lang], True, args)
    translates = not english and not args.no_translation and is_free(files["en"], False, args)
    write_english = translates or (english and is_worth_keeping(english_source, files["en"], args))
    if not (write_text or write_english):
        srt = " (an SRT file does not tell who made it: delete it to have it made again)"
        again = srt if args.srt else " (-f makes them again)" * bool(source.get("own"))
        return print("  Its subtitles are there already" + again)
    if translates and (error := unreachable()):
        raise Failed(error)

    if lines:
        where = "its file " + os.path.basename(source["external-filename"]) if source.get("external") else ""
        print(f"  The text comes from {where or 'the ' + NAMES[lang] + ' subtitles in it'}")
    if not lines or (write_text and not args.srt and all(x["voice"] is None for x in lines)):
        lang, lines = hear(video, number, lang, duration, lines)
    if not lines:
        raise Failed("nobody was heard")
    if english and not write_english:
        print("  It has English subtitles: nothing to translate")
    if not args.mkv:  # the text at once, whatever happens to the translation
        if write_text:
            save(files[lang], write, lines, lang)
        if write_english:
            save(files["en"], write, english or in_english(lang, lines, title), "en")
        return None
    texts, failed = {lang: lines}, None
    if write_english:
        try:
            texts["en"] = english or in_english(lang, lines, title)
        except Failed as e:  # what was heard must not be lost
            failed = Failed(f"{e}. The copy has no translation; -f makes it again")
    write_copy(video, copy, texts, suffix, write)
    if failed:
        raise failed
    return None


def write_copy(video, copy, texts, suffix, write):
    """The video with these subtitles in it."""
    with tempfile.TemporaryDirectory(dir=os.environ.get("XDG_RUNTIME_DIR")) as folder:
        files = {code: f"{folder}/{code}{suffix}" for code in texts}
        for code, path in files.items():
            write(path, texts[code], code)
        merge(video, copy, files)


def unreachable():
    try:
        requests.get(f"{OLLAMA}/api/version", timeout=5).raise_for_status()
    except requests.RequestException:
        return "Ollama, which translates, does not answer (systemctl status ollama; -n does without a translation)"


def merge(video, copy, files):
    step = Step("Merging    ")
    command = ["mkvmerge", "--quiet", "-o", copy + ".part", video]
    for code, path in files.items():
        command += [
            "--language",
            f"0:{CODES_3[code]}",
            "--track-name",
            f"0:{NAMES[code]} (yomyomi)",
            "--default-track-flag",
            "0:no",
            path,
        ]
    try:
        r = subprocess.run(command, capture_output=True, text=True, errors="replace")
        if r.returncode not in (0, 1):  # 1: with warnings; below 0: killed
            step.done("failed")
            raise Failed(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "mkvmerge failed")
        os.replace(copy + ".part", copy)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(copy + ".part")
    step.done(f"{os.path.basename(copy)}, {os.path.getsize(copy) / 1e6:.0f} MB")


def main():
    parser = argparse.ArgumentParser(
        prog="yomyomi-subs",
        usage=argparse.SUPPRESS,
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
    )
    parser.add_argument("videos", nargs="*", help=argparse.SUPPRESS)
    parser.add_argument("-h", "--help", action="store_true", help=argparse.SUPPRESS)
    for names in ("--mkv",), ("--srt",), ("-n", "--no-translation"), ("-f", "--force"):
        parser.add_argument(*names, action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("-l", "--lang", choices=LANGUAGES, help=argparse.SUPPRESS)
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.help or not args.videos:
        sys.exit(print(__doc__.strip()))
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]  # names of files can be anything
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    open(LOG, "w", encoding="utf-8").close()
    failed = 0
    for i, video in enumerate(args.videos, 1):
        print(f"[{i}/{len(args.videos)}] {os.path.basename(video)}")
        with open(LOG, "a", encoding="utf-8", errors="replace") as file:  # a name need not be UTF-8
            log.note(f"--- {video if DEBUG else i}", file)
        try:
            prepare(video, args)
        except (Failed, OSError) as e:
            failed += 1
            print(f"  Failed: {e}")
        except Exception as e:
            failed += 1
            with open(LOG, "a", encoding="utf-8") as file:
                log.wrong("yomyomi-subs", e, file)
            print(f"  Failed: {type(e).__name__}: {e}, see {LOG}")
        except KeyboardInterrupt:
            sys.exit("\nstopped")
    sys.exit(bool(failed))


if __name__ == "__main__":
    log.begin()
    main()
