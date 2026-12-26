"""No text of the user in a log, unless `debug = true` asks for it."""

import errno
import os
import subprocess
import sys

import pytest
from conftest import SHARE
from yomi import log

PRIVATE = "秘密の文"


def fail(kind=ValueError):
    try:
        raise KeyError(PRIVATE)
    except KeyError as e:
        raise kind(PRIVATE) from e


def told(capsys, job, *arguments):
    try:
        job(*arguments)
    except Exception as e:
        log.wrong("here", e)
    return capsys.readouterr().err


def test_what_failed_and_where_but_not_the_message(capsys):
    first, second = told(capsys, fail).splitlines()
    assert first.startswith("here: KeyError at test_log.py:") and second.startswith("here: ValueError at test_log.py:")
    assert " > test_log.py:" in second  # the way there
    assert PRIVATE not in first + second


def test_what_the_system_says_is_kept_without_the_name(capsys):
    text = told(capsys, open, f"/nowhere/{PRIVATE}")
    assert f"FileNotFoundError ({os.strerror(errno.ENOENT)}) at" in text and PRIVATE not in text


def test_with_debug_everything_is_told(capsys, monkeypatch):
    monkeypatch.setattr(log, "DEBUG", True)
    text = told(capsys, fail)
    assert "Traceback" in text and PRIVATE in text


def test_into_a_file(tmp_path):
    with open(tmp_path / "x.log", "w", encoding="utf-8") as f:
        log.wrong("here", ValueError(PRIVATE), f)
        log.note("loaded", f)
    assert (tmp_path / "x.log").read_text(encoding="utf-8") == "here: ValueError at an unknown place\nloaded\n"


PROGRAM = f"""
import os, subprocess, sys, threading
sys.path.insert(0, {str(SHARE)!r})
from yomi import log
log.begin(models=MODELS)
print("{PRIVATE}")
print("{PRIVATE}", file=sys.stderr)
os.write(2, "{PRIVATE}".encode())  # as a library in C
subprocess.run(["sh", "-c", "echo {PRIVATE} >&2"])
def fail():
    raise ValueError("{PRIVATE}")
class Left:
    def __del__(self):
        fail()
thread = threading.Thread(target=fail)
thread.start()
thread.join()
Left()
log.note("loaded")
fail()
"""


@pytest.mark.parametrize("debug, models", [(False, True), (False, False), (True, True)])
def test_a_whole_program(tmp_path, debug, models):
    (tmp_path / "yomyomi").mkdir()
    (tmp_path / "yomyomi/settings.toml").write_text(f"debug = {str(debug).lower()}\n", encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-B", "-c", PROGRAM.replace("MODELS", str(models))],
        capture_output=True,
        text=True,
        env={"XDG_CONFIG_HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "PYTHONUTF8": "1"},
    )
    assert r.returncode == 1 and "loaded\n" in r.stderr
    if debug:
        assert PRIVATE in r.stdout and r.stderr.count(f"ValueError: {PRIVATE}") == 3
        return
    for begin in "a thread ended", "left aside", "ended":
        assert f"\n{begin}: ValueError at " in f"\n{r.stderr}"
    if models:
        assert PRIVATE not in r.stdout + r.stderr
