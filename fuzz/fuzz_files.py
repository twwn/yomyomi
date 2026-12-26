"""Atheris looks for files with lyrics or subtitles that yomyomi cannot read: others have made them, and they may be
damaged. Any exception is a finding, and so is a line whose times make no sense.

docs/development.md#fuzzing says how to run it. .github/workflows/fuzzing.yml does."""

import math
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
    for start, end, text, *_ in lines:
        if not (math.isfinite(start) and math.isfinite(end) and start <= end and text.strip()):
            raise ValueError(f"not a line: {start} {end} {text!r}")


def read(data):
    text = data.decode("utf-8", "replace")
    for lines in lyrics.parse_lrc(text).values():
        check(lines)
    check(subtitles.parse_ass(text))


if __name__ == "__main__":
    atheris.Setup(sys.argv, read)
    atheris.Fuzz()
