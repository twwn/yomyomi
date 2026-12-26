"""Records what the models and dictionaries answer to share/yomyomi/examples.py, for test/test_examples.py.

usage: ~/.local/share/yomyomi/venv/bin/python -I test/recorded/record.py

After new examples, and after an update that changes what the self-test sees. It needs an installed yomyomi, and
the network for KANJIDIC and Kanjium. Settings, accents and kanji of your own stay out.
"""

import gzip
import json
import lzma
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHARE = HERE.parent.parent / "share/yomyomi"
INSTALLED = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "yomyomi"
KANJIDIC = "https://www.edrdg.org/kanjidic/kanjidic2.xml.gz"
ACCENTS = "https://raw.githubusercontent.com/mifunetoshiro/kanjium/master/data/source_files/raw/accents.txt"

folder = Path(tempfile.mkdtemp(prefix="yomyomi-record."))
os.environ["XDG_CONFIG_HOME"] = str(folder / "config")  # nothing of the user's
base = folder / "base"
shutil.copytree(SHARE, base, ignore=shutil.ignore_patterns("__pycache__"))
(base / "dictionaries").mkdir()
for path in [*INSTALLED.glob("dictionaries/himotoki.*"), *INSTALLED.glob("wordlist-*.db")]:
    (base / path.relative_to(INSTALLED)).symlink_to(path)
for name in "mecari", "models-folder", "dictionaries/ready":
    (base / name).symlink_to(INSTALLED / name)

print("fetching KANJIDIC and Kanjium")
for url, name in (KANJIDIC, "kanjidic2.xml.gz"), (ACCENTS, "accents.txt"):
    with urllib.request.urlopen(url, timeout=60) as answer:  # noqa: S310  # https
        (folder / name).write_bytes(answer.read())
built = [base / "dictionaries/japanese.db", folder / "kanjidic2.xml.gz", folder / "accents.txt"]
subprocess.run([sys.executable, "-I", base / "build-japanese.py", *built], check=True)
sys.path.insert(0, str(base))
from paddleocr_hebrew import heb_postprocess
from sqlalchemy import event
from sqlalchemy.engine import Engine
from yomi import dicta, dictionaries, homophones, mecari, ocr_hebrew, ocr_japanese, pronounce, readings, wordlist
from yomi.core import onnx_threads, to_hiragana

import examples

onnx_threads()
# of the columns of the Hebrew word list; its grammar comes as a whole
READ = "lex lex_maleh root poetry pre_modern_form aramaic tanakh rabbinic_rare loazi_word passive".split()
answers = {name: {} for name in ("parsed", "lemmas", "nikud", "stress", "words", "english")}
heard, compared, read, asked, looked_up = {}, {}, {}, set(), []


# --- the dictionaries: what is asked for, from the start ---
@event.listens_for(Engine, "before_cursor_execute")
def note_query(_connection, _cursor, statement, parameters, *_):
    if "conj_id" not in statement and len(parameters) < 1000:  # numbers of entries, but not the list of all old words
        asked.update(parameters)


# --- the models: what goes in and what comes out ---
def noted(name, real):
    """For a function that takes several sentences."""

    def note(sentences, *rest, **options):
        said = real(sentences, *rest, **options)
        answers[name].update(zip(sentences, said, strict=True))
        return said

    return note


model, _ = dicta.joint()
model.predict = noted("parsed", model.predict)
model, _ = dicta.menaked()
model.predict = noted("nikud", model.predict)
dicta.lemmas = dicta.reader(noted("lemmas", dicta.lemmas.__wrapped__))
sys.modules["yomi.hebrew"].lemmas = dicta.lemmas
stress = pronounce.phonikud()
marks, english, options, listen = stress.add_diacritics, pronounce.english, wordlist.word_options, mecari.ask


def with_marks(text):
    answers["stress"][text] = said = marks(text)
    return said


def in_english(word):
    answers["english"][word] = said = english(word)
    return said


def word_options(word):
    found = options(word)
    answers["words"][word] = [
        {
            "prefix": m.prefix,
            "wordform": m.wordform,
            "morph_anchor": m.morph_anchor,
            # what is not there is None, False or empty
            "row": {k: m.row[k] for k in READ if m.row[k]},
            "morph": {k: v for k, v in m.row["morph"]._asdict().items() if v},
        }
        for m in found
    ]
    return found


def ask(lines):
    said = listen(lines)
    heard.update(zip(lines, said, strict=True))
    return said


def as_read(sentence):
    read[sentence] = said = read_out(sentence)
    if said is None:
        sys.exit("the model for the readings does not answer: yomyomi-update --join")
    return said


def likelihoods(self, a, b, spellings):
    said = compare(self, a, b, spellings)
    compared[f"{self.text} {a}"] = {s: round(x, 2) for s, x in zip(spellings, said, strict=True)}
    return said


compare, homophones.Sentence.likelihoods = homophones.Sentence.likelihoods, likelihoods
read_out, readings.ask = readings.ask, as_read
stress.add_diacritics, pronounce.english, mecari.ask = with_marks, in_english, ask
for module in list(sys.modules.values()):
    if getattr(module, "word_options", None) is options:
        module.word_options = word_options


dictionaries.japanese_db().set_trace_callback(looked_up.append)


# --- the models for pictures: their answers in the order of the questions ---
def as_data(x):
    if isinstance(x, dict):
        return {k: as_data(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [as_data(v) for v in x]
    return x.item() if hasattr(x, "item") else x


def in_order(thing, name):
    real = getattr(thing, name)

    def note(*question, **options):
        global asking
        if asking:  # one of them asks another
            return real(*question, **options)
        asking = True
        said = real(*question, **options)
        asking = False
        told.append([name, json.loads(json.dumps(as_data(said)))])  # as it is now: it is changed later
        return said

    setattr(thing, name, note)


asking = False
in_order(ocr_japanese.meiki(), "look")
in_order(ocr_japanese.manga(), "read")
in_order(ocr_hebrew.hebrew_ocr(), "read_array")
in_order(ocr_hebrew.hebrew_ocr().rec, "rec_crops")
for name in "cluster_rows", "row_directions", "order_row", "fix_geresh_yod_text":
    in_order(heb_postprocess, name)
pictures = {}
for name, job, right in examples.PICTURES:
    told = pictures[name] = []
    got = job()
    if not (right(got) if callable(right) else got == right):
        sys.exit(f"wrong already with the models themselves: {name}: {got}")

results = {}
for name, job, right in examples.EXAMPLES + examples.READINGS:
    results[name] = got = job()
    if not (right(got) if callable(right) else got == right):
        sys.exit(f"wrong already with the models themselves: {name}: {got}")
print(len(results), "examples")


def write(name, data):
    """One entry per line, so that git shows what has changed."""
    lines = (f"{json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}" for k, v in data.items())
    (HERE / name).write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")


for name, said in answers.items():
    write(f"he-{name}.json", dict(sorted(said.items())))
write("ja-mecari.json", dict(sorted(heard.items())))
write("ja-readings.json", dict(sorted(read.items())))
write("ja-zenz.json", dict(sorted(compared.items())))
write("pictures.json", pictures)

# --- JMdict: the entries that were asked for, or whose spelling was, with all that belongs to them ---
db = sqlite3.connect(f"file:{INSTALLED}/dictionaries/himotoki.db?mode=ro", uri=True)
spellings, numbers = [x for x in asked if isinstance(x, str)], {x for x in asked if isinstance(x, int) and x > 999999}
db.executescript("CREATE TEMP TABLE want (seq INTEGER PRIMARY KEY); CREATE TEMP TABLE spelled (text PRIMARY KEY);")
db.executemany("INSERT OR IGNORE INTO spelled VALUES (?)", [(s,) for s in spellings])
db.executemany("INSERT OR IGNORE INTO want VALUES (?)", [(n,) for n in numbers])
for table in "kanji_text", "kana_text":
    db.execute(f"INSERT OR IGNORE INTO want SELECT seq FROM {table} WHERE text IN (SELECT text FROM spelled)")  # noqa: S608
db.execute('INSERT OR IGNORE INTO want SELECT "from" FROM conjugation WHERE seq IN want')
db.execute("INSERT OR IGNORE INTO want SELECT via FROM conjugation WHERE seq IN want AND via IS NOT NULL")
WHERE = dict.fromkeys(("entry", "kanji_text", "kana_text", "sense", "restricted_reading", "conjugation"), "seq IN want")
WHERE |= {"sense_prop": "seq IN want", "gloss": "sense_id IN (SELECT id FROM sense WHERE seq IN want)"}
WHERE |= dict.fromkeys(
    ("conj_prop", "conj_source_reading"), "conj_id IN (SELECT id FROM conjugation WHERE seq IN want)"
)
# himotoki asks some things without an order: SQLite's own depends on these statistics
WHERE["sqlite_stat1"] = "true"
rows = {table: db.execute(f"SELECT * FROM {table} WHERE {where}").fetchall() for table, where in WHERE.items()}  # noqa: S608
with lzma.open(HERE / "ja-jmdict.json.xz", "wt", encoding="utf-8", preset=9) as f:
    json.dump(rows, f, ensure_ascii=False)
print({table: len(found) for table, found in rows.items()})

# --- KANJIDIC and Kanjium: the kanji and the accents that were asked for, in the form that they are published in ---
db = dictionaries.japanese_db()
db.set_trace_callback(None)
kanji, words = set(), set()
for query in looked_up:
    found = db.execute(query.replace("SELECT accents", "SELECT word, kana")).fetchall()
    if "FROM kanji" in query:
        kanji.update(row["kanji"] for row in found)
    else:
        words.update(map(tuple, found))
with gzip.open(folder / "kanjidic2.xml.gz") as f:
    tree = ET.parse(f)  # noqa: S314  # from edrdg.org over https
root = tree.getroot()
for c in root.findall("character"):
    if c.findtext("literal") not in kanji:
        root.remove(c)
        continue
    for part in "codepoint", "radical", "dic_number", "query_code":
        for x in c.findall(part):
            c.remove(x)
(HERE / "ja-kanjidic2.xml").write_bytes(ET.tostring(root, encoding="utf-8") + b"\n")
with open(folder / "accents.txt", encoding="utf-8") as f:
    kept = [x for x in f if (x.split("\t")[0], to_hiragana(x.split("\t")[1] or x.split("\t")[0])) in words]
(HERE / "ja-kanjium.txt").write_text("".join(kept), encoding="utf-8")
print(len(kanji), "kanji,", len(kept), "accents")
shutil.rmtree(folder)
sys.stdout.flush()
os._exit(0)  # not all threads of the models would end
