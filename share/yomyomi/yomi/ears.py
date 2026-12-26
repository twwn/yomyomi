"""The models that listen: who speaks (Nemotron 3 Diarization), what is said (Cohere Transcribe for
Japanese, ivrit.ai's Whisper for Hebrew). For listener.py; on the graphics card if PyTorch can use it."""

import threading

import numpy as np
import torch
import transformers
from transformers import (  # here and not where they are needed: two threads at once break its lazy imports
    AutoModelForAudioFrameClassification,
    AutoModelForSpeechSeq2Seq,
    AutoProcessor,
    WhisperForConditionalGeneration,
    WhisperProcessor,
)
from transformers.models.whisper.tokenization_whisper import _combine_tokens_into_words

from .card import choose
from .core import once, snapshot
from .languages import KNOWN
from .settings import LANGUAGES

RATE = 16000
HOP = 100  # results of the voice model per second
VOICES = "nvidia/Nemotron-3-Diarization"
JAPANESE = "CohereLabs/cohere-transcribe-2.0"
HEBREW = "ivrit-ai/whisper-large-v3-turbo"
WHICH = "openai/whisper-tiny"  # which language it is; the one for Hebrew takes everything for Hebrew
WINDOW = 1200  # seconds; of a longer stream the last half of this is looked at again when it has grown
PART = 300  # seconds that are prepared for the voice model at once
DEVICE, _ = choose()
NUMBERS = torch.bfloat16 if DEVICE == "cuda" else torch.float32  # which a processor calculates about nine times as fast
OutOfMemory, make_room = torch.cuda.OutOfMemoryError, torch.cuda.empty_cache
transformers.logging.disable_progress_bar()
transformers.logging.set_verbosity_error()  # else dozens of remarks about options
loading = threading.Lock()  # from_pretrained changes torch's default type for all threads meanwhile


def on_card(model_class, repo, **options):
    with loading:
        return model_class.from_pretrained(snapshot(repo), dtype=NUMBERS, **options).to(DEVICE).eval()


@once
def voice_model():
    return AutoProcessor.from_pretrained(snapshot(VOICES)), on_card(AutoModelForAudioFrameClassification, VOICES)


class Voices:
    """The probability for each of up to eight voices, every 10 ms."""

    def __init__(self):
        self.begin, self.p = None, np.zeros((0, 8), np.float32)

    @property
    def end(self):
        return 0 if self.begin is None else self.begin + len(self.p) / HOP

    def follow(self, sound, whole=False):
        """Again over the last part, or the whole, and what is new. The model numbers the voices in the order
        in which they come, so the numbers of the new result are matched to those that are already used."""
        if self.begin is None:
            self.begin = sound.begin
        keep = 0 if whole or len(self.p) < WINDOW * HOP else len(self.p) - WINDOW * HOP // 2
        processor, model = voice_model()
        features = []
        for a in np.arange(self.begin + keep / HOP, sound.end, PART):  # of three hours at once they would need 7 GB
            part = sound(a, a + PART)
            features.append(processor(part, sampling_rate=RATE).input_features[:, : max(1, len(part) * HOP // RATE)])
        with loading, torch.inference_mode():
            new = (
                model(input_features=torch.cat(features, 1).to(DEVICE, dtype=model.dtype))
                .logits[0]
                .float()
                .sigmoid()
                .cpu()
                .numpy()
            )
        old = self.p[keep:]
        if len(old):
            alike, order = old.T @ new[: len(old)], [None] * 8  # old number: new number
            for _ in range(8):
                i, j = np.unravel_index(alike.argmax(), alike.shape)
                order[i] = j
                alike[i], alike[:, j] = -1, -1
            new = new[:, order]
        self.p = np.concatenate([self.p[:keep], new])

    def part(self, a, b):
        if b <= self.begin or a >= self.end:
            return np.zeros((1, 8), np.float32)
        i = min(max(0, int((a - self.begin) * HOP)), len(self.p) - 1)
        return self.p[i : max(i + 1, int((b - self.begin) * HOP))]

    def speech(self, a, b):
        """Seconds with speech."""
        return float((self.part(a, b).max(1) > 0.5).sum()) / HOP

    def spoken(self, a, b):
        """The part of a to b in which someone speaks: a word's time often begins in the silence before it."""
        loud = np.flatnonzero(self.part(a, b).max(1) > 0.5)
        return (a + float(loud[0]) / HOP, max(b - 0.1, a + float(loud[-1] + 1) / HOP)) if len(loud) else (a, b)

    def pause(self, a, b):
        """The middle and the length of the longest silence between a and b, or the most silent moment."""
        loud = self.part(a, b).max(1)
        edges = np.flatnonzero(np.diff(np.concatenate([[0], loud < 0.4, [0]])))
        if len(edges):
            i = (edges[1::2] - edges[::2]).argmax()
            return a + float(edges[2 * i] + edges[2 * i + 1]) / 2 / HOP, float(edges[2 * i + 1] - edges[2 * i]) / HOP
        # beyond the ends as at the ends: with zeros there, these would always be the most silent
        smooth = np.convolve(np.pad(loud, 7, "edge"), np.ones(15) / 15, "valid")
        return a + float(smooth.argmin()) / HOP, 0.0


@once
def ear(lang):
    """A function: [sound, ...] -> [[(start, end, word), ...], ...]"""
    make = {"ja": japanese, "he": hebrew}.get(lang)
    if not make:
        raise RuntimeError(f"There is no speech recognition for {KNOWN[lang].name} yet")
    return make()


def japanese():
    processor, model = AutoProcessor.from_pretrained(snapshot(JAPANESE)), on_card(AutoModelForSpeechSeq2Seq, JAPANESE)

    def hear(sounds):
        inputs = processor.apply_transcription_request(sounds, language="ja").to(DEVICE, dtype=model.dtype)
        rows = inputs.pop("audio_chunk_index")
        with torch.inference_mode():
            out = model.generate(**inputs, max_new_tokens=400, return_alignment_logits=True)
        texts = processor.decode(out.sequences, skip_special_tokens=True, audio_chunk_index=rows)
        timed = processor.align_word_timestamps(texts, out.alignment_logits, inputs["attention_mask"], "ja", rows)
        return [with_marks(text, t["chunks"]) for text, t in zip(texts, timed, strict=True)]

    return hear


def with_marks(text, chunks):
    """The timed parts leave out the punctuation: it goes to the part before it."""
    words, at = [], 0
    for c in chunks:
        i = text.find(c["text"], at)
        if i < 0:
            continue
        if words:
            words[-1][2] += text[at:i]
        words.append([*c["timestamp"], (text[:i] if not words else "") + c["text"]])
        at = i + len(c["text"])
    if words:
        words[-1][2] += text[at:]
    return words


def hebrew():
    processor = WhisperProcessor.from_pretrained(snapshot(HEBREW))
    model = on_card(WhisperForConditionalGeneration, HEBREW, attn_implementation="eager")

    def hear(sounds):
        inputs = processor(sounds, sampling_rate=RATE, return_tensors="pt", return_attention_mask=True).to(
            DEVICE, dtype=model.dtype
        )
        with torch.inference_mode():
            # generate would keep the encoder's attentions as well, 3 GB for each piece
            heard = model.model.encoder(inputs.pop("input_features"))
            out = model.generate(
                encoder_outputs=heard,
                **inputs,
                language="he",
                task="transcribe",
                return_token_timestamps=True,
                max_new_tokens=400,
            )
        found, first = [], processor.tokenizer.eos_token_id
        for ids, times in zip(out["sequences"].tolist(), out["token_timestamps"].tolist(), strict=True):
            kept = [(i, t) for i, t in zip(ids, times, strict=False) if i < first]
            if not kept:
                found.append([])
                continue
            words, _, which = _combine_tokens_into_words(processor.tokenizer, [i for i, _ in kept], "he")
            # the first token always has the time 0: a first word of one token ends where the next one begins
            found.append(
                [
                    [kept[max(0, w[0] - 1)][1], kept[max(1, w[-1])][1] if len(kept) > 1 else 30.0, text]
                    for text, w in zip(words, which, strict=True)
                ]
            )
        return found

    return hear


def language(sounds):
    """The likeliest of those that yomyomi is to know."""
    if len(LANGUAGES) < 2:
        return LANGUAGES[0]
    likely = languages(sounds)
    return max(LANGUAGES, key=lambda k: likely[f"<|{k}|>"])


def foreign(sounds, lang):
    """Whether another language is far likelier. Where Japanese or Hebrew were spoken, but little, up to 7 were missing; in English more than 30."""
    likely = languages(sounds)
    return max(likely.values()) - likely[f"<|{lang}|>"] > 10


def languages(sounds):
    """{"<|ja|>": the logarithm of how likely it is that all are in it, ...}"""
    processor = WhisperProcessor.from_pretrained(snapshot(WHICH))
    with loading:
        model = WhisperForConditionalGeneration.from_pretrained(snapshot(WHICH), dtype=torch.float32).eval()
    start = torch.full((len(sounds), 1), model.generation_config.decoder_start_token_id)
    with torch.inference_mode():
        scores = (
            model(**processor(sounds, sampling_rate=RATE, return_tensors="pt"), decoder_input_ids=start)
            .logits[:, -1]
            .log_softmax(-1)
            .sum(0)
        )
    return {name: scores[i].item() for name, i in model.generation_config.lang_to_id.items()}
