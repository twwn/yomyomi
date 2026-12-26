"""Lines of a video into English, by the language model. For worker.py and prepare.py."""

import re

import requests

from .core import Outdated
from .desktop import make_room
from .idioms import idioms
from .languages import KNOWN
from .settings import CONTEXT, LLM, LLM_KEEP_ALIVE, MADE, OLLAMA

ASK = """These are lines of a video in {language}, written down by a speech recognition that can mishear. \
The letter before a line stands for the voice, ? for an uncertain one.{title}
{before}
Translate these lines into natural spoken English:
{lines}
{after}{names}{phrases}
Answer with one line for each of the {count} lines, beginning with its number and a period, without the letter of the voice. \
Keep who does what to whom. Where a line is only a part of a sentence, translate only that part. Add nothing. \
Where a word or a name makes no sense, write … in its place: no guess and no brackets."""
PHRASES = """
Set phrases in these lines and what they usually mean; use this where it fits:
{}
"""
NAMES = """
Names of people and places in these lines: {}. Write them as names, never what they mean as words.
"""


def told(lines):
    return [f"{'?' if voice is None else chr(65 + voice)}: {text}" for voice, text in lines]


def around(where, lines):
    return "\n".join([f"\nThe lines {where}, only for the context:", *told(lines), ""]) if lines else ""


def load(lang, keep, wait=60):
    """The model into the graphics memory, or with `keep` 0 out of it."""
    model, _ = next(iter(LLM[lang].values()))
    if keep:
        make_room()
    requests.post(
        f"{OLLAMA}/api/generate",
        timeout=wait,
        json={"model": model, "keep_alive": keep, "options": {"num_ctx": CONTEXT}},
    )


def missing(model):
    return f"Ollama does not have {model}: run " + (
        "yomyomi-update --join" if model in MADE else f"ollama pull {model}"
    )


def names(lang, lines):
    if lang != "he":
        return ""
    from .hebrew import names_in  # prepare.py needs it only here

    try:
        found = names_in(lines)
    except Outdated:
        return ""
    return NAMES.format(", ".join(found)) if found else ""


def translate(lang, lines, before=(), after=(), title="", keep=LLM_KEEP_ALIVE, wait=120):
    """English for each of `lines`, [(voice, text), ...], "" where none came; and what went wrong, or None."""
    model, _ = next(iter(LLM[lang].values()))  # the fast one: the video does not wait
    found = dict.fromkeys(phrase for _, text in lines for phrase in idioms(lang, text))
    ask = ASK.format(
        language=KNOWN[lang].exactly or KNOWN[lang].name,
        count=len(lines),
        before=around("before", before),
        after=around("after", after),
        names=names(lang, [text for _, text in lines]),
        phrases=PHRASES.format("\n".join(found)) if found else "",
        title=f" The title of the video, which may help with names: {title}" if title else "",
        lines="\n".join(f"{i}. {x}" for i, x in enumerate(told(lines), 1)),
    )
    answer, error = {}, None
    make_room()
    try:
        r = requests.post(
            f"{OLLAMA}/api/chat",
            timeout=wait,
            json={
                "model": model,
                "think": False,
                "stream": False,
                "keep_alive": keep,
                "options": {"num_ctx": CONTEXT, "num_predict": 1500, "temperature": 0.2},
                "messages": [{"role": "user", "content": ask}],
            },
        )
        if r.status_code == 404:
            return [""] * len(lines), missing(model)
        r.raise_for_status()
        for number, text in re.findall(
            r"^[ \t]*(\d+)[.)][ \t]*(?:[A-H?]:[ \t]*)?(\S.*?)[ \t]*$", r.json()["message"]["content"], re.MULTILINE
        ):
            answer.setdefault(int(number), re.sub(r"\[[^\]]*\]", "…", text.replace("**", "")))  # no "[unclear]"
    except requests.Timeout:
        error = f"The language model took longer than {wait} s: docs/settings.md, Language model, says how to use a smaller one"
    except requests.ConnectionError:
        error = "Ollama does not answer (systemctl status ollama)"
    except (requests.RequestException, KeyError, ValueError) as e:
        error = f"No translation: {e}"
    return [answer.get(i, "") for i in range(1, len(lines) + 1)], error
