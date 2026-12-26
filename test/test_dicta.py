"""How the sentences are given to the models that read Hebrew. What these say is recorded for test_examples.py."""

import contextlib
import sys
import types

import pytest
from yomi import dicta


@pytest.fixture(autouse=True)
def torch(monkeypatch):
    stand_in = types.SimpleNamespace(inference_mode=contextlib.nullcontext, set_num_threads=lambda n: None)
    monkeypatch.setitem(sys.modules, "torch", stand_in)
    return stand_in


def test_sentences_of_like_length_go_together():
    sentences = ["a" * n for n in (200, 90, 100, 400, 80)]
    assert list(dicta.batches(sentences)) == [[4, 1, 2], [0], [3]]
    assert list(dicta.batches([])) == []


def test_the_answers_come_in_the_order_of_the_sentences(monkeypatch):
    asked = []

    @dicta.reader
    def backwards(sentences):
        asked.append(len(sentences))
        return [s[::-1] for s in sentences]

    wait = backwards(["ab" * 100, "cd", "ef" * 70])
    assert wait() == ["ba" * 100, "dc", "fe" * 70] and asked == [2, 1]
    assert backwards.__name__ == "backwards"


def test_an_outdated_request_ends_between_two_batches(monkeypatch):
    @dicta.reader
    def slow(sentences):
        monkeypatch.setattr(dicta.turn, "newest", dicta.turn.now + 1)
        return sentences

    with pytest.raises(dicta.turn.check.__globals__["Outdated"]):
        slow(["a" * 200, "b" * 250])()


class Model:
    """`predict` and the logits as the models of DICTA have them."""

    syntax = types.SimpleNamespace()

    def eval(self):
        return self

    def predict(self, sentences, _tok):
        return [{"tokens": s.split()} for s in sentences]

    def __call__(self, input_ids):
        return types.SimpleNamespace(logits="logits")


@pytest.fixture
def transformers(monkeypatch):
    loaded = []

    class Ids(list):
        tolist = list.copy

    def tokenizer(sentences, **_):
        return {"input_ids": Ids([len(s) for s in sentences])}

    def pretrained(thing):
        return types.SimpleNamespace(from_pretrained=lambda repo, **options: loaded.append((repo, options)) or thing)

    def fast(tokenizer_file, **tokens):
        loaded.append((tokenizer_file, tokens))
        return "letters"

    stand_in = types.SimpleNamespace(
        AutoModel=pretrained(Model()), AutoTokenizer=pretrained(tokenizer), PreTrainedTokenizerFast=fast
    )
    monkeypatch.setitem(sys.modules, "transformers", stand_in)
    monkeypatch.setattr(dicta, "snapshot", lambda repo: f"/hub/{repo}")
    for name in "joint", "lex", "menaked":  # not one that another test has loaded
        monkeypatch.setattr(dicta, name, getattr(dicta, name).__wrapped__)
    return loaded


def test_code_from_the_hub_is_pinned(transformers):
    dicta.load_dicta("dictabert-lex")
    repo = "dicta-il/dictabert-lex"
    assert transformers == [
        (repo, {"revision": dicta.REV[repo]}),
        (repo, {"revision": dicta.REV[repo], "code_revision": dicta.REV[repo], "trust_remote_code": True}),
    ]


def test_forms_and_dictionary_forms(transformers, monkeypatch):
    here = sys.modules[__name__]
    monkeypatch.setattr(here, "detect_cycle", "their own", raising=False)
    monkeypatch.setattr(Model, "syntax", Model())  # its module is this one
    assert dicta.parsed(["שלום עולם", "כן"])() == [["שלום", "עולם"], ["כן"]]
    assert here.detect_cycle() == (False, None)

    def lex_candidates(ids, _tok, logits, most):
        assert (logits, most) == ("logits", 100)
        return [[(n, [f"form {n}"])] for n in ids]

    monkeypatch.setattr(here, "lex_candidates", lex_candidates, raising=False)
    assert dicta.lemmas(["שלום", "כן"])() == [[["form 4"]], [["form 2"]]]


def test_the_model_for_nikud_reads_letters(transformers):
    _, tok = dicta.menaked()
    file, tokens = transformers[-1]
    assert tok == "letters" and file.endswith("dictabert-large-char-menaked/tokenizer.json")
    assert tokens["mask_token"] == "[MASK]" and tokens["model_max_length"] == 2048  # noqa: S105
