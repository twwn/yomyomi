"""Builds japanese.db for yomyomi: pitch accents of words, and meanings and readings of kanji.

usage: build-japanese.py OUT.db KANJIDIC2.xml.gz KANJIUM.txt

Kanjium (CC BY-SA 4.0) has the accents, KANJIDIC2 (CC BY-SA 4.0, EDRDG) the kanji. An accent is
the number of the mora after which the pitch falls, 0 for none; several are separated by
commas, the usual one first.

~/.config/yomyomi/accents.tsv can hold accents from another source, which then come first:
word, reading in kana, accents and the name of the source, separated by tabs. An empty word
stands for all words with this reading. See docs/settings.md.
"""

import gzip
import os
import re
import sqlite3
import sys
import unicodedata
import xml.etree.ElementTree as ET

out, kanjidic, kanjium = sys.argv[1:]
OWN = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "yomyomi", "accents.tsv")
SMALL = "ャュョァィゥェォヮゃゅょぁぃぅぇぉゎ"


def hiragana(s):
    return "".join(chr(ord(c) - 96) if "ァ" <= c <= "ヶ" else c for c in unicodedata.normalize("NFKC", s))


def length(kana):
    return len(re.sub(f"[{SMALL}]", "", kana))


rows, known = [], set()


def add(spelling, reading, accents, source):
    key = spelling, hiragana(reading or spelling)
    accents = [a for a in re.findall(r"\d+", accents) if int(a) <= length(key[1])]  # some are slips
    if accents and key not in known:
        rows.append((*key, ",".join(dict.fromkeys(accents)), source))
        known.add(key)


if os.path.exists(OWN):
    with open(OWN, encoding="utf-8") as f:
        for line in f:
            if len(columns := line.rstrip("\n").split("\t")) >= 3:
                spelling, reading, accents, source = [*columns, "own"][:4]
                add(spelling, reading, accents, source)
own = len(rows)
with open(kanjium, encoding="utf-8") as f:
    for line in f:
        spelling, reading, accents = line.rstrip("\n").split("\t")
        add(spelling, reading, accents, "Kanjium")

kanji = []
with gzip.open(kanjidic) as xml:
    characters = ET.parse(xml).getroot().iter("character")  # noqa: S314  # from edrdg.org over https
for c in characters:
    readings = {t: [r.text for r in c.iter("reading") if r.get("r_type") == t] for t in ("ja_on", "ja_kun")}
    meanings = [m.text for m in c.iter("meaning") if not m.get("m_lang")]
    if meanings or any(readings.values()):
        kanji.append(
            (
                c.findtext("literal"),
                "; ".join(meanings),
                " ".join(readings["ja_on"]),
                " ".join(readings["ja_kun"]),
                c.findtext("misc/grade"),
                c.findtext("misc/stroke_count"),
            )
        )

new = f"{out}.new"
if os.path.exists(new):
    os.unlink(new)
db = sqlite3.connect(new)
db.executescript("""
    CREATE TABLE accent (word TEXT, kana TEXT, accents TEXT, source TEXT);
    CREATE TABLE kanji (kanji TEXT PRIMARY KEY, meanings TEXT, ons TEXT, kuns TEXT, grade INT, strokes INT);""")
db.executemany("INSERT INTO accent VALUES (?,?,?,?)", rows)
db.executemany("INSERT INTO kanji VALUES (?,?,?,?,?,?)", kanji)
db.executescript("CREATE INDEX accent_word ON accent (word, kana); CREATE INDEX accent_kana ON accent (kana);")
db.commit()
db.close()
os.replace(new, out)
print(
    f"{len(rows) - own} accents from Kanjium"
    + f", {own} from {OWN}" * bool(own)
    + f"; {len(kanji)} kanji ({sum(bool(k[1]) for k in kanji)} with meanings); {os.path.getsize(out) // 1048576} MB"
)
