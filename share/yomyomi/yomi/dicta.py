"""The models that read Hebrew sentences: dictabert-joint (forms and syntax), dictabert-lex
(dictionary forms), menaked (nikud) and phonikud (stress)."""

import functools
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from .core import REV, once, snapshot, turn
from .nikud import vowels
from .pronounce import for_phonikud, mended_nikud, spoken_nikud
from .settings import THREADS

_loading = threading.RLock()  # transformers cannot do it in several threads


def load_dicta(name):
    with _loading:
        import torch
        from transformers import AutoModel, AutoTokenizer

        torch.set_num_threads(THREADS)
        repo = f"dicta-il/{name}"
        tok = AutoTokenizer.from_pretrained(repo, revision=REV[repo])
        model = AutoModel.from_pretrained(repo, revision=REV[repo], code_revision=REV[repo], trust_remote_code=True)
        return model.eval(), tok


@once
def joint():
    model, tok = load_dicta("dictabert-joint")
    # It looks for cycles in the syntax tree only where a sentence is padded, and can fail
    # there: without this the result would depend on the other sentences.
    sys.modules[type(model.syntax).__module__].detect_cycle = lambda *_: (False, None)  # type: ignore[attr-defined]
    return model, tok


@once
def lex():
    return load_dicta("dictabert-lex")


@once
def menaked():
    with _loading:
        # AutoTokenizer (transformers 5) splits into words here, although the
        # model reads single letters; tokenizer.json has it right.
        from transformers import PreTrainedTokenizerFast

        model, _ = load_dicta("dictabert-large-char-menaked")
        tok = PreTrainedTokenizerFast(
            tokenizer_file=snapshot("dicta-il/dictabert-large-char-menaked") + "/tokenizer.json",
            **{f"{name}_token": f"[{name.upper()}]" for name in ("pad", "unk", "cls", "sep", "mask")},
            model_max_length=2048,
        )
        return model, tok


ROOM = 300  # characters that a model reads in one go: more is slower again


def batches(sentences):
    """Their numbers, those of like length together."""
    batch = []
    for i in sorted(range(len(sentences)), key=lambda i: len(sentences[i])):
        if batch and len(sentences[i]) * (len(batch) + 1) > ROOM:
            yield batch
            batch = []
        batch.append(i)
    if batch:
        yield batch


def reader(read):
    """A model with a thread of its own, so that all of them read at the same time.
    Called with sentences it returns a function that waits for what it says of each."""
    thread = ThreadPoolExecutor(1)

    def in_batches(sentences):
        import torch

        out = {}
        with torch.inference_mode():
            for batch in batches(sentences):
                turn.check()
                out.update(zip(batch, read([sentences[i] for i in batch]), strict=True))
        return [out[i] for i in range(len(sentences))]

    return functools.wraps(read)(lambda sentences: thread.submit(in_batches, sentences).result)


@reader
def parsed(sentences):
    """Their tokens with segments, grammar and syntax."""
    model, tok = joint()
    return [said["tokens"] for said in model.predict(sentences, tok)]


@reader
def lemmas(sentences):
    """The likeliest dictionary forms of each token."""
    model, tok = lex()
    enc = tok(sentences, truncation=True, padding=True, return_tensors="pt")
    ranked = sys.modules[type(model).__module__].lex_candidates(
        enc["input_ids"].tolist(), tok, model(**enc).logits, 100
    )
    return [[forms for _, forms in words] for words in ranked]


@reader
def with_nikud(sentences):
    model, tok = menaked()
    return [mended_nikud(marked) for marked in model.predict(sentences, tok, mark_matres_lectionis="|")]


@reader
def with_stress(sentences):
    """The nikud that they are spoken with."""
    return [spoken_nikud(for_phonikud(sentence)) for sentence in sentences]


@functools.lru_cache(5000)
def usual_nikud(word):
    """How the nikud model reads a word on its own: its commonest sense."""
    return vowels(with_nikud([word])()[0])
