"""yomyomi.lua in mpv, without a window: its keys, what it changes in mpv, and that all of it comes back. strip.py has a
stand-in."""

import hashlib
import itertools
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import wave

import pytest
from conftest import REPO
from screen import until

if not shutil.which("mpv"):
    pytest.skip("mpv is not installed", allow_module_level=True)

STRIP = """
import json, socket, sys, time
from pathlib import Path

here = Path(__file__).parent
with open(here / "started", "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + chr(10))
while not Path(sys.argv[1]).exists():  # mpv has not opened it yet
    time.sleep(0.01)
mpv = socket.socket(socket.AF_UNIX)
mpv.connect(sys.argv[1])
said = mpv.makefile(encoding="utf-8")

def do(*command):
    mpv.sendall(json.dumps({"command": command, "request_id": 1}).encode() + b"\\n")
    while json.loads(said.readline()).get("request_id") != 1:
        pass

BEGIN
do("set_property", "user-data/yomyomi/on", True)
while json.loads(said.readline()).get("args") != ["yomyomi", "quit"]:
    pass
END
"""
CHANGED = "sub-pos", "sub-scale", "sub-visibility", "watch-later-options", "force-window", "script-opts"


class Mpv:
    def __init__(self, folder):
        self.folder, self.ids, self.events = folder, itertools.count(1), []
        self.base, self.state = folder / ".local/share/yomyomi", folder / "state/yomyomi"
        for new in self.base, self.state, folder / "runtime", folder / "songs", folder / "others":
            new.mkdir(parents=True)
        for path in "songs/one.wav", "songs/two.wav", "others/three.wav":
            with wave.open(str(folder / path), "wb") as f:
                f.setnchannels(1), f.setsampwidth(1), f.setframerate(8000)
                f.writeframes(b"\x80" * 8000 * 60)
        lua = (REPO / "share/mpv/yomyomi.lua").read_text(encoding="utf-8")
        (folder / "yomyomi.lua").write_text(lua.replace("/usr/bin/python3", sys.executable), encoding="utf-8")
        self.replace_strip()

    def replace_strip(self, begin="", end=""):
        """What the stand-in does before it takes messages, and what it does after "quit"."""
        (self.base / "strip.py").write_text(STRIP.replace("BEGIN", begin).replace("END", end), encoding="utf-8")

    def start(self, *options, **more):
        ours, its = socket.socketpair()
        env = {k: v for k, v in os.environ.items() if k != "YOMYOMI_BASE"} | {
            "HOME": str(self.folder),
            "XDG_STATE_HOME": str(self.folder / "state"),
            "XDG_RUNTIME_DIR": str(self.folder / "runtime"),
        }
        with its, open(self.folder / "log", "wb") as log:
            self.process = subprocess.Popen(
                [
                    "mpv", "--no-config", "--vo=null", "--ao=null", "--idle", "--pause", "--term-osd=force", "--no-input-terminal", "--input-key-fifo-size=99",
                    f"--script={self.folder / 'yomyomi.lua'}", f"--input-ipc-client=fd://{its.fileno()}", *options,
                ],
                env=env | more, stdout=log, stderr=log, pass_fds=[its.fileno()],
            )  # fmt: skip
        ours.settimeout(10)
        self.socket, self.said = ours, ours.makefile(encoding="utf-8")
        self.play("songs/one.wav")

    def __call__(self, *command):
        number = next(self.ids)
        self.socket.sendall(json.dumps({"command": command, "request_id": number}).encode() + b"\n")
        for line in self.said:
            d = json.loads(line)
            if d.get("request_id") == number and "event" not in d:
                return d.get("data")
            self.events.append(d)
        return None

    def __getitem__(self, name):
        return self("get_property", name)

    def __setitem__(self, name, value):
        self("set_property", name, value)

    def play(self, path):
        self("loadfile", path if "://" in path else str(self.folder / path))
        until(lambda: self["time-pos"] is not None and (self["path"] or "").endswith(path))

    def becomes(self, **wanted):
        """Waits for these values: the script gets a key a moment later."""
        found, end = {}, time.monotonic() + 5
        while time.monotonic() < end:
            found = {name: self[name.replace("_", "-")] for name in wanted}
            if all(
                found[name] == (value if isinstance(value, bool) else pytest.approx(value))
                for name, value in wanted.items()
            ):
                return
        pytest.fail(f"{found} instead of {wanted}")

    def key(self, *names):
        for name in names:
            self("keypress", name)

    def messages(self, count=0):
        """What scripts were told since the last time, at least so many."""
        found = []
        while self["pid"] and (len(found) < count or self.events):
            found += [e["args"] for e in self.events if e.get("event") == "client-message"]
            self.events = []
        return found

    def on(self):
        self.key("Ctrl+u")
        until(lambda: self["user-data/yomyomi/on"])

    def off(self):
        self.key("Ctrl+u")
        self.over()

    def over(self):
        until(lambda: ["yomyomi-active", "no"] in self.messages())

    def started(self):
        """The arguments of each strip.py that was started."""
        path = self.base / "started"
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def log(self):
        return (self.folder / "log").read_text(encoding="utf-8", errors="replace")

    def close(self):
        if self.process.poll() is None:
            self("quit")
        self.said.close()
        self.socket.close()
        self.process.wait(10)


@pytest.fixture
def mpv(tmp_path):
    found = Mpv(tmp_path)
    yield found
    found.close()
    print(found.log())


def test_on_and_off(mpv):
    mpv.start("--input-ipc-server=~/mpv socket", "--sub-pos=90", "--sub-scale=1.3")
    before = [mpv[name] for name in CHANGED]
    mpv.key("Ctrl+u")
    assert mpv.messages(1) == [["yomyomi-active", "yes"]]
    until(lambda: mpv["user-data/yomyomi/on"])
    assert mpv.started() == [[str(mpv.folder / "mpv socket"), str(mpv.process.pid)]]
    assert mpv["sub-visibility"] is False and mpv["force-window"] is True
    assert (mpv["sub-pos"], mpv["sub-scale"], mpv["user-data/yomyomi/chosen"]) == (90, 1.3, False)
    # mpv would keep them for this video otherwise
    gone = set(before[3]) - set(mpv["watch-later-options"])
    assert gone == {"sub-pos", "sub-scale", "sub-visibility"} and len(before[3]) == len(mpv["watch-later-options"]) + 3
    assert "yomyomi: starting" in mpv.log()
    mpv.off()
    assert [mpv[name] for name in CHANGED] == before and mpv["user-data/yomyomi"] is None


def test_the_keys(mpv):
    mpv.start("--input-ipc-server=~/mpv")
    keys = {
        "Ctrl+LEFT": "before", "Ctrl+RIGHT": "after", "Ctrl+UP": "again", "t": "translation", "Alt+u": "language",
        "Alt+l": "lyrics",
    }  # fmt: skip
    mpv.on()
    mpv.messages()
    mpv.key(*keys)
    assert mpv.messages(len(keys)) == [["yomyomi", x] for x in keys.values()]
    mpv.off()
    mpv.key(*keys, "r", "F")
    mpv.on()  # by now it has got them all
    assert not [x for x in mpv.messages() if x[0] == "yomyomi"]
    assert not (mpv.state / "heights.json").exists() and not (mpv.state / "strip-size").exists()


def test_an_empty_state_folder_is_none(mpv):
    """As for the Python programs: not a folder at the top of the disk."""
    kept = mpv.folder / ".local/state/yomyomi"
    kept.mkdir(parents=True)
    mpv.start(XDG_STATE_HOME="")
    mpv.on()
    mpv.key("r")
    until((kept / "heights.json").exists)


def test_the_height_is_kept_for_a_folder(mpv):
    mpv.start("--input-ipc-server=~/mpv", "--sub-pos=95")
    kept = mpv.state / "heights.json"
    kept.write_text("damaged", encoding="utf-8")

    def heights():
        return json.loads(kept.read_text(encoding="utf-8") or "{}")

    mpv.on()
    mpv.key("R", "r", "r")  # 91 only after the last one
    songs, others = (hashlib.sha256(f"{mpv.folder}/{x}/".encode()).hexdigest() for x in ("songs", "others"))
    mpv.becomes(sub_pos=91)
    until(lambda: mpv["user-data/yomyomi/chosen"] and heights() == {songs: 91})
    mpv.play("others/three.wav")
    until(lambda: mpv["sub-pos"] == 95 and mpv["user-data/yomyomi/chosen"] is False)
    mpv.key("R", "R")
    mpv.becomes(sub_pos=100)
    mpv.key(*["r"] * 21)
    mpv.becomes(sub_pos=20)
    until(lambda: heights() == {songs: 91, others: 20})
    mpv.play("songs/two.wav")
    until(lambda: mpv["sub-pos"] == 91 and mpv["user-data/yomyomi/chosen"])
    mpv.play("av://lavfi:anullsrc")  # a stream has no folder
    until(lambda: mpv["sub-pos"] == 95 and mpv["user-data/yomyomi/chosen"] is False)
    mpv.key("r")
    mpv.becomes(sub_pos=91)
    assert len(heights()) == 2
    mpv.off()
    assert mpv["sub-pos"] == 95
    mpv.play("songs/one.wav")
    mpv.on()  # by now the script has seen the new file
    mpv.off()
    mpv.play("songs/two.wav")
    assert mpv["sub-pos"] == 95  # while it is off, mpv's own subtitles stay where they are
    mpv.on()
    assert mpv["sub-pos"] == 91 and mpv["user-data/yomyomi/chosen"]


def test_the_size_is_kept(mpv):
    mpv.start("--input-ipc-server=~/mpv")
    mpv.on()
    mpv.key("F", "G", "G", "G")
    mpv.becomes(sub_scale=1.2)
    mpv.off()
    assert mpv["sub-scale"] == 1
    mpv.on()
    assert mpv["sub-scale"] == pytest.approx(1.2)
    mpv.key(*["F"] * 12)
    mpv.becomes(sub_scale=0.4)
    mpv.key(*["G"] * 30)
    mpv.becomes(sub_scale=2.5)
    until(lambda: (mpv.state / "strip-size").read_text(encoding="utf-8") == "2.5")


CRASH = """
do("change-list", "script-opts", "append", "ytdl_hook-all_formats=no")
mpv.sendall(json.dumps({"command": ["dump-cache", 0, "no", str(here / "dump.mkv")], "async": True}).encode() + b"\\n")  # answers at its end
do("set_property", "user-data/yomyomi/holds", HOLDS)
do("set_property", "pause", True)
print("Traceback:", "ValueError: odd", sep=chr(10), file=sys.stderr)
sys.exit(1)
"""


@pytest.mark.parametrize("holds", [True, False])
def test_a_crash_leaves_nothing_behind(mpv, holds):
    mpv.start(
        "--input-ipc-server=~/mpv", "--script-opts=a=b", "--cache=yes", "--demuxer-max-bytes=1MiB", "--sub-pos=90"
    )
    mpv.play("av://lavfi:anullsrc")
    before = [mpv[name] for name in CHANGED]
    mpv.replace_strip(CRASH.replace("HOLDS", str(holds)))
    mpv["pause"] = False
    mpv.key("Ctrl+u")
    mpv.over()
    assert [mpv[name] for name in CHANGED] == before and mpv["user-data/yomyomi"] is None
    assert mpv["pause"] is not holds  # it had paused the video itself, or somebody else has
    until(lambda: "yomyomi ended: ValueError: odd" in mpv.log())
    assert (mpv.base / "dump.mkv").exists() and "Cache dumping stopped" in mpv.log()
    mpv.replace_strip()
    mpv.on()  # it can be started again


def test_off_before_it_listens(mpv):
    mpv.start("--input-ipc-server=~/mpv")
    mpv.replace_strip("time.sleep(60)")
    mpv.key("Ctrl+u")
    until(mpv.started)
    mpv.key("Ctrl+u")
    mpv.over()
    assert "yomyomi ended" not in mpv.log() and len(mpv.started()) == 1


@pytest.mark.parametrize("presses, starts", [(1, 2), (2, 1), (3, 2)])
def test_on_again_while_it_ends(mpv, presses, starts):
    mpv.start("--input-ipc-server=~/mpv")
    mpv.replace_strip(end="while not (here / 'may').exists(): time.sleep(0.01)")
    mpv.on()
    mpv.key("Ctrl+u", *["Ctrl+u"] * presses)
    mpv.messages()
    (mpv.base / "may").touch()
    mpv.over()
    if starts == 2:
        until(lambda: len(mpv.started()) == 2 and mpv["user-data/yomyomi/on"])
        mpv.off()  # and this time it stays off
    assert mpv["sub-visibility"] is True and len(mpv.started()) == starts


def test_a_socket_of_its_own(mpv):
    mpv.start()
    mpv.on()
    path = mpv.folder / f"runtime/yomyomi-mpv-{mpv.process.pid}"
    assert mpv.started() == [[str(path), str(mpv.process.pid)]] and path.is_socket()
    mpv.off()
    mpv.on()
    assert mpv.started()[1] == mpv.started()[0]
    mpv.close()
    assert not path.exists()


def test_a_trial_on_a_copy(mpv):
    copy = mpv.folder / "copy"
    shutil.copytree(mpv.base, copy)
    mpv.start(YOMYOMI_BASE=str(copy))
    mpv.on()
    assert (copy / "started").exists() and not mpv.started()
