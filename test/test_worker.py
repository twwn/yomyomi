"""The worker without its models: which request outdates which, the questions for the language model, its answers."""

import io
import json
import queue
import threading
import types

import pytest
from conftest import SHARE, load

pytest.importorskip("numpy")
pytest.importorskip("cv2")
pytest.importorskip("requests")
worker = load(SHARE / "worker.py")


@pytest.fixture
def told(monkeypatch):
    events = []
    monkeypatch.setattr(worker, "emit", lambda id_, event, **d: events.append({"id": id_, "event": event, **d}))
    monkeypatch.setattr(worker, "kanji_meanings", lambda text: {})
    monkeypatch.setattr(worker, "mark", lambda sentences, lang: None)
    monkeypatch.setattr(worker, "idioms", lambda lang, text: [])
    monkeypatch.setattr(worker, "last", {})
    monkeypatch.setattr(worker.turn, "now", 0)
    monkeypatch.setattr(worker.turn, "newest", 0)
    for lang in worker.ANALYZE:
        monkeypatch.setitem(worker.ANALYZE, lang, lambda text: [{"text": text, "tokens": []}])
    return events


def answer(jobs):
    """Works on these requests until there are no more."""

    class Done(BaseException):
        pass

    waiting = queue.Queue()
    for job in jobs:
        waiting.put(job)

    def get():
        if waiting.empty():
            raise Done
        return waiting.get()

    with pytest.raises(Done):
        worker.models_loop(types.SimpleNamespace(get=get))


def test_only_the_newest_text_is_analysed(told):
    worker.turn.newest = 2
    answer([
        {"id": 1, "op": "analyze", "text": "猫", "lang": "ja", "turn": 1},
        {"id": 2, "op": "analyze", "text": " שלום ", "lang": None, "turn": 2},
        {"id": 9, "op": "annotate", "text": "犬", "lang": "ja", "turn": float("inf")},
    ])  # fmt: skip
    assert [(e["id"], e["event"], e["lang"], e["text"]) for e in told] == [
        (2, "analysis", "he", "שלום"),
        (9, "annotation", "ja", "犬"),
    ]
    assert worker.last["text"] == "שלום"  # what the window shows, not the line of a video


def test_a_failure_is_told_and_the_next_text_still_analysed(told, monkeypatch):
    def broken(*_):
        raise RuntimeError("No text found")

    monkeypatch.setattr(worker, "op_ocr", broken)
    answer([{"id": 1, "op": "ocr", "turn": 0}, {"id": 2, "op": "analyze", "text": "猫", "lang": "ja", "turn": 0}])
    assert [(e["event"], e.get("message")) for e in told] == [("error", "No text found"), ("analysis", None)]


def card(n, s, gloss=(), minor=False, **more):
    return {"n": n, "s": s, "lemma": s, "form": [], "gloss": list(gloss), "minor": minor, **more}


def test_what_the_language_model_is_told_of_japanese(told):
    sees = [{"tokens": [card(1, "猫", ["cat", "shamisen"]), card(2, "が", ["but", "subject"], True), {"s": "。"}]}]
    text = worker.prompt("ja", "猫が。", sees, before="昨日。", english="A cat.")
    assert "1. 猫 = 猫; senses: (1) cat | (2) shamisen\n2. が = が\n" in text
    assert "number of the sense" in text and "昨日。" in text and "already sees this translation" in text
    assert "WORDS\n" not in worker.prompt("ja", "猫。", [{"tokens": [card(1, "猫", ["cat"])]}])


def test_what_the_language_model_is_told_of_hebrew(told, monkeypatch):
    monkeypatch.setattr(worker, "idioms", lambda lang, text: ["על הפנים: awful"])
    home = card(1, "לבית", prefix=[["ל", "to"]], root="", form=["noun, masculine"]) | {"lemma": "בית"}
    only = card(2, "ב", prefix=[["ב", "in"]], root="", form=["preposition"])
    text = worker.prompt("he", "לבית ב", [{"tokens": [home, only]}])
    assert "1. לבית = ל + בית; noun, masculine\n2. ב = ב; preposition\n" in text  # not ב + ב
    assert "each of the 2 words" in text and "על הפנים: awful" in text


def lines(*parts):
    return [json.dumps(p).encode() for p in parts]


def heard(response, over=None):
    said = []
    over = over or threading.Event()
    return worker.answered(response, lambda state, **d: said.append(d.get("delta") or state), over), said


def test_an_answer_of_the_language_model():
    think, text = {"message": {"thinking": "hm"}}, {"message": {"content": "A "}}
    end = {"message": {"content": "cat"}, "done": True, "done_reason": "stop"}
    assert heard(lines(think, think, text, end)) == (True, ["thinking", "A ", "cat"])
    for parts, error in (
        ((text,), "stopped in the middle"),
        (({"error": "no memory"},), "no memory"),
        ((text, {**end, "done_reason": "length"}), "too long"),
    ):
        with pytest.raises(RuntimeError, match=error):
            heard(lines(*parts))


def test_an_answer_that_nobody_wants_any_more():
    over = threading.Event()
    over.set()
    assert heard(lines({"message": {"content": "A"}}), over) == (False, [])


class Ollama:
    """Instead of the connection."""

    status, reason, body = 200, "OK", ()

    def __init__(self, *_, **__):
        self.sock = types.SimpleNamespace(settimeout=lambda _: None, shutdown=lambda _: None)

    def connect(self):
        if self.status is None:
            raise ConnectionRefusedError

    def request(self, method, path, body, headers):
        type(self).asked = json.loads(body)

    def getresponse(self):
        return self

    def __iter__(self):
        return iter(self.body)

    def close(self):
        pass


@pytest.mark.parametrize(
    "status, body, says",
    [
        (None, (), "Ollama does not answer (systemctl status ollama)"),
        (404, (), "ollama pull"),
        (500, [b"<html>"], "Ollama reports an error: 500 broken"),
        (200, [b"{"], "Ollama broke off (journalctl -u ollama)"),
    ],
)
def test_what_goes_wrong_with_ollama(told, monkeypatch, status, body, says):
    monkeypatch.setattr(Ollama, "status", status)
    monkeypatch.setattr(Ollama, "reason", "broken")
    monkeypatch.setattr(Ollama, "body", body)
    monkeypatch.setattr(worker.http.client, "HTTPConnection", Ollama)
    monkeypatch.setattr(worker, "missing", lambda model: f"ollama pull {model}")
    over = threading.Event()
    worker.op_explain({"id": 1, "lang": "ja", "text": "猫", "sentences": []}, over)
    assert told[0]["state"] == "loading" and told[-1]["state"] == "error" and says in told[-1]["message"]
    assert over.is_set()


def test_which_model_explains(told, monkeypatch):
    models = {"ja": {"Gemma": ("gemma", False)}, "he": {"Gemma": ("gemma", False), "DictaLM": ("dicta", True)}}
    monkeypatch.setattr(worker, "LLM", models)
    monkeypatch.setattr(worker.http.client, "HTTPConnection", Ollama)
    monkeypatch.setattr(Ollama, "body", lines({"message": {"content": "A"}, "done": True}))
    for lang, wanted, model, think in (
        ("he", "DictaLM", "dicta", True),
        ("he", "Other", "gemma", False),
        ("ja", "DictaLM", "gemma", False),
    ):
        worker.op_explain({"id": 1, "lang": lang, "model": wanted, "text": "x", "sentences": []}, threading.Event())
        assert (Ollama.asked["model"], Ollama.asked["think"], told[-1]["state"]) == (model, think, "done")
    assert Ollama.asked["options"]["num_ctx"] == 8192
    worker.op_explain({"id": 1, "lang": "ja", "text": "x" * 20000, "sentences": []}, threading.Event())
    assert Ollama.asked["options"]["num_ctx"] == 16384
    assert len(Ollama.asked["messages"]) == 1
    first = Ollama.asked["options"]["temperature"]
    about = {"id": 1, "lang": "ja", "text": "x", "sentences": []}
    worker.op_explain(about | {"earlier": "TRANSLATION\nOne"}, threading.Event())
    assert [m["role"] for m in Ollama.asked["messages"]] == ["user", "assistant", "user"]
    assert Ollama.asked["messages"][1]["content"] == "TRANSLATION\nOne"
    assert Ollama.asked["options"]["temperature"] > first
    before = len(told)
    worker.op_explain({"id": 1}, threading.Event())  # nothing has been analysed yet
    assert len(told) == before


def test_the_lines_of_a_video_get_an_answer_whatever_happens(told, monkeypatch):
    def broken(**_):
        raise ValueError("x")

    monkeypatch.setattr(worker, "translate", broken)
    worker.op_translate({"id": 3, "op": "translate", "lang": "he", "lines": [[0, "a"], [1, "b"]]})
    assert told == [{"id": 3, "event": "translation", "lines": ["", ""], "error": "No translation: ValueError: x"}]


def test_the_end(monkeypatch):
    """Without a request left: the language model of a video leaves the memory, the voice stops."""
    done = []

    class Ended(BaseException):
        pass

    def leave(code):
        done.append("left")
        raise Ended

    monkeypatch.setattr(worker, "onnx_threads", lambda: None)
    monkeypatch.setattr(worker, "in_background", lambda run, *args: types.SimpleNamespace(join=lambda _: None))
    monkeypatch.setattr(worker, "op_llm", done.append)
    monkeypatch.setattr(worker.engine, "stop", lambda: done.append("voice"))
    monkeypatch.setattr(worker.os, "_exit", leave)
    monkeypatch.setattr("sys.stdin", io.StringIO('{"op": "llm", "lang": "he", "keep": "30m"}\n'))
    with pytest.raises(Ended):
        worker.main()
    assert done == [{"lang": "he", "keep": 0}, "voice", "left"]


def test_what_belongs_to_the_language(told, monkeypatch):
    marked, looked = [], []
    monkeypatch.setattr(worker, "mark", lambda sentences, lang: marked.append(lang))
    monkeypatch.setattr(worker, "kanji_meanings", lambda text: looked.append(text) or {"猫": {}})
    monkeypatch.setitem(worker.ANALYZE, "ja", lambda text: [{"text": text, "tokens": [{"s": "ねこ", "lemma": "猫"}]}])
    worker.op_analyze({"id": 1}, "ja", "ねこ")
    worker.op_analyze({"id": 2}, "he", "חתול")
    assert (marked, looked) == (["ja", "he"], ["ねこ猫"])  # the kanji of the dictionary form in Japanese
    assert [e["kanji"] for e in told] == [{"猫": {}}, {}]


def test_requests_from_the_windows(told, monkeypatch):
    begun, jobs = [], queue.Queue()
    monkeypatch.setattr(worker, "onnx_threads", lambda: None)
    monkeypatch.setattr(worker.queue, "Queue", lambda: jobs)
    monkeypatch.setattr(
        worker,
        "in_background",
        lambda run, *args: begun.append((run.__name__, args)) or types.SimpleNamespace(join=lambda _: None),
    )
    monkeypatch.setattr(worker.engine, "stop", lambda: None)
    monkeypatch.setattr(worker.os, "_exit", lambda _: None)
    requests = [
        {"id": 1, "op": "analyze", "text": "猫"},
        {"id": 1, "op": "explain"},
        {"id": 7, "op": "annotate", "text": "犬"},
        {"id": 1, "op": "stop"},
    ]
    monkeypatch.setattr("sys.stdin", io.StringIO("".join(json.dumps(r) + "\n" for r in requests)))
    worker.main()
    assert [(j["op"], j["turn"]) for j in jobs.queue] == [("analyze", 1), ("annotate", float("inf"))]
    ((_, (_, over)),) = [b for b in begun if b[0] == "op_explain"]
    assert over.is_set() and worker.turn.newest == 2  # nobody waits for either any more


def test_each_request_goes_where_it_belongs(told, monkeypatch):
    """One after the other as they come in, and what they make outdated."""
    ran, queued, stopped = [], [], []

    class Ended(BaseException):
        pass

    def leave(code):
        raise Ended

    def in_background(run, *args):
        ran.append((run.__name__, args))
        return types.SimpleNamespace(join=lambda seconds: ran.append(("join", seconds)))

    requests = [
        {"op": "analyze", "id": 1, "text": "猫", "lang": "ja"},
        {"op": "explain", "id": 1},
        {"op": "speak", "id": 1, "text": "猫"},
        {"op": "annotate", "id": 5, "text": "犬"},
        {"op": "translate", "id": 6, "lines": []},
        {"op": "explain", "id": 1},
        {"op": "hush"},
        {"op": "stop"},
        {"op": "ocr", "id": 2, "path": "x"},
    ]
    monkeypatch.setattr(worker, "onnx_threads", lambda: None)
    monkeypatch.setattr(worker, "in_background", in_background)
    monkeypatch.setattr(worker.queue, "Queue", lambda: types.SimpleNamespace(put=queued.append))
    monkeypatch.setattr(worker.player, "stop", lambda: stopped.append(1) or len(stopped))
    monkeypatch.setattr(worker.os, "_exit", leave)
    monkeypatch.setattr("sys.stdin", io.StringIO("".join(json.dumps(r) + "\n" for r in requests)))
    with pytest.raises(Ended):
        worker.main()
    assert [(r["op"], r["turn"]) for r in queued] == [("analyze", 1), ("annotate", float("inf")), ("ocr", 3)]
    background = [(name, args[-1]) for name, args in ran if name.startswith("op_") and name != "op_speak"]
    assert [name for name, _ in background] == ["op_explain", "op_translate", "op_explain"]
    assert background[0][1].is_set() and background[2][1].is_set()  # by the next one, and by "stop"
    assert ran[-1] == ("join", 2)  # the speech removes its files


def test_ollama_that_is_not_there_is_told_with_the_first_question(monkeypatch):
    def load(*_):
        raise worker.requests.ConnectionError

    monkeypatch.setattr(worker, "load", load)
    worker.op_llm({"lang": "he", "keep": 0})


def test_the_models_are_loaded_while_the_picture_is_read(told, monkeypatch):
    seen = []
    monkeypatch.setitem(worker.ANALYZE, "he", seen.append)
    worker.warm_up.cache_clear()
    worker.warm_up("he")
    worker.warm_up("he")
    worker._analysis.submit(int).result()
    assert seen == ["שלום לכם."]


def test_a_question(told, monkeypatch):
    monkeypatch.setattr(worker, "LLM", {"ja": {"Gemma": ("gemma", False)}})
    monkeypatch.setattr(worker.http.client, "HTTPConnection", Ollama)
    monkeypatch.setattr(Ollama, "body", lines({"message": {"content": "B"}, "done": True}))
    request = {"id": 1, "question": "Why?", "turns": [["What?", "A"]], "seen": "It rains."}
    worker.op_ask(request, threading.Event())
    assert told == []  # there is no text yet
    worker.last.update(lang="ja", text="雨だ。", sentences=[])
    worker.op_ask(request, threading.Event())
    first, answer, second = Ollama.asked["messages"]
    assert "雨だ。" in first["content"] and "It rains." in first["content"] and first["content"].endswith("\nWhat?")
    assert (answer, second) == ({"role": "assistant", "content": "A"}, {"role": "user", "content": "Why?"})
    assert [(d["event"], d["state"]) for d in told] == [("answer", s) for s in ("loading", "text", "done")]
    worker.op_ask(request | {"turns": [], "seen": ""}, threading.Event())
    assert "already sees" not in Ollama.asked["messages"][0]["content"]


def test_a_new_text_ends_the_answer(told, monkeypatch):
    begun = []
    monkeypatch.setattr(worker, "onnx_threads", lambda: None)
    monkeypatch.setattr(worker, "in_background", lambda run, *args: begun.append((run.__name__, args[-1])))
    monkeypatch.setattr(worker.engine, "stop", lambda: None)
    monkeypatch.setattr(worker.os, "_exit", lambda _: None)
    requests = [{"op": "explain"}, {"op": "ask"}, {"op": "ask"}]
    for more, over in (([], [False, True, False]), ([{"op": "stop"}], [True] * 3)):
        begun.clear()
        text = "".join(json.dumps({"id": 1, **r}) + "\n" for r in requests + more)
        monkeypatch.setattr("sys.stdin", io.StringIO(text))
        worker.main()
        assert [x.is_set() for name, x in begun if name in ("op_explain", "op_ask")] == over
