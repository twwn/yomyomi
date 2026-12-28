import datetime
import errno
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from conftest import SHARE

NEW = json.loads((SHARE / "versions.json").read_text(encoding="utf-8"))


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


def installed(update, **changes):
    old = {**json.loads(json.dumps(NEW)), **changes}
    old["models"][0]["rev"] = "0" * 40
    write(update.VERSIONS, old)
    return old


def use_settings(update, monkeypatch, **changes):
    known = {**update.settings(), **changes}
    monkeypatch.setattr(update, "settings", lambda: known)


def test_first_installation(update, tmp_path):
    write(str(tmp_path / "new.json"), NEW)
    update.adopt(str(tmp_path / "new.json"))
    assert update.versions() == NEW


def test_an_older_repository_does_not_take_updates_back(update, tmp_path):
    installed(update, date="2999-01-01")
    write(str(tmp_path / "new.json"), NEW)
    update.adopt(str(tmp_path / "new.json"))
    assert update.versions()["models"][0]["rev"] == "0" * 40 and update.versions()["date"] == "2999-01-01"


def test_an_update_on_the_day_of_the_release_stays(update, tmp_path):
    release = {**NEW, "date": datetime.date.today().isoformat()}
    write(str(tmp_path / "new.json"), release)
    updated = json.loads(json.dumps(release))
    updated["models"][0]["rev"] = "0" * 40
    update.save_versions(updated)
    update.adopt(str(tmp_path / "new.json"))
    assert update.versions()["models"][0]["rev"] == "0" * 40


def test_the_small_language_model_only_with_its_large_one(update, monkeypatch):
    small = {repo for large, repo, _ in update.settings()["MADE"].values() if large}
    assert small <= {m["repo"] for m in update.models(NEW)}
    use_settings(update, monkeypatch, LLM={lang: {"Mine": ("another:1b", False)} for lang in ("ja", "he")})
    assert not small & {m["repo"] for m in update.models(NEW)}


def test_the_folder_of_the_models_is_remembered(update, monkeypatch, tmp_path):
    """A desktop starts programs without what a shell's startup file sets."""
    monkeypatch.setenv("HF_HOME", f"{tmp_path}/elsewhere")
    monkeypatch.delenv("HF_HUB_CACHE", raising=False)
    monkeypatch.setattr(update, "versions", lambda: {"models": []})
    use_settings(update, monkeypatch, LANGUAGES=["he"])
    update.fetch_all()
    monkeypatch.delenv("HF_HOME")
    assert update.hub() == f"{tmp_path}/elsewhere/hub"
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    update.fetch_all()  # install.sh again, from a shell that does not set it
    assert update.hub() == f"{tmp_path}/elsewhere/hub"


def test_somebody_elses_voicevox_is_left_alone(update):
    assert not update.voicevox_is_ours()
    write(update.UNIT, "ExecStart=/opt/voicevox/run")
    assert not update.voicevox_is_ours()
    write(update.UNIT, "Description=VOICEVOX engine (Japanese voices for yomyomi)")
    assert update.voicevox_is_ours()


@pytest.mark.parametrize("wrong", ["install", "test"])
def test_everything_returns_if_an_update_fails(update, monkeypatch, wrong):
    old = installed(update)
    model = next(m for m in old["models"] if m.get("main"))
    write(update.main_ref(model), model["rev"])
    done = []

    def run(self, command, tick=None, env=None):
        done.append(command)
        if ("selftest.py" in " ".join(command)) == (wrong == "test"):
            raise RuntimeError("WRONG")

    monkeypatch.setattr(update.Update, "run", run)
    monkeypatch.setattr(update, "made", dict)
    u = {"kind": "model", "name": model["repo"], "for": model["for"], "old": model["rev"], "new": "1" * 40, "size": 1}
    with pytest.raises(RuntimeError, match="WRONG"):
        update.Update([u], lambda *_: None).everything()
    with open(update.main_ref(model), encoding="utf-8") as f:
        assert f.read().strip('"') == model["rev"]
    assert update.versions() == old and not os.path.exists(update.UNFINISHED) and done


def test_a_newer_repository_brings_its_versions(update, tmp_path, capsys):
    installed(update, date="2000-01-01")
    write(str(tmp_path / "new.json"), NEW)
    update.adopt(str(tmp_path / "new.json"))
    assert update.versions()["models"] == NEW["models"] and "run ./install.sh" in capsys.readouterr().out


def test_only_the_models_of_the_chosen_languages(update, monkeypatch):
    all_of_them = {m["repo"] for m in update.models(NEW)}
    use_settings(update, monkeypatch, LANGUAGES=["he"])
    hebrew = {m["repo"] for m in update.models(NEW)}
    assert hebrew < all_of_them == {m["repo"] for m in NEW["models"]}
    assert all(m.get("lang") != "ja" for m in update.models(NEW))


def test_a_failed_update_returns(update):
    old = installed(update)
    for folder, text in (
        (update.MECARI, "new"),
        (f"{update.MECARI}.before", "old"),
        (f"{update.DICTIONARIES}.new", "half"),
    ):
        os.makedirs(folder)
        with open(f"{folder}/x", "w", encoding="utf-8") as f:
            f.write(text)
    write(
        update.UNFINISHED,
        {
            "versions": old,
            "started": [
                {"kind": "mecari", "name": "Mecari", "for": "readings"},
                {"kind": "dictionaries", "name": "JMdict and KANJIDIC2", "for": "dictionaries"},
            ],
        },
    )
    write(update.VERSIONS, {**old, "date": "half done"})
    assert update.restore() == []
    with open(f"{update.MECARI}/x", encoding="utf-8") as f:
        assert f.read() == "old"
    assert (
        update.versions() == old
        and not os.path.exists(f"{update.DICTIONARIES}.new")
        and not os.path.exists(update.UNFINISHED)
    )


def test_a_full_disk_leaves_the_old_file(update, tmp_path):
    path = tmp_path / "state/pending.json"
    update.write_json(path, {"updates": []})
    before = path.read_text(encoding="utf-8")
    (path.parent / "pending.json.new").symlink_to("/dev/full")  # where every write fails as on a full disk
    with pytest.raises(OSError) as error:
        update.write_json(path, {"updates": ["much"]})
    assert error.value.errno == errno.ENOSPC  # its text is in the language of the system
    assert path.read_text(encoding="utf-8") == before and os.listdir(path.parent) == ["pending.json"]


def test_what_cannot_return_is_told(update):
    old = installed(update)
    # Ollama does not answer
    write(update.UNFINISHED, {"versions": old, "started": [{"kind": "llm", "name": "gemma", "for": "translation"}]})
    assert [s for s in update.restore() if s.startswith("translation:")] and os.path.exists(update.UNFINISHED)


def test_dictionaries_are_offered_after_a_month(update):
    assert update.check_dictionaries()["old"] == "none"
    os.makedirs(update.DICTIONARIES)
    ready = f"{update.DICTIONARIES}/ready"
    open(ready, "w", encoding="utf-8").close()
    assert update.check_dictionaries() is None
    before = (datetime.datetime.now() - datetime.timedelta(days=40)).timestamp()
    os.utime(ready, (before, before))
    assert update.check_dictionaries()["kind"] == "dictionaries"


def test_new_dictionaries_replace_the_old_ones(update):
    for folder, names in (
        (update.DICTIONARIES, ["ready"]),
        (f"{update.DICTIONARIES}.before", ["older"]),
        (f"{update.DICTIONARIES}.new", ["kanjidic2.xml.gz", "accents.txt", "japanese.db", "ready"]),
    ):
        os.makedirs(folder)
        for name in names:
            open(f"{folder}/{name}", "w", encoding="utf-8").close()
    update.use_dictionaries()
    assert sorted(os.listdir(update.DICTIONARIES)) == ["japanese.db", "ready"]
    assert os.listdir(f"{update.DICTIONARIES}.before") == ["ready"]


def test_without_network_nothing_is_found_and_all_is_told(update, monkeypatch):
    installed(update)
    monkeypatch.setattr(update.shutil, "which", lambda _: None)
    monkeypatch.setattr(update, "check_packages", lambda v: (_ for _ in ()).throw(OSError("offline")))
    os.makedirs(update.DICTIONARIES)
    open(f"{update.DICTIONARIES}/ready", "w", encoding="utf-8").close()
    found, failed = update.check()
    assert found == [] and len(failed) >= len(NEW["models"])


@pytest.mark.parametrize(
    "n, text", [(None, "size unknown"), (12_300_000_000, "12.3 GB"), (100, "1 MB"), (254_000_000, "254 MB")]
)
def test_sizes(update, n, text):
    assert update.size_text(n) == text


# --- what is newer ---
@pytest.fixture
def web(update, monkeypatch):
    """The network: {the end of an address: what it answers}"""
    pages = {}

    def fetch(url, *_, **__):
        found = next((page for end, page in pages.items() if url.endswith(end)), None)
        if found is None:
            raise OSError(url)
        return json.dumps(found).encode()

    monkeypatch.setattr(update, "fetch", fetch)
    return pages


def file(path, sha, size=10):
    return {"type": "file", "path": path, "oid": sha, "size": size}


@pytest.mark.parametrize(
    "files, size, code",
    [
        ([file("model.bin", "b", 30), file("run.py", "c")], 30, False),
        ([file("model.bin", "a"), file("run.py", "d")], 10, True),
        ([file("model.bin", "a"), file("run.py", "c"), file("extra.onnx", "e", 5)], None, None),  # not one of ours
        ([file("model.bin", "a"), file("run.py", "c"), file("README.md", "e")], None, None),
    ],
)
def test_a_newer_model(update, web, files, size, code):
    model = {"repo": "a/b", "rev": "old", "for": "voice", "files": ["*.bin", "*.py"]}
    web["/models/a/b"] = {"sha": "new"}
    web["/tree/old?recursive=1"] = [file("model.bin", "a"), file("run.py", "c")]
    web["/tree/new?recursive=1"] = files
    u = update.check_model(model)
    assert (u and (u["new"], u["size"], u["code"])) == (size and ("new", size, code))
    assert update.check_model({**model, "rev": "new"}) is None


def test_a_newer_program_from_github(update, web):
    g = NEW["git"]
    web["/commits/HEAD"] = {"sha": "new"}
    web["...new"] = {"files": [{"filename": "docs/x.md"}]}
    assert update.check_git(NEW) is None
    web["...new"] = {"files": [{"filename": g["paths"][0] + "/x.py"}]}
    assert (update.check_git(NEW)["old"], update.check_git(NEW)["new"]) == (g["rev"], "new")


@pytest.mark.parametrize("tag, offered", [("models-20260120", False), ("models-20260215", True), ("v2", False)])
def test_a_newer_mecari_after_a_month(update, web, tag, offered):
    asset = {"name": update.MECARI_MODEL, "size": 1, "digest": "sha256:abc"}
    web["/releases"] = [{"tag_name": tag, "assets": [asset]}]
    u = update.check_mecari({"mecari": {"version": "models-20260110"}})
    assert (u and (u["new"], u["sha256"])) == ((tag, "abc") if offered else None)


def test_a_newer_voicevox(update, web):
    name = "voicevox_engine-linux-cpu-x64-9.9.9.7z.001"
    asset = {"name": name, "size": 5, "browser_download_url": "https://x/y", "digest": "sha256:abc"}
    web["/releases/latest"] = {"tag_name": "9.9.9", "assets": [{"name": "windows.7z"}, asset]}
    u = update.check_voicevox(NEW)
    assert (u["new"], u["url"], u["sha256"], u["size"]) == ("9.9.9", "https://x/y", "abc", 5)
    assert update.check_voicevox({"voicevox": {"version": "9.9.9"}}) is None


@pytest.mark.parametrize(
    "plan, says",
    [
        (" - torch==1.0\n + torch==2.0\n - idna==1\n + idna==2\n", ("torch 1.0", "torch 2.0", 1)),
        (" - idna==1\n + idna==2\n", None),  # nothing that yomyomi asks for itself
        ("", None),
    ],
)
def test_newer_packages(update, monkeypatch, plan, says):
    result = types.SimpleNamespace(returncode=0, stderr=plan)
    monkeypatch.setattr(update.subprocess, "run", lambda *_, **__: result)
    u = update.check_packages({"packages": ["torch", "numpy"]})
    assert (u and (u["old"], u["new"], u["for"].count("and 1 more"))) == says


def test_an_update_that_succeeds(update, monkeypatch):
    old = installed(update)
    model = next(m for m in old["models"] if m.get("main"))
    write(update.main_ref(model), model["rev"])
    u = {"kind": "model", "name": model["repo"], "for": model["for"], "old": model["rev"], "new": "1" * 40, "size": 1}
    later = {**u, "name": "another/model"}
    write(update.PENDING, {"checked": "", "updates": [u, later]})
    monkeypatch.setattr(update.Update, "run", lambda *_, **__: [])
    monkeypatch.setattr(update, "made", dict)
    forgotten = []
    monkeypatch.setattr(update, "forget_revision", lambda *x: forgotten.append(x))
    update.Update([u], lambda *_: None).everything()
    with open(update.main_ref(model), encoding="utf-8") as f:
        assert f.read().strip() == "1" * 40
    with open(update.PENDING, encoding="utf-8") as f:
        assert json.load(f)["updates"] == [later]
    now = {m["repo"]: m["rev"] for m in update.versions()["models"]}
    assert now[model["repo"]] == "1" * 40 and forgotten == [(model["repo"], model["rev"])]
    assert not os.path.exists(update.UNFINISHED)


def test_replaced_models_are_removed_once_the_new_ones_are_there(update, monkeypatch, tmp_path):
    old = installed(update, date="2000-01-01")
    repo = old["models"][0]["repo"]
    write(str(tmp_path / "new.json"), NEW)
    update.adopt(str(tmp_path / "new.json"))
    update.adopt(str(tmp_path / "new.json"))  # ./install.sh program twice, then models
    assert update.versions()["replaced"] == [[repo, "0" * 40]]
    done = []
    monkeypatch.setattr(update, "files_of", lambda *_: {})
    monkeypatch.setattr(update.subprocess, "run", lambda command, **_: done.append(command[-1]))
    monkeypatch.setattr(update, "forget_revision", lambda *x: done.append(x))
    use_settings(update, monkeypatch, LANGUAGES=["he"])
    update.fetch_all()
    assert done[-1] == (repo, "0" * 40) and done.count((repo, "0" * 40)) == 1
    assert update.versions() == NEW


@pytest.mark.parametrize("name", ["qwen9", "qwen9:latest", "qwen9:1b"])
def test_a_newer_language_model(update, web, name):
    tag = name.partition(":")[2] or "latest"
    web["/api/tags"] = {"models": [{"name": f"qwen9:{tag}", "digest": "old"}]}
    web[f"/library/qwen9/manifests/{tag}"] = {"layers": [{"size": 2}, {"size": 3}]}
    assert (update.check_llm(name)["old"], update.check_llm(name)["size"]) == ("old", 5)
    assert update.check_llm("another") is None


def test_uv_from_its_own_installer_is_found(update):
    """systemd does not look into ~/.local/bin."""
    assert update.os.environ["PATH"].split(":")[-1] == os.path.expanduser("~/.local/bin")


def test_a_disk_that_is_full_while_the_old_versions_return(update, monkeypatch):
    installed(update)
    calls = []

    def restore():
        calls.append(1)
        if len(calls) > 1:
            raise OSError(28, "No space left on device")
        return []

    monkeypatch.setattr(update, "restore", restore)
    monkeypatch.setattr(update.Update, "model", lambda *_: (_ for _ in ()).throw(RuntimeError("WRONG")), raising=False)
    job = update.Update([{"kind": "model", "name": "a/b", "for": "x"}], lambda *_: None)
    with pytest.raises(RuntimeError, match="WRONG"):  # what went wrong first
        job.everything()
    assert "No space" in job.stuck[0]


def test_all_that_an_update_has_raised_stays(update, tmp_path):
    raised = {"version": "9.9", "sha256": "f" * 64}
    installed(update, date="2999-01-01", git={**NEW["git"], "rev": "1" * 40}, voicevox=raised, mecari=raised)
    write(str(tmp_path / "new.json"), NEW)
    update.adopt(str(tmp_path / "new.json"))
    now = update.versions()
    assert now["git"]["rev"] == "1" * 40 and now["voicevox"] == now["mecari"] == raised


# --- installing, with stand-ins for all programs ---
NEW_FILE = "new"  # what is in everything that is downloaded
SHA256 = hashlib.sha256(NEW_FILE.encode()).hexdigest()
DOWNLOAD = f'while [ $# -gt 0 ]; do if [ "$1" = -o ]; then printf {NEW_FILE} > "$2"; fi; shift; done'


@pytest.fixture
def install(update, programs, ollama, monkeypatch):
    """Installs updates; `test`: what the self-test does."""
    old = installed(update)
    write(update.PENDING, {"checked": "", "updates": []})
    use_settings(update, monkeypatch, OLLAMA=ollama.address)
    monkeypatch.setattr(update, "PYTHON", programs.put("python", folder=f"{update.BASE}/venv/bin"))
    quick = types.SimpleNamespace(time=time.time, monotonic=time.monotonic, sleep=lambda _: time.sleep(0.01))
    monkeypatch.setattr(update, "time", quick)

    def fetch(url, data=None, timeout=30):
        if not url.startswith(ollama.address):
            raise OSError(f"the tests have no network: {url}")
        with urllib.request.urlopen(url) as r:  # noqa: S310 (the test's own server)
            return r.read()

    monkeypatch.setattr(update, "fetch", fetch)
    for name, script in {
        "curl": DOWNLOAD,
        "7z": 'for x; do case $x in -o*) mkdir -p "${x#-o}/linux"; touch "${x#-o}/linux/run";; esac; done',
        "node": """echo '[["雨"]]'""",
        "ollama": 'if [ "$1" = create ]; then cat "$4" >> "$0.txt"; fi',
        "uv": 'case "$*" in *freeze*) echo torch==1.0;; esac',
        "systemctl": "",
    }.items():
        programs.put(name, script)

    def go(kind, test="", **more):
        programs.put("systemd-run", test)
        go.reports = []
        update.Update(
            [{"kind": kind, "name": "", "for": kind, "size": 1, **more}], lambda *x: go.reports.append(x)
        ).everything()

    go.old = old
    return go


FAILS = "echo 'WRONG: 雨'; exit 1"


def files(folder):
    return {
        str(p.relative_to(folder)): p.read_text(encoding="utf-8")
        for p in sorted(Path(folder).rglob("*"))
        if p.is_file()
    }


def make_files(folder, **texts):
    os.makedirs(folder)
    for name, text in texts.items():
        Path(folder, name).write_text(text, encoding="utf-8")


def test_packages_that_fail_the_test_go_back(install, update, programs):
    with pytest.raises(RuntimeError, match="WRONG: 雨"):
        install("packages", FAILS)
    assert Path(update.PACKAGES_BEFORE).read_text(encoding="utf-8") == "torch==1.0\n"
    assert programs.calls("uv")[-1].endswith(f"{update.PACKAGES_BEFORE} --offline")
    programs.put("uv", 'case "$*" in *freeze*) echo torch==1.0;; *--offline) exit 1;; esac')  # not in its cache
    with pytest.raises(RuntimeError, match="WRONG: 雨"):
        install("packages", FAILS)
    assert programs.calls("uv")[-1].endswith(f"sync --python {update.PYTHON} {update.PACKAGES_BEFORE}")


def test_newer_packages_are_installed(install, update, programs):
    install("packages")
    assert programs.calls("uv")[-1] == " ".join(["uv pip install --upgrade --python", update.PYTHON, *NEW["packages"]])
    assert programs.calls("systemd-run")[-1].endswith("selftest.py")


def test_a_list_of_packages_from_an_earlier_update_is_not_used(install, update, programs):
    """Its cleaning up was interrupted. Then the next one fails before it has written its own."""
    Path(update.PACKAGES_BEFORE).write_text("torch==0.1\n", encoding="utf-8")
    programs.put("uv", "exit 1")
    with pytest.raises(subprocess.CalledProcessError):
        install("packages")
    assert [x.split()[2] for x in programs.calls("uv")] == ["freeze"]


def test_a_program_from_github_goes_back(install, programs):
    git = NEW["git"]
    install("git", old=git["rev"], new="1" * 40)
    assert programs.calls("uv")[-1].endswith(f"{git['repo']}@{'1' * 40}")
    with pytest.raises(RuntimeError, match="WRONG: 雨"):
        install("git", FAILS, old="1" * 40, new="2" * 40)
    assert programs.calls("uv")[-1].endswith(f"{git['repo']}@{'1' * 40}")


def test_a_newer_mecari_is_installed(install, update, programs):
    make_files(update.MECARI, **{update.MECARI_MODEL: "old"})
    install("mecari", new="models-20990101", sha256=SHA256)
    assert files(update.MECARI) == dict.fromkeys((update.MECARI_MODEL, *update.MECARI_PROGRAM), NEW_FILE)
    assert update.versions()["mecari"] == {"version": "models-20990101", "sha256": SHA256}
    assert programs.calls("systemd-run")[-1].endswith("selftest.py --voicevox")


@pytest.mark.parametrize("wrong", ["exit 1", """echo '[["雨"]]'; exit 1""", "echo 'no model'"])
def test_a_mecari_that_does_not_run_goes_back(install, update, programs, wrong):
    make_files(update.MECARI, **{update.MECARI_MODEL: "old"})
    programs.put("node", wrong)
    with pytest.raises(RuntimeError, match="Mecari does not run"):
        install("mecari", new="models-20990101", sha256=SHA256)
    assert files(update.MECARI) == {update.MECARI_MODEL: "old"} and update.versions() == install.old


def test_a_damaged_mecari_is_not_used(install, update):
    make_files(update.MECARI, **{update.MECARI_MODEL: "old"})
    with pytest.raises(RuntimeError, match="damaged"):
        install("mecari", new="models-20990101", sha256="0" * 64)
    assert files(update.MECARI) == {update.MECARI_MODEL: "old"}


@pytest.fixture
def voicevox(install, update):
    """Installs VOICEVOX 9.9.9 over 9.9.8."""
    make_files(f"{update.ENGINES}/voicevox_engine-9.9.8", run="old")
    write(update.UNIT, f"yomyomi {update.ENGINES}/voicevox_engine-9.9.8/run")
    more = {"old": "9.9.8", "new": "9.9.9", "url": "https://example.com/engine.7z.001"}
    return lambda test="", sha256=SHA256: install("voicevox", test, **more, sha256=sha256)


def test_a_newer_voicevox_takes_the_place_of_the_old_one(voicevox, update, programs):
    voicevox()
    assert os.listdir(update.ENGINES) == ["voicevox_engine-9.9.9"]
    assert sorted(os.listdir(f"{update.ENGINES}/voicevox_engine-9.9.9")) == [update.OURS, "run"]  # for the uninstaller
    assert "voicevox_engine-9.9.9/run" in Path(update.UNIT).read_text(encoding="utf-8")
    assert update.versions()["voicevox"]["version"] == "9.9.9"
    assert programs.calls("systemctl") == ["systemctl --user daemon-reload", "systemctl --user stop voicevox-engine"]


def test_a_voicevox_that_was_half_installed(voicevox, update, programs):
    make_files(f"{update.ENGINES}/voicevox_engine-9.9.9", half="of an attempt that was killed")
    folders = 'mkdir -p "$d/a/run" "$d/m" "$d/z/run"; touch "$d/m/run"'  # some of this name, too
    programs.put("7z", f'for x; do case $x in -o*) d="${{x#-o}}"; {folders};; esac; done')
    voicevox()
    assert files(f"{update.ENGINES}/voicevox_engine-9.9.9") == {update.OURS: "", "run": ""}


def test_what_the_window_shows(voicevox, install):
    voicevox("sleep 0.1")
    shown = [(*step, detail) for *step, _, detail in install.reports]
    assert shown[0] == (1, 2, "", "starting") and (1, 2, "", "checking the archive") in shown
    assert shown[-1] == (2, 2, "Test with known examples", "")
    with pytest.raises(RuntimeError, match="WRONG: 雨"):
        voicevox(FAILS)
    assert install.reports[-1][:3] == (2, 2, "Putting the versions from before back")


def test_a_voicevox_that_fails_the_test_goes_back(voicevox, update):
    with pytest.raises(RuntimeError, match="WRONG: 雨"):
        voicevox(FAILS)
    assert files(f"{update.ENGINES}/voicevox_engine-9.9.8") and "voicevox_engine-9.9.8/run" in Path(
        update.UNIT
    ).read_text(encoding="utf-8")
    assert not os.path.exists(f"{update.ENGINES}/voicevox_engine-9.9.9")


def test_a_damaged_voicevox_is_downloaded_anew_the_next_time(voicevox, update):
    with pytest.raises(RuntimeError, match="damaged"):
        voicevox(sha256="0" * 64)
    assert files(update.ENGINES) == {"voicevox_engine-9.9.8/run": "old"}  # curl would go on with the rest


@pytest.fixture
def language_model(install, ollama, programs):
    """Pulls the large language model, which is there in an older version."""
    os.unlink(f"{programs.folder}/curl")  # the one of the system asks the stand-in for Ollama
    ollama.models["gemma4:12b-it-qat"] = "old"

    def pull(model):
        ollama.models[model] = "new"
        return {"status": "success"}

    ollama.pull = pull
    return lambda test="": install("llm", test, name="gemma4:12b-it-qat")


needs_curl = pytest.mark.skipif(not shutil.which("curl"), reason="curl is not installed")


@needs_curl
def test_a_newer_language_model_is_installed(language_model, ollama, programs):
    language_model()
    assert ollama.models == {"gemma4:12b-it-qat": "new"}
    created = [call.split()[2] for call in programs.calls("ollama create")]
    assert created == [
        "gemma4:12b-it-qat-drafted",
        "jasmine-yomi:0.8b",
    ]  # the fast one of it, and what stands beside it
    assert programs.calls("systemd-run")[-1].endswith("selftest.py --llm gemma4:12b-it-qat-drafted")


@needs_curl
def test_a_language_model_that_fails_the_test_goes_back(language_model, ollama, programs):
    with pytest.raises(RuntimeError, match="WRONG: 雨"):
        language_model(FAILS)
    assert ollama.models == {"gemma4:12b-it-qat": "old"} and len(programs.calls("ollama create gemma4")) == 2


@needs_curl
def test_a_language_model_that_cannot_be_downloaded(language_model, ollama):
    ollama.pull = lambda _: {"error": "no space left on device"}
    with pytest.raises(RuntimeError, match="no space left on device"):
        language_model()
    assert ollama.models == {"gemma4:12b-it-qat": "old"}


def test_a_language_model_from_before_the_last_update_does_not_return(language_model, ollama, monkeypatch):
    """Its cleaning up was interrupted. Then the next one fails before it has made its own copy."""
    ollama.models["gemma4:12b-it-qat-before"] = "older"
    reply = ollama.reply
    monkeypatch.setattr(ollama, "reply", lambda what, data: (500, {}) if what == "copy" else reply(what, data))
    with pytest.raises(urllib.error.HTTPError, match="500") as e:
        language_model()
    e.value.close()
    assert ollama.models == {"gemma4:12b-it-qat": "old"}


def test_nothing_is_changed_if_ollama_does_not_answer(install, update, monkeypatch):
    use_settings(update, monkeypatch, OLLAMA="http://127.0.0.1:9")
    with pytest.raises(RuntimeError, match="nothing was changed"):
        install("llm", name="gemma4:12b-it-qat")
    assert not os.path.exists(update.UNFINISHED)


def test_a_newer_small_language_model_is_joined_with_the_large_one(install, update, programs):
    (repo,) = {repo for large, repo, _ in update.settings()["MADE"].values() if large}
    old = next(m["rev"] for m in install.old["models"] if m["repo"] == repo)
    install("model", name=repo, old=old, new="1" * 40)
    assert programs.calls("ollama")[0] == "ollama pull gemma4:12b-it-qat"  # was not there
    made = programs.folder / "ollama.txt"
    assert f"snapshots/{'1' * 40}/" in made.read_text(encoding="utf-8")
    with pytest.raises(RuntimeError, match="WRONG: 雨"):
        install("model", FAILS, name=repo, old="1" * 40, new="2" * 40)
    drafts = [x for x in made.read_text(encoding="utf-8").splitlines() if x.startswith("DRAFT")]
    assert f"snapshots/{'1' * 40}/" in drafts[-1]  # of the version from before again


def test_a_newer_model_for_readings_is_made_without_a_large_one(install, update, programs):
    ((name, repo),) = {(name, repo) for name, (large, repo, _) in update.settings()["MADE"].items() if not large}
    old = next(m["rev"] for m in install.old["models"] if m["repo"] == repo)
    install("model", name=repo, old=old, new="1" * 40)
    assert f"ollama create {name}" in "\n".join(programs.calls("ollama create"))
    made = (programs.folder / "ollama.txt").read_text(encoding="utf-8").splitlines()
    assert made[-1].startswith("FROM /") and f"snapshots/{'1' * 40}/" in made[-1]
    assert "--llm" not in programs.calls("systemd-run")[-1]  # it does not translate


def test_the_fast_language_model_that_cannot_be_made_again_blocks_no_update(install, update, programs):
    (repo,) = {repo for large, repo, _ in update.settings()["MADE"].values() if large}
    write(update.UNFINISHED, {"versions": install.old, "started": [{"kind": "model", "name": repo, "for": "x"}]})
    programs.put("ollama", "exit 1")
    (stuck,) = update.restore()
    assert stuck.startswith("models for Ollama: ") and not os.path.exists(update.UNFINISHED)


# Building leaves them in the folder that is named last; all else is the self-test
BUILD = 'case "$*" in *build-himotoki*) for new; do :; done; printf new > "$new/ready";; *) %s;; esac'


def test_newer_dictionaries_are_installed(install, update):
    make_files(update.DICTIONARIES, ready="old")
    make_files(f"{update.DICTIONARIES}.new", half="of an attempt that was killed")
    install("dictionaries", BUILD % ":")
    assert files(update.DICTIONARIES) == {"ready": "new"}
    assert not glob.glob(f"{update.DICTIONARIES}.*")  # each has 2 GB


def test_dictionaries_that_fail_the_test_go_back(install, update):
    make_files(update.DICTIONARIES, ready="old")
    with pytest.raises(RuntimeError, match="WRONG: 雨"):
        install("dictionaries", BUILD % FAILS)
    assert files(update.DICTIONARIES) == {"ready": "old"} and not glob.glob(f"{update.DICTIONARIES}.*")


def test_dictionaries_from_before_the_last_update_do_not_return(install, update, programs):
    """Its cleaning up was interrupted. Then the next one fails before it has changed anything."""
    make_files(update.DICTIONARIES, ready="current")
    make_files(f"{update.DICTIONARIES}.before", ready="older")
    programs.put("curl", "exit 22")
    with pytest.raises(RuntimeError):
        install("dictionaries")
    assert files(update.DICTIONARIES) == {"ready": "current"}


@pytest.mark.parametrize("kind", ["packages", "git", "dictionaries"])
def test_yomyomi_ends_before_its_files_are_replaced(install, update, programs, monkeypatch, kind):
    """It would go on with the old ones, or load half of the new ones."""
    make_files(update.DICTIONARIES, ready="old")
    ended = []

    def end():
        installs = [x for x in programs.calls("uv") if " install " in x]
        ended.append((len(installs), files(update.DICTIONARIES)["ready"], len(programs.calls("systemd-run"))))

    monkeypatch.setattr(update, "end_yomyomi", end)
    builds = kind == "dictionaries"
    more = {"old": "1" * 40, "new": "2" * 40}
    install(kind, BUILD % ":", **more)
    assert ended == [(0, "old", builds), (not builds, "new" if builds else "old", builds + 1)]  # and after the test
    with pytest.raises(RuntimeError, match="WRONG: 雨"):
        install(kind, BUILD % FAILS, **more)
    assert len(ended) == 4  # it has loaded what was tested


def test_an_update_waits_until_an_earlier_one_is_undone(install, update, programs):
    earlier = {"kind": "git", "name": NEW["git"]["repo"], "for": "OCR", "old": "1" * 40}
    write(update.UNFINISHED, {"versions": install.old, "started": [earlier]})
    programs.put("uv", "echo offline >&2; exit 1")
    with pytest.raises(RuntimeError, match="could not be undone:\nOCR: offline"):
        install("packages")
    assert os.path.exists(update.UNFINISHED) and len(programs.calls("uv")) == 1


def test_only_one_window_installs(install, update):
    with update.only_one(), pytest.raises(RuntimeError, match="Another window"):
        install("packages")
    install("packages")


def test_the_copy_for_going_back_is_complete(update):
    make_files(update.MECARI, model="current")
    make_files(f"{update.MECARI}.before", model="older")
    make_files(f"{update.MECARI}.before.part", half="older")
    update.Update([], lambda *_: None).keep(update.MECARI)
    assert files(f"{update.MECARI}.before") == {"model": "current"}


def test_what_is_cancelled_ends_at_once(update):
    job, began = update.Update([], lambda *_: None), time.monotonic()
    with pytest.raises(update.Cancelled):
        job.run(["sleep", "5"], tick=job.cancel)
    assert time.monotonic() - began < 3 and job.process.returncode


def test_a_program_does_not_go_on_after_an_error(update):
    def tick():
        raise ValueError("odd")

    job = update.Update([], lambda *_: None)
    with pytest.raises(ValueError, match="odd"):
        job.run(["sleep", "5"], tick=tick)
    assert job.process.returncode


def test_a_failed_test_tells_the_examples_that_are_wrong(update):
    say = "echo 'WRONG: 雨'; seq 20; exit 1"
    with pytest.raises(RuntimeError) as e:
        update.Update([], lambda *_: None).run(["sh", "-c", say], tick=lambda: None)
    assert str(e.value) == "WRONG: 雨"


def test_a_revision_that_another_program_uses_is_not_deleted(update, programs, monkeypatch):
    monkeypatch.setattr(update, "PYTHON", programs.put("python"))
    write_ref = Path(f"{update.HUB}/models--a--b/refs/main")
    write_ref.parent.mkdir(parents=True)
    write_ref.write_text("1" * 40, encoding="utf-8")
    update.forget_revision("a/b", "1" * 40)
    assert programs.calls() == []
    update.forget_revision("a/b", "2" * 40)
    assert programs.calls()[0].endswith(f"hf cache rm {'2' * 40} --yes")


# --- the first download ---
def test_all_models_are_downloaded_as_they_are_listed(update, web, programs, monkeypatch, capsys):
    models = [
        {"repo": "a/b", "rev": "1" * 40, "for": "OCR", "main": True},
        {"repo": "c/d", "rev": "2" * 40, "for": "voice", "kind": "dataset", "files": ["*.onnx"], "skip": ["x.onnx"]},
    ]
    installed(update)
    write(update.VERSIONS, {**NEW, "models": models})
    use_settings(update, monkeypatch, LANGUAGES=["he"])
    monkeypatch.setenv("HF_HUB_CACHE", update.HUB)  # or it fills the cache of whoever runs the tests
    monkeypatch.setattr(update, "PYTHON", programs.put("python"))
    web["?recursive=1"] = [file("a.onnx", "a")]
    update.fetch_all()
    first, second = programs.calls()  # and no Mecari, which is for Japanese
    assert capsys.readouterr().out == "   1/2 a/b: OCR (1 MB)\n   2/2 c/d: voice (1 MB)\n"
    assert first.endswith(f"hf download a/b --revision {'1' * 40}")
    assert second.endswith(f"c/d --revision {'2' * 40} --repo-type dataset --include *.onnx --exclude x.onnx")
    refs = {str(p.relative_to(update.HUB)) for p in Path(update.HUB).rglob("main")}
    assert refs == {"models--a--b/refs/main"}  # its library takes what this names


def test_mecari_is_downloaded_for_japanese(install, update, monkeypatch, capfd):
    monkeypatch.setattr(update, "versions", lambda: {"models": [], "mecari": {"version": "v1", "sha256": SHA256}})
    monkeypatch.setenv("HF_HUB_CACHE", update.HUB)
    update.fetch_all()
    assert files(update.MECARI) == dict.fromkeys((update.MECARI_MODEL, *update.MECARI_PROGRAM), NEW_FILE)
    assert "google/mecari" in capfd.readouterr().out
    monkeypatch.setattr(update, "versions", lambda: {"models": [], "mecari": {"version": "v1", "sha256": "0" * 64}})
    with pytest.raises(RuntimeError, match="damaged"):
        update.fetch_all()


def test_pytorch_stays_the_one_for_this_computer(update):
    """AMD, or no graphics card at all: an update must not bring the build for NVIDIA."""
    assert "UV_TORCH_BACKEND" not in update.uv_environment()
    Path(update.BASE, "torch-backend").write_text("cpu\n", encoding="utf-8")
    assert update.uv_environment()["UV_TORCH_BACKEND"] == "cpu"


# --- looking for updates ---
def test_packages_that_cannot_be_looked_for_are_told(update, programs):
    programs.put("uv", "echo 'error: offline' >&2; exit 1")
    with pytest.raises(RuntimeError, match="error: offline"):
        update.check_packages(NEW)


def test_a_newer_language_model_is_offered(update, web, ollama, monkeypatch):
    manifest = {"layers": [{"size": 5}, {"size": 6}]}
    digest = hashlib.sha256(json.dumps(manifest).encode()).hexdigest()
    names = "gemma4:12b", "hf.co/a/b:Q4"
    for old, offered in ("old", True), (digest, False):
        web["/api/tags"] = {"models": [{"name": name, "digest": old} for name in names]}
        web["/library/gemma4/manifests/12b"] = manifest
        u = update.check_llm("gemma4:12b")
        assert (u and (u["new"], u["size"])) == ((digest, 11) if offered else None)
    assert update.check_llm("hf.co/a/b:Q4") is None and update.check_llm("not:there") is None


def test_only_the_voicevox_that_was_installed_here_is_updated(update, monkeypatch):
    installed(update)
    monkeypatch.setattr(update, "check_packages", lambda _: None)
    write(update.UNIT, "ExecStart=/opt/voicevox/run")
    assert not [x for x in update.check()[1] if x.startswith("VOICEVOX")]
    write(update.UNIT, "Description=for yomyomi")
    assert [x for x in update.check()[1] if x.startswith("VOICEVOX")]


def test_without_network_the_updates_that_are_known_stay(update, monkeypatch):
    installed(update)
    monkeypatch.setattr(update, "check_packages", lambda _: update.get("https://pypi.org"))
    monkeypatch.setattr(update, "check_dictionaries", lambda: update.get("https://www.edrdg.org"))
    write(update.PENDING, {"updates": [1, 2]})
    update.check()
    assert json.loads(Path(update.PENDING).read_text(encoding="utf-8"))["updates"] == [1, 2]


UPDATE = {"kind": "model", "name": "a/b", "for": "OCR", "old": "1", "new": "2", "size": 1, "code": False}


@pytest.mark.parametrize(
    "found, failed, status, told",
    [
        ([UPDATE], [], 0, ["yomyomi: 1 update, 1 MB OCR"]),
        ([], [], 0, []),
        ([], ["offline"] * 99, 1, []),  # systemd then tries again
    ],
)
def test_the_weekly_look_for_updates(update, programs, monkeypatch, found, failed, status, told):
    installed(update)
    programs.put("notify-send")
    monkeypatch.setattr(update, "check", lambda report: (found, failed))
    monkeypatch.setattr(sys, "argv", ["yomyomi-update", "--notify"])
    with pytest.raises(SystemExit) as end:
        update.main()
    assert end.value.code == status
    assert [x.partition("default=Show ")[2] for x in programs.calls("notify-send")] == told


# --- the commands that install.sh and the timer use ---
@pytest.mark.parametrize(
    "option, does",
    [
        ("--fetch", "fetch_all"),
        ("--join", "join"),
        ("--dictionaries", "build_dictionaries"),
        ("--adopt=x", "adopt"),
        ("", "window"),
    ],
)
def test_the_options(update, monkeypatch, option, does):
    ran = []
    monkeypatch.setattr(update, does, lambda *x: ran.append(x))
    monkeypatch.setattr(sys, "argv", ["yomyomi-update", *option.split()])
    update.main()
    assert ran == [("x",) if does == "adopt" else ()]


def test_the_look_for_updates_by_hand(update, monkeypatch, capsys):
    installed(update)
    new = {**UPDATE, "old": "1", "new": "2", "size": 5 << 20}

    def check(report):
        report(1, 2, "a/model")
        return [new], ["b/model: no network"]

    monkeypatch.setattr(update, "check", check)
    monkeypatch.setattr(sys, "argv", ["yomyomi-update", "--check"])
    with pytest.raises(SystemExit) as end:
        update.main()
    said = capsys.readouterr().out
    assert end.value.code == 0 and said.startswith("[1/2] a/model\nnew: ")
    assert "1 -> 2, 5 MB" in said and said.endswith("not checked: b/model: no network\n")


def test_a_click_on_the_notification_opens_the_window(update, programs):
    programs.put("notify-send", "echo default")
    programs.put("systemd-run")
    update.notify([UPDATE])
    assert programs.calls("systemd-run")[0].endswith("/bin/yomyomi-update")


def test_the_size_of_a_package(update, web):
    files = [
        ("torch-2-cp314-cp314-manylinux_2_28_x86_64.whl", 9),
        ("torch-2-cp314-cp314-win_amd64.whl", 99),
        ("torch-2.tar.gz", 999),
    ]
    web["torch/2/json"] = {"urls": [{"filename": name, "size": size} for name, size in files]}
    assert update.wheel_size("torch", "2") == 9 and update.wheel_size("none", "1") == 0


def test_the_dictionaries_that_install_builds(install, update, programs, monkeypatch):
    make_files(update.DICTIONARIES, ready="old")
    programs.put("systemd-run", BUILD % ":")
    ended = []
    monkeypatch.setattr(update, "end_yomyomi", lambda: ended.append(files(update.DICTIONARIES)["ready"]))
    update.build_dictionaries()
    assert ended == ["old"]  # it has them open
    assert files(update.DICTIONARIES) == {"ready": "new"} and not glob.glob(f"{update.DICTIONARIES}.*")
    last = ["curl", "curl", "python", "systemd-run"]
    assert [x.split()[0] for x in programs.calls()] == last
    programs.put("curl", "exit 22")
    with pytest.raises(subprocess.CalledProcessError):
        update.build_dictionaries()
    assert files(update.DICTIONARIES) == {"ready": "new"}
