"""Atheris looks for files with lyrics or subtitles that yomyomi cannot read: others have made them, and they may be
damaged. Any exception is a finding, and so is a line whose times make no sense.

docs/development.md#fuzzing says how to run it. .github/workflows/fuzzing.yml does."""

import os
import sys
import tempfile
from pathlib import Path

import atheris

SHARE = Path(__file__).resolve().parent.parent / "share/yomyomi"
# Before yomi is imported: neither the developer's own settings nor an installed yomyomi take part
folder = tempfile.TemporaryDirectory(prefix="yomyomi-fuzz.")
os.environ.update(
    XDG_CONFIG_HOME=f"{folder.name}/config", XDG_STATE_HOME=f"{folder.name}/state", YOMYOMI_BASE=str(SHARE)
)
sys.path.insert(0, str(SHARE))
with atheris.instrument_imports(include=["yomi"]):
    from yomi import lyrics, subtitles


def check(lines):
    """What strip.py and prepare.py count on: a time that passes, a text, one of eight colours, and the order."""
    for start, end, text, *voice in lines:
        if not (-1e6 < start < end < 1e6 and text.strip() and {*voice} <= {None, *range(8)}):
            raise ValueError(f"not a line: {start} {end} {text!r} {voice}")
    starts = [x[0] for x in lines]
    if starts != sorted(starts):
        raise ValueError(f"not in order: {starts}")


def read(data):
    file = Path(folder.name, "file")
    file.write_bytes(data)
    with open(subtitles.in_unicode(str(file), folder.name), encoding="utf-8-sig", errors="replace") as f:
        text = f.read()
    for lines in lyrics.parse_lrc(text).values():
        check(lines)
        if not lines or lines[0][0] < 0:  # without lines it would hide the next file
            raise ValueError(f"nothing, or before the beginning: {lines}")
    check(subtitles.parse_ass(text))


if __name__ == "__main__":
    atheris.Setup(sys.argv, read)
    atheris.Fuzz()
