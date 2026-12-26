"""How a small language model reads a sentence: 朝の市場 as いちば, 株式市場 as しじょう.

himotoki takes the more frequent reading of such a word, and Mecari looks only at its neighbours. The model answers with
the whole sentence in kana, which is laid along the words. JMdict has to know what comes out for a word: japanese.py."""

import http.client
import json
import re
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from .core import KANJI
from .log import wrong
from .settings import LLM_KEEP_ALIVE, OLLAMA, READING_CONTEXT, READING_MODEL

LONGEST = 200  # characters; a longer sentence is read without the model
TIMEOUT = 8  # seconds, for loading it as well
MISREAD, LEFT_OUT = 1.2, 1  # costs of a letter that is another one, and of one that only one side has
# Ollama's server keeps up to 8 GB of what it was asked in memory, 40 MB for each sentence. Only loading it again, for
# which it needs 2.5 s, frees that: after so many sentences, or already after fewer if nothing is asked for PAUSE seconds
FULL, HALF_FULL, PAUSE = 40, 15, 10
_LETTERS = {c: c + 0x60 for c in range(ord("ぁ"), ord("ゖ") + 1)} | str.maketrans("をヲぢヂづヅ", "オオジジズズ")
_heard, _asked = {}, 0


def request(**what):
    """What Ollama answers, None if it does not."""
    what = {"model": READING_MODEL, "stream": False, "keep_alive": LLM_KEEP_ALIVE, **what}
    what["options"] = {"num_ctx": READING_CONTEXT, **what.get("options", {})}
    ollama = http.client.HTTPConnection(urllib.parse.urlsplit(OLLAMA).netloc, timeout=TIMEOUT)
    try:
        ollama.request("POST", "/api/generate", json.dumps(what), {"Content-Type": "application/json"})
        answer = json.loads(ollama.getresponse().read())
        if "response" not in answer:
            raise ValueError(answer.get("error"))
        return answer["response"]
    except (OSError, http.client.HTTPException, ValueError) as e:
        wrong("readings", e)
        return None
    finally:
        ollama.close()


def forget():
    """Has Ollama unload the model with all that it keeps."""
    global _asked
    _asked = 0
    request(keep_alive=0)


def ask(sentence):
    """The sentence in kana, None without an answer."""
    global _asked
    if sentence in _heard:
        return _heard[sentence]
    if _asked >= FULL:
        forget()
    _asked += 1
    kana = request(
        prompt=f"{sentence}<sep>",
        raw=True,
        options={"temperature": 0, "num_predict": 3 * LONGEST, "stop": ["<|im_end|>"]},
    )
    if kana is not None:
        if len(_heard) > 1000:
            _heard.clear()
        _heard[sentence] = kana
    return kana


class Ahead:
    """Asks for all sentences of a text while the first ones are analysed. After one failure it gives up."""

    pool = ThreadPoolExecutor(1)  # for all texts, one question at a time
    pause: threading.Timer | None = None

    def __init__(self, sentences):
        if Ahead.pause:
            Ahead.pause.cancel()
        self.works, self.over = bool(READING_MODEL), False
        self.answers = [self.pool.submit(self.one, s) for s in sentences]

    def one(self, sentence):
        if not self.works or self.over or len(sentence) > LONGEST or not re.search(f"[{KANJI}]", sentence):
            return None
        kana = ask(sentence)
        self.works = kana is not None
        return kana

    def __getitem__(self, n):
        return self.answers[n].result()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        """After the text, or when it is not wanted any more."""
        self.over = True
        Ahead.pause = pause = threading.Timer(PAUSE, self.pool.submit, [self.ready_again])
        pause.daemon = True
        pause.start()

    @staticmethod
    def ready_again():
        if _asked >= HALF_FULL:
            forget()
            request()  # loads it


def letters(kana):
    """Kana for comparing: unlike Mecari, the model writes long vowels as the dictionary does."""
    return kana.replace(" ", "").translate(_LETTERS)


def lay(words, whole):
    """The parts of `whole`, the sentence in kana, that can belong to each of the words, given as they were read so far.
    Letters that fit neither a word nor its neighbour can be of both: the longest part comes first."""
    ours = "".join(words)
    costs = [[LEFT_OUT * k for k in range(len(whole) + 1)]]
    for i, a in enumerate(ours, 1):
        above, row = costs[-1], [LEFT_OUT * i]
        for j, b in enumerate(whole, 1):
            row.append(min(above[j - 1] + (a != b) * MISREAD, above[j] + LEFT_OUT, row[-1] + LEFT_OUT))
        costs.append(row)
    i, j = len(ours), len(whole)
    first, last = [0] * (i + 1), [0] * i + [j]  # letters of `whole` before each of ours, at least and at most
    while i or j:  # back along the cheapest way
        first[i] = j
        if i and j and costs[i][j] == costs[i - 1][j - 1] + (ours[i - 1] != whole[j - 1]) * MISREAD:
            i, j = i - 1, j - 1
        elif i and costs[i][j] == costs[i - 1][j] + LEFT_OUT:
            i -= 1
        else:
            j -= 1
            continue
        last[i] = j
    first[0] = 0
    parts, end = [], 0
    for word in words:
        start, end = end, end + len(word)
        ways = [whole[a:b] for a in (first[start], last[start]) for b in (last[end], first[end]) if a <= b]
        parts.append(sorted(dict.fromkeys(ways), key=len, reverse=True))
    return parts


def meant(words, whole):
    """What the model can mean for each word, in the form of letters()."""
    return lay([letters(w) for w in words], letters(whole)) if whole else [()] * len(words)
