"""The presets of yomyomi. Values in ~/.config/yomyomi/settings.toml take their place: docs/settings.md lists them.

The names there are the same in small letters. Only the standard library is used here, as the windows (the system's
Python), the worker (the venv) and yomyomi-update all read this file.
"""

import os
import re
import sys
import tomllib

LANGUAGES = ["ja", "he"]  # one alone needs less disk space; the first one is taken where neither is likelier
FONT = "Noto Sans"  # for everything in Latin letters

GEMMA = "gemma4:12b-it-qat-drafted"
READING_MODEL = "jasmine-yomi:0.8b"  # tells which reading of a Japanese word the sentence wants; "" does without
MADE = {  # models that yomyomi-update --join makes of a file from Hugging Face, with or without a model of Ollama's
    # the same answers 2.5 times as fast: Google's small model writes ahead, the large one checks
    GEMMA: ("gemma4:12b-it-qat", "unsloth/gemma-4-12B-it-qat-GGUF", "mtp-gemma-4-12B-it.gguf"),
    READING_MODEL: (None, "pakutoma/jasmine-yomi-0.8b-GGUF", "jasmine-yomi-0.8b-Q8_0.gguf"),
}
LLM = {  # for each language that there is: Ollama model, thinking on or off; the first is preset, m in the window takes the next
    "ja": {"Gemma": (GEMMA, False)},
    # about ten times slower
    "he": {"Gemma": (GEMMA, False), "DictaLM": ("dicta-il/DictaLM-3.0-24B-Thinking:iq4_xs", True)},
}
# What a click on a word starts, by language and by the key held; "kanji" is for the single kanji beside a word.
# {word} is replaced by the word. Two dictionaries for one language need groups in GoldenDict: see docs/settings.md
LOOKUP = {lang: {"click": {"name": "GoldenDict", "run": ["goldendict", "-s", "{word}"]}} for lang in LLM}
LLM_KEEP_ALIVE = "5m"
CONTEXT = 8192  # tokens; the same everywhere, as Ollama loads the model again for another size
READING_CONTEXT = 1024  # a sentence and its reading
LLM_ANSWER = 4000  # tokens at most, with the thinking
OLLAMA = "http://127.0.0.1:11434"

VOICEVOX = "http://127.0.0.1:50021"
VOICEVOX_VOICES = {"female": 30, "male": 11}  # No.7 as announcer, Kurono Takehiro; list: curl 127.0.0.1:50021/speakers
HEBREW_VOICES = {  # repository of a Piper voice, its files, length of the sounds (more = slower; Michael speaks faster than Noa)
    "female": ("thewh1teagle/piper-he-noa", "he_IL-noa-medium.onnx", "he_IL-noa-medium.onnx.json", 1.08),
    "male": ("Phonikud/phonikud-tts-checkpoints", "michael.onnx", "model.config.json", 1.26),
}
HEBREW_NOISE = 0.4  # variation of the sound; Piper's usual 0.667 is less clear
HEBREW_SYLLABLE = 165  # ms; words whose syllables are shorter than this are slowed down towards it
HEBREW_GAP = 45, 90  # ms, shortest and longest gap between words inside a phrase
HEBREW_PAUSE = 250, 380  # ms, at a comma, and after a sentence
LOUDNESS = -20  # dB, of all voices


def fast_cores():
    """The physical cores, only the fast ones where a processor has two kinds."""

    def numbers(text):  # "0-3,8"
        parts = [p.split("-") for p in text.strip().split(",") if p]
        return {n for p in parts for n in range(int(p[0]), int(p[-1]) + 1)}

    cores = set()
    try:
        allowed = os.sched_getaffinity(0)
        if os.path.exists("/sys/devices/cpu_core/cpus"):
            with open("/sys/devices/cpu_core/cpus", encoding="utf-8") as f:
                allowed = allowed & numbers(f.read()) or allowed
        for n in allowed:
            with open(f"/sys/devices/system/cpu/cpu{n}/topology/thread_siblings_list", encoding="utf-8") as f:
                cores.add(f.read())
    except OSError, ValueError:
        return max(1, (os.process_cpu_count() or 2) // 2)
    return max(1, len(cores))


THREADS = min(8, fast_cores())  # for each model on the CPU; more than 8 gain nothing
SPEECH_ON = "auto"  # the speech recognition: "auto" takes a graphics card with 6 GB or more, "processor" leaves the card to the language model
DEBUG = False  # whether logs may hold what is read, heard and asked: log.py

FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "yomyomi", "settings.toml")
# their files are in versions.json
PRESETS = {
    name: value
    for name, value in list(globals().items())
    if name.isupper() and name not in ("FILE", "GEMMA", "MADE", "READING_CONTEXT", "HEBREW_VOICES")
}


def text(value):
    return isinstance(value, str)


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def positive(value):
    return number(value) and value > 0


def whole(value):
    return positive(value) and isinstance(value, int)


def address(value):
    return text(value) and re.fullmatch(r"http://[^/\s]+", value) is not None


def row(*kinds):
    return lambda value: (
        isinstance(value, (list, tuple))
        and len(value) == len(kinds)
        and all(fits(v) for fits, v in zip(kinds, value, strict=True))
    )


def table(keys, fits):
    """`keys`: the ones allowed, None for any."""
    return lambda value: (
        isinstance(value, dict)
        and bool(value)
        and all((keys is None or k in keys) and fits(v) for k, v in value.items())
    )


def dictionary(value):
    return (
        isinstance(value, dict)
        and set(value) == {"name", "run"}
        and text(value["name"])
        and isinstance(value["run"], list)
        and bool(value["run"])
        and all(map(text, value["run"]))
    )


# The settings that are not simply a number or a text: how they have to look, and in words
SHAPES = {
    "LANGUAGES": (
        lambda v: isinstance(v, list) and bool(v) and all(x in LLM for x in v),
        "a list of one or more of these: " + ", ".join(f'"{lang}"' for lang in LLM),
    ),
    "LOOKUP": (
        table(LLM, table(("click", "shift", "ctrl", "kanji"), dictionary)),
        '[lookup.ja], or another language, with lines such as click = {name = "GoldenDict", run = ["goldendict", "-s", "{word}"]}',
    ),
    "LLM": (
        table(LLM, table(None, row(text, lambda v: isinstance(v, bool)))),
        '[llm.ja], or another language, with lines such as Name = ["model:tag", false]',
    ),
    "OLLAMA": (address, 'an address such as "http://127.0.0.1:11434"'),
    "VOICEVOX": (address, 'an address such as "http://127.0.0.1:50021"'),
    "VOICEVOX_VOICES": (
        table(("female", "male"), lambda v: number(v) and v >= 0 and float(v).is_integer()),
        "female and male with the number of a voice",
    ),
    "HEBREW_GAP": (row(positive, positive), "two numbers above 0"),
    "HEBREW_PAUSE": (row(positive, positive), "two numbers above 0"),
    "HEBREW_SYLLABLE": (positive, "a number above 0"),
    "HEBREW_NOISE": (lambda v: number(v) and v >= 0, "a number, 0 or more"),
    "CONTEXT": (whole, "a whole number above 0"),
    "LLM_ANSWER": (whole, "a whole number above 0"),
    "THREADS": (whole, "a whole number above 0"),
    "DEBUG": (lambda v: isinstance(v, bool), "true or false"),
    "SPEECH_ON": (lambda v: v in ("auto", "processor"), '"auto" or "processor"'),
}


def own(path, presets):
    """The values in the user's file that take the place of presets. A wrong one is told and left out."""

    def wrong(what):
        print(f"{path}: {what}", file=sys.stderr)

    try:
        with open(path, "rb") as f:
            values = tomllib.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:  # ValueError: not TOML, or not UTF-8
        wrong(f"not used: {e}")
        return {}
    taken = {}
    for key, value in values.items():
        name = key.upper()
        if key != key.lower() or name not in presets:
            wrong(f"there is no setting {key}")
            continue
        fits, words = SHAPES.get(name) or ((text, "a text") if text(presets[name]) else (number, "a number"))
        if not fits(value):
            wrong(f"{key} has to be {words}")
            continue
        taken[name] = {**presets[name], **value} if isinstance(value, dict) else value
        if name == "LOOKUP":  # without a key at least one
            taken[name] = {lang: {**presets[name][lang], **keys} for lang, keys in taken[name].items()}
    return taken


globals().update(own(FILE, PRESETS))
