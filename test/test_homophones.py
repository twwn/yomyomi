"""The small language model without its weights: reading the file, going on from a memory, and what does without it."""

import json
import sys
import types

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("himotoki")
from yomi import homophones


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """A model with one head, two layers and an alphabet of 90 letters."""
    random, size = np.random.default_rng(1), 64
    shapes = {"wte.weight": (90, size), "wpe.weight": (150, size), "ln_f.weight": (size,), "ln_f.bias": (size,)}
    for n in range(2):
        for part, wide in ("ln_1", 0), ("attn.c_attn", 3), ("attn.c_proj", 1), ("ln_2", 0), ("mlp.c_fc", 4):
            shapes[f"h.{n}.{part}.weight"] = (size, size * wide) if wide else (size,)
            shapes[f"h.{n}.{part}.bias"] = (size * (wide or 1),)
        shapes |= {f"h.{n}.mlp.c_proj.weight": (size * 4, size), f"h.{n}.mlp.c_proj.bias": (size,)}
    about, data = {"__metadata__": {"format": "pt"}}, b""
    for name, shape in shapes.items():
        half = (random.normal(0, 0.1, shape).astype("<f4").view("<u4") >> 16).astype("<u2").tobytes()
        about["transformer." + name] = {
            "dtype": "BF16",
            "shape": shape,
            "data_offsets": [len(data), len(data) + len(half)],
        }
        data += half
    head = json.dumps(about).encode()
    (tmp_path / "model.safetensors").write_bytes(len(head).to_bytes(8, "little") + head + data)
    letters = types.SimpleNamespace(
        encode=lambda text: types.SimpleNamespace(ids=[ord(c) % 89 for c in text]), token_to_id=lambda _: 89
    )
    monkeypatch.setitem(sys.modules, "tokenizers", types.SimpleNamespace(ByteLevelBPETokenizer=lambda *_: letters))
    return tmp_path


def test_weights(folder):
    found = dict(homophones.weights(folder / "model.safetensors"))
    assert found["transformer.wte.weight"].shape == (90, 64) and found["transformer.wte.weight"].dtype == np.float32
    assert 0.09 < found["transformer.wte.weight"].std() < 0.11


def test_going_on_gives_the_same_as_all_at_once(folder):
    model, ids = homophones.Zenz(folder), np.arange(12).reshape(1, 12)
    whole, _ = model.run(ids)
    assert np.allclose(np.exp(whole).sum(-1), 1, atol=1e-4)
    _, memory = model.run(ids[:, :5])
    rest, _ = model.run(np.repeat(ids[:, 5:], 3, 0), memory)
    assert np.allclose(rest, np.repeat(whole[:, 5:], 3, 0), atol=1e-4)
    changed = ids.copy()
    changed[0, -1] = 50
    assert np.allclose(model.run(changed)[0][:, :-1], whole[:, :-1], atol=1e-5)  # nothing sees what comes later


def test_likelihood_of_a_spelling_is_that_of_its_sentence(folder, monkeypatch):
    model = homophones.Zenz(folder)
    monkeypatch.setattr(homophones, "zenz", lambda: model)
    found = homophones.Sentence("手紙をかく。", "てがみをかく。").likelihoods(3, 5, ["かく", "書く", "描いた"])
    head = model.encode("\uee00テガミヲカク。\uee01手紙を")
    for spelling, said in zip(["かく", "書く", "描いた"], found, strict=True):
        ids = [*head, *model.encode(spelling + "。"), 89]
        logs, _ = model.run(np.array([ids]))
        assert said == pytest.approx(sum(logs[0, i - 1, ids[i]] for i in range(len(head), len(ids))), abs=1e-3)


def test_a_sentence_too_long_for_the_model_changes_nothing(folder, monkeypatch):
    model = homophones.Zenz(folder)
    monkeypatch.setattr(homophones, "zenz", lambda: model)
    assert homophones.Sentence("あ" * 60, "あ" * 60).likelihoods(3, 5, ["かく", "書く"]) == [0, 0]


def test_without_the_model_the_words_stay(monkeypatch, capsys):
    def missing(_):
        raise RuntimeError("zenz is missing")

    monkeypatch.setattr(homophones, "snapshot", missing)
    assert homophones.zenz.__wrapped__() is None and "homophones: RuntimeError at" in capsys.readouterr().err
    monkeypatch.setattr(homophones, "zenz", lambda: None)
    monkeypatch.setattr(homophones, "choices", lambda w: (w.text, [1, 2]))
    words = [types.SimpleNamespace(text="かく", kana="かく")]
    assert homophones.settled(words, "かく") == words
