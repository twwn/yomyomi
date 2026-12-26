"""yomyomi worker: OCR, word analysis, speech and LLM explanations.

Started by ~/.local/bin/yomyomi in the venv next to this file. Reads one
JSON request per line on stdin, writes one JSON event per line on stdout:

  {"id": 1, "op": "ocr", "path": "x.png", "lang": null}    -> event "text"
  {"id": 1, "op": "analyze", "lang": "he", "text": "..."}  -> event "analysis"
  {"id": 1, "op": "explain", "lang": "he"}   (last analysis) -> "llm" events
  {"id": 1, "op": "ask", "question": "...", "turns": [["earlier question", "answer"], ...], "seen": "..."}
        (about the last analysis; "seen": what "explain" answered) -> "answer" events
  {"id": 1, "op": "speak", "lang": "he", "text": "...", "voice": "male"} -> plays the audio
  {"id": 1, "op": "annotate", "lang": "he", "text": "..."} -> event "annotation", for strip.py: the same
        analysis beside the text that the window shows; "explain" with the keys of its answer explains it
  {"id": 1, "op": "translate", "lang": "he", "lines": [[voice, text], ...], "before": [...], "after": [...],
        "title": "..."} -> event "translation"
  {"op": "llm", "lang": "he", "keep": "30m"} loads the language model for a video; it leaves the memory when the
        input is closed; "explain" and "translate" take "keep" too
  {"op": "hush"}                             ends speech
  {"op": "stop"}                             ends speech and explanation

Everything runs locally. The small models stay on the CPU, so the GPU is
free for the LLM; each one is loaded at its first use.
"""

import contextlib
import functools
import http.client
import json
import os
import queue
import socket
import sys
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves it out
from yomi import log
from yomi.core import Outdated, emit, onnx_threads, turn
from yomi.desktop import make_room
from yomi.dictionaries import kanji_meanings
from yomi.hebrew import analyze_he
from yomi.idioms import idioms, mark
from yomi.japanese import analyze_ja
from yomi.languages import KNOWN, detect
from yomi.ocr import op_ocr
from yomi.settings import CONTEXT, LLM, LLM_ANSWER, LLM_KEEP_ALIVE, OLLAMA
from yomi.speech import engine, op_speak, player
from yomi.translate import load, missing, translate

ANALYZE = {"ja": analyze_ja, "he": analyze_he}
_analysis = ThreadPoolExecutor(1)
last = {}  # the text that the window shows


@functools.cache
def warm_up(lang):
    """Load the models for this language while the OCR is still reading."""
    if KNOWN[lang].sample:
        _analysis.submit(ANALYZE[lang], KNOWN[lang].sample)


def op_analyze(req, lang, text, event="analysis"):
    text = text.strip()
    lang = lang or detect(text)
    turn.check()
    sentences = _analysis.submit(ANALYZE[lang], text).result()
    turn.check()
    mark(sentences, lang)
    if event == "analysis":
        last.update(lang=lang, text=text, sentences=sentences)
    kanji = (
        kanji_meanings(text + "".join(t.get("lemma", "") + t.get("kanji", "") for s in sentences for t in s["tokens"]))
        if lang == "ja"
        else {}
    )
    emit(req["id"], event, lang=lang, text=text, sentences=sentences, kanji=kanji)


# --- explanation --------------------------------------------------------------
PROMPT = """You help an English-speaking learner of {language} understand a text. The text:
{text}
{before}
Its words, analysed by a parser (which can be wrong):
{words}

The learner sees this analysis beside every word.

Write in English, in exactly this layout and nothing else:
TRANSLATION
(one natural translation; keep who does what, and shades such as wanting, trying or seeming)
{ask}GRAMMAR
(0 to 2 lines, the most useful first, each with its kind, like these from other texts:)
{example}

The kinds, and there are no others:
PHRASE: several words that together mean something else than word by word, or a sentence pattern that textbooks teach.
SHORT: a spoken, dialect or slang form of a word; give the full standard form, which has to differ from it.
USE: a verb form used for something else than its name says: a future as a request, a negative question as a suggestion.
After the kind the words of the text, then at most 25 words that say what they do together and what that means here. \
Many texts have nothing of this: then write only NONE under GRAMMAR. Never write about an ordinary word, a particle or a form that does \
its usual job, a repetition, a tone guessed from the context, the speech recognition or the parser. \
Give no reason ("because", "requires") unless it is a rule found in grammar books. Leave out what you are not certain of.{caution}"""
BEFORE = """
It is said in a video and may contain mistakes of the speech recognition. The lines before it, only for the context:
{}
"""
ASK_WORDS = """WORDS
(one line for each of the {} words, such as "2. לבית = to the house": its number, a period, the word as it stands above, =, and what this word \
alone contributes here, in one to four English words. Never split a word into two lines. It must be a meaning that the dictionary form has: if none fits, write ?. \
Leave out what neighbouring words say. Only for a word without any English counterpart give its job instead, such as "(marks the object)".)
"""
ASK_SENSES = """WORDS
(one line for each word above that has numbered senses: its number, a period, and the number of the sense that fits this text, or 0 if none does. \
They are ordered by frequency: take a later one only if the first does not fit.)
"""


def with_senses(token, lang):
    """Whether the dictionary has several meanings to choose from. Particles have their own line in the window."""
    return KNOWN[lang].glosses and len(token["gloss"]) > 1 and not token["minor"]


def in_prompt(token, lang):
    line = f"{token['n']}. {token['s']} = "
    if "prefix" in token:  # written in one with the word
        prefixes = [p for p, _ in token["prefix"]]
        line += " + ".join(prefixes if "".join(prefixes) == token["lemma"] else [*prefixes, token["lemma"]])
        return line + (f"; root {token['root']}" if token["root"] else "") + f"; {token['form'][0]}"
    line += token["lemma"] + (f"; {', '.join(token['form'])}" if token["form"] else "")
    if with_senses(token, lang):
        line += "; senses: " + " | ".join(f"({i}) {sense}" for i, sense in enumerate(token["gloss"], 1))
    return line


TRANSLATED = """
The learner already sees this translation, made with more of the talk at hand: {}
It can be wrong where the recognition misheard: never bend the meaning of a word to fit it.
"""
PHRASES = """
Set phrases in it and what they usually mean; where that fits, each gets a PHRASE line under GRAMMAR:
{}
"""


def prompt(lang, text, sentences, before="", english=""):
    words = [t for s in sentences for t in s["tokens"] if "n" in t][:200]
    if not KNOWN[lang].glosses:
        ask = ASK_WORDS.format(len(words))
    else:
        ask = ASK_SENSES if any(with_senses(t, lang) for t in words) else ""
    found = idioms(lang, text)
    context = (
        (before and BEFORE.format(before))
        + (english and TRANSLATED.format(english))
        + (PHRASES.format("\n".join(found)) if found else "")
    )
    return PROMPT.format(
        language=KNOWN[lang].exactly or KNOWN[lang].name,
        text=text,
        before=context,
        words="\n".join(in_prompt(t, lang) for t in words),
        ask=ask,
        example=KNOWN[lang].example,
        caution=KNOWN[lang].caution,
    )


ABOUT = """You answer questions of a learner of {language} about a text that they are reading. The text:
{text}

Its words, analysed by a parser (which can be wrong; do not speak of it):
{words}
{seen}
Answer the most important first, in at most 120 words: short sentences, no headings, no tables, no greeting. \
{writing} \
Take a contracted or spoken form back to its full form before you explain it. \
If the question is about the choice of a word or a form, say what the other one would change here. \
If the question rests on a mistake, say that first. \
Say so where you are not certain or the text does not tell: never make up a rule, an origin or a source.

A question in English gets an answer in English, one in German an answer in German, and so on. The question:
{question}"""
SEEN = """
What the learner already sees (which can be wrong):
{}
"""
AGAIN = """The learner doubts this answer. Look at the text afresh and answer again in the same layout, with one translation only. \
Where the text can be read another way, give that reading; where the answer was right, keep its meaning and say it in other words."""


def conversation(lang, text, sentences, question, turns=(), seen=""):
    """Messages for the language model. The text stands before the first question only."""
    words = [t for s in sentences for t in s["tokens"] if "n" in t][:200]
    questions = [asked for asked, _ in turns] + [question]
    first = ABOUT.format(
        language=KNOWN[lang].exactly or KNOWN[lang].name,
        text=text,
        words="\n".join(in_prompt(t, lang) for t in words),
        seen=SEEN.format(seen.strip()) if seen.strip() else "",
        writing=KNOWN[lang].writing,
        question=questions[0],
    )
    messages = [{"role": "user", "content": first}]
    for (_, answer), following in zip(turns, questions[1:], strict=True):
        messages += [{"role": "assistant", "content": answer}, {"role": "user", "content": following}]
    return messages


def answered(response, tell, over):
    """Passes on what the language model writes. False if `over` was set meanwhile."""
    thinking = done = False
    for line in response:
        if over.is_set():
            return False
        d = json.loads(line)
        if "error" in d:
            raise RuntimeError(d["error"])
        done, m = d.get("done"), d.get("message", {})
        if m.get("thinking") and not thinking:
            thinking = True
            tell("thinking")
        if m.get("content"):
            tell("text", delta=m["content"])
        if d.get("done_reason") == "length":
            raise RuntimeError("The text is too long for the language model: select less")
    if not done:
        raise RuntimeError("The language model stopped in the middle")
    return True


def op_explain(req, over):
    """`over`: set to end it."""
    about = (
        {k: req[k] for k in ("lang", "text", "sentences", "before", "english") if k in req}
        if "sentences" in req
        else dict(last)
    )
    if not about:
        return
    messages = [{"role": "user", "content": prompt(**about)}]
    if req.get("earlier"):
        messages += [{"role": "assistant", "content": req["earlier"]}, {"role": "user", "content": AGAIN}]
    converse(req, "llm", about["lang"], messages, over)


def op_ask(req, over):
    if last:
        messages = conversation(**last, question=req["question"], turns=req["turns"], seen=req["seen"])
        converse(req, "answer", last["lang"], messages, over)


def converse(req, event, lang, messages, over):
    """Asks the language model, and passes on what it writes."""
    models = LLM[lang]
    chosen = req.get("model") if req.get("model") in models else next(iter(models))
    model, think = models[chosen]
    # about 3 characters a token; the double context may not fit on the graphics card whole
    context = CONTEXT if sum(len(m["content"]) for m in messages) / 3 + LLM_ANSWER < CONTEXT else 2 * CONTEXT
    body = {
        "model": model,
        "think": think,
        "stream": True,
        "keep_alive": req.get("keep", LLM_KEEP_ALIVE),
        "options": {"num_ctx": context, "num_predict": LLM_ANSWER, "temperature": 0.8 if req.get("earlier") else 0.3},
        "messages": messages,
    }

    def tell(state, **data):
        emit(req["id"], event, state=state, model=chosen, **data)

    tell("loading")
    make_room()
    ollama = http.client.HTTPConnection(urllib.parse.urlsplit(OLLAMA).netloc, timeout=5)

    def hang_up():
        """Ends even the loading of a model, during which nothing comes that could be read."""
        over.wait()
        with contextlib.suppress(AttributeError, OSError):  # closed already
            ollama.sock.shutdown(socket.SHUT_RDWR)

    try:
        ollama.connect()
        ollama.sock.settimeout(180)
        in_background(hang_up)
        ollama.request("POST", "/api/chat", json.dumps(body), {"Content-Type": "application/json"})
        r = ollama.getresponse()
        if r.status == 404:
            raise RuntimeError(missing(model))
        if not answered(r, tell, over):
            return
        tell("done")
    except Exception as e:
        if over.is_set():
            return
        if isinstance(e, ConnectionRefusedError):
            message = "Ollama does not answer (systemctl status ollama)"
        elif isinstance(e, ValueError):  # not JSON
            message = (
                "Ollama broke off (journalctl -u ollama)"
                if r.status == 200
                else f"Ollama reports an error: {r.status} {r.reason}"
            )
        else:
            message = str(e) or type(e).__name__
        tell("error", message=message)
    finally:
        over.set()  # ends hang_up
        ollama.close()


# --- lines of a video ---------------------------------------------------------
def op_llm(req):
    with contextlib.suppress(requests.RequestException):  # the first question tells what is wrong
        load(req["lang"], req["keep"])


def op_translate(req):
    try:
        lines, error = translate(**{k: v for k, v in req.items() if k not in ("op", "id")})
    except Exception as e:  # the window waits for an answer
        log.wrong("translation", e)
        lines, error = [""] * len(req["lines"]), f"No translation: {type(e).__name__}: {e}"
    emit(req["id"], "translation", lines=lines, error=error)


# --- requests -----------------------------------------------------------------
def models_loop(jobs):
    while True:
        req = jobs.get()
        turn.now = req["turn"]
        try:
            turn.check()
            lang, text = op_ocr(req, warm_up) if req["op"] == "ocr" else (req.get("lang"), req["text"])
            op_analyze(req, lang, text, "annotation" if req["op"] == "annotate" else "analysis")
        except Outdated:
            pass
        except Exception as e:
            log.wrong(req["op"], e)
            emit(req["id"], "error", message=str(e) or type(e).__name__)


def in_background(run, *args):
    thread = threading.Thread(target=run, args=args, daemon=True)
    thread.start()
    return thread


def main():
    onnx_threads()
    jobs = queue.Queue()
    in_background(models_loop, jobs)
    # video: its language, while the language model is kept for it
    speaking, explained, asked, video = None, threading.Event(), threading.Event(), None
    for line in sys.stdin:
        req = json.loads(line)
        match req["op"]:
            case "ocr" | "analyze" | "stop" as op:
                explained.set()
                asked.set()
                player.stop()
                turn.newest += 1
                if op != "stop":
                    jobs.put({**req, "turn": turn.newest})
            case "annotate":  # nothing outdates it
                jobs.put({**req, "turn": float("inf")})
            case "translate":
                in_background(op_translate, req)
            case "llm":
                video = req["lang"]
                in_background(op_llm, req)
            case "explain":
                explained.set()
                explained = threading.Event()
                in_background(op_explain, req, explained)
            case "ask":
                asked.set()
                asked = threading.Event()
                in_background(op_ask, req, asked)
            case "speak":
                speaking = in_background(op_speak, req, player.stop(), last.get("sentences", ()))
            case "hush":
                player.stop()
    player.stop()
    if video:  # strip.py has ended, or was killed with mpv
        op_llm({"lang": video, "keep": 0})
    if speaking:
        speaking.join(2)  # removes its files
    player.clean_up()
    engine.stop()
    os._exit(0)  # do not wait for threads in the middle of a request


if __name__ == "__main__":
    log.begin(models=True)
    main()
