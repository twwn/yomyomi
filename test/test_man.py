"""The man pages say what the programs do: their options, keys, settings, variables and files are compared with the code."""

import argparse
import json
import re
import shutil
import subprocess
import tomllib

import pytest
from conftest import REPO, SHARE, load
from test_repo import keys_in
from yomi import settings

PAGES = {path.name: path.read_text(encoding="utf-8") for path in (REPO / "share/man").glob("man?/*")}
SOURCES = {
    path: path.read_text(encoding="utf-8")
    for path in (
        *(REPO / "bin").iterdir(),
        REPO / "share/mpv/yomyomi.lua",
        *SHARE.glob("*.py"),
        *SHARE.glob("yomi/*.py"),
    )
}
ESCAPES = {r"\-": "-", r"\(ti": "~", r"\(dq": '"', r"\&": ""}
STATE = "~/.local/state/yomyomi/"


def plain(text):
    for escape, letter in ESCAPES.items():
        text = text.replace(escape, letter)
    assert "\\" not in text, text
    return text


def section(page, name):
    """What stands below this heading, with the parts of a section."""
    kind, text = re.search(rf"^\.(S[hs]) {name}\n(.+)", PAGES[page], re.MULTILINE | re.DOTALL).groups()
    return re.split(r"^\.S[hs] " if kind == "Ss" else r"^\.Sh ", text, flags=re.MULTILINE)[0]


def marked(macro, text):
    """What stands behind this macro, at the beginning of a line or in an item: {"XDG_CONFIG_HOME", ...}"""
    found = re.findall(rf"^\.(?:It )?{macro} (.+)$", text, re.MULTILINE)
    return {word for line in found for word in plain(line).split()} - {macro, *",.:"}


def test_every_command_has_a_page():
    assert {name for name in PAGES if name.endswith(".1")} == {f"{path.name}.1" for path in (REPO / "bin").iterdir()}
    for name, text in PAGES.items():
        stem, number = name.rsplit(".", 1)
        title, called = re.search(r"^\.Dt (.+)$", text, re.MULTILINE)[1], section(name, "NAME")
        assert plain(title) == f"{stem.upper()} {number}" and plain(called).startswith(f".Nm {stem}\n.Nd ")


def test_the_pages_that_they_name_exist():
    for name, text in PAGES.items():
        named = {".".join(x) for x in re.findall(r"^\.Xr (yomyomi\S*) (\d)", text.replace(r"\-", "-"), re.MULTILINE)}
        assert named and named <= set(PAGES), name


@pytest.mark.skipif(not shutil.which("groff"), reason="groff is not installed")
@pytest.mark.parametrize("name", PAGES)
def test_groff_has_no_complaints(name):
    r = subprocess.run(["groff", "-mdoc", "-Tutf8", "-ww", "-z"], input=PAGES[name], capture_output=True, text=True)
    assert (r.returncode, r.stderr) == (0, "") and PAGES[name].isascii()


# --- options ---
class Asked(Exception):
    pass


def parser(monkeypatch, name):
    """The one that the command makes."""

    def parse_args(self, *_):
        raise Asked(self)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", parse_args)
    if name == "yomyomi-subs":
        pytest.importorskip("requests")
    module = load(SHARE / "prepare.py" if name == "yomyomi-subs" else REPO / "bin" / name)
    with pytest.raises(Asked) as asked:
        module.options([]) if name == "yomyomi" else module.main()
    return asked.value.args[0]


@pytest.mark.parametrize("name", ["yomyomi", "yomyomi-subs", "yomyomi-update"])
def test_every_option(monkeypatch, name):
    documented = {}
    for head, text in re.findall(
        r"^\.It (Fl .+)\n((?:(?!\.It |\.El).*\n)*)", section(f"{name}.1", "OPTIONS"), re.MULTILINE
    ):
        flags, _, value = plain(head).removeprefix("Fl ").partition(" Ar ")
        documented[frozenset(f"-{x}" for x in flags.split(" , "))] = bool(value), marked("Cm", text)
    there = {
        frozenset(action.option_strings): (action.nargs != 0, set(action.choices or ()))
        for action in parser(monkeypatch, name)._actions
        if action.option_strings and "--area" not in action.option_strings  # bin/yomyomi gives it to itself
    }
    assert len(there) > 4 and documented == there


# --- keys ---
def test_every_key():
    """test_repo.py compares those of docs/ with the code."""
    window, video = (section("yomyomi.1", name).split("\n.El\n")[0] for name in ("Keys", "VIDEOS"))
    assert marked("Ic", window) == keys_in("window.md", "Keys")
    assert marked("Ic", video) == keys_in("videos.md", "Keys")


# --- settings ---
def test_every_setting_with_its_preset():
    text = section("yomyomi.5", "SETTINGS")
    heads = [plain(x) for x in re.findall(r"^\.It Ic (.+)$", text, re.MULTILINE)]
    named = [x.split(" = ")[0] for x in heads]
    assert sorted(named) == sorted(name.lower() for name in settings.PRESETS)
    tables = re.findall(r"^\.Bd -literal\n(.+?)^\.Ed$", text, re.MULTILINE | re.DOTALL)
    said = tomllib.loads("\n".join([*(x for x in heads if " = " in x), *map(plain, tables)]))
    # the preset of threads depends on the computer
    known = {name.lower(): value for name, value in settings.PRESETS.items() if name != "THREADS"}
    assert said == json.loads(json.dumps(known))


def test_the_examples_are_right(tmp_path, capsys):
    examples = re.findall(
        r"^\.Bd -literal[^\n]*\n(.+?)^\.Ed$", section("yomyomi.5", "EXAMPLES"), re.MULTILINE | re.DOTALL
    )
    for text in map(plain, examples):
        (tmp_path / "settings.toml").write_text(text, encoding="utf-8")
        assert len(settings.own(str(tmp_path / "settings.toml"), settings.PRESETS)) == 2
    assert len(examples) == 2 and not capsys.readouterr().err


# --- variables and files ---
def test_every_variable():
    used = {
        name
        for text in SOURCES.values()
        for name in re.findall(r'(?:environ(?:\.get)?|getenv|\be\.get|\bvalue)[\[(][\'"]([A-Z][A-Z0-9_]+)', text)
        + re.findall(r"\$\{([A-Z_]+):-", text)
    }
    of_the_system = {"HOME", "PATH"}
    # or asked for by them, for programs that they start
    set_by_the_programs = {"DISPLAY", "GDK_BACKEND", "GDK_GL", "HIMOTOKI_DATA_DIR", "SQLITE_TMPDIR"}
    documented = set().union(*(marked("Ev", section(name, "ENVIRONMENT")) for name in PAGES))
    assert documented == used - of_the_system - set_by_the_programs


def test_every_file_that_is_kept():
    kept = {
        name
        for text in SOURCES.values()
        for name in re.findall(r'(?:path\.join\(STATE, |\{STATE\}/|STATE \.\. |remembered\()"?([a-z][\w.-]+)"', text)
    } | {f"model-{lang}" for lang in settings.LLM}
    documented = set()
    for name in PAGES:
        if "\n.Sh FILES\n" in PAGES[name]:
            for path in marked("Pa", section(name, "FILES")):
                if path.startswith(STATE):
                    documented.add(path.removeprefix(STATE))
                elif "/" not in path and not path.endswith(".service"):  # beside one whose folder is named
                    documented.add(path)
    assert len(kept) > 10 and documented == kept


@pytest.mark.parametrize(
    "arguments, says",
    [(["-t", ""], "there is no text"), (["-t", " "], "there is no text"), (["-i", ""], "cannot read")],
)
def test_nothing_to_read_ends_with_one(monkeypatch, arguments, says):
    """And does not start to select an area."""
    command = load(REPO / "bin/yomyomi")
    monkeypatch.setattr(command, "wake", lambda *_: pytest.fail("the models are loaded"))
    monkeypatch.setattr(command, "select", lambda: pytest.fail("an area is selected"))
    monkeypatch.setattr("sys.argv", ["yomyomi", *arguments])
    with pytest.raises(SystemExit, match=says):
        command.main()
