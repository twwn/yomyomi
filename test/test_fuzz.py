"""fuzz/fuzz_files.py, here without Atheris: it still runs, it notices what it is there for, and it finds nothing in
the files of fuzz/corpus. Those that once broke something are among them."""

import contextlib
import os
import sys
import types

import pytest
from conftest import REPO, load


@pytest.fixture
def target(monkeypatch):
    atheris = types.ModuleType("atheris")
    atheris.instrument_imports = lambda **_: contextlib.nullcontext()
    monkeypatch.setitem(sys.modules, "atheris", atheris)
    monkeypatch.setattr(sys, "path", [*sys.path])
    for name in "XDG_CONFIG_HOME", "XDG_STATE_HOME", "YOMYOMI_BASE":  # it sets them
        monkeypatch.setenv(name, os.environ[name])
    found = load(REPO / "fuzz/fuzz_files.py")
    yield found
    found.folder.cleanup()


def test_the_corpus_can_be_read(target):
    files = sorted((REPO / "fuzz/corpus").iterdir())
    assert files
    for file in files:
        target.read(file.read_bytes())


@pytest.mark.parametrize(
    "lines",
    [
        [(1.0, 1.0, "猫")],
        [(1.0, float("inf"), "猫")],
        [(float("nan"), 2.0, "猫")],
        [(1.0, 2.0, " ")],
        [(1.0, 2.0, "猫", 8)],
        [(3.0, 4.0, "猫"), (1.0, 2.0, "犬")],
    ],
)
def test_what_is_a_finding(target, lines):
    target.check([(1.0, 2.0, "猫", None), (1.0, 2.0, "犬", 7)])
    with pytest.raises(ValueError, match="not"):
        target.check(lines)
