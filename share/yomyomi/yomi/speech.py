"""Speech: VOICEVOX for Japanese with Mecari's pitch, Piper voices for Hebrew with even timing."""

import difflib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import groupby

import numpy as np

from .core import emit, once, snapshot, split_sentences
from .languages import KNOWN
from .log import wrong
from .mecari import PARTICLE_SOUNDS, morae, phrases, sound
from .pronounce import hebrew_sounds
from .settings import (
    HEBREW_GAP,
    HEBREW_NOISE,
    HEBREW_PAUSE,
    HEBREW_SYLLABLE,
    HEBREW_VOICES,
    LOUDNESS,
    VOICEVOX,
    VOICEVOX_VOICES,
)


# --- Japanese -----------------------------------------------------------------
class Voicevox:
    """The engine, started when it is first needed."""

    started = False

    def ask(self, what, **kw):
        import requests

        answer = requests.post(f"{VOICEVOX}/{what}", timeout=120, **kw)
        answer.raise_for_status()
        return answer

    def answers(self):
        import requests

        try:
            return bool(requests.get(f"{VOICEVOX}/version", timeout=2))
        except requests.ConnectionError:
            return False

    def start(self):
        if self.answers():
            return
        if subprocess.run(["systemctl", "--user", "start", "voicevox-engine"], capture_output=True).returncode:
            raise RuntimeError(
                "VOICEVOX does not start (systemctl --user status voicevox-engine); ./install.sh voicevox installs it"
            )
        self.started = True
        for _ in range(100):
            if self.answers():
                return
            time.sleep(0.3)

    def stop(self):
        if self.started:
            subprocess.run(["systemctl", "--user", "stop", "voicevox-engine"])


engine = Voicevox()


def japanese_voice(text, path, accent=None, written=None, who="female", sentences=()):
    """`accent`: of a single word given in kana. `written`: the same word as in the
    text, for an inflected form, whose accent has to be worked out. `sentences`: the
    analysis that the window shows."""
    engine.start()
    speaker = {"speaker": VOICEVOX_VOICES[who]}
    query = engine.ask("audio_query", params={"text": text, **speaker}).json()
    spoken = [m for p in query["accent_phrases"] for m in p["moras"]]
    if accent is not None and spoken:
        phrase = {"moras": spoken, "accent": accent or len(spoken), "pause_mora": None, "is_interrogative": False}
        query["accent_phrases"] = engine.ask("mora_data", params=speaker, json=[phrase]).json()
    elif spoken:
        query["accent_phrases"] = with_pitch(text, written, spoken, speaker, sentences) or query["accent_phrases"]
    save_speech(path, engine.ask("synthesis", params=speaker, json=query).content)


def with_pitch(text, written, spoken, speaker, sentences):
    """VOICEVOX's phrases with the pitch and the readings of Mecari, None if they don't fit."""
    import requests

    ours, theirs = phrases(written or text), [m["text"] for m in spoken]
    if (
        not ours
        or not as_shown(ours, theirs, text, sentences)
        or (written and [m for p in ours for m in p[0]] != theirs)
    ):
        return None
    try:
        return engine.ask(
            "accent_phrases", params={"text": in_kana(ours, spoken, text), "is_kana": True, **speaker}
        ).json()
    except requests.HTTPError as e:  # a sound that VOICEVOX does not have
        wrong("voicevox", e)


def as_shown(phrases, other, text, sentences):
    """Where Mecari and VOICEVOX (`other`) read a word differently, the reading shown
    in the window decides, if it is one of the two: さむかった, not さぶかった. False if
    that takes VOICEVOX's reading of the whole sentence."""

    def fold(morae):
        return sound([m.translate(PARTICLE_SOUNDS) for m in morae])

    tokens = next((s["tokens"] for s in sentences if s["text"] == text), [])
    shown = fold(morae("".join(t.get("say") or t["s"] for t in tokens)))
    ours = [(p[0], k) for p in phrases for k in range(len(p[0]))]
    said = [phrase[k] for phrase, k in ours]
    for what, a, b, c, d in difflib.SequenceMatcher(None, said, other, autojunk=False).get_opcodes():
        near = slice(max(0, a - 1), b + 1), slice(max(0, c - 1), d + 1)
        if what != "equal" and fold(other[near[1]]) in shown and fold(said[near[0]]) not in shown:
            if b - a != d - c:
                return False
            for (phrase, k), m in zip(ours[a:b], other[c:d], strict=True):
                phrase[k] = m
    return True


def in_kana(phrases, spoken, text):
    """VOICEVOX's notation: キョ'オワ/ア_ツイ、... The vowels it would leave voiceless
    (_, the u of です) are taken over from its own reading, `spoken`."""
    ours = [m for p in phrases for m in p[0]]
    whispered = set()
    for a, b, n in difflib.SequenceMatcher(
        None, ours, [m["text"] for m in spoken], autojunk=False
    ).get_matching_blocks():
        whispered |= {a + i for i in range(n) if spoken[b + i]["vowel"] in ("A", "I", "U", "E", "O")}
    out, i = "", 0
    for phrase, fall in phrases:
        if not phrase:
            out += "、"
            continue
        out += "/" if out and out[-1] != "、" else ""
        for k, m in enumerate(phrase, 1):
            out += ("_" if i in whispered else "") + m + ("'" if k == (fall or len(phrase)) else "")
            i += 1
    return out.strip("、") + ("？" if re.search(r"[?？]\W*$", text) else "")


# --- Hebrew --------------------------------------------------------------------
@once
def hebrew_speaker(who):
    from onnxruntime import InferenceSession

    repo, model, config, _ = HEBREW_VOICES[who]
    with open(f"{snapshot(repo)}/{config}", encoding="utf-8") as f:
        ids = json.load(f)["phoneme_id_map"]
    return InferenceSession(with_lengths(f"{snapshot(repo)}/{model}"), providers=["CPUExecutionProvider"]), ids


def with_lengths(path):
    """The Piper voice, changed so that it takes the length of every sound from outside. Piper (VITS) draws them
    at random. The predicted lengths become a second output ("lengths", in frames of 256 samples, not rounded),
    the ones to use an input ("use_lengths")."""
    import onnx
    from onnx import TensorProto, helper

    model = onnx.load(path)
    graph = model.graph
    (ceil,) = (n for n in graph.node if n.op_type == "Ceil")  # fails for another kind of voice
    predicted, used = ceil.input[0], ceil.output[0]
    graph.node.remove(ceil)
    for node in graph.node:
        node.input[:] = ["use_lengths" if i == used else i for i in node.input]
    graph.input.append(helper.make_tensor_value_info("use_lengths", TensorProto.FLOAT, [None, 1, None]))
    at = next(i for i, n in enumerate(graph.node) if predicted in n.output)
    graph.node.insert(at + 1, helper.make_node("Identity", [predicted], ["lengths"]))
    graph.output.append(helper.make_tensor_value_info("lengths", TensorProto.FLOAT, [None, 1, None]))
    return model.SerializeToString()


def hebrew_voice(text, path, ipa=None, who="female"):
    """Speech with regular timing. Left alone, the voice draws the length of every
    sound at random: some words come out at twice the speed of others, words run
    into each other, and a gap of 0.4 s can open in the middle of a phrase."""
    from onnxruntime import RunOptions

    ipa = ipa or hebrew_sounds(text)
    session, table = hebrew_speaker(who)
    sounds = [c for c in ipa.strip() if c in table]
    ids = table["^"] + table["_"] + [i for c in sounds for i in table[c] + table["_"]] + table["$"]
    request = {
        "input": np.array([ids]),
        "input_lengths": np.array([len(ids)]),
        # variation of the sound, length, variation of the length
        "scales": np.array([HEBREW_NOISE, 1, 0.01], np.float32),
        "use_lengths": np.ones((1, 1, len(ids)), np.float32),
    }
    if any(i.name == "sid" for i in session.get_inputs()):  # a file with several speakers
        request["sid"] = np.array([0])
    half = RunOptions()
    half.only_execute_path_to_fetches = True
    lengths = even(sounds, session.run(["lengths"], request, half)[0][0, 0] * HEBREW_VOICES[who][3])
    request["use_lengths"] = lengths[None, None]
    speech = session.run(["output"], request)[0].squeeze()
    save_speech(path, without_breaths(speech, sounds, lengths), 22050)


def stretches(sounds):
    """(start, end, whether it is a word) of each word and of what is between them."""
    i = 0
    for word, group in groupby(sounds, str.isalpha):  # ˈ counts as a letter
        j = i + len(list(group))
        yield i, j, word
        i = j


def without_breaths(speech, sounds, lengths):
    """The voice learnt to breathe in at every pause, also after the last word and
    where nobody would. It cannot pass for real breathing, which is 28 dB below the
    speech when reading aloud (Trouvain et al. 2020); this noise is 48 dB below.
    The pauses are where `lengths` says; the sounds beside them reach into them a
    little, and are louder than the noise."""
    step = 128  # samples, half a frame
    n = len(speech) // step + 1
    level = np.sqrt((np.pad(speech, (0, n * step - len(speech))).reshape(n, step) ** 2).mean(1))
    loud = level > 0.016 * np.sqrt((speech**2).mean()) + 1e-6  # -36 dB
    at = (np.concatenate([[0], np.cumsum(lengths)]) * 2).astype(int)  # of each length, in steps
    pauses = [(0, at[2])] + [
        (at[2 * i + 2], at[2 * j + 2] if j < len(sounds) else n) for i, j, word in stretches(sounds) if not word
    ]
    gain = np.ones(n)
    for start, end in pauses:
        while start < end and (loud[start] if start else False):
            start += 1
        while end > start and end < n and loud[end - 1]:
            end -= 1
        if end - start > 5:  # 30 ms
            gain[start + (start > 0) : end - (end < n)] = 0.03
    smooth = np.interp(np.arange(len(speech)), np.arange(n) * step + step / 2, gain)
    return speech * smooth.astype(speech.dtype)


def even(sounds, lengths):
    """Whole numbers of frames for all sounds, from those predicted. Each sound has
    two of them, its own and that of the blank after it; one more pair comes first."""
    frame = 1000 * 256 / 22050  # ms
    out = np.array(lengths)
    for i, j, word in stretches(sounds):
        part = slice(2 * i + 2, 2 * j + 2)
        now = out[part].sum() * frame
        if word:
            syllables = sum(c in "aeiou" for c in sounds[i:j]) or 1
            want = max(now, HEBREW_SYLLABLE * syllables * (now / syllables / HEBREW_SYLLABLE) ** 0.35)
        elif j == len(sounds):
            want = HEBREW_PAUSE[1]
        elif set(sounds[i:j]) - {" "}:
            want = HEBREW_PAUSE[0]
        else:  # where the voice wants a break itself, it gets a short one
            want = min(max(now, HEBREW_GAP[0]), HEBREW_GAP[1]) if now < 120 else 1.6 * HEBREW_GAP[1]
        out[part] *= want / now
    return np.maximum(1, np.diff(np.round(np.cumsum(out)), prepend=0)).astype(np.float32)


# --- playing -------------------------------------------------------------------
def save_speech(path, sound, rate=None):
    """`sound`: samples, or the bytes of a WAV file. All voices get the same loudness."""
    import soundfile

    if rate is None:
        sound, rate = soundfile.read(io.BytesIO(sound), dtype="float32")
    n = rate // 50
    level = np.sqrt((sound[: len(sound) // n * n].reshape(-1, n) ** 2).mean(1)) if len(sound) >= n else np.zeros(1)
    level = np.sqrt((level[level > 0.1 * level.max()] ** 2).mean()) if level.max() > 0 else 1  # without the pauses
    if level < 0.003:  # nothing was said, as in "……": do not make the noise loud
        level = 1
    soundfile.write(
        path, sound * min(10 ** (LOUDNESS / 20) / level, 0.98 / max(np.abs(sound).max(initial=0), 1e-6)), rate
    )


class Player:
    """Plays one request at a time. Each has a number; it is over when a later one has come."""

    def __init__(self):
        self.now, self.process, self.lock, self.folder = 0, None, threading.Lock(), None

    def stop(self):
        """Returns the number for the next request."""
        with self.lock:
            self.now += 1
            if self.process and self.process.poll() is None:
                self.process.terminate()
            return self.now

    def start(self, path, number):
        with self.lock:
            if number == self.now:
                self.process = subprocess.Popen(["pw-play", path])
                return self.process
        return None

    def clean_up(self):
        """At the end of the worker, which does not wait for a voice that is still at work."""
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)


player = Player()


def op_speak(req, number, sentences=()):
    lang, who = req["lang"], req.get("voice") or "female"
    parts = [req["text"]] if req.get("ipa") else split_sentences(req["text"], lang)

    def synthesize(n):
        if number == player.now:
            path = f"{folder}/{n}.wav"
            if lang == "ja":
                japanese_voice(parts[n], path, req.get("accent"), req.get("written"), who, sentences)
            elif lang == "he":
                hebrew_voice(parts[n], path, req.get("ipa"), who)
            else:
                raise RuntimeError(f"there is no voice for {KNOWN[lang].name} yet")
            return path
        return None

    try:
        # One sentence ahead, so that the pauses between them do not depend on the computer
        with (
            tempfile.TemporaryDirectory(dir=os.environ.get("XDG_RUNTIME_DIR")) as folder,
            ThreadPoolExecutor(1) as ahead,
        ):
            player.folder = folder
            coming = ahead.submit(synthesize, 0)
            for n in range(1, len(parts) + 1):
                path = coming.result()
                playing = player.start(path, number)
                if not playing:
                    return
                if n < len(parts):
                    coming = ahead.submit(synthesize, n)
                emit(req["id"], "speech", state="playing")
                playing.wait()
                os.unlink(path)
                if number != player.now:
                    return
    except Exception as e:
        wrong("speech", e)
        emit(req["id"], "speech", state="error", message=f"Speech failed: {e}")
        return
    emit(req["id"], "speech", state="done")
