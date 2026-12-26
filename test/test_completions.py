"""The completions offer what the commands take. Each is asked for in its own shell."""

import json
import os
import pty
import re
import select
import shutil
import subprocess
import time

import pytest
from conftest import REPO
from test_man import parser

FOLDER = REPO / "share/completions"
LOADER = "/usr/share/bash-completion/bash_completion"
COMMANDS = "yomyomi", "yomyomi-subs", "yomyomi-update"
OPTION = r"(?<![\w-])--?[a-z][a-z-]*"


@pytest.fixture
def home(tmp_path):
    for name in "one.mkv", "two [2].mkv":
        (tmp_path / name).write_text("")
    return tmp_path


def run(home, *command):
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "LC_ALL": "C.UTF-8", "TERM": "dumb"}
    return subprocess.run(command, cwd=home, env=env, capture_output=True, text=True, timeout=30).stdout


def bash(home, line, _):
    words = line.split(" ")
    quoted = " ".join(f"'{w}'" for w in words)
    return run(
        home, "bash", "--norc", "-c",
        f"source {LOADER}; source '{FOLDER}/yomyomi.bash'; COMP_LINE='{line}' COMP_POINT={len(line)} COMP_WORDS=({quoted}) "
        f"COMP_CWORD={len(words) - 1}; _comp_cmd_yomyomi '{words[0]}' '{words[-1]}' '{words[-2]}'; printf '%s\\n' \"${{COMPREPLY[@]}}\"",
    )  # fmt: skip


def fish(home, line, _):
    said = run(home, "fish", "--no-config", "-c", f"source '{FOLDER}/{line.split()[0]}.fish'; complete -C '{line}'")
    return "\n".join(x.split("\t")[0] for x in said.splitlines())


def nu(home, line, _):
    script = home / "line.nu"
    text = f"source '{FOLDER}/yomyomi.nu'\n{line}"
    script.write_text(text, encoding="utf-8")
    return "\n".join(json.loads(run(home, "nu", "-n", "--ide-complete", str(len(text)), str(script)))["completions"])


def zsh(home, line, wanted):
    """It completes only at a terminal."""
    terminal, its = pty.openpty()
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "LC_ALL": "C.UTF-8", "TERM": "dumb"}
    shell = subprocess.Popen(
        ["setsid", "--ctty", "zsh", "-f", "-i"], cwd=home, env=env, stdin=its, stdout=its, stderr=its
    )
    os.close(its)

    def read(done):
        said, end = "", time.monotonic() + 20
        while time.monotonic() < end and not done(said):
            if select.select([terminal], [], [], 0.1)[0]:
                said += os.read(terminal, 65536).decode(errors="replace")
        return said

    try:
        ready = f"fpath=('{FOLDER}' $fpath); autoload -Uz compinit; compinit -u -D; setopt no_list_ambiguous; PS1='REA''DY>'\n"
        os.write(terminal, ready.encode())
        read(lambda said: "READY>" in said)
        os.write(terminal, line.encode() + b"\x04")  # Ctrl+d: list them
        return read(lambda said: all(x in said.partition("\n")[2] for x in wanted))
    finally:
        os.close(terminal)  # ends it
        shell.wait(10)


SHELLS = [
    pytest.param(bash, marks=pytest.mark.skipif(not os.path.exists(LOADER), reason="not installed: bash-completion")),
    pytest.param(zsh, marks=pytest.mark.skipif(not shutil.which("zsh"), reason="zsh is not installed")),
    pytest.param(fish, marks=pytest.mark.skipif(not shutil.which("fish"), reason="fish is not installed")),
    *(
        [nu] if shutil.which("nu") else []
    ),  # Ubuntu has none, and there no test may be left out: the next test reads the file
]


def options(monkeypatch, name):
    return {
        x
        for action in parser(monkeypatch, name)._actions
        for x in action.option_strings
        if x != "--area"  # bin/yomyomi gives it to itself
    }


@pytest.mark.parametrize("name", COMMANDS)
def test_nushell_knows_every_option(monkeypatch, name):
    text = (FOLDER / "yomyomi.nu").read_text(encoding="utf-8")
    signature = re.search(rf"extern {name} \[\n(.+?)^    \]", text, re.MULTILINE | re.DOTALL)[1]
    found = re.findall(r"^\s+(--[a-z-]+)(?:\((-\w)\))?", signature, re.MULTILINE)
    assert {x for pair in found for x in pair if x} == options(monkeypatch, name)


@pytest.mark.parametrize("name", COMMANDS)
@pytest.mark.parametrize("shell", SHELLS)
def test_every_option_is_offered(monkeypatch, home, shell, name):
    wanted = options(monkeypatch, name)
    assert set(re.findall(OPTION, shell(home, f"{name} -", wanted))) == wanted


@pytest.mark.parametrize(
    "line, wanted, others",
    [
        ("yomyomi -l ", ["ja", "he"], ["one"]),
        ("yomyomi --direction ", ["v", "h", "auto"], ["one"]),
        ("yomyomi-subs -l ", ["ja", "he"], ["one"]),
        ("yomyomi -i ", ["one.mkv", "two"], []),
        ("yomyomi-subs -n ", ["one.mkv", "two"], []),
        ("yomyomi-update --adopt ", ["one.mkv", "two"], []),
    ],
)
@pytest.mark.parametrize("shell", SHELLS)
def test_what_an_option_takes(home, shell, line, wanted, others):
    words = re.findall(r"[\w.]+", shell(home, line, wanted))
    assert set(wanted) <= set(words) and not {x for x in words if x.startswith(tuple(others))}


def test_nushell_still_expands_patterns(home):
    """With a type such as path, *.mkv would reach the program as it is."""
    assert "...videos: glob" in (FOLDER / "yomyomi.nu").read_text(encoding="utf-8")
    if not shutil.which("nu"):
        return
    command = home / "yomyomi-subs"
    command.write_text('#!/bin/sh\nprintf "%s|" "$@"\n', encoding="utf-8")
    command.chmod(0o755)
    line = f"source '{FOLDER}/yomyomi.nu'; $env.PATH = ['{home}' /usr/bin]; yomyomi-subs -n *.mkv 'two [2].mkv'"
    assert run(home, "nu", "-n", "-c", line) == "--no-translation|one.mkv|two [2].mkv|two [2].mkv|"
