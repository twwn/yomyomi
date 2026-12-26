"""dicta-il/wordlist: every Hebrew word form with its dictionary form and grammar.

The dataset brings its own lookup (prefix rules, ranking). That wants the Hub even
when everything is cached, and holds the four million forms in memory or in DuckDB,
which takes 10 ms for a word. Here they are in SQLite: well under 1 ms."""

import contextlib
import fcntl
import functools
import glob
import importlib.util
import json
import os
import sqlite3
import threading

from .core import BASE, REV, once, snapshot
from .log import note, wrong

REPO = "dicta-il/wordlist"
_one_at_a_time = threading.Lock()  # the analysis and the voice both ask


@functools.lru_cache(5000)
def word_options(word):
    """Its possible readings, the likeliest first: objects with prefix, wordform and row,
    where row["morph"] is the grammar."""
    words = wordlist()
    with _one_at_a_time:
        try:
            return tuple(words.get_word_options(word))
        except sqlite3.DatabaseError as e:
            words.renew(e)
            return tuple(words.get_word_options(word))


@once
def wordlist():
    folder = snapshot(REPO, "datasets")
    spec = importlib.util.spec_from_file_location("wordlist_query", f"{folder}/wordlist_query.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    columns = module.WordlistQuery._ROW_SCALARS
    path = f"{BASE}/wordlist-{REV[REPO][:8]}.db"
    if not os.path.exists(path):
        build(folder, path, columns, module.MORPH_COLS)

    class Wordlist(module.WordlistQuery):  # type: ignore[name-defined]
        genre = "Modern"

        def __init__(self):
            with open(f"{folder}/prefix-table.json", encoding="utf-8") as f:
                self.prefixes = json.load(f)
            try:
                self.open()
            except sqlite3.DatabaseError as e:
                self.renew(e)

        def open(self):
            self.inode = os.stat(path).st_ino
            self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
            self.morphs = [module.Morph(*m) for _, *m in self.db.execute("SELECT * FROM morph ORDER BY id")]

        def renew(self, error):
            wrong("the Hebrew word list is damaged", error)
            self.db.close()
            build(folder, path, columns, module.MORPH_COLS, self.inode)
            self.open()

        def _lookup_rows(self, spelling):
            rows = []
            for *values, morph in self.db.execute(
                f"SELECT {', '.join(columns)}, morph FROM word WHERE id IN (SELECT id FROM spelling WHERE spelling = ?) ORDER BY id",  # noqa: S608  # names of columns
                (spelling,),
            ):
                rows.append({**dict(zip(columns, values, strict=True)), "morph": self.morphs[morph]})
                rows[-1]["maleh_forms"] = list(filter(None, rows[-1]["maleh_forms"].split("|")))
            return rows

        def _attested_at(self, wordform, prefix):
            return {
                self.morphs[morph]: set(genres.split())
                for morph, genres in self.db.execute(
                    "SELECT morph, genres FROM attested WHERE wordform = ? AND prefix = ?", (wordform, prefix)
                )
            }

    return Wordlist()


def build(folder, path, columns, morph_columns, damaged=None):
    """Takes a quarter of a minute, once for each revision of the dataset. `damaged`: the file (its inode) to replace."""
    with open(f"{BASE}/wordlist.lock", "w", encoding="utf-8") as lock:  # the window and a video may need it at once
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not os.path.exists(path) or os.stat(path).st_ino == damaged:
            build_alone(folder, path, columns, morph_columns)


def build_alone(folder, path, columns, morph_columns):
    note("building the Hebrew word list")
    new = f"{path}.new"
    try:
        if os.path.exists(new):
            os.remove(new)
        with contextlib.closing(sqlite3.connect(new)) as db:
            fill(db, folder, columns, morph_columns)
        with open(new, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(new, path)
    except BaseException:  # above all a full disk: the half list would keep it full
        if os.path.exists(new):
            os.remove(new)
        raise
    for old in glob.glob(f"{BASE}/wordlist-*"):  # of earlier revisions, 600 MB each
        if old != path:
            os.remove(old)


def fill(db, folder, columns, morph_columns):
    import pyarrow.parquet as pq

    db.executescript(f"""
        PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF; PRAGMA cache_size = -500000;
        CREATE TABLE morph (id INTEGER PRIMARY KEY, {", ".join(morph_columns)});
        CREATE TABLE word (id INTEGER PRIMARY KEY, {", ".join(columns[1:])}, morph);
        CREATE TABLE forms (spelling, id);
        CREATE TABLE attested (wordform, prefix, morph, genres, PRIMARY KEY (wordform, prefix, morph)) WITHOUT ROWID;""")
    morphs = {}

    def batches(name):
        """The dataset in parts: {column: its values}, and for each row the number of its grammar."""
        file = pq.ParquetFile(f"{folder}/{name}.parquet")
        features = json.loads(file.schema_arrow.metadata[b"huggingface"])["info"]["features"]
        for batch in file.iter_batches(100_000):
            data = batch.to_pydict()
            named = ([None if v is None or v < 0 else features[c]["names"][v] for v in data[c]] for c in morph_columns)
            yield data, [morphs.setdefault(m, len(morphs)) for m in zip(*named, strict=True)], features

    for data, morph, _ in batches("wordlist"):
        data["maleh_forms"] = [forms or [] for forms in data["maleh_forms"]]
        db.executemany(
            "INSERT INTO forms VALUES (?, ?)",
            (
                (form, i)
                for i, word, haser, more in zip(
                    data["id"], data["word"], data["haser"], data["maleh_forms"], strict=True
                )
                for form in {word, haser, *more} - {None}
            ),
        )
        data["maleh_forms"] = map("|".join, data["maleh_forms"])
        db.executemany(
            f"INSERT INTO word VALUES ({', '.join('?' * (len(columns) + 1))})",  # noqa: S608  # question marks
            zip(*(data[c] for c in columns), morph, strict=True),
        )
    for data, morph, features in batches("attested-wordlist"):
        names = features["genres"]["feature"]["names"]
        db.executemany(
            "INSERT INTO attested VALUES (?, ?, ?, ?) ON CONFLICT DO UPDATE SET genres = genres || ' ' || excluded.genres",
            (
                (form, prefix, m, " ".join(names[g] for g in genres or ()))
                for form, prefix, m, genres in zip(data["wordform"], data["prefix"], morph, data["genres"], strict=True)
            ),
        )
    db.executemany(
        f"INSERT INTO morph VALUES ({', '.join('?' * (len(morph_columns) + 1))})",  # noqa: S608  # question marks
        ((i, *m) for m, i in morphs.items()),
    )
    db.executescript("""
        CREATE TABLE spelling (spelling, id, PRIMARY KEY (spelling, id)) WITHOUT ROWID;
        INSERT INTO spelling SELECT * FROM forms ORDER BY spelling, id; DROP TABLE forms; VACUUM;""")
