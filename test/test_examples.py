"""The known examples of the self-test, with what the models and dictionaries answered when test/recorded/record.py ran."""

import collections
import contextlib
import gzip
import json
import lzma
import sqlite3
import subprocess
import sys
import types
from pathlib import Path

import pytest

pytest.importorskip("himotoki")
pytest.importorskip("phonikud")
from conftest import SHARE
from himotoki.db.models import Base
from sqlalchemy import create_engine
from yomi import dicta, dictionaries, homophones, mecari, ocr_hebrew, ocr_japanese, pronounce, readings
from yomi.core import turn

import examples

RECORDED = Path(__file__).parent / "recorded"
KNOWN = examples.EXAMPLES + examples.READINGS


class Answers(dict):
    def __init__(self, name):
        super().__init__(json.loads((RECORDED / name).read_text(encoding="utf-8")))

    def __missing__(self, question):
        raise LookupError(f"nothing is recorded for {question!r}: run test/recorded/record.py")

    def predict(self, sentences, *_, **__):
        """As a model does."""
        return [self[s] for s in sentences]


Morph = collections.namedtuple(
    "Morph",
    "pos binyan gender number person tense status suffix_function suffix_gender suffix_number suffix_person",
    defaults=[None] * 11,
)


class Sentence:
    """homophones.Sentence without its model."""

    answers = None

    def __init__(self, text, _kana):
        self.text, Sentence.answers = text, Sentence.answers or Answers("ja-zenz.json")

    def likelihoods(self, a, _b, spellings):
        return [self.answers[f"{self.text} {a}"][s] for s in spellings]


def word_list():
    """What wordlist.word_options() gives."""

    def option(o):
        row = collections.defaultdict(lambda: None, o["row"], morph=Morph(**o["morph"]))
        return types.SimpleNamespace(**{**o, "row": row})

    options = Answers("he-words.json")
    return lambda word: tuple(map(option, options[word]))


def dictionary(path):
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    with lzma.open(RECORDED / "ja-jmdict.json.xz") as f, contextlib.closing(sqlite3.connect(path)) as db:
        db.executescript("ANALYZE; DELETE FROM sqlite_stat1")
        for table, rows in json.load(f).items():
            db.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows)  # noqa: S608  # our own tables
        db.commit()


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    base = tmp_path_factory.mktemp("recorded")
    folder = base / "dictionaries"
    folder.mkdir()
    (folder / "ready").touch()
    dictionary(folder / "himotoki.db")
    kanjidic = base / "kanjidic2.xml.gz"
    kanjidic.write_bytes(gzip.compress((RECORDED / "ja-kanjidic2.xml").read_bytes()))
    build = [sys.executable, SHARE / "build-japanese.py", folder / "japanese.db", kanjidic, RECORDED / "ja-kanjium.txt"]
    subprocess.run(build, check=True, stdout=subprocess.DEVNULL)
    heard, stress, lemmas = Answers("ja-mecari.json"), Answers("he-stress.json"), Answers("he-lemmas.json")
    options, real = word_list(), pronounce.word_options
    with pytest.MonkeyPatch.context() as m:
        m.setenv("HIMOTOKI_DB_PATH", str(folder / "himotoki.db"))
        m.setitem(sys.modules, "torch", types.SimpleNamespace(inference_mode=contextlib.nullcontext))
        for thing, name, value in (
            (dictionaries, "BASE", str(base)),
            (mecari, "ask", lambda lines: [heard[line] for line in lines]),
            (dicta, "joint", lambda: (Answers("he-parsed.json"), None)),
            (dicta, "menaked", lambda: (Answers("he-nikud.json"), None)),
            (pronounce, "phonikud", lambda: types.SimpleNamespace(add_diacritics=stress.__getitem__)),
            (pronounce, "english", Answers("he-english.json").__getitem__),
            (readings, "READING_MODEL", "recorded"),
            (readings, "ask", Answers("ja-readings.json").__getitem__),
            (homophones, "zenz", lambda: True),
            (homophones, "Sentence", Sentence),
            (turn, "now", 0),
            (turn, "newest", 0),
        ):
            m.setattr(thing, name, value)
        m.setattr("yomi.hebrew.lemmas", dicta.reader(lemmas.predict))
        for module in [x for name, x in sys.modules.items() if name.startswith("yomi.")]:
            if getattr(module, "word_options", None) is real:
                m.setattr(module, "word_options", options)
        yield
    dictionaries.himotoki_db().close()
    for keeps in (
        *(
            vars(dictionaries)[x]
            for x in "senses_of root_of usual_spelling jmdict kanjidic is_common is_written_in_kana".split()
        ),
        *(vars(homophones)[x] for x in "alike in_kanji readings".split()),
        dicta.usual_nikud,
        pronounce.native,
    ):
        keeps.cache_clear()


@pytest.mark.parametrize("known", examples.PICTURES, ids=lambda known: known[0])
def test_picture(known, monkeypatch, capsys):
    name, job, right = known
    answers = iter(Answers("pictures.json")[name])

    def recogniser(*names):
        def answer(name):
            def told(*_, **__):
                asked, said = next(answers)
                assert asked == name  # else other things are asked than were recorded: run test/recorded/record.py
                return said

            return told

        return types.SimpleNamespace(**{name: answer(name) for name in names})

    after = recogniser("cluster_rows", "row_directions", "order_row", "fix_geresh_yod_text")
    monkeypatch.setitem(sys.modules, "paddleocr_hebrew", types.SimpleNamespace(heb_postprocess=after))
    monkeypatch.setitem(sys.modules, "paddleocr_hebrew.heb_postprocess", after)
    hebrew = recogniser("read_array")
    hebrew.rec = recogniser("rec_crops")
    monkeypatch.setattr(ocr_hebrew, "hebrew_ocr", lambda: hebrew)
    monkeypatch.setattr(ocr_japanese, "meiki", lambda: recogniser("look"))
    monkeypatch.setattr(ocr_japanese, "manga", lambda: recogniser("read"))
    got = job()
    assert right(got) if callable(right) else got == right
    assert next(answers, None) is None


@pytest.mark.parametrize("job, right", [pytest.param(job, right, id=name) for name, job, right in KNOWN])
def test_example(recorded, job, right):
    got = job()
    assert right(got) if callable(right) else got == right
