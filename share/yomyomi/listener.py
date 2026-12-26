"""Listens to a video for strip.py: who says what, and when, ahead of the picture.

One JSON object per line. In:
  {"op": "open", "path": "...", "track": 1, "lang": "ja" | "he" | null, "live": null | FIFO,
   "time": 12.3 | null,                     where the picture is, null if nobody waits
   "track_lang": "jpn" | null, "known": [[start, end], ...],   the parts that are already known
   "video": "..." | null,                   the file whose picture may contain subtitles
   "lines": null | [[start, end], ...],    with "lines" (from subtitles) only their voices are wanted
   "lyrics": null | [[[start, end, "..."], ...], ...]}   of songs that this one may be, the likeliest first
  {"op": "at", "time": 99.0}               the video has jumped there
  {"op": "begins", "time": 5.0}            what comes through the FIFO begins there
Out:
  {"event": "ready"}                       the FIFO is being read
  {"event": "language", "lang": "ja"}      heard, when none was given
  {"event": "picture", "top": 0.8}         there are subtitles in the picture, from this part of its height on; the text comes from them
  {"event": "lines", "lines": [{"start": 1.2, "end": 3.4, "text": "...", "voice": 0 | ... | 7 | null}, ...], "ranges": ...}
  {"event": "voices", "voices": [0, null, ...]}    for the given lines
  {"event": "lyrics", "which": 0 | null, "move": -1.5}   the lyrics that are sung, and how much later than they say; null: none.
                             "voices" follow for those of the moved lines that do not end before the beginning
  {"event": "until", "time": 99.0, "end": false, "ranges": [[start, end], ...], "begin": 0}
                             everything from the picture up to there is known; all known parts; where the sound begins
  {"event": "note", "message": "...", "error": true}
It ends when everything is heard, which frees the graphics memory, and when its input is closed: with
status 0, or 3 after an error that it has told.

A second mpv without picture and sound gives the sound, as fast as it can be read; for a live stream
the first one passes on what it receives (its command dump-cache, through a FIFO). The model of
yomi/ears.py for the voices then runs over it; it also tells where nobody speaks. The speech
recognition gets pieces of up to half a minute, cut where nobody speaks, from the current
position on; what lies before it comes last.

Subtitles that are part of the picture say more exactly what is said than the speech recognition: if a file
has some (yomi/burned_in.py), it only listens where somebody speaks without one, in the same language.

Lyrics may be of another recording, or the video has an introduction: they are compared with what the speech
recognition hears of the singing. That is too full of mistakes to be read, but enough to find the place.
"""

import ctypes
import itertools
import json
import multiprocessing
import os
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I leaves it out
from yomi import log
from yomi.core import emit, onnx_threads


def find_in_picture(video, lang):
    onnx_threads()
    from yomi.burned_in import BurnedIn

    return BurnedIn.find(video, lang)


def end_with_parent():
    ctypes.CDLL(None).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG


request = finding = None
# already now and in its own process: importing torch takes two seconds and keeps other threads waiting
if __name__ == "__main__":
    log.begin(models=True)
    request = json.loads(sys.stdin.readline())
    if request.get("video") and request["lines"] is None:
        finding = ProcessPoolExecutor(1, multiprocessing.get_context("fork"), end_with_parent).submit(
            find_in_picture, request["video"], request["lang"]
        )

from yomi.ears import RATE, OutOfMemory, Voices, ear, foreign, language, make_room
from yomi.languages import KNOWN
from yomi.lines import make_lines, voice_of, without_loops
from yomi.lyrics import fit, moved

FAR = 600  # seconds; a stream from the network is read from its beginning if the picture is not further than this
SHORTEST, LONGEST = 14, 28  # seconds of a piece
SHORTEST_LIVE = 5
BATCH = 8  # pieces at once
FITS = 0.3  # the part of the lines of a song that has to be found in what is sung


class Sound:
    """What is said; grows until `ended`."""

    def __init__(self, command, begin=0):
        self.begin, self.data, self.ended = begin, bytearray(), False
        self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        threading.Thread(target=self.read, daemon=True).start()

    @classmethod
    def of_video(cls, path, track, track_lang, begin):
        network = "://" in path
        return cls(
            [
                "mpv",
                "--no-config",
                "--msg-level=all=error",
                "--no-video",
                "--no-sub",
                "--ytdl-format=ba/b",
                f"--start={begin}",
                *(
                    [f"--alang={track_lang}"]
                    if network and track_lang
                    else []
                    if network or not track
                    else [f"--aid={track}"]
                ),
                "--of=s16le",
                "--oac=pcm_s16le",
                "--audio-channels=mono",
                f"--audio-samplerate={RATE}",
                "--af=lavfi=[aresample=async=1]"
                if network
                else "--af=lavfi=[aresample=async=1:first_pts=0]",  # silence where the file has no sound
                "--o=-",
                "--",
                path,
            ],
            begin,
        )

    @classmethod
    def of_stream(cls, fifo):
        return cls(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-i",
                fifo,
                "-vn",
                "-af",
                "aresample=async=1",
                "-ac",
                "1",
                "-ar",
                str(RATE),
                "-f",
                "s16le",
                "-flush_packets",
                "1",
                "-",
            ]
        )

    def read(self):
        while part := self.process.stdout.read1(1 << 20):  # type: ignore[attr-defined]
            self.data += part
        self.ended = True

    @property
    def end(self):
        return self.begin + len(self.data) // 2 / RATE

    def __call__(self, a, b):
        a, b = (2 * max(0, int((t - self.begin) * RATE)) for t in (a, b))
        return np.frombuffer(bytes(self.data[a:b]), np.int16).astype(np.float32) / 32768


class Listener:
    def __init__(self, req, finding=None):
        """`finding`: the search for subtitles in the picture, which has begun already."""
        self.req, self.at, self.live = req, req["time"] or 0, req["live"]
        self.stream = bool(self.live or "://" in req["path"])
        self.lang = req["lang"]
        self.known = req["known"]  # [start, end] of what has been heard, in order
        self.batch = 1  # pieces at once: few at first and after a jump, as somebody waits
        self.voices = Voices()
        # BurnedIn; [(start, end, text), ...] that have come from it
        self.finding, self.picture, self.subtitles = (finding, None, [])
        self.foreign, self.settled = None, False  # whether they are translated, and whether that is certain
        if self.live:
            self.sound, self.begins = Sound.of_stream(self.live), threading.Event()
            emit(0, "ready")
        else:
            self.sound = self.read_from(self.at)

    def order(self, op, time):
        if op == "at":
            self.at, self.batch = time, 1
        else:
            self.sound.begin = time
            self.begins.set()

    def read_from(self, t):
        begin = max(0, t - 30) if self.stream and t > FAR else 0
        return Sound.of_video(self.req["path"], self.req["track"], self.req["track_lang"], begin)

    def run(self):
        if self.live:
            self.begins.wait()
        if self.lang and self.req["lines"] is None:
            threading.Thread(target=ear, args=(self.lang,), daemon=True).start()  # loads the model meanwhile
        if self.req["lines"] is not None:
            return self.only_voices(self.req["lines"])
        if self.req.get("lyrics"):
            return self.compare(self.req["lyrics"])
        most = BATCH
        while True:
            self.follow_sound()
            pieces, self.batch = self.next_pieces(self.batch), min(most, 2 * self.batch)
            if not pieces:
                self.batch = 1
                if self.sound.ended and max(self.voices.end, self.sound.begin) >= self.sound.end - 0.1:
                    break
                time.sleep(0.1)
                continue
            if self.finding:
                self.found_in_picture()
                if self.picture:
                    most = 3  # reading takes longer than listening, and a jump should not wait for that
            if not self.lang and not self.find_language(pieces):
                self.batch = 1
                time.sleep(0.1)
                continue
            try:
                self.hear(pieces)
            except OutOfMemory:  # another program needs the graphics card too
                make_room()
                if len(pieces) == 1:
                    raise
                self.batch = most = len(pieces) // 2
        if self.sound.end - self.sound.begin < 0.5:
            emit(0, "note", message="The sound of this video cannot be read", error=True)
        emit(0, "until", time=self.sound.end, end=True, ranges=self.known, begin=self.sound.begin)
        return None

    def found_in_picture(self):
        try:
            self.picture = self.finding.result()
        except Exception as e:  # then there is still the sound
            log.wrong("subtitles in the picture", e)
        self.finding = None
        if self.picture:
            onnx_threads()
            emit(0, "picture", top=self.picture.highest)
            if not self.lang:
                self.lang = self.picture.lang
                emit(0, "language", lang=self.lang)

    def follow_sound(self):
        """Voices for the new sound: for a stream as soon as it is worth it; for a file when all is read, and
        before that once for the part around the picture, as reading a long film takes a while."""
        new = self.sound.end - max(self.voices.end, self.sound.begin)
        if self.sound.ended:
            due = new > 0.1  # the voices come in whole steps: something always remains
        elif self.stream:
            due = new > (4 if self.live or self.voices.end < self.at + 60 else 60)
        else:
            due = self.req["time"] is not None and not self.voices.end and self.sound.end > self.at + 60
        if due:
            self.voices.follow(self.sound, whole=not self.stream)

    def compare(self, songs):
        while not self.sound.ended:
            time.sleep(0.1)
        self.voices.follow(self.sound)
        pieces, start = [], 0
        while start < self.sound.end - 0.5:
            stop = self.voices.pause(start + 15, start + 25)[0] if self.sound.end - start > 28 else self.sound.end
            pieces.append([start, stop])
            start = stop
        words, count = [], BATCH
        while pieces:
            try:
                words += [w for some in self.listen(pieces[:count]) for w in some]
                pieces = pieces[count:]
            except OutOfMemory:
                make_room()
                if count == 1:
                    raise
                count //= 2
        found = [fit(lines, words) for lines in songs]
        fitting = [i for i, (_, share, _) in enumerate(found) if share > FITS]
        if not fitting:
            return emit(0, "lyrics", which=None, move=0)
        # shortened lyrics fit just as well, but leave something out
        which = max(fitting, key=lambda i: (found[i][2], found[i][1]))
        move = round(found[which][0], 2)
        emit(0, "lyrics", which=which, move=move)
        emit(0, "voices", voices=[voice_of(self.voices, a, b) for a, b, _ in moved(songs[which], move)])
        return None

    def only_voices(self, lines):
        while True:
            ended = self.sound.ended
            before = self.voices.end
            self.follow_sound()
            if self.voices.end > before:
                emit(0, "voices", voices=[voice_of(self.voices, a, b) for a, b in lines])
            if ended:
                return
            time.sleep(0.2)

    # --- pieces ---
    def next_pieces(self, count):
        pieces, known = [], [*self.known]
        for _ in range(count):
            piece = self.next_piece(known)
            if not piece:
                break
            pieces.append(piece)
            known = merged([*known, piece])
        return pieces

    def next_piece(self, known):
        """The next [start, end] that has not been heard: from the picture on, then from the beginning."""
        last = self.voices.end - (0 if self.sound.ended else 1)
        for start in (max(self.sound.begin, self.at - 3), self.sound.begin):
            stop = last
            for a, b in known:
                if a - 0.05 <= start < b:  # a smaller gap is none
                    start = b
                elif a > start:
                    stop = min(stop, a)
                    break
            if start < stop - 0.05:
                break
        else:
            return None
        if stop - start <= LONGEST:
            if stop < last or self.sound.ended:  # up to something known, or to the end
                return [start, stop]
            if stop - start < (SHORTEST_LIVE if self.live else SHORTEST):
                return None
        quiet, length = self.voices.pause(
            start + (SHORTEST_LIVE if self.live else SHORTEST), min(stop, start + LONGEST)
        )
        if length < 0.3 and stop - start < LONGEST:  # the sentence goes on
            return None
        return [start, quiet]

    def words(self, pieces):
        """[(start, end, text), ...] for each of them. When several people shout at once the models leave out
        whole sentences of a long piece, and over music they fall into loops: where someone speaks but hardly
        a word has come, they listen again to that part alone. At its edges words can come twice or torn, so it
        has to bring something new."""
        found = self.listen(pieces)
        poor = [
            (i, a, b)
            for i, piece in enumerate(pieces)
            for a, b in self.parts(*piece)
            if [a, b] != piece and self.lacks_words(a, b, found[i])
        ]
        for some in itertools.batched(poor, 2 * BATCH, strict=False):
            try:
                again = self.listen([[a, b] for _, a, b in some])
            except OutOfMemory:  # what is there already is better than nothing
                make_room()
                break
            for (i, a, b), new in zip(some, again, strict=True):
                # else it is there, on the other side of a seam
                if letters(new, a, b) >= letters(found[i], a, b) + 3 and plain(new) not in plain(found[i]):
                    found[i] = sorted([w for w in found[i] if not a <= w[0] < b] + new, key=lambda w: w[0])
        return found

    def listen(self, pieces):
        return [
            without_loops([(start + a, min(start + b, end), text) for a, b, text in words if start + a < end])
            for (start, end), words in zip(pieces, ear(self.lang)([self.sound(*p) for p in pieces]), strict=True)
        ]

    def parts(self, start, end):
        """3 to 7 seconds each, cut where nobody speaks."""
        while end - start > 7:
            cut = self.voices.pause(start + 3, start + 7)[0]
            yield [start, cut]
            start = cut
        yield [start, end]

    def lacks_words(self, a, b, words):
        seconds = self.voices.speech(a, b)
        return seconds > 1.5 and letters(words, a, b) < KNOWN[self.lang].sparse * seconds

    def find_language(self, pieces):
        """From the 80 seconds with the most speech, not from a shout over the music at the beginning. False: wait for more."""
        parts = self.most_spoken()
        if sum(s for s, _ in parts) < 3 and not self.sound.ended:
            # a live stream goes on without words meanwhile
            return self.live and all(self.voices.speech(*p) < 0.4 for p in pieces)
        if spoken := [self.sound(*p) for s, p in parts if s > 0.4]:
            self.lang = language(spoken)
            emit(0, "language", lang=self.lang)
        return True

    def most_spoken(self):
        """[(seconds of speech, (start, end)), ...] of up to four parts of 20 seconds."""
        begin, end = self.sound.begin, self.voices.end
        parts = [(t, min(t + 20, end)) for t in np.arange(begin, end - 0.5, 20)]
        return sorted(((self.voices.speech(*p), p) for p in parts), reverse=True)[:4]

    def in_another_language(self):
        """Whether the sound is in another language than the subtitles in the picture."""
        if self.foreign is None or not self.settled:  # a minute with little speech says too little
            self.settled = self.sound.ended or self.voices.end - self.sound.begin > 180
            spoken = [self.sound(*p) for s, p in self.most_spoken() if s > 0.4]
            self.foreign = bool(spoken) and foreign(spoken, self.lang)
        return self.foreign

    def hear(self, pieces):
        lines, spoken = self.read(pieces) if self.picture else ([], pieces)
        # at once: the graphics memory may not suffice for listening, and what has been read is not read again
        if lines:
            emit(0, "lines", lines=lines, ranges=self.known)
            lines = []
        spoken = [p for p in spoken if self.voices.speech(*p) > 0.4]  # in seconds
        if spoken and self.lang and not (self.picture and self.in_another_language()):
            for words in self.words(spoken):
                words = [w for w in words if not any(a <= (w[0] + w[1]) / 2 <= b for a, b, _ in self.subtitles)]
                lines += make_lines(words, self.voices, self.lang)
        self.known = merged([*self.known, *pieces])
        if lines:
            emit(0, "lines", lines=lines, ranges=self.known)
        until = next((b for a, b in self.known if a <= max(self.at, self.sound.begin) + 0.1 and b > self.at), None)
        if until:
            emit(
                0,
                "until",
                time=until,
                end=self.sound.ended and until >= self.sound.end - 0.1,
                ranges=self.known,
                begin=self.sound.begin,
            )

    def read(self, pieces):
        """The subtitles in the picture as lines, and the parts in which somebody speaks without one."""
        lines, bare = [], []
        for a, b in merged(pieces):
            for start, end, text in self.picture.read(a, b):
                # it has come with the part before
                if not any(min(end, d) - max(start, c) > 0.5 * min(end - start, d - c) for c, d, _ in self.subtitles):
                    self.subtitles.append((start, end, text))
                    lines.append(
                        {
                            "start": round(start, 2),
                            "end": round(end, 2),
                            "text": text,
                            "voice": voice_of(self.voices, start, end),
                        }
                    )
        for piece in pieces:
            for a, b in self.parts(*piece):
                speech = self.voices.speech(a, b)
                written = sum(self.voices.speech(max(a, c), min(b, d)) for c, d, _ in self.subtitles if c < b and d > a)
                if speech > 1 and written < 0.25 * speech:
                    if bare and bare[-1][1] == a and b - bare[-1][0] <= LONGEST:
                        bare[-1][1] = b
                    else:
                        bare.append([a, b])
        return lines, bare


def plain(words):
    return "".join(c for w in words for c in w[2] if c.isalnum())


def letters(words, a, b):
    """How many of them begin between a and b, without punctuation."""
    return sum(c.isalnum() for start, _, text in words if a <= start < b for c in text)


def merged(ranges):
    out = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1] + 0.01:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def main():
    listener, status = None, 0

    def orders(listener):
        for line in sys.stdin:
            listener.order(**json.loads(line))
        listener.sound.process.kill()
        os._exit(0)  # closed: nobody waits for the rest

    try:
        listener = Listener(request, finding)
        threading.Thread(target=orders, args=(listener,), daemon=True).start()
        listener.run()
    except OutOfMemory:
        emit(
            0,
            "note",
            message="The graphics card has too little free memory: the speech recognition needs about 6 GB. "
            'With speech_on = "processor" in settings.toml it does without the card',
            error=True,
        )
        status = 3  # told
    except Exception as e:
        log.wrong("speech recognition", e)
        emit(0, "note", message=f"The speech recognition failed: {type(e).__name__}: {str(e)[:200]}", error=True)
        status = 3  # told
    if listener:
        listener.sound.process.kill()
    os._exit(status)  # without waiting for the threads


if __name__ == "__main__":
    main()
