"""What all parts of the worker share: folders, loading models, the output, letters and sentences."""

import contextlib
import functools
import json
import multiprocessing
import os
import re
import threading
import time

from .languages import KNOWN, letter, own_letter
from .log import note
from .settings import THREADS

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.update(
    HF_HUB_OFFLINE="1",  # yomyomi-update --fetch has got everything
    HF_HUB_DISABLE_TELEMETRY="1",
    ORT_DISABLE_TELEMETRY="1",  # or onnxruntime sends data about the computer, at times about the models, to Microsoft
    HIMOTOKI_DB_PATH=f"{BASE}/dictionaries/himotoki.db",
    TOKENIZERS_PARALLELISM="false",
    OPENBLAS_NUM_THREADS=str(THREADS),  # numpy: with those of all cores, small models take ten times as long
    # PyTorch's threads sleep while they wait. Else they go round in circles, and models that run side by side
    # slow each other down: five times the processor time, and nearly three times as long on a busy computer
    OMP_WAIT_POLICY="PASSIVE",
)
# where install.sh has put them
with contextlib.suppress(OSError), open(f"{BASE}/models-folder", encoding="utf-8") as _f:
    os.environ["HF_HUB_CACHE"] = _f.read().strip()
# Revisions of the models, fetched by yomyomi-update. Those of
# dicta-il also pin the Python code that trust_remote_code runs.
with open(f"{BASE}/versions.json", encoding="utf-8") as _f:
    REV = {m["repo"]: m["rev"] for m in json.load(_f)["models"]}

# The progress bars of the libraries want a lock between processes. Python's own choice, "forkserver", starts a process
# for that, which complains at the end
multiprocessing.set_start_method("fork", force=True)

# Libraries print to stdout; keep the real one for events only.
_out = os.fdopen(os.dup(1), "w", encoding="utf-8")
os.dup2(2, 1)
_out_lock = threading.Lock()


def emit(id_, event, **data):
    with _out_lock:
        print(json.dumps({"id": id_, "event": event, **data}, ensure_ascii=False), file=_out, flush=True)


class Outdated(Exception):
    """A newer request has come, or the window is closed: nobody waits for this one."""


class Turn:
    """Which of the numbered requests is being answered, and the newest one."""

    now = newest = 0

    def check(self):
        if self.now < self.newest:
            raise Outdated


turn = Turn()


def once(load):
    """Load a model at its first use and keep it. Different ones can load at the same time."""
    kept, lock = {}, threading.Lock()

    @functools.wraps(load)
    def get(*which):
        if which not in kept:
            with lock:
                if which not in kept:
                    t = time.perf_counter()
                    kept[which] = load(*which)
                    note(f"{' '.join((load.__name__, *which))} loaded in {time.perf_counter() - t:.1f}s")
        return kept[which]

    return get


def onnx_threads():
    """Left alone, onnxruntime takes all cores for each model, and the threads of one that is
    done keep spinning for a while: the next model then needs almost twice the time."""
    import onnxruntime

    class Session(onnxruntime.InferenceSession):
        def __init__(self, path, sess_options=None, **kw):
            options = sess_options or onnxruntime.SessionOptions()
            options.intra_op_num_threads = options.intra_op_num_threads or THREADS
            options.add_session_config_entry("session.force_spinning_stop", "1")
            super().__init__(path, options, **kw)

    onnxruntime.InferenceSession = Session


def snapshot(repo, kind="models"):
    """The folder with the files of a model, in the cache that all programs share which use Hugging Face."""
    from huggingface_hub.constants import HF_HUB_CACHE

    path = f"{HF_HUB_CACHE}/{kind}--{repo.replace('/', '--')}/snapshots/{REV[repo]}"
    if not os.path.isdir(path):
        raise RuntimeError(f"{repo} is missing: run yomyomi-update --fetch")
    return path


# --- letters and sentences ----------------------------------------------------
KANJI = "\u3400-\u9fff\U00020000-\U0003ffff"  # for use in [...]
KANA, JA, HE = own_letter("ja"), letter("ja"), letter("he")
_katakana = {c: c - 0x60 for c in range(ord("ァ"), ord("ヶ") + 1)}


def to_hiragana(s):
    return s.translate(_katakana)


def share(pattern, text):
    letters = [c for c in text if c.isalpha()]
    return sum(bool(pattern.match(c)) for c in letters) / len(letters) if letters else 0.0


def split_sentences(text, lang):
    """Also at a comma or space where a sentence is too long: the analysis takes four
    times as long for twice the length, and fails at some point."""
    ends, longest = KNOWN[lang].ends, KNOWN[lang].longest
    inside = r"(?<=[0-9A-Za-z])\.(?=[0-9A-Za-z])|(?<=(?<![א-ת\"'])[א-ת])\.(?=\s?[א-ת])"  # 3.5, example.com, א.ב. יהושע
    out = []
    for s in re.findall(rf"(?:[^{ends}\n]|{inside})+[{ends}]*[」』\"”)）]*|[{ends}]+", text):
        while len(s) > longest:
            cut = max(s.rfind(c, 0, longest) for c in "、，, ") + 1 or longest
            out.append(s[:cut])
            s = s[cut:]
        out.append(s)
    return [s for s in out if s.strip()]
