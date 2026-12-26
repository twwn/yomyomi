"""Which of several words that sound alike a word in kana is: かく as 書く, 欠く or 核.

himotoki takes the more frequent one. Here zenz, the language model of a Japanese input method, reads the sentence with
each of them in kanji and tells which it would rather write."""

import copy
import functools
import json
import re

import numpy as np

from .core import once, snapshot
from .dictionaries import Entry, himotoki_db, is_common, is_written_in_kana, jmdict, root_of, senses_of, tags
from .forms import kana_of, seq_of
from .log import wrong

REPO = "Miwa-Keita/zenz-v3.2-xsmall"
INPUT, OUTPUT, END = "\uee00", "\uee01", "</s>"
AFTER = 12  # characters behind the word that count
# In logarithms of likelihoods:
AHEAD, AHEAD_OF_KANA = 0.3, 1.5  # what another word needs before himotoki's, and before one usually written in kana
SELDOM_IN_KANA = 3  # how much less the spelling in kana speaks for a word that is usually written in kanji
RARE = 4
POTENTIAL = 1  # 帰る before 買える
# Only nouns, pronouns, verbs, adjectives and adverbs, by the first kind that JMdict has: not かな as 仮名, より as 依る
CONTENT = re.compile("n$|n-(adv|t)|pn|v|adj-(i|na|no|ix)$|adv")
FIXED = Entry.DO, Entry.GOOD, Entry.LEAVE_ALONE
# rather 出る, 持って, 勝つ, 待って
DOUBTFUL = {Entry.IS: "で[るたて]", Entry.HAVING: "もって", Entry.BESIDES: "かつ", Entry.TO_DO_ALL: "ま"}
NEVER = Entry.ENTER, Entry.GOOD  # 入る is いる only in 気に入る and the like
_katakana = {c: c + 0x60 for c in range(ord("ぁ"), ord("ゖ") + 1)}


def weights(path):
    """(name, array) of a safetensors file in bfloat16, the upper half of float32, which numpy does not know."""
    with open(path, "rb") as f:
        tensors = json.loads(f.read(int.from_bytes(f.read(8), "little")))
        data = f.read()
    for name, about in tensors.items():
        if name != "__metadata__":
            half = np.frombuffer(data[slice(*about["data_offsets"])], "<u2").astype("<u4")
            yield name, (half << 16).view(np.float32).reshape(about["shape"])


class Zenz:
    """A GPT-2 small enough for numpy: PyTorch alone would take longer to load than all of Japanese."""

    def __init__(self, folder):
        from tokenizers import ByteLevelBPETokenizer

        w = {k.removeprefix("transformer."): v for k, v in weights(f"{folder}/model.safetensors")}
        self.tokenizer = ByteLevelBPETokenizer(f"{folder}/vocab.json", f"{folder}/merges.txt")
        self.end = self.tokenizer.token_to_id(END)
        self.letters, self.places = w["wte.weight"], w["wpe.weight"]
        self.last = w["ln_f.weight"], w["ln_f.bias"]
        parts = "ln_1", "attn.c_attn", "attn.c_proj", "ln_2", "mlp.c_fc", "mlp.c_proj"
        self.layers = []
        while f"h.{len(self.layers)}.ln_1.weight" in w:
            at = f"h.{len(self.layers)}."
            self.layers.append([(w[f"{at}{p}.weight"], w[f"{at}{p}.bias"]) for p in parts])
        self.heads = self.letters.shape[1] // 64

    def encode(self, text):
        return self.tokenizer.encode(text).ids

    def run(self, ids, before=None):
        """Logarithms of what follows each of the ids (texts, length), and the memory for going on."""
        texts, length = ids.shape
        start = before[0][0].shape[2] if before else 0
        x = self.letters[ids] + self.places[start : start + length]
        hidden = np.triu(np.full((length, start + length), -np.inf, np.float32), start + 1)
        memory = []
        for i, (norm1, attention, joined, norm2, wide, narrow) in enumerate(self.layers):
            parts = np.split(linear(norm(x, norm1), attention), 3, axis=-1)
            q, k, v = (p.reshape(texts, length, self.heads, 64).transpose(0, 2, 1, 3) for p in parts)
            if before:
                k, v = (
                    np.concatenate([np.broadcast_to(old, (texts, *old.shape[1:])), new], axis=2)
                    for old, new in zip(before[i], (k, v), strict=True)
                )
            memory.append((k, v))
            seen = softmax(q @ k.transpose(0, 1, 3, 2) / 8 + hidden) @ v
            x = x + linear(seen.transpose(0, 2, 1, 3).reshape(texts, length, -1), joined)
            x = x + linear(gelu(linear(norm(x, norm2), wide)), narrow)
        return np.log(softmax(norm(x, self.last) @ self.letters.T) + 1e-30), memory


def norm(x, weights):
    x = x - x.mean(-1, keepdims=True)
    return x / np.sqrt((x * x).mean(-1, keepdims=True) + 1e-5) * weights[0] + weights[1]


def linear(x, weights):
    return x @ weights[0] + weights[1]


def gelu(x):
    return 0.5 * x * (1 + np.tanh(np.sqrt(2 / np.pi).astype(np.float32) * (x + 0.044715 * x * x * x)))


def softmax(x):
    x = np.exp(x - x.max(-1, keepdims=True))
    return x / x.sum(-1, keepdims=True)


@once
def zenz():
    try:
        return Zenz(snapshot(REPO))
    except (RuntimeError, OSError) as e:  # an update has not fetched it yet
        wrong("homophones", e)
        return None


class Sentence:
    """The sentence as it is written, with its reading in front."""

    def __init__(self, text, kana):
        self.model, self.text = zenz(), text
        ids, self.starts = self.model.encode(INPUT + kana.translate(_katakana) + OUTPUT), []
        for c in text:
            self.starts.append(len(ids))
            ids += self.model.encode(c)
        self.fits = len(ids) + 100 < len(self.model.places)
        if self.fits:
            self.logs, self.memory = self.model.run(np.array([ids]))

    def likelihoods(self, a, b, spellings):
        """Of each spelling at a:b, with what follows."""
        if not self.fits:
            return [0] * len(spellings)
        after = self.text[b : b + AFTER]
        rest = [t for c in after for t in self.model.encode(c)] + ([] if self.text[b + AFTER :] else [self.model.end])
        texts = [[t for c in s for t in self.model.encode(c)] + rest for s in spellings]
        at = self.starts[a]
        ids = np.zeros((len(texts), max(map(len, texts))), int)
        for row, t in zip(ids, texts, strict=True):
            row[: len(t)] = t
        logs, _ = self.model.run(ids, [(k[:, :, :at], v[:, :, :at]) for k, v in self.memory])
        return [
            float(self.logs[0, at - 1, t[0]] + logs[i, np.arange(len(t) - 1), t[1:]].sum()) for i, t in enumerate(texts)
        ]


@functools.lru_cache(5000)
def alike(text):
    """himotoki's words for all of this text: also inflected ones, and 待ってる as well as 舞ってる."""
    from himotoki.output.word_info import word_info_from_segment
    from himotoki.scoring import gen_score
    from himotoki.segment import join_substring_words_impl

    found = []
    for a, b, segments in join_substring_words_impl(himotoki_db(), text)[0]:
        if (a, b) == (0, len(text)):
            for s in segments:
                gen_score(himotoki_db(), s, final=False, kanji_break=None)
                found.append(word_info_from_segment(himotoki_db(), s))
    return found


def first_part(w):
    """The part that has the meaning: 待って of 待ってる."""
    while w.components:
        w = w.components[0]
    return w


def entry_of(part):
    seq = seq_of(part)
    return seq if senses_of(seq) else root_of(seq) or seq


@functools.lru_cache(5000)
def in_kanji(seq):
    return [k for (k,) in jmdict("SELECT text FROM kanji_text WHERE seq = :value ORDER BY ord", seq)][:2]


class Reading:
    """One of the words that a text can be."""

    def __init__(self, word, text):
        self.word, part = word, first_part(word)
        self.entry = entry_of(part)
        self.verb = root_of(seq_of(part)) or self.entry  # 聞く for 聞き, an entry of its own
        self.kind = kind(word)
        same = next((i for i, (a, b) in enumerate(zip(part.text, text, strict=False)) if a != b), len(part.text))
        # くって, くっちゃ: 食っちゃ
        self.kanji = [k[: len(k) - len(part.text) + same] + text[same:] for k in in_kanji(seq_of(part))]
        self.usually_kana = not self.kanji or is_written_in_kana(self.entry)
        self.doubt = RARE * (not (is_common(self.entry) or is_common(self.verb))) + POTENTIAL * (
            self.kind == "Potential"
        )

    def likelihood(self, found, text):
        kanji = max((found[k] for k in self.kanji), default=-20)
        kana = found[text] - SELDOM_IN_KANA * (not self.usually_kana)
        return max(kana, kanji) + kanji / 10 - self.doubt  # / 10: decides between equal ones


def has_content(entry):
    return entry not in FIXED and bool(CONTENT.match((tags(senses_of(entry)) or [""])[0]))


def kind(w):
    """Conjunctive, Past, …"""
    from himotoki.output.conjugation_display import _get_conjugation_display

    return next((t.split("─ ")[1].split()[0] for t in _get_conjugation_display(himotoki_db(), w) if "└─ " in t), "")


@functools.lru_cache(5000)
def readings(text):
    return [r for r in (Reading(w, text) for w in alike(text)) if has_content(r.entry)]


def choices(w):
    """(text, its readings, the present one first)"""
    if not re.fullmatch("[ぁ-ゖー]{2,}", w.text) or not w.seq:
        return w.text, []
    if hasattr(w, "meant"):
        slang = w.meant[1] and w.meant[1][0].startswith(w.text)  # "なげえ, for ながい"
        return rebuilt(w) if all(w.meant) and w.meant[0] not in FIXED and not slang else (w.text, [])
    own = Reading(w, w.text)
    others = [r for r in readings(w.text) if r.entry not in (own.entry, *NEVER)]
    if own.entry == Entry.GOOD and w.text.startswith("いく"):  # no form of いい, as himotoki has it
        return w.text, others
    doubtful = own.verb in DOUBTFUL and re.match(DOUBTFUL[own.verb], w.text)
    return w.text, [own, *others] if doubtful or has_content(own.entry) else []


def rebuilt(w):
    """For a word that recut has put together: its longest beginning that is a form of its verb, and the readings of that."""
    for end in range(len(w.text), 1, -1):
        text = w.text[:end]
        found = [Reading(r, text) for r in alike(text)]
        if own := next((r for r in found if w.meant[0] in (r.entry, r.verb)), None):
            others = [
                r
                for r in found
                if r.verb != own.verb
                and r.entry not in NEVER
                and has_content(r.entry)
                and r.kind
                and (r.kind == own.kind or not own.kind or set(r.kanji) & set(own.kanji))
            ]
            return w.text[:end], [own, *others]
    return w.text, []


def likeliest(readings, text, a, sentence):
    ways = list(dict.fromkeys([text, *(k for r in readings for k in r.kanji)]))
    found = dict(zip(ways, sentence.likelihoods(a, a + len(text), ways), strict=True))
    own, best = readings[0], max(readings, key=lambda r: r.likelihood(found, text))
    ahead = best.likelihood(found, text) - own.likelihood(found, text)
    return best if ahead > (AHEAD_OF_KANA if own.usually_kana and own.doubt < RARE else AHEAD) else own


def settled(words, sentence):
    """The words, with others for those in hiragana where they fit the sentence better."""
    reading, end, places = "", 0, []
    for w in words:
        a = sentence.find(w.text, end)
        reading += sentence[end:a] + (kana_of(w) or w.text).replace(" ", "")
        end = a + len(w.text)
        places.append(a)
    whole = None
    for i, (w, a) in enumerate(zip(words, places, strict=True)):
        text, found = choices(w)
        if len(found) < 2 or not zenz():
            continue
        whole = whole or Sentence(sentence, reading + sentence[end:])
        best = likeliest(found, text, a, whole)
        if best.word is w or (best is found[0] and hasattr(w, "meant")):
            continue
        words[i] = best.word
        if hasattr(w, "meant"):  # its form in words stays
            words[i] = copy.copy(w)
            words[i].seq, words[i].meant = best.verb, (best.verb, w.meant[1])
    return words
