"""Known examples through all of yomyomi's local parts, after an update or an installation.

usage: selftest.py [--voicevox] [--llm MODEL]...     exit status 0: all right
Prints one line per example. The pictures and talks in selftest/ were made for this;
THIRD-PARTY.md names the voices.
"""

import difflib
import os
import re
import subprocess
import sys
import tempfile
import time

if {"-h", "--help"} & set(sys.argv):
    sys.exit(print(__doc__.strip()))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from yomi.core import BASE, onnx_threads
from yomi.settings import HEBREW_VOICES, LANGUAGES, OLLAMA, READING_MODEL, VOICEVOX_VOICES
from yomi.speech import engine, hebrew_voice, japanese_voice

from examples import EXAMPLES, PICTURES, READINGS

onnx_threads()
FOLDER = tempfile.TemporaryDirectory(prefix="yomyomi.", dir=os.environ.get("XDG_RUNTIME_DIR"))
OUT = f"{FOLDER.name}/spoken.wav"
bad = []


def example(name, job, right, lang=None):
    if (lang or ("he" if "Hebrew" in name or name.endswith(", he") else "ja")) not in LANGUAGES:
        return
    t = time.monotonic()
    try:
        got = job()
        ok = right(got) if callable(right) else got == right
    except Exception as e:
        got, ok = f"{type(e).__name__}: {e}", False
    print(
        "ok   " if ok else "WRONG",
        name,
        f"{time.monotonic() - t:.1f}s",
        "" if ok else repr(got)[:300],
        file=sys.stderr,
        flush=True,
    )
    if not ok:
        bad.append(name)


def language_of(lang):
    import soundfile
    from yomi.ears import language

    return language([soundfile.read(f"{BASE}/selftest/talk-{lang}.flac", dtype="float32")[0]])


def heard(lang):
    """The voices and the text of a talk between two, made with the voices of yomyomi."""
    import soundfile
    from yomi.ears import RATE, Voices, ear
    from yomi.lines import make_lines

    class Sound:
        data = soundfile.read(f"{BASE}/selftest/talk-{lang}.flac", dtype="float32")[0]
        begin, end = 0, len(data) / RATE

        def __call__(self, a, b):
            return self.data[int(a * RATE) : int(b * RATE)]

    voices = Voices()
    voices.follow(Sound())
    lines = make_lines(ear(lang)([Sound.data])[0], voices, lang)
    return [v for i, v in enumerate(x["voice"] for x in lines) if not i or v != lines[i - 1]["voice"]], " ".join(
        x["text"] for x in lines
    )


TALK = {
    "ja": "昨日の映画、もう見ましたか。 いいえ、まだ見ていません。 週末に友だちと行くつもりです。 じゃあ、一緒に行ってもいいですか。 もちろん。土曜日の三時に駅で会いましょう。",
    "he": "ראית כבר את הסרט החדש? לא, עוד לא. אני הולך לראות אותו בסוף השבוע עם חברים. אפשר לבוא איתכם? בטח. ניפגש ביום שישי בשלוש ליד התחנה.",
}


def in_picture(lang):
    """What is read from a video with 20 subtitles of two rows, two sentences from TALK: how many, and how right each is."""
    from yomi.burned_in import BurnedIn

    parts = [p.strip() for p in re.findall(r"[^.?。]+[.?。]", TALK[lang])]
    texts = [(parts[i % len(parts)], parts[(i + 1 + i // len(parts)) % len(parts)]) for i in range(20)]
    with tempfile.TemporaryDirectory(dir=os.environ.get("XDG_RUNTIME_DIR")) as folder:
        with open(f"{folder}/text.srt", "w", encoding="utf-8") as f:
            for i, rows in enumerate(texts):
                a, b = (f"00:{t // 60:02}:{t % 60:02},000" for t in (4 * i, 4 * i + 3))
                f.write(f"{i + 1}\n{a} --> {b}\n" + "\n".join(rows) + "\n\n")
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "fatal",
                "-f",
                "lavfi",
                "-i",
                "gradients=s=640x360:r=12:d=80:speed=0.05:c0=0x103050:c1=0xa08060",
                "-vf",
                f"subtitles={folder}/text.srt:force_style='FontName={'Noto Sans CJK JP' if lang == 'ja' else 'Arimo'},FontSize=20'",
                "-c:v",
                "ffv1",
                f"{folder}/video.mkv",
            ],
            check=True,
        )
        got = BurnedIn.find(f"{folder}/video.mkv").read(0, 80)
    return len(got), [
        difflib.SequenceMatcher(None, text, " ".join(rows), autojunk=False).ratio()
        for (_, _, text), rows in zip(got, texts, strict=False)
    ]


def spoken(make):
    def job():
        import soundfile

        make()
        return soundfile.info(OUT).duration

    return job


def letters(text):
    return re.sub(r"\W", "", text)


def answer(model, lang):
    import requests

    r = requests.post(
        f"{OLLAMA}/api/chat",
        timeout=300,
        json={
            "model": model,
            "stream": False,
            "keep_alive": 0,
            "options": {"num_predict": 2000, "temperature": 0},
            "messages": [
                {
                    "role": "user",
                    "content": "Translate into English, answer with the translation only: "
                    + ("החתול ישן על הספה." if lang == "he" else "猫がソファーで寝ている。"),
                }
            ],
        },
    )
    r.raise_for_status()
    return r.json()["message"]["content"]


def reads():
    """Whether Ollama has the model for the readings, which yomyomi can do without."""
    import requests

    try:
        there = [m["name"] for m in requests.get(f"{OLLAMA}/api/tags", timeout=10).json()["models"]]
    except OSError:
        there = []
    return READING_MODEL in there


if sys.argv[1:2] == ["--video"]:
    lang = sys.argv[2]
    example(f"which language is spoken, {lang}", lambda: language_of(lang), lang)
    example(
        f"subtitles in the picture, {lang}", lambda: in_picture(lang), lambda got: got[0] == 20 and min(got[1]) > 0.9
    )
    example(
        f"talk of two voices, {lang}",
        lambda: heard(lang),
        lambda got: (
            got[0] == [0, 1, 0, 1]
            and difflib.SequenceMatcher(None, letters(got[1]), letters(TALK[lang]), autojunk=False).ratio() > 0.9
        ),
    )
    sys.stderr.flush()
    FOLDER.cleanup()  # os._exit() does not
    os._exit(bool(bad))
# each in a process of its own and before the rest: without a graphics card the models take up to 9 GB of memory
bad += [
    f"videos, {lang}"
    for lang in LANGUAGES
    if subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--video", lang]).returncode
]
for known in PICTURES + EXAMPLES:
    example(*known)
if "ja" in LANGUAGES and READING_MODEL:
    if reads():
        for known in READINGS:
            example(*known)
    else:
        print("left out: readings by the sentence, as Ollama does not have", READING_MODEL, file=sys.stderr)
for who in HEBREW_VOICES:
    example(
        f"Hebrew voice, {who}", spoken(lambda: hebrew_voice("הילדים אכלו תפוחים.", OUT, who=who)), lambda s: 1.2 < s < 4
    )
if "--voicevox" in sys.argv:
    for who in VOICEVOX_VOICES:
        example(
            f"Japanese voice, {who}",
            spoken(lambda: japanese_voice("猫が魚を食べた。", OUT, who=who)),
            lambda s: 0.8 < s < 5,
        )
    engine.stop()
for flag, model in zip(sys.argv[1:], sys.argv[2:]):
    if flag == "--llm":
        lang = "he" if "dicta" in model else LANGUAGES[0]
        example(
            model, lambda: answer(model, lang), lambda text: "cat" in text.lower() and "sleep" in text.lower(), lang
        )
FOLDER.cleanup()
print("all right" if not bad else "wrong: " + ", ".join(bad), file=sys.stderr)
os._exit(bool(bad))
