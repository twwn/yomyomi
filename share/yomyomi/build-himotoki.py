"""Builds the database of himotoki, JMdict with all inflected forms, with little memory.

usage: build-himotoki.py FOLDER    for yomyomi-update --dictionaries; "ready" in it tells that it is complete

`himotoki setup` starts one process per CPU core and gives each a full copy of
the dictionary data, inserts everything from memory in one piece, and runs
VACUUM with the temporary copy in RAM: more than 30 GB in the worst case on a
24-thread machine. This runs himotoki's own code in one process and in
chunks, with temporary files on disk: 6 GB, about ten minutes.
"""

import logging
import os
import sqlite3
import sys
import time

os.environ["HIMOTOKI_DATA_DIR"] = sys.argv[1]
import himotoki.db.connection as connection
import himotoki.loading.conjugations as conjugations
import himotoki.setup
from himotoki.setup import get_data_dir, get_db_path, run_setup

CHUNK = 20000
start = time.monotonic()
logging.basicConfig(level=logging.INFO, format="  %(message)s")
logging.getLogger("sqlalchemy").setLevel(logging.WARNING)


class SerialPool:
    """Stands in for multiprocessing.Pool: same results, no copies."""

    def __init__(self, _workers):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def imap_unordered(self, fn, args):
        return map(fn, args)


class Multiprocessing:
    Pool = SerialPool
    cpu_count = staticmethod(lambda: 4)


insert_all = conjugations._bulk_insert_conjugations


def insert_in_chunks(session, data, seq):
    # himotoki merges duplicates within one call. They share from_seq, so a
    # chunk only ends where from_seq changes.
    data.sort(key=lambda d: (d["from_seq"], d.get("via") or 0))
    new = reused = i = 0
    level = conjugations.logger.level
    conjugations.logger.setLevel(logging.WARNING)
    said = time.monotonic()
    while i < len(data):
        j = min(i + CHUNK, len(data))
        while j < len(data) and data[j]["from_seq"] == data[j - 1]["from_seq"]:
            j += 1
        n, r = insert_all(session, data[i:j], seq + new)
        new, reused = new + n, reused + r
        data[i:j] = [None] * (j - i)
        i = j
        if time.monotonic() - said > 5:
            said = time.monotonic()
            print(f"  {i:,} of {len(data):,} conjugations stored", flush=True)
    conjugations.logger.setLevel(level)
    return new, reused


def vacuum_on_disk():
    conjugations._clear_reading_index()
    connection.close_connection()
    os.environ["SQLITE_TMPDIR"] = str(get_data_dir())  # not /tmp, a tmpfs
    db = sqlite3.connect(get_db_path(), isolation_level=None)
    db.execute("PRAGMA temp_store=FILE")
    db.execute("VACUUM")
    db.close()


himotoki.setup.JMDICT_URL = "https://www.edrdg.org/pub/Nihongo/JMdict_e.gz"  # it has http
conjugations.mp = Multiprocessing
conjugations._bulk_insert_conjugations = insert_in_chunks
connection.vacuum = vacuum_on_disk

if not run_setup(force=True, confirm=False):
    raise SystemExit("the himotoki database could not be built")
(get_data_dir() / "JMdict_e.xml").unlink(missing_ok=True)
(get_data_dir() / "ready").touch()
print(f"  built in {time.monotonic() - start:.0f}s")
