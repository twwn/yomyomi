"""The database of himotoki is built with its own code, but in pieces and in one process. A stand-in for that code here."""

import itertools
import json
import os
import sqlite3
import subprocess
import sys

import pytest
from conftest import SHARE

SETUP = """
import json, os, sqlite3
from pathlib import Path
from himotoki.db import connection
from himotoki.loading import conjugations

JMDICT_URL = "http://"


def get_data_dir():
    return Path(os.environ["HIMOTOKI_DATA_DIR"])


def get_db_path():
    return get_data_dir() / "himotoki.db"


def run_setup(force, confirm):
    if "FAIL" in os.environ:
        return False
    (get_data_dir() / "JMdict_e.xml").write_text(JMDICT_URL)
    with conjugations.mp.Pool(conjugations.mp.cpu_count()) as pool:
        verbs = list(pool.imap_unordered(lambda n: n, range(30000)))
    data = [{"from_seq": n, "via": via} for n in reversed(verbs) for via in (7, None)]
    stored = conjugations._bulk_insert_conjugations(None, data, 100)
    db = sqlite3.connect(get_db_path())
    db.execute("CREATE TABLE stored (result)")
    db.execute("INSERT INTO stored VALUES (?)", [json.dumps([stored, conjugations.calls, data.count(None)])])
    db.commit()
    db.close()
    connection.vacuum()
    return True
"""
CONJUGATIONS = """
import logging, multiprocessing as mp

logger, calls = logging.getLogger("himotoki"), []


def _bulk_insert_conjugations(session, data, seq):
    calls.append([len(data), data[0]["from_seq"], data[-1]["from_seq"], data[0]["via"], seq])
    return len(data) - 1, 1  # new ones, and one that was there already


def _clear_reading_index():
    pass
"""


@pytest.fixture
def build(tmp_path):
    code = tmp_path / "code/himotoki"
    for path, text in {
        "__init__.py": "",
        "setup.py": SETUP,
        "db/__init__.py": "",
        "db/connection.py": "def close_connection(): pass\n\ndef vacuum(): raise MemoryError",
        "loading/__init__.py": "",
        "loading/conjugations.py": CONJUGATIONS,
    }.items():
        (code / path).parent.mkdir(parents=True, exist_ok=True)
        (code / path).write_text(text, encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()

    def run(**env):
        env = {**os.environ, "PYTHONPATH": str(code.parent), **env}
        r = subprocess.run([sys.executable, SHARE / "build-himotoki.py", out], env=env, capture_output=True, text=True)
        return r, out

    return run


def test_words_stay_together_when_they_are_stored_in_pieces(build):
    r, out = build()
    assert r.returncode == 0, r.stderr
    db = sqlite3.connect(out / "himotoki.db")
    stored, calls, empty = json.loads(db.execute("SELECT result FROM stored").fetchone()[0])
    db.close()
    assert [n for n, *_ in calls] == [20000, 20000, 20000] and all(via is None for *_, via, _ in calls)  # sorted
    assert all(before[2] < after[1] for before, after in itertools.pairwise(calls))
    assert [seq for *_, seq in calls] == [100, 100 + 19999, 100 + 2 * 19999] and stored == [3 * 19999, 3]
    assert empty == 60000  # their memory is given back
    assert (out / "ready").exists() and not (out / "JMdict_e.xml").exists()


def test_a_failure_leaves_it_unready(build):
    r, out = build(FAIL="1")
    assert r.returncode and "could not be built" in r.stderr and not (out / "ready").exists()
