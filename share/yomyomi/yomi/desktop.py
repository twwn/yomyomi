"""What the window (~/.local/bin/yomyomi) and the text over videos (strip.py) share: how they start the other
programs, what they remember, and the dictionaries that a click opens. Only the standard library, as they run in
the system's Python."""

import contextlib
import http.client
import json
import os
import subprocess
import threading
import time
import urllib.parse

from .languages import KNOWN
from .settings import CONTEXT, FONT, LANGUAGES, LLM, LLM_KEEP_ALIVE, LOOKUP, OLLAMA, READING_CONTEXT, READING_MODEL

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "yomyomi")


def in_venv(program, memory, swap):
    """Its own memory-capped scope: a program that grows too large ends alone instead of taking others with it."""
    return [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        "-p",
        f"MemoryMax={memory}",
        "-p",
        f"MemorySwapMax={swap}",
        "--",
        f"{BASE}/venv/bin/python",
        "-I",
        f"{BASE}/{program}.py",
    ]


WORKER, LISTENER = in_venv("worker", "6G", "1G"), in_venv("listener", "10G", "1G")
WATCHER = [
    *("systemd-run", "--user", "--unit=yomyomi-makeroom", "--quiet", "--collect", "-p", "MemoryMax=200M", "--"),
    *(f"{BASE}/venv/bin/python", "-I", f"{BASE}/makeroom.py"),
]
_watched = float("-inf")


def make_room():
    """While a language model is loaded, makeroom.py watches whether another program needs the graphics memory. To be
    called whenever a model may have been loaded; systemd refuses a second one."""
    global _watched
    if time.monotonic() - _watched > 30:
        _watched = time.monotonic()
        with contextlib.suppress(OSError):
            subprocess.Popen(WATCHER, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def updates():
    """How many updates the last check by yomyomi-update found."""
    try:
        with open(os.path.join(STATE, "updates.json"), encoding="utf-8") as f:
            return len(json.load(f)["updates"])
    except OSError, ValueError, KeyError:
        return 0


def direction(new=None):
    """The chosen direction of Japanese text, "v", "h" or None for automatic;
    `new` ("v", "h" or "auto") replaces it."""
    return remembered("direction", ("v", "h"), new)


def voice(new=None):
    return remembered("voice", ("female", "male"), new) or "female"


def furigana(new=None):
    return remembered("furigana", ("shown", "hidden"), new) or "shown"


def spelling(new=None):
    """Of words that the text has in kana: as in the text, or with the kanji that they could have."""
    return remembered("spelling", ("text", "kanji"), new) or "text"


def translation(new=None):
    return remembered("translation", ("shown", "hidden"), new) or "shown"


def size(new=None):
    """Of the text, as a factor."""
    return float(remembered("size", ("0.7", "0.8", "0.9", "1", "1.1", "1.25", "1.4", "1.6", "1.8"), new) or 1)


def model(lang, new=None):
    """The language model for this language, by its name in the settings."""
    return remembered(f"model-{lang}", LLM[lang], new) or next(iter(LLM[lang]))


def installed():
    """{language: names of the models for it that Ollama has}, None if it does not answer."""
    try:
        with contextlib.closing(http.client.HTTPConnection(urllib.parse.urlsplit(OLLAMA).netloc, timeout=5)) as ollama:
            ollama.request("GET", "/api/tags")
            there = {m["name"].lower() for m in json.load(ollama.getresponse())["models"]}
    except OSError, http.client.HTTPException, ValueError, KeyError:
        return None
    return {
        lang: [name for name, (full, _) in LLM[lang].items() if {full.lower(), f"{full.lower()}:latest"} & there]
        for lang in LANGUAGES
    }


def remembered(name, values, new=None):
    path = os.path.join(STATE, name)
    if new:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(new + "\n")
    try:
        with open(path, encoding="utf-8") as f:
            value = f.read().strip()
    except OSError:
        return None
    return value if value in values else None


def wake(lang=None):
    """Has Ollama load the language model, and for Japanese that for the readings, in the background, as that takes
    longer than reading the text. Returns the thread, or None if the language has to be known first."""
    languages = [lang] if lang else LANGUAGES
    wanted = {tuple(LLM[l][model(l)]) for l in languages}
    if len(wanted) > 1:
        return None
    contexts = {wanted.pop()[0]: CONTEXT}
    if "ja" in languages and READING_MODEL:
        contexts[READING_MODEL] = READING_CONTEXT

    make_room()

    def load(name):  # Ollama goes on loading only as long as somebody waits for it
        with contextlib.suppress(OSError, http.client.HTTPException):  # the window will tell what is wrong
            ollama = http.client.HTTPConnection(urllib.parse.urlsplit(OLLAMA).netloc, timeout=60)
            what = {"model": name, "keep_alive": LLM_KEEP_ALIVE, "options": {"num_ctx": contexts[name]}}
            ollama.request("POST", "/api/generate", json.dumps(what), {"Content-Type": "application/json"})
            ollama.getresponse().read()

    def load_all():
        others = [threading.Thread(target=load, args=(name,), daemon=True) for name in contexts]
        for t in others:
            t.start()
        for t in others:
            t.join()

    thread = threading.Thread(target=load_all, daemon=True)
    thread.start()
    return thread


def for_page(languages):
    """What page.html and strip.html have to know of these."""
    return [
        {"code": lang, **{k: getattr(KNOWN[lang], k) for k in ("name", "rtl", "spaced", "glosses")}}
        for lang in languages
    ]


def page(html):
    """The content of a window with the settings that it needs."""
    names = {lang: {key: entry["name"] for key, entry in keys.items()} for lang, keys in LOOKUP.items()}
    font = FONT.replace("\\", "").replace('"', "")
    return (
        html.replace("@LOOKUP@", json.dumps(names))
        .replace("@LANGUAGES@", json.dumps(for_page(LANGUAGES)))
        .replace("@FONT@", font)
    )


def look_up(lang, key, word):
    """Opens a word in the program for this key. Returns what went wrong, if anything."""
    entry = LOOKUP[lang][key]
    command = [part.replace("{word}", urllib.parse.quote(word) if "://" in part else word) for part in entry["run"]]
    environment = dict(os.environ)
    if environment.pop("YOMYOMI_X11", None):
        for name in "GDK_BACKEND", "GDK_GL":  # only strip.py needs them, in GNOME
            environment.pop(name, None)
    nothing = subprocess.DEVNULL
    try:
        subprocess.Popen(command, start_new_session=True, stdout=nothing, stderr=nothing, env=environment)
    except OSError as e:
        return f"{command[0]} does not start: {e.strerror}. ~/.config/yomyomi/settings.toml can name another dictionary"
    return None
