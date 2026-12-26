"""Has Ollama unload yomyomi's language models as soon as another program needs the graphics memory.

Runs in a unit of its own, from the loading of a model until Ollama has none of them any more: yomi/desktop.py,
make_room(). Ollama itself makes room only for other models of its own. Needs NVIDIA's driver, and does nothing without.

A program that wants more at once than there is can still fail: the driver tells only who has how much.
"""

import contextlib
import ctypes
import http.client
import json
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from yomi.settings import LLM, OLLAMA, READING_MODEL

GB = 1 << 30
SCARCE = 2 * GB  # free memory below which another program gets more
AHEAD = 1  # seconds: also if there will be so little then, should the program go on growing like this
FOREIGN = GB // 2  # what another program has at least to count
# yomyomi's own speech recognition, and mpv with its video, are no reason to unload the model that translates it
OURS = re.compile(rb"ollama|/yomyomi/\w+\.py|^(\S*/)?mpv\0")
IDLE = 20  # seconds since the last answer: who is asking right now needs the model
LOOK, ASK = 0.25, 5  # seconds between two looks at the card, which cost 0.2 ms, and between two questions to Ollama
GONE = 90  # seconds without a model after which this ends; loading one may take that long


class Process(ctypes.Structure):
    _fields_ = [("pid", ctypes.c_uint), ("used", ctypes.c_ulonglong), ("gi", ctypes.c_uint), ("ci", ctypes.c_uint)]


class Memory(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class Cards:
    """The graphics cards, by the library that comes with NVIDIA's driver. OSError where there is none."""

    def __init__(self):
        self.nvml = ctypes.CDLL("libnvidia-ml.so.1")
        count = ctypes.c_uint()
        if self.nvml.nvmlInit_v2() or self.nvml.nvmlDeviceGetCount_v2(ctypes.byref(count)):
            raise OSError("NVIDIA's driver does not answer")
        self.cards = [ctypes.c_void_p() for _ in range(count.value)]
        for n, card in enumerate(self.cards):
            self.nvml.nvmlDeviceGetHandleByIndex_v2(n, ctypes.byref(card))

    def __iter__(self):
        """(free memory, {process: its memory}) of each."""
        for card in self.cards:
            memory, processes = Memory(), {}
            if self.nvml.nvmlDeviceGetMemoryInfo(card, ctypes.byref(memory)):
                continue
            for kind in "Compute", "Graphics":
                count, found = ctypes.c_uint(256), (Process * 256)()
                if not self.nvml[f"nvmlDeviceGet{kind}RunningProcesses_v3"](card, ctypes.byref(count), found):
                    # one that does both is in both lists; the largest number stands for "not known"
                    processes |= {p.pid: p.used for p in found[: count.value] if p.used < 1 << 63}
            yield memory.free, processes


def command(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return f.read()
    except OSError:
        return b""


class Others:
    """The programs that are not yomyomi's, on the cards that Ollama uses."""

    def __init__(self, cards):
        self.cards, self.had, self.at = cards, {}, None

    def in_need(self, now):
        """The name of the one for which there is too little memory, or None."""
        needs, had, since = None, self.had, self.at
        self.had, self.at = {}, now
        for n, (free, processes) in enumerate(self.cards):
            commands = {pid: command(pid) for pid in processes}
            others = [pid for pid, line in commands.items() if processes[pid] >= FOREIGN and not OURS.search(line)]
            self.had[n] = sum(processes[pid] for pid in others)
            grown = max(0, self.had[n] - had.get(n, 0)) / (now - since) if since is not None and now > since else 0
            if others and free - AHEAD * grown < SCARCE and any(b"ollama" in line for line in commands.values()):
                largest = max(others, key=processes.__getitem__)
                needs = os.path.basename(commands[largest].split(b"\0")[0]).decode(errors="replace") or str(largest)
        return needs


def ask(method, path, **what):
    ollama = http.client.HTTPConnection(urllib.parse.urlsplit(OLLAMA).netloc, timeout=10)
    try:
        ollama.request(method, path, json.dumps(what) if what else None, {"Content-Type": "application/json"})
        return json.loads(ollama.getresponse().read())
    finally:
        ollama.close()


class Models:
    """yomyomi's models that Ollama has loaded."""

    names = {name for models in LLM.values() for name, _ in models.values()} | {READING_MODEL}

    def __init__(self):
        self.loaded, self.until, self.since = {}, {}, {}

    def look(self, now):
        found = [m for m in ask("GET", "/api/ps")["models"] if m["name"] in self.names]
        self.loaded = {m["name"]: m["size_vram"] for m in found}
        for m in found:  # each answer moves the time at which it is unloaded
            if self.until.get(m["name"]) != m["expires_at"]:
                self.until[m["name"]], self.since[m["name"]] = m["expires_at"], now

    def idle(self, now):
        """The largest one that nobody has used for a while, or None."""
        idle = [name for name, size in self.loaded.items() if size and now - self.since[name] >= IDLE]
        return max(idle, key=self.loaded.__getitem__, default=None)


def free(name):
    with contextlib.suppress(OSError, http.client.HTTPException, ValueError):
        ask("POST", "/api/generate", model=name, keep_alive=0)  # after the answer that it may be writing


def watch(others, models, clock=time.monotonic, sleep=time.sleep):
    seen = clock()
    asked = seen - ASK
    while clock() - seen < GONE:
        now = clock()
        if now - asked >= ASK:
            asked = now
            try:
                models.look(now)
            except OSError, http.client.HTTPException, ValueError, KeyError:  # Ollama is starting again, or has ended
                models.loaded = {}
        if models.loaded:
            seen = now
        program = others.in_need(now)
        if program and (name := models.idle(now)):
            print(f"{name} leaves the graphics card for {program}", flush=True)
            free(name)
            asked = now - ASK
        sleep(LOOK)


if __name__ == "__main__":
    try:
        watch(Others(Cards()), Models())
    except OSError as e:
        sys.exit(print(f"nothing to do: {e}"))
