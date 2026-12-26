"""The tests need no models and no graphics card, and run in a few seconds: what the models answer is recorded, or said
by a stand-in. The real ones are tested by share/yomyomi/selftest.py."""

import contextlib
import http.server
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SHARE = REPO / "share/yomyomi"
# A D-Bus that starts no services: the system's desktop portal would open its selection on the screen of the developer
BUS = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:tmpdir=/tmp</listen><policy context="default">
<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>"""

# Before yomi is imported: neither the developer's own settings nor an installed yomyomi take part
_folder = tempfile.TemporaryDirectory(prefix="yomyomi-test.")
os.environ.update(
    XDG_CONFIG_HOME=f"{_folder.name}/config", XDG_STATE_HOME=f"{_folder.name}/state", YOMYOMI_BASE=str(SHARE)
)
sys.path.insert(0, str(SHARE))
sys.dont_write_bytecode = True

with contextlib.suppress(ImportError):  # test_properties.py is then left out
    from hypothesis import settings

    settings.register_profile("short", deadline=None, database=None)
    settings.register_profile("long", deadline=None, database=None, max_examples=5000)
    settings.load_profile("short")


def pytest_configure():
    """No test reaches the screen of the developer."""
    for name in "DISPLAY SWAYSOCK I3SOCK HYPRLAND_INSTANCE_SIGNATURE NIRI_SOCKET XDG_CURRENT_DESKTOP".split():
        os.environ.pop(name, None)
    os.environ["WAYLAND_DISPLAY"] = "nonexistent"  # without it, a program would try wayland-0
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/nonexistent"


def pytest_sessionfinish(session):
    """With YOMYOMI_TEST_ALL a test that is left out is a failure: there, everything that the tests need is installed."""
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if os.environ.get("YOMYOMI_TEST_ALL") and reporter and reporter.stats.get("skipped"):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def load(path):
    """A command without the ending .py as a module."""
    name = Path(path).name.replace("-", "_")
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


@pytest.fixture(scope="session", autouse=True)
def without_ollama():
    """No test asks an Ollama that runs on this computer, or starts the program that watches over its models."""
    with pytest.MonkeyPatch.context() as m:
        m.setattr("yomi.readings.READING_MODEL", "")
        m.setattr("yomi.desktop._watched", float("inf"))
        yield


@pytest.fixture
def update(tmp_path, monkeypatch):
    """yomyomi-update with a folder of its own, and without a way to the network or to other programs."""
    module = load(REPO / "bin/yomyomi-update")
    base, state = tmp_path / "base", tmp_path / "state"
    (base / "yomi").mkdir(parents=True)
    (base / "yomi/settings.py").write_text((SHARE / "yomi/settings.py").read_text(encoding="utf-8"), encoding="utf-8")
    for name, value in {
        "BASE": str(base),
        "STATE": str(state),
        "VERSIONS": f"{base}/versions.json",
        "PENDING": f"{state}/updates.json",
        "UNFINISHED": f"{state}/unfinished.json",
        "PACKAGES_BEFORE": f"{state}/packages-before.txt",
        "MECARI": f"{base}/mecari",
        "DICTIONARIES": f"{base}/dictionaries",
        "ENGINES": f"{tmp_path}/opt",
        "UNIT": f"{tmp_path}/voicevox-engine.service",
        "HUB": f"{tmp_path}/hub",
    }.items():
        monkeypatch.setattr(module, name, value)

    def no_network(url, *_, **__):
        raise OSError(f"the tests have no network: {url}")

    monkeypatch.setattr(module, "fetch", no_network)
    monkeypatch.setattr(module, "end_yomyomi", lambda: None)
    return module


class Programs:
    """Stand-ins for other programs, which come first in PATH and note how they were called."""

    def __init__(self, folder):
        self.folder, self.noted = folder, folder / "calls.txt"
        folder.mkdir()

    def put(self, name, script="", folder=None):
        """`script`: what it does, in the language of the shell."""
        path = Path(folder or self.folder) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\nprintf '%s\\n' \"{name} $*\" >> '{self.noted}'\n{script}\n", encoding="utf-8")
        path.chmod(0o755)
        return str(path)

    def calls(self, name=""):
        lines = self.noted.read_text(encoding="utf-8").splitlines() if self.noted.exists() else []
        return [x for x in lines if x.startswith(name)]


@pytest.fixture
def programs(tmp_path, monkeypatch):
    found = Programs(tmp_path / "programs")
    monkeypatch.setenv("PATH", f"{found.folder}:{os.environ['PATH']}")
    return found


class Server:
    """A stand-in for a service, at an address of its own. `reply` gives the status and the answer to what is asked,
    e.g. "tags", as data or as bytes. `asked`: all of it."""

    def __init__(self):
        self.asked, stand_in = [], self

        class Handler(http.server.BaseHTTPRequestHandler):
            def answer(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"] or 0)) or "{}")
                what = self.path.rsplit("/", 1)[1]
                stand_in.asked.append((what, data))
                status, answer = stand_in.reply(what, data)
                self.send_response(status)
                self.end_headers()
                self.wfile.write(answer if isinstance(answer, bytes) else json.dumps(answer).encode() + b"\n")

            do_GET = do_POST = do_DELETE = answer

            def log_message(self, *_):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.handle_error = lambda *_: None  # who asks may be gone before the answer
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def reply(self, what, data):
        return 200, {}

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Ollama(Server):
    """`models`: {name: digest}. `answer`: gives the answer to a question, or a number, the status of a failure.
    `pull`: does what a download does, and gives its last line."""

    def __init__(self):
        super().__init__()
        self.models, self.answer, self.pull = {}, lambda question: "", lambda model: {"status": "success"}

    def reply(self, what, data):
        match what:
            case "tags":
                return 200, {"models": [{"name": k, "digest": v} for k, v in self.models.items()]}
            case "copy":
                self.models[data["destination"]] = self.models[data["source"]]
            case "delete":
                del self.models[data["model"]]
            case "pull":
                return 200, self.pull(data["model"])
            case "chat":
                answer = self.answer(data["messages"][0]["content"])
                return (answer, {}) if isinstance(answer, int) else (200, {"message": {"content": answer}})
        return 200, {}


@pytest.fixture
def server():
    stand_in = Server()
    yield stand_in
    stand_in.close()


@pytest.fixture
def ollama():
    stand_in = Ollama()
    yield stand_in
    stand_in.close()


@pytest.fixture(scope="module")
def screen():
    from screen import Screen

    with tempfile.TemporaryDirectory(prefix="yy.") as folder:  # short: a socket's path has 107 characters at most
        found = Screen(Path(folder))
        yield found
        found.close()
