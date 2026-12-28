"""The files of the repository agree with each other."""

import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO, SHARE

VERSIONS = json.loads((SHARE / "versions.json").read_text(encoding="utf-8"))


def names(path):
    return [
        re.split("[=@ ]", x)[0].lower()
        for x in path.read_text(encoding="utf-8").splitlines()
        if x and not x.startswith("#")
    ]


def test_packages():
    assert names(REPO / "requirements.in") == [p.lower() for p in VERSIONS["packages"]]
    assert set(names(REPO / "requirements.in")) <= set(names(REPO / "constraints.txt"))


def test_versions():
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", VERSIONS["date"])
    for m in VERSIONS["models"]:
        assert re.fullmatch("[0-9a-f]{40}", m["rev"]), m["repo"]
        assert m.get("lang") in (None, "ja", "he") and m["for"]
    assert re.fullmatch("[0-9a-f]{40}", VERSIONS["git"]["rev"])
    assert all(re.fullmatch("[0-9a-f]{64}", VERSIONS[x]["sha256"]) for x in ("voicevox", "mecari"))


def test_every_part_is_in_the_licence_list():
    text = (REPO / "THIRD-PARTY.md").read_text(encoding="utf-8").lower()
    parts = [m["repo"] for m in VERSIONS["models"]] + [
        VERSIONS["git"]["repo"],
        *VERSIONS["packages"],
        "JMdict",
        "KANJIDIC2",
        "Kanjium",
        "Mecari",
        "VOICEVOX",
    ]
    assert [p for p in parts if p.lower() not in text] == []


@pytest.mark.parametrize("folder", ["test/recorded", "docs/images"])
def test_every_file_is_in_the_table_of_its_folder(folder):
    """The table names the licence or the source."""
    text = (REPO / folder / "README.md").read_text(encoding="utf-8")
    data = [p.name for p in (REPO / folder).iterdir() if p.suffix not in (".md", ".py") and p.is_file()]
    assert data and [name for name in data if f"`{name}`" not in text] == []


def files():
    """Without .git, .venv and the caches of tools."""
    for folder, folders, found in os.walk(REPO):
        folders[:] = [d for d in folders if d == ".github" or not d.startswith((".", "__"))]
        yield from (Path(folder) / name for name in found if name == ".coveragerc" or not name.startswith(".coverage"))


def pages():
    return sorted(p for p in files() if p.suffix == ".md")


@pytest.mark.parametrize("page", pages(), ids=lambda p: str(p.relative_to(REPO)))
def test_links_to_files(page):
    text = page.read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(r'(?:src|href)="([^"]+)"', text)
    for link in links:
        path, _, anchor = link.partition("#")
        if "://" in link or link.startswith("mailto:"):
            continue
        target = page.parent / path if path else page
        assert target.exists(), link
        if anchor:
            headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf-8"), re.MULTILINE)
            assert anchor in {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}, link


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
@pytest.mark.parametrize("name", ["mecari.js", "page.html", "strip.html"])
def test_javascript(name, tmp_path):
    text = (SHARE / name).read_text(encoding="utf-8")
    if name.endswith(".html"):
        text = (
            "\n".join(re.findall(r"<script[^>]*>(.*?)</script[^>]*>", text, re.DOTALL | re.IGNORECASE))
            .replace("@LOOKUP@", "{}")
            .replace("@LANGUAGES@", "[]")
        )
        assert text.strip()
    (tmp_path / "x.js").write_text(text, encoding="utf-8")
    r = subprocess.run(["node", "--check", tmp_path / "x.js"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# would be there twice: left alone, with a message
@pytest.mark.parametrize(
    "before, after",
    [
        (None, 'languages = ["he"]\n'),
        ('font = "Inter"\n', 'languages = ["he"]\nfont = "Inter"\n'),
        ('# mine\nlanguages = [\n  "ja",\n  "he",\n]\nthreads = 4\n', '# mine\nlanguages = ["he"]\nthreads = 4\n'),
        ('  languages = ["ja"]\n', 'languages = ["he"]\n'),
        ('[lookup.ja]\nlanguages = ["ja"]\n', 'languages = ["he"]\n[lookup.ja]\nlanguages = ["ja"]\n'),
        ('languages = "ja"\n', 'languages = "ja"\n'),
    ],
)
def test_only_one_language(tmp_path, before, after):
    """The installer writes this setting before it looks at the system, which may lack everything."""
    folder, elsewhere = tmp_path / "config dir/yomyomi", tmp_path / "elsewhere.toml"
    folder.mkdir(parents=True)
    if before:
        elsewhere.write_text(before)
        (folder / "settings.toml").symlink_to(elsewhere)  # as managers of dotfiles do
    subprocess.run(
        [REPO / "install.sh", "--only", "he", "check"],
        env={**os.environ, "XDG_CONFIG_HOME": str(folder.parent)},
        capture_output=True,
    )
    assert (folder / "settings.toml").read_text() == after and (folder / "settings.toml").is_symlink() == bool(before)


@pytest.mark.skipif(not (shutil.which("luac") or shutil.which("luajit")), reason="Lua is not installed")
def test_lua():
    command = ["luac", "-p"] if shutil.which("luac") else ["luajit", "-bl"]
    r = subprocess.run([*command, REPO / "share/mpv/yomyomi.lua"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_nothing_private():
    """Paths of a developer's computer."""
    for path in files():
        if path.suffix not in (".png", ".avif", ".flac", ".xz"):
            assert not re.search(r"/home/\w+/", path.read_text(encoding="utf-8")), path


def test_the_windows_need_nothing_from_the_venv():
    """They run in the system's Python."""
    parts = (
        "capture",
        "compositor",
        "desktop",
        "webpage",
        "window",
        "settings",
        "log",
        "version",
        "languages",
        "subtitles",
        "lyrics",
    )
    named = (REPO / "AGENTS.md").read_text(encoding="utf-8")
    assert [part for part in parts if f"`{part}.py`" not in named] == []
    allowed = {*sys.stdlib_module_names, "gi", "cairo", "yomi"}
    for path in (REPO / "bin/yomyomi", SHARE / "strip.py", *(SHARE / f"yomi/{p}.py" for p in parts)):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                assert {x.name.split(".")[0] for x in node.names} <= allowed, path
                assert not any(x.name.startswith("yomi.") for x in node.names), path  # from yomi import ...
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                ours = module.removeprefix("yomi").lstrip(".") if node.level or module.startswith("yomi") else None
                if ours is None:
                    assert module.split(".")[0] in allowed, path
                else:
                    assert ({ours} if ours else {x.name for x in node.names}) <= set(parts), path


def test_errors_go_through_log_py():
    """Else a text of the user could get into the journal: docs/privacy.md, Logs."""
    apart = "log.py", "settings.py", "selftest.py", "examples.py", "build-himotoki.py", "build-japanese.py"
    for path in (REPO / "bin/yomyomi", *SHARE.glob("*.py"), *SHARE.glob("yomi/*.py")):
        if path.name not in apart:
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"file=sys\.stderr|sys\.stderr\.write|import (traceback|logging)\b", text), path


def test_the_docs_name_the_checks_that_run_on_github():
    text = (REPO / "docs/development.md").read_text(encoding="utf-8")
    block = re.search(r"^## Checks\n\n```bash\n(.+?)```", text, re.MULTILINE | re.DOTALL)[1]
    named = [x.removeprefix("uv run --with-requirements .github/requirements/lint.txt ") for x in block.splitlines()]
    job = (REPO / ".github/workflows/tests.yml").read_text(encoding="utf-8").partition("\n  lint:\n")[2]
    runs = [
        re.sub(" --(check|output-format=github)$", "", x) for x in re.findall(r"^ +- run: (.+)$", job, re.MULTILINE)
    ]
    assert runs[0].startswith("python -m pip install")
    assert [x for x in named if "pytest" not in x] == runs[1:]


def test_all_name_the_same_python():
    """The version in install.sh is the one that counts."""
    (version,) = re.findall(r"uv venv .*--python (\S+)", (REPO / "install.sh").read_text(encoding="utf-8"))
    digits = version.replace(".", "")
    for path, says in {
        "bin/yomyomi-update": f'"(cp{digits}|',
        "ruff.toml": f'target-version = "py{digits}"',
        "mypy.ini": f"python_version = {version}",
        "README.md": f"[![Python {version}+]",
        "docs/development.md": f"--python-version {version}",
        "test/requirements.in": f"--python {version}",
        "AGENTS.md": f"--python {version}",
    }.items():
        assert says in (REPO / path).read_text(encoding="utf-8"), path
    texts = {
        path: path.read_text(encoding="utf-8") for path in files() if path.suffix in (".md", ".yml", ".txt", ".sh")
    }
    said = {
        (path.name, x)
        for path, text in texts.items()
        for line in text.splitlines()
        if not line.startswith("  - Too old: ")  # docs/install.md: systems with an older one
        for x in re.findall(r"[Pp]ython[ -](?:version:? )?\"?(3\.\d+)", line)
    }
    assert ("privacy.md", version) in said and {x for _, x in said} == {version}, said


def keys_in(page, heading):
    """Those of the table below this heading."""
    table = (REPO / "docs" / page).read_text(encoding="utf-8").split(f"## {heading}\n")[1].split("\n## ")[0]
    rows = [line.split(" | ")[0] for line in table.splitlines() if " | " in line]
    return {key for row in rows for key in re.findall(r"`([^`]+)`", row)}


def test_every_key_of_the_window_is_documented():
    script = (SHARE / "page.html").read_text(encoding="utf-8")
    keys = re.search(r"const f = \{(.+?)\}\[e\.key\]", script)[1]
    named = {a or b for a, b in re.findall(r'(?:^|, )(?:"(.)"|(\w)): ', keys)}
    assert len(named) > 15
    others = {"Space", "Ctrl+c", "Tab", "Enter", "Escape"}  # not in that list
    assert keys_in("window.md", "Keys") == named - {" "} | others


def test_every_key_over_a_video_is_documented():
    script = (REPO / "share/mpv/yomyomi.lua").read_text(encoding="utf-8")
    tables = re.findall(r"^local (?:KEYS|STEPS|SIZES) = \{(.+?)\}", script, re.MULTILINE | re.DOTALL)
    named = {key for table in tables for key in re.findall(r'\["(.+?)"\]', table)}
    documented = {
        key.replace("Left", "LEFT").replace("Right", "RIGHT").replace("Up", "UP")
        for key in keys_in("videos.md", "Keys")
    }
    assert len(named) > 8 and documented == named | {"z", "Z"}  # these two are mpv's


def test_the_website_has_every_page():
    """And the lists of the pages name them all, in the order of its sidebar."""
    settings = (REPO / ".github/pages/_config.yml").read_text(encoding="utf-8")
    order = re.findall(r"path: ([\w./-]+)\}, values: \{(?:title: \w+, )?nav_order: (\d+)\}", settings)
    assert [int(number) for _, number in order] == list(range(1, len(order) + 1))
    manual = [Path(path).name for path, _ in order if path.startswith("docs/")]
    assert sorted(manual) == sorted(p.name for p in (REPO / "docs").glob("*.md") if p.name != "README.md")
    for page, link in (
        (REPO / "docs/README.md", r"^- \[.+?\]\((\w+\.md)\)"),
        (REPO / "README.md", r"^- \[.+?\]\(docs/(\w+\.md)\) –"),
    ):
        assert re.findall(link, page.read_text(encoding="utf-8"), re.MULTILINE) == manual, page


def test_the_keys_in_the_docs_are_those_of_the_examples():
    text = (REPO / "docs/install.md").read_text(encoding="utf-8")
    for name in "sway.conf", "hyprland.lua", "niri.kdl", "labwc.xml":
        _, lines = (REPO / "examples" / name).read_text(encoding="utf-8").split("\n\n", 1)
        assert lines in text, name


def test_every_release_has_its_notes():
    """The page of a release on GitHub cannot follow a link that starts from a folder."""
    script = REPO / ".github/scripts/release-notes.py"
    changelog = (REPO / "ChangeLog.md").read_text(encoding="utf-8")
    for version in re.findall("^## (.+)$", changelog, re.MULTILINE):
        notes = subprocess.run(
            [sys.executable, script, version], capture_output=True, encoding="utf-8", check=True
        ).stdout
        assert "\n## " not in notes
        assert [x for x in re.findall(r"\]\(([^)]+)\)", notes) if not x.startswith("https://")] == []
    unknown = subprocess.run([sys.executable, script, "1.0"], capture_output=True, encoding="utf-8")
    assert unknown.returncode == 1 and "no section 1.0" in unknown.stderr
