"""install.sh in a home of its own. All programs that it calls by name are stand-ins: nothing is downloaded, and
neither systemd nor the desktop notice anything."""

import hashlib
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
ENGINE = "what is downloaded"
DOWNLOAD = f'while [ $# -gt 0 ]; do if [ "$1" = -o ]; then printf \'{ENGINE}\' > "$2"; fi; shift; done'
UNPACK = 'for x; do case $x in -o*) mkdir -p "${x#-o}/linux"; echo "#!" > "${x#-o}/linux/run"; chmod +x "${x#-o}/linux/run";; esac; done'
UV = 'if [ "$1" = venv ]; then for x; do :; done; mkdir -p "$x/bin"; cp "$0" "$x/bin/python"; fi'


class Installer:
    def __init__(self, tmp_path, programs):
        self.home, self.programs = tmp_path / "home", programs
        self.base, self.config = self.home / ".local/share/yomyomi", self.home / ".config"
        self.bin, self.engines = self.home / ".local/bin", self.home / ".local/opt"
        self.unit = self.config / "systemd/user/voicevox-engine.service"
        self.home.mkdir()
        idle = (
            "git ffmpeg setpriv systemd-run pw-play wl-paste slurp grim notify-send node espeak-ng mpv ollama systemctl"
        )
        for name in idle.split():
            programs.put(name)
        for name, script in {"curl": DOWNLOAD, "7z": UNPACK, "uv": UV, "fc-list": "echo Noto"}.items():
            programs.put(name, script)
        programs.put("nvidia-smi", "exit 1")
        # The system's Python may lack GTK. These also keep the installed programs from the desktop
        (tmp_path / "modules/gi").mkdir(parents=True)
        (tmp_path / "modules/gi/__init__.py").write_text("def require_version(*_): pass\n")
        self.gtk = tmp_path / "modules/gi/repository.py"
        self.gtk.write_text("Gtk = WebKit2 = GtkLayerShell = None\n")
        (tmp_path / "modules/cairo.py").write_text("")
        self.environment = {
            "HOME": str(self.home),
            "PATH": f"{programs.folder}:/usr/bin:/bin",
            "PYTHONPATH": str(tmp_path / "modules"),
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent",
            "LC_ALL": "C.UTF-8",
        }

    def __call__(self, *arguments, answer="", script=REPO / "install.sh"):
        r = subprocess.run([script, *arguments], env=self.environment, input=answer, capture_output=True, text=True)
        self.told = r.stdout + r.stderr
        return r.returncode

    def write(self, path, text="", executable=False):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755 if executable else 0o644)

    def has_program(self):
        """As if the section program had run."""
        self.programs.put("yomyomi-update", folder=self.bin)
        self.write(self.base / "versions.json", json.dumps(VERSIONS))


@pytest.fixture
def install(tmp_path, programs):
    return Installer(tmp_path, programs)


def test_the_program_replaces_an_earlier_one(install):
    install.write(install.base / "yomi/gone.py")  # a module that is no longer there
    install.write(install.base / "dictionaries/ready")
    assert install("program") == 0, install.told
    assert json.loads((install.base / "versions.json").read_text(encoding="utf-8")) == VERSIONS
    assert (install.base / "yomi/core.py").exists() and not (install.base / "yomi/gone.py").exists()
    assert (install.base / "dictionaries/ready").exists() and os.access(install.bin / "yomyomi", os.X_OK)
    assert (install.config / "mpv/scripts/yomyomi.lua").exists()
    assert (install.config / "systemd/user/yomyomi-update.timer").exists()
    assert (install.home / ".local/share/icons/hicolor/scalable/apps/yomyomi.svg").exists()


def test_the_man_pages(install):
    """man looks beside the folders in PATH, whatever XDG_DATA_HOME says."""
    install.environment["XDG_DATA_HOME"] = str(install.home / "elsewhere")
    assert install("program") == 0, install.told
    assert "add it, or the commands and their man pages are not found" in install.told
    there = install.home / ".local/share/man"
    assert files(there) == files(REPO / "share/man") and len(files(there)) > 3
    if shutil.which("man"):
        path = f"{install.bin}:{install.environment['PATH']}"
        for name in files(there):
            page, number = Path(name).name.rsplit(".", 1)
            found = [
                subprocess.run(["man", "-w", number, page], env=environment, capture_output=True, text=True).stdout
                for environment in (install.environment, {**install.environment, "PATH": path})
            ]
            assert found == ["", f"{there / name}\n"]


def test_the_version_is_noted(install):
    release = re.search(r"^## (.+)$", (REPO / "ChangeLog.md").read_text(encoding="utf-8"), re.MULTILINE)[1]
    install.programs.put("git", "echo 1a2b3c4")
    commit = " (1a2b3c4)" if (REPO / ".git").exists() else ""  # these tests may run from an archive, too
    for expected in release + commit, release:  # then without git
        assert install("program") == 0, install.told
        for name in "yomyomi", "yomyomi-update":
            r = subprocess.run(
                [sys.executable, install.bin / name, "--version"],
                env=install.environment, capture_output=True, text=True,
            )  # fmt: skip
            assert (r.returncode, r.stdout, r.stderr) == (0, f"{name} {expected}\n", "")
        install.programs.put("git", "exit 128")


def test_the_completions_are_where_the_shells_look(install):
    assert install("program") == 0, install.told
    data = install.home / ".local/share"
    script = REPO / "share/completions/yomyomi.bash"
    for name in "yomyomi", "yomyomi-subs", "yomyomi-update":
        assert (data / "bash-completion/completions" / name).read_text() == script.read_text()
        assert (data / f"fish/vendor_completions.d/{name}.fish").exists()
    assert (data / "zsh/site-functions/_yomyomi").exists() and (data / "nushell/vendor/autoload/yomyomi.nu").exists()


def test_the_program_leaves_newer_versions_alone(install):
    newer = json.loads(json.dumps(VERSIONS)) | {"date": "2999-01-01"}
    newer["models"][0]["rev"] = "1" * 40
    install.write(install.base / "versions.json", json.dumps(newer))
    assert install("program") == 0, install.told
    assert json.loads((install.base / "versions.json").read_text(encoding="utf-8")) == newer


def test_what_is_missing_is_named_before_anything_is_done(install):
    install.programs.put("node", "exit 1")  # too old
    install.programs.put("fc-list")
    assert install("program") == 1
    assert "missing: node 22.13 or newer, a font for ja, a font for he." in install.told and not install.base.exists()


@pytest.mark.parametrize("arguments", [[], ["check"], ["--only", "ja"]])
def test_an_older_python_is_named(install, tmp_path, arguments):
    install.programs.put("python3", "exit 1")
    text = (REPO / "install.sh").read_text(encoding="utf-8")
    install.write(
        tmp_path / "install.sh", text.replace("PY=/usr/bin/python3", f"PY={install.programs.folder}/python3"), True
    )
    assert install(*arguments, script=tmp_path / "install.sh") == 1
    assert "older than 3.14" in install.told and "Traceback" not in install.told and not install.config.exists()
    assert install("--help", script=tmp_path / "install.sh") == 0 and "usage:" in install.told


@pytest.mark.skipif(os.path.exists("/usr/bin/spectacle"), reason="KDE is there")
def test_what_only_kde_needs(install):
    install.environment["XDG_CURRENT_DESKTOP"] = "ubuntu:KDE"
    assert install("check") == 1 and "missing: spectacle." in install.told
    install.programs.put("spectacle")
    assert install("check") == 0


def test_a_gtk_that_is_there_but_does_not_load(install):
    """Fedora without gobject-introspection: the version is right, and a file that GTK needs is not there."""
    install.gtk.write_text("Gtk = None\n", encoding="utf-8")
    assert install("check") == 1
    assert "missing: WebKit2 4.1 for Python (PyGObject)." in install.told
    install.gtk.write_text("Gtk = WebKit2 = None\n", encoding="utf-8")
    assert install("check") == 0
    assert "without GtkLayerShell and cairo for Python there is no text over videos" in install.told


def test_not_as_root(install):
    install.programs.put("id", "echo 0")
    assert install("program") == 1 and "not as root" in install.told and not install.base.exists()


def test_only_languages_that_are_known(install):
    assert install("--only", "fr", "check") == 1 and "--only needs one of these: ja he" in install.told
    assert not install.config.exists()


# --- Python packages ---
@pytest.mark.parametrize("date, tested", [(VERSIONS["date"], True), ("2999-01-01", False)])
def test_packages_that_an_update_has_raised_stay(install, date, tested):
    install.has_program()
    install.write(install.base / "versions.json", json.dumps(VERSIONS | {"date": date}))
    install.programs.put("python", folder=install.base / "venv/bin")
    assert install("venv") == 0, install.told
    assert ("constraints.txt" in install.programs.calls("uv pip install")[0]) == tested


def test_which_pytorch_is_installed(install):
    install.has_program()
    assert install("venv") == 0, install.told
    noted = install.base / "torch-backend"  # for yomyomi-update
    assert "--torch-backend auto" in install.programs.calls("uv pip install")[0] and noted.read_text() == "auto\n"
    install.programs.put("nvidia-smi", "echo RTX, 16384")
    assert install("venv") == 0, install.told
    assert "--torch-backend" not in install.programs.calls("uv pip install")[-2] and not noted.exists()


# --- downloads ---
def test_a_firewall_is_noticed_before_the_download(install):
    install.has_program()
    install.programs.put("hf", folder=install.base / "venv/bin")
    install.programs.put("python", "exit 1", folder=install.base / "venv/bin")
    assert install("models") == 1 and "a firewall per program blocks it" in install.told
    install.programs.put("python", folder=install.base / "venv/bin")
    assert install("models") == 0, install.told
    assert install.programs.calls("yomyomi-update") == ["yomyomi-update --fetch"]


def test_ollama_has_to_run(install):
    install.has_program()
    install.programs.put("curl", "exit 7")
    assert install("ollama") == 1 and "Ollama does not run" in install.told
    assert install.programs.calls("yomyomi-update") == []


def test_dictionaries_are_built_once(install, tmp_path):
    """Without a section, all that is there already is left as it is."""
    shutil.copytree(REPO / "share", tmp_path / "repo/share", ignore=shutil.ignore_patterns("__pycache__"))
    for name in "install.sh", "requirements.in", "constraints.txt", "ChangeLog.md":
        shutil.copy(REPO / name, tmp_path / "repo")
    for name in "yomyomi", "yomyomi-update":  # which would download the models
        install.programs.put(name, folder=tmp_path / "repo/bin")
    install.has_program()
    for name in "hf", "python":
        install.programs.put(name, folder=install.base / "venv/bin")
    install.write(install.base / "dictionaries/ready")
    install.write(install.engines / f"voicevox_engine-{VERSIONS['voicevox']['version']}/run", executable=True)
    assert install(script=tmp_path / "repo/install.sh") == 0, install.told
    updates = [x.split()[1] for x in install.programs.calls("yomyomi-update")]
    assert updates == ["--adopt", "--fetch", "--join"]
    assert install("dictionaries") == 0 and install.programs.calls("yomyomi-update")[-1].endswith("--dictionaries")


# --- VOICEVOX ---
def test_voicevox(install):
    install.has_program()
    digest = hashlib.sha256(ENGINE.encode()).hexdigest()
    install.write(
        install.base / "versions.json", json.dumps(VERSIONS | {"voicevox": {"version": "9.9", "sha256": digest}})
    )
    install.unit.parent.mkdir(parents=True)
    assert install("voicevox") == 0, install.told
    assert os.listdir(install.engines) == ["voicevox_engine-9.9"]
    folder = install.engines / "voicevox_engine-9.9"
    unit = install.unit.read_text(encoding="utf-8")
    assert "StandardOutput=null" in unit and "StandardError=null" in unit  # it logs what it speaks
    assert sorted(os.listdir(folder)) == [".installed-by-yomyomi", "run"]
    assert f'ExecStart="{folder}/run"' in install.unit.read_text(encoding="utf-8")


def test_a_damaged_voicevox_is_not_installed(install):
    install.has_program()
    assert install("voicevox") == 1 and "SHA-256" in install.told
    assert os.listdir(install.engines) == [] and not install.unit.exists()


def test_a_voicevox_of_ones_own_is_used(install):
    install.has_program()
    install.write(install.unit, "ExecStart=/opt/voicevox/run")
    assert install("voicevox") == 0 and install.unit.read_text(encoding="utf-8") == "ExecStart=/opt/voicevox/run"
    assert not install.engines.exists()


def test_what_only_japanese_needs(install):
    install.has_program()
    install.programs.put("node", "exit 1")
    assert install("--only", "he", "voicevox", "dictionaries") == 0, install.told
    assert not install.engines.exists() and install.programs.calls("yomyomi-update") == []


# --- the end ---
@pytest.fixture
def installed(install):
    """All that a program folder and home can hold: yomyomi's and that of others."""
    install.has_program()
    install.write(install.engines / "voicevox_engine-9.9/run")
    install.write(install.engines / "voicevox_engine-9.9/.installed-by-yomyomi")
    install.write(install.engines / "voicevox_engine-1.0/run")  # somebody's own
    install.write(install.config / "yomyomi/settings.toml")
    install.write(install.config / "mpv/scripts/other.lua")
    install.write(install.unit, "Description=VOICEVOX engine (Japanese voices for yomyomi)")
    return install


def files(folder):
    return {str(p.relative_to(folder)) for p in Path(folder).rglob("*") if p.is_file()}


def test_the_uninstaller_asks_first(installed):
    before = files(installed.home)
    assert installed("uninstall", answer="\n") == 1
    assert files(installed.home) == before and str(installed.base) in installed.told


def test_the_uninstaller_leaves_what_belongs_to_others(installed):
    assert installed("uninstall", answer="y\n") == 0, installed.told
    assert files(installed.home) == {
        ".local/opt/voicevox_engine-1.0/run",
        ".config/yomyomi/settings.toml",
        ".config/mpv/scripts/other.lua",
    }
    assert "systemctl --user stop voicevox-engine" in installed.programs.calls("systemctl")


def test_the_uninstaller_takes_all_that_was_installed(install):
    assert install("program") == 0, install.told
    documented = (
        (REPO / "docs/install.md").read_text(encoding="utf-8").split("## What it puts where\n")[1].split("\n## ")[0]
    )
    brought = {name for name in files(install.home) if not name.startswith(".local/share/yomyomi/")}
    assert len(brought) > 10 and [name for name in brought if Path(name).name not in documented] == []
    assert install("uninstall", answer="y\n") == 0, install.told
    assert files(install.home) == set()


def test_without_a_systemd_for_the_user(installed):
    """As in a container."""
    installed.programs.put("systemctl", "echo Failed to connect to user scope bus >&2; exit 1")
    assert installed("program") == 0, installed.told
    assert "but needs it to start" in installed.told and "Failed to connect" not in installed.told
    before = len(installed.programs.calls("curl"))
    assert installed("voicevox") == 1
    assert "systemd does not run" in installed.told
    assert len(installed.programs.calls("curl")) == before  # nothing is downloaded in vain
    assert installed("uninstall", answer="y\n") == 0, installed.told
    assert not installed.base.exists() and "Left, as other programs" in installed.told


def test_the_uninstaller_leaves_a_voicevox_of_ones_own(installed):
    installed.write(installed.unit, "ExecStart=/opt/voicevox/run")
    assert installed("uninstall", answer="y\n") == 0, installed.told
    assert installed.unit.exists()
    assert "systemctl --user stop voicevox-engine" not in installed.programs.calls("systemctl")
