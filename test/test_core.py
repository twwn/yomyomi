"""What all parts of the worker share."""

import os
import subprocess
import sys
import types

import pytest
from conftest import SHARE
from yomi import core
from yomi.languages import KNOWN


@pytest.mark.parametrize(
    "lang, text, sentences",
    [
        ("ja", "行く？「うん。」そう。", ["行く？", "「うん。」", "そう。"]),
        ("he", "זה עולה 3.5 שקל. באמת?", ["זה עולה 3.5 שקל.", " באמת?"]),
        ("he", "א.ב. יהושע כתב ספר. קראתי.", ["א.ב. יהושע כתב ספר.", " קראתי."]),
        ("he", "ראו example.com עכשיו.", ["ראו example.com עכשיו."]),
        ("ja", "。。。", ["。。。"]),
        ("ja", " \n ", []),
    ],
)
def test_sentences(lang, text, sentences):
    assert core.split_sentences(text, lang) == sentences


def test_long_sentences_are_cut_and_nothing_is_lost():
    text = "とても長い文なので、" * 50
    parts = core.split_sentences(text, "ja")
    assert "".join(parts) == text and all(len(p) <= 200 for p in parts) and all(p.endswith("、") for p in parts)


def test_hiragana():
    assert core.to_hiragana("カタカナとヴァー") == "かたかなとゔぁー"


def test_a_newer_request_ends_the_old_one():
    turn = core.Turn()
    turn.now = turn.newest = 3
    turn.check()
    turn.newest = 4
    with pytest.raises(core.Outdated):
        turn.check()


def test_a_model_is_loaded_once():
    loads = []

    @core.once
    def model(which):
        loads.append(which)
        return object()

    assert model("a") is model("a") and model("a") is not model("b") and loads == ["a", "b"]


def test_only_events_are_printed(capfd):
    code = "from yomi import core; print('a library'); core.emit(3, 'text', text='猫')"
    r = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(SHARE)}, capture_output=True)
    assert r.stdout.decode() == '{"id": 3, "event": "text", "text": "猫"}\n' and r.stderr == b"a library\n"


def test_a_model_that_is_missing(monkeypatch, tmp_path):
    constants = types.SimpleNamespace(HF_HUB_CACHE=str(tmp_path))
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(constants=constants))
    monkeypatch.setitem(sys.modules, "huggingface_hub.constants", constants)
    repo = next(iter(core.REV))
    with pytest.raises(RuntimeError, match="yomyomi-update --fetch"):
        core.snapshot(repo)
    folder = tmp_path / f"datasets--{repo.replace('/', '--')}/snapshots/{core.REV[repo]}"
    folder.mkdir(parents=True)
    assert core.snapshot(repo, "datasets") == str(folder)


def test_no_model_takes_all_cores(monkeypatch):
    made = []

    class InferenceSession:
        def __init__(self, path, options, **more):
            made.append((path, options.intra_op_num_threads, options.entries, more))

    class SessionOptions:
        intra_op_num_threads = 0

        def __init__(self):
            self.entries = {}
            self.add_session_config_entry = self.entries.__setitem__

    runtime = types.SimpleNamespace(InferenceSession=InferenceSession, SessionOptions=SessionOptions)
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    core.onnx_threads()
    runtime.InferenceSession("a", providers=["CPU"])
    own = SessionOptions()
    own.intra_op_num_threads = 1
    runtime.InferenceSession("b", own)
    stops = {"session.force_spinning_stop": "1"}
    assert made == [("a", core.THREADS, stops, {"providers": ["CPU"]}), ("b", 1, stops, {})]


@pytest.mark.parametrize("lang", ["ja", "he"])
def test_a_sentence_of_the_longest_length_stays_whole(lang):
    longest = KNOWN[lang].longest
    assert core.split_sentences("א" * longest, lang) == ["א" * longest]
    assert [len(s) for s in core.split_sentences("א" * (longest + 1), lang)] == [longest, 1]
