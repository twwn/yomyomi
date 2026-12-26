"""The Hebrew word list: from the dataset to the answer. It is built once, also when two programs need it."""

import contextlib
import json
import os
import sqlite3
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from yomi import wordlist
from yomi.core import once


def test_two_programs_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(wordlist, "BASE", str(tmp_path))
    path, built = f"{tmp_path}/wordlist-1.db", []

    def fill(db, *_):
        built.append(1)
        time.sleep(0.1)
        db.execute("CREATE TABLE word (id)")

    monkeypatch.setattr(wordlist, "fill", fill)
    (tmp_path / "wordlist-0.db").touch()  # of an earlier revision
    with contextlib.closing(sqlite3.connect(f"{path}.new")) as half:  # of a build that was killed
        half.execute("CREATE TABLE word (id)")
    both = [threading.Thread(target=wordlist.build, args=("", path, [], [])) for _ in range(2)]
    [t.start() for t in both], [t.join() for t in both]
    assert len(built) == 1 and sorted(os.listdir(tmp_path)) == ["wordlist-1.db", "wordlist.lock"]
    damaged = os.stat(path).st_ino
    wordlist.build("", path, [], [], damaged)
    assert len(built) == 2
    wordlist.build("", path, [], [], damaged)  # another program has replaced it already
    assert len(built) == 2


# --- the dataset ---
QUERY = """
import collections

MORPH_COLS = ("pos", "tense")
Morph = collections.namedtuple("Morph", MORPH_COLS)


class WordlistQuery:
    _ROW_SCALARS = ("id", "lemma_id", "word", "haser", "maleh_forms", "lex")

    def get_word_options(self, word):
        return [(row, self._attested_at(word, "").get(row["morph"], set())) for row in self._lookup_rows(word)]
"""
NAMES = {"pos": {"names": ["NOUN", "VERB"]}, "tense": {"names": ["PAST"]}}
DATA = {
    "wordlist": {
        "id": [1, 2],
        "lemma_id": [1, 2],
        "word": ["ספר", "סיפר"],
        "haser": [None, "ספר"],
        "maleh_forms": [None, ["סיפר", "סיפור"]],
        "lex": ["סֵפֶר", "סִפֵּר"],
        "pos": [0, 1],
        "tense": [-1, 0],
    },
    "attested-wordlist": {
        "wordform": ["ספר", "ספר"],
        "prefix": ["", ""],
        "pos": [0, 0],
        "tense": [None, -1],
        "genres": [[0], [1]],
    },
}


LIST = wordlist.wordlist.__wrapped__  # opens it each time


@pytest.fixture
def dataset(tmp_path, monkeypatch):
    """A word list of two words, with stand-ins for its own code and for pyarrow."""
    base, folder = tmp_path / "base", tmp_path / "dataset"
    base.mkdir()
    folder.mkdir()
    (folder / "wordlist_query.py").write_text(QUERY, encoding="utf-8")
    (folder / "prefix-table.json").write_text("{}", encoding="utf-8")
    features = {**NAMES, "genres": {"feature": {"names": ["Modern", "Rabbinic"]}}}
    schema = types.SimpleNamespace(metadata={b"huggingface": json.dumps({"info": {"features": features}})})

    class ParquetFile:
        def __init__(self, path):
            self.data, self.schema_arrow = DATA[Path(path).stem], schema

        def iter_batches(self, _):
            for i in 0, 1:
                yield types.SimpleNamespace(to_pydict=lambda i=i: {k: v[i : i + 1] for k, v in self.data.items()})

    parquet = types.SimpleNamespace(ParquetFile=ParquetFile)
    monkeypatch.setitem(sys.modules, "pyarrow", types.SimpleNamespace(parquet=parquet))
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", parquet)
    monkeypatch.setattr(wordlist, "BASE", str(base))
    monkeypatch.setattr(wordlist, "snapshot", lambda *_: str(folder))
    opened = []

    @once
    def kept():
        opened.append(LIST())
        return opened[-1]

    monkeypatch.setattr(wordlist, "wordlist", kept)
    wordlist.word_options.cache_clear()
    yield base
    wordlist.word_options.cache_clear()
    for words in opened:
        words.db.close()


def test_every_spelling_leads_to_the_word(dataset):
    (noun, modern), (verb, never) = wordlist.word_options("ספר")
    assert (noun["lex"], noun["morph"].pos, noun["morph"].tense) == ("סֵפֶר", "NOUN", None)
    assert (verb["lex"], verb["morph"], verb["maleh_forms"]) == ("סִפֵּר", ("VERB", "PAST"), ["סיפר", "סיפור"])
    assert modern == {"Modern", "Rabbinic"} and not never
    assert [row["word"] for row, _ in wordlist.word_options("סיפור")] == ["סיפר"]
    assert wordlist.word_options("אין") == ()


def test_a_damaged_word_list_is_built_again(dataset, capsys):
    wordlist.word_options("ספר")
    (path,) = dataset.glob("wordlist-*.db")
    words = wordlist.wordlist()
    words.db.close()
    size = path.stat().st_size
    path.write_bytes(b"SQLite format 3\0" + b"x" * size)  # while it is in use
    words.db = sqlite3.connect(path)
    assert len(wordlist.word_options("סיפר")) == 1 and "damaged" in capsys.readouterr().err
    words.db.close()
    path.write_bytes(b"no database, but as long as one: " * 200)  # when it is opened
    wordlist.word_options.cache_clear()
    words = LIST()
    assert len(words.get_word_options("סיפר")) == 1
    words.db.close()


def test_a_full_disk_leaves_no_half_list(dataset, monkeypatch):
    def fill(db, *_):
        db.execute("CREATE TABLE word (id)")
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(wordlist, "fill", fill)
    with pytest.raises(sqlite3.OperationalError):
        wordlist.word_options("ספר")
    assert [p.name for p in dataset.iterdir()] == ["wordlist.lock"]
