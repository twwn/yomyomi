"""What surrounds the models that listen: which voice is which, where a word begins, where it may be cut.
PyTorch and the models have stand-ins here; share/yomyomi/selftest.py asks the models themselves."""

import contextlib
import importlib
import sys
import types

import pytest

np = pytest.importorskip("numpy")


class Tensor(np.ndarray):
    """What the code needs of one."""

    def same(self, *_, **__):
        return self

    to = float = cpu = eval = same

    def numpy(self):
        return np.asarray(self)

    def sigmoid(self):
        return self  # the stand-ins answer with probabilities

    def log_softmax(self, _axis):
        return self


def tensor(x):
    return np.asarray(x).view(Tensor)


@pytest.fixture
def ears(monkeypatch):
    cuda = types.SimpleNamespace(is_available=lambda: False, OutOfMemoryError=MemoryError, empty_cache=lambda: None)
    torch = types.SimpleNamespace(
        cuda=cuda,
        bfloat16="bfloat16",
        float32="float32",
        long="long",
        inference_mode=contextlib.nullcontext,
        cat=lambda parts, axis: tensor(np.concatenate(parts, axis)),
        full=lambda shape, value: tensor(np.full(shape, value)),
    )
    logging = types.SimpleNamespace(disable_progress_bar=lambda: None, set_verbosity_error=lambda: None)
    names = "AutoModelForAudioFrameClassification AutoModelForSpeechSeq2Seq AutoProcessor"
    names += " WhisperForConditionalGeneration WhisperProcessor"
    whisper = types.SimpleNamespace(_combine_tokens_into_words=None)
    transformers = types.SimpleNamespace(logging=logging, **dict.fromkeys(names.split()))
    for name, module in {
        "torch": torch,
        "transformers": transformers,
        "transformers.models": types.SimpleNamespace(),
        "transformers.models.whisper": types.SimpleNamespace(),
        "transformers.models.whisper.tokenization_whisper": whisper,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    for name in "yomi.card", "yomi.ears":
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("yomi.ears")
    monkeypatch.setattr(module, "snapshot", lambda repo, *_: repo)
    yield module
    for name in "yomi.card", "yomi.ears":
        sys.modules.pop(name, None)


def pretrained(thing):
    """A class of transformers that loads this."""
    return types.SimpleNamespace(from_pretrained=lambda *_, **__: thing)


# --- voices ---
class Sound:
    begin = 0

    def __init__(self, end):
        self.end = end

    def __call__(self, a, b):
        return np.zeros(int((min(b, self.end) - a) * 16000), np.float32)


def listening(ears, monkeypatch, answers):
    """The voice model gives these one after the other; notes how long the sound was that it got, in seconds."""
    lengths = []

    class Model:
        dtype = "float32"

        def __call__(self, input_features):
            lengths.append(input_features.shape[1] / ears.HOP)
            return types.SimpleNamespace(logits=[tensor(answers.pop(0))])

    def processor(part, sampling_rate):
        return types.SimpleNamespace(input_features=np.zeros((1, len(part) * ears.HOP // sampling_rate + 3, 1)))

    monkeypatch.setattr(ears, "voice_model", lambda: (processor, Model()))
    return lengths


def speaking(seconds, *who):
    """Who speaks: (number, start, end)."""
    p = np.zeros((int(seconds * 100), 8), np.float32)
    for i, a, b in who:
        p[int(a * 100) : int(b * 100), i] = 0.9
    return p


def test_the_voices_keep_their_numbers(ears, monkeypatch):
    # over the longer sound the model has numbered them the other way round, and a third has come
    first = speaking(4, (0, 0, 1), (1, 2, 3))
    second = speaking(8, (1, 0, 1), (0, 2, 3), (2, 5, 6), (0, 7, 8))
    lengths = listening(ears, monkeypatch, [first, second])
    voices = ears.Voices()
    assert voices.end == 0
    voices.follow(Sound(4))
    voices.follow(Sound(8))
    assert lengths == [4, 8] and voices.end == 8
    assert [int(voices.part(a, a + 1).mean(0).argmax()) for a in (0, 2, 7)] == [0, 1, 1]
    assert int(voices.part(5, 6).mean(0).argmax()) not in (0, 1)


def test_of_a_long_stream_only_the_end_is_looked_at_again(ears, monkeypatch):
    monkeypatch.setattr(ears, "WINDOW", 4)
    monkeypatch.setattr(ears, "PART", 3)  # prepared in two pieces
    lengths = listening(ears, monkeypatch, [speaking(5, (0, 0, 1)), speaking(4, (3, 3, 4)), speaking(7, (0, 0, 1))])
    voices = ears.Voices()
    voices.follow(Sound(5))
    voices.follow(Sound(7))
    assert lengths == [5, 4] and voices.end == 7  # from the third second on
    assert voices.speech(0, 1) == pytest.approx(1) and voices.speech(6, 7) == pytest.approx(1)
    voices.follow(Sound(7), whole=True)
    assert lengths[2] == 7


def test_where_somebody_speaks(ears):
    voices = ears.Voices()
    voices.begin, voices.p = 10, speaking(10, (0, 1, 2), (1, 5, 6))
    assert voices.speech(10, 20) == pytest.approx(2)
    assert voices.spoken(10.5, 13) == pytest.approx((11, 12.9))  # not much less than what the word says
    assert voices.spoken(13, 14) == (13, 14)  # nobody does
    assert voices.pause(10, 20) == pytest.approx((18, 4))
    assert voices.part(0, 5).shape == (1, 8) and voices.part(30, 40).max() == 0
    voices.p = np.full((1000, 8), 0.9, np.float32)  # all the time, but once less clearly
    voices.p[300:320] = 0.6
    at, length = voices.pause(10, 20)
    assert 13 <= at <= 13.2 and length == 0


# --- words ---
def test_a_language_that_nobody_can_hear_yet(ears, monkeypatch):
    monkeypatch.setitem(ears.KNOWN, "xx", ears.KNOWN["ja"])
    with pytest.raises(RuntimeError, match="no speech recognition for Japanese yet"):
        ears.ear("xx")


def test_marks_go_to_the_word_before_them(ears):
    chunks = [
        {"text": "はい", "timestamp": (0.1, 0.4)},
        {"text": "没", "timestamp": (0.4, 0.5)},  # is not in the text
        {"text": "行く", "timestamp": (0.8, 1.2)},
    ]
    assert ears.with_marks("「はい、行く。」", chunks) == [[0.1, 0.4, "「はい、"], [0.8, 1.2, "行く。」"]]
    assert ears.with_marks("。", []) == []


class Inputs(dict):
    def to(self, *_, **__):
        return self


def test_the_japanese_ear(ears, monkeypatch):
    asked = {}

    class Processor:
        def apply_transcription_request(self, sounds, language):
            asked["language"] = language
            return Inputs(input_features=len(sounds), attention_mask="mask", audio_chunk_index="rows")

        def decode(self, sequences, skip_special_tokens, audio_chunk_index):
            return sequences

        def align_word_timestamps(self, texts, logits, mask, language, rows):
            assert (logits, mask, language, rows) == ("logits", "mask", "ja", "rows")
            return [{"chunks": [{"text": t.strip("。"), "timestamp": (0, 1)}]} for t in texts]

    said = types.SimpleNamespace(sequences=["猫。", "犬"], alignment_logits="logits")
    model = types.SimpleNamespace(dtype="float32", generate=lambda **options: asked.update(options) or said)
    monkeypatch.setattr(ears, "AutoProcessor", pretrained(Processor()))
    monkeypatch.setattr(ears, "on_card", lambda *_, **__: model)
    assert ears.ear("ja")(["a", "b"]) == [[[0, 1, "猫。"]], [[0, 1, "犬"]]]
    assert asked["language"] == "ja" and "audio_chunk_index" not in asked


def test_the_hebrew_ear(ears, monkeypatch):
    end = 90  # the numbers from here on are signs for the model

    class Processor:
        tokenizer = types.SimpleNamespace(eos_token_id=end)

        def __call__(self, sounds, **_):
            return Inputs(input_features="sound", attention_mask="mask")

    def generate(encoder_outputs, language, **_):
        assert (encoder_outputs, language) == ("heard", "he")
        times = [[0, 0, 0.5, 0.7, 1.2, 1.5], [0, 0, 0, 0, 0, 0], [0, 0.4, 0, 0, 0, 0]]
        return {
            "sequences": tensor([[91, 1, 2, 3, 4, end], [91, end, end, end, end, end], [7, end, end, end, end, end]]),
            "token_timestamps": tensor(times),
        }

    def words(_tokenizer, ids, _language):
        # the first word is one token long, the second two, the third one
        return (["a", "b", "c"], None, [[0], [1, 2], [3]]) if len(ids) == 4 else (["d"], None, [[0]])

    model = types.SimpleNamespace(
        dtype="float32", generate=generate, model=types.SimpleNamespace(encoder=lambda sound: "heard")
    )
    monkeypatch.setattr(ears, "WhisperProcessor", pretrained(Processor()))
    monkeypatch.setattr(ears, "on_card", lambda *_, **__: model)
    monkeypatch.setattr(ears, "_combine_tokens_into_words", words)
    first, nothing, one = ears.ear("he")(["x", "y", "z"])
    assert first == [[0, 0.5, "a"], [0, 0.7, "b"], [0.7, 1.2, "c"]]
    assert nothing == [] and one == [[0, 30.0, "d"]]  # of a word alone nothing tells the end


# --- languages ---
@pytest.fixture
def likely(ears, monkeypatch):
    """Sets how likely each language is, for each of the sounds."""
    kinds = {"<|ja|>": 0, "<|he|>": 1, "<|en|>": 2}

    class Model:
        generation_config = types.SimpleNamespace(decoder_start_token_id=5, lang_to_id=kinds)

        def eval(self):
            return self

        def __call__(self, decoder_input_ids, **_):
            assert decoder_input_ids.tolist() == [[5]] * len(scores)
            return types.SimpleNamespace(logits=tensor(scores)[:, None])

    scores = []
    monkeypatch.setattr(ears, "WhisperProcessor", pretrained(lambda *_, **__: {}))
    monkeypatch.setattr(ears, "WhisperForConditionalGeneration", pretrained(Model()))
    return lambda *new: scores.__setitem__(slice(None), new)


def test_which_language_it_is(ears, likely, monkeypatch):
    likely([-1, -5, -2], [-9, -4, -8])  # all together, not the first alone
    assert ears.language(["a", "b"]) == "he"
    monkeypatch.setattr(ears, "LANGUAGES", ("ja",))
    assert ears.language(["a", "b"]) == "ja"


def test_only_what_is_clearly_foreign(ears, likely):
    likely([-8, -20, -1])
    assert not ears.foreign(["a"], "ja") and ears.foreign(["a"], "he")


# --- the graphics card ---
@pytest.mark.parametrize(
    "setting, card, device, words",
    [
        ("processor", {}, "cpu", "as settings.toml says"),
        ("auto", None, "cpu", "finds no graphics card"),
        ("auto", {}, "cuda", "Card"),
        ("auto", {"kind": (6, 1)}, "cpu", "too old"),
        ("auto", {"memory": 4e9}, "cpu", "less than 6 GB"),
        ("auto", {"kinds": ["gfx1100"], "kind": (0, 0)}, "cuda", "Card"),
    ],
)
def test_where_the_speech_recognition_runs(ears, monkeypatch, setting, card, device, words):
    card_module = sys.modules["yomi.card"]
    known = {"kind": (8, 9), "memory": 16e9, "kinds": ["sm_75", "sm_120"], **(card or {})}
    cuda = types.SimpleNamespace(
        is_available=lambda: card is not None,
        get_device_name=lambda: "Card",
        get_arch_list=lambda: known["kinds"],
        get_device_capability=lambda: known["kind"],
        get_device_properties=lambda _: types.SimpleNamespace(total_memory=known["memory"]),
    )
    monkeypatch.setattr(card_module, "SPEECH_ON", setting)
    monkeypatch.setattr(card_module, "torch", types.SimpleNamespace(cuda=cuda))
    chosen, why = card_module.choose()
    assert chosen == device and words in why
