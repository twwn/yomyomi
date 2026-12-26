# What yomyomi uses, and its licences

The [MIT licence](LICENSE) covers the code in this repository.
It does not cover the sounds and the test data [at the end](#files-in-this-repository).
Nothing else below is part of the repository: `install.sh` and `yomyomi-update` download it from its makers, or you install it as a package of your system.
Checked in December 2026. The linked pages are what counts.

## Limits to know

yomyomi is a non-commercial project, and uses parts that are free for such use only:

- **Non-commercial only:** `dicta-il/wordlist` (roots and binyanim) and `Phonikud/phonikud-tts-checkpoints` (the male Hebrew voice).
- **VOICEVOX voices** have terms of their own, one page for each voice. All want a credit when you publish what they speak, e.g. "VOICEVOX:玄野武宏".
- **No.7**, the preset female Japanese voice: free for private persons in non-commercial use. Anything else needs a confirmation first.
- [Settings](docs/settings.md#voices) says how to choose other voices.

## Models

Model | For | Licence
------|-----|--------
[muscgab/manga-ocr-charspot-base](https://huggingface.co/muscgab/manga-ocr-charspot-base) | Japanese text recognition | Apache-2.0
[rtr46/meiki.text.detect.v0](https://huggingface.co/rtr46/meiki.text.detect.v0) | finding Japanese lines | LGPL-3.0
[rtr46/meiki.txt.recognition.v0](https://huggingface.co/rtr46/meiki.txt.recognition.v0) | horizontal Japanese text | LGPL-3.0
[Miwa-Keita/zenz-v3.2-xsmall](https://huggingface.co/Miwa-Keita/zenz-v3.2-xsmall) | Japanese words that sound alike | CC BY-SA 4.0
[pakutoma/jasmine-yomi-0.8b-GGUF](https://huggingface.co/pakutoma/jasmine-yomi-0.8b-GGUF) | which reading of a Japanese word the sentence wants | Apache-2.0
[Rivok/paddleocr-hebrew](https://huggingface.co/Rivok/paddleocr-hebrew) | Hebrew text recognition, finding text in videos | Apache-2.0
[dicta-il/dictabert-joint](https://huggingface.co/dicta-il/dictabert-joint) | Hebrew words and forms | CC BY 4.0
[dicta-il/dictabert-lex](https://huggingface.co/dicta-il/dictabert-lex) | Hebrew dictionary forms | CC BY 4.0
[dicta-il/dictabert-large-char-menaked](https://huggingface.co/dicta-il/dictabert-large-char-menaked) | Hebrew nikud | CC BY 4.0
[dicta-il/wordlist](https://huggingface.co/datasets/dicta-il/wordlist) | Hebrew roots and binyanim | **CC BY-NC 4.0**
[Phonikud/phonikud-onnx](https://huggingface.co/Phonikud/phonikud-onnx) | Hebrew stress and sounds | MIT
[thewh1teagle/piper-he-noa](https://huggingface.co/thewh1teagle/piper-he-noa) | Hebrew voice, female | CC BY 4.0
[Phonikud/phonikud-tts-checkpoints](https://huggingface.co/Phonikud/phonikud-tts-checkpoints) | Hebrew voice, male | **non-commercial (CC-NC)**
[CohereLabs/cohere-transcribe-2.0](https://huggingface.co/CohereLabs/cohere-transcribe-2.0) | Japanese speech recognition | Apache-2.0
[ivrit-ai/whisper-large-v3-turbo](https://huggingface.co/ivrit-ai/whisper-large-v3-turbo) | Hebrew speech recognition | Apache-2.0
[openai/whisper-tiny](https://huggingface.co/openai/whisper-tiny) | which language is spoken | Apache-2.0
[nvidia/Nemotron-3-Diarization](https://huggingface.co/nvidia/Nemotron-3-Diarization) | telling voices apart | OpenMDW-1.1
[gemma4:12b-it-qat](https://ollama.com/library/gemma4) and [unsloth/gemma-4-12B-it-qat-GGUF](https://huggingface.co/unsloth/gemma-4-12B-it-qat-GGUF) | translation and grammar | [Apache-2.0](https://ai.google.dev/gemma/docs/gemma_4_license)
[dicta-il/DictaLM-3.0-24B-Thinking](https://huggingface.co/dicta-il/DictaLM-3.0-24B-Thinking) | the same for Hebrew, optional | Apache-2.0

## Dictionaries

- **JMdict** and **KANJIDIC2** are the property of the [Electronic Dictionary Research and Development Group](https://www.edrdg.org/), and are used in conformance with the Group's [licence](https://www.edrdg.org/edrdg/licence.html) (CC BY-SA 4.0). Pages: [JMdict](https://www.edrdg.org/jmdict/j_jmdict.html), [KANJIDIC](https://www.edrdg.org/wiki/index.php/KANJIDIC_Project). `yomyomi-update` offers their current state after a month.
- **[Kanjium](https://github.com/mifunetoshiro/kanjium)**, the pitch accents: CC BY-SA 4.0. They were provided by Uros O. (mifunetoshiro) through the free database Kanjium. They come from two or three sources, [not named](https://github.com/mifunetoshiro/kanjium/issues/13) there because of possible copyright issues.

`yomyomi-update --dictionaries` builds databases from them on your computer.
Passed on, those databases stay under CC BY-SA 4.0.
With [accents of your own](docs/settings.md#your-own-accents-and-kanji-meanings) in it, `japanese.db` also falls under the terms of their source.

## Programs

- [VOICEVOX engine](https://github.com/VOICEVOX/voicevox_engine): LGPL-3.0, or a licence without the duty to publish source code; [terms of use](https://voicevox.hiroshiba.jp/term/).
- [Mecari](https://github.com/google/mecari), Japanese readings and accents in sentences: Apache-2.0.
- [Ollama](https://github.com/ollama/ollama): MIT.
- [eSpeak NG](https://github.com/espeak-ng/espeak-ng), the sounds of English words in Hebrew text: GPL-3.0-or-later. Called as a separate program, as are ffmpeg, mpv, grim and slurp.
- [GoldenDict-ng](https://github.com/xiaoyifang/goldendict-ng), if you use it: GPL-3.0-or-later. A separate program, too. yomyomi only gives it the word, and neither brings nor reads its dictionaries.

## Website

The documentation on the web is built with [Just the Docs](https://github.com/just-the-docs/just-the-docs): MIT.

## Python packages

`install.sh` puts them into an environment of their own.

- [himotoki](https://github.com/moikdev/himotoki-py): MIT. A port of [ichiran](https://github.com/tshatrov/ichiran).
- [manga-ocr-charspot](https://github.com/muscgab/manga-ocr-charspot), [meikiocr](https://github.com/rtr46/meikiocr), [paddleocr-hebrew](https://github.com/RivoksLab/paddleocr-hebrew), [BudouX](https://github.com/google/budoux) (`budoux`), [transformers](https://github.com/huggingface/transformers), [requests](https://github.com/psf/requests), [pyarrow](https://github.com/apache/arrow), [onnx](https://github.com/onnx/onnx): Apache-2.0.
- [phonikud](https://github.com/phonikud/phonikud): CC BY 4.0. [phonikud-onnx](https://pypi.org/project/phonikud-onnx/): its package names no licence; the model it runs is MIT.
- [torch](https://github.com/pytorch/pytorch), [numpy](https://github.com/numpy/numpy), [soundfile](https://github.com/bastibe/python-soundfile): BSD-3-Clause. [torchaudio](https://github.com/pytorch/audio): BSD-2-Clause. 
- [onnxruntime](https://github.com/microsoft/onnxruntime), [pyclipper](https://github.com/fonttools/pyclipper): MIT. [pillow](https://github.com/python-pillow/Pillow): MIT-CMU.
- [opencv-python-headless](https://github.com/opencv/opencv-python): MIT. The OpenCV in it: Apache-2.0, the FFmpeg in it: LGPL-2.1.
- PyTorch for NVIDIA cards brings NVIDIA's CUDA libraries, which are [proprietary](https://docs.nvidia.com/cuda/eula/).
- What these packages need in turn is listed in [constraints.txt](constraints.txt), mostly under MIT, BSD or Apache licences. num2words and the libsndfile in soundfile are LGPL-2.1, certifi and tqdm MPL-2.0. None is under the GPL, except GCC's own libraries in torch and OpenCV, which have the [GCC Runtime Library Exception](https://www.gnu.org/licenses/gcc-exception-3.1.html).

## Voices of VOICEVOX

The engine brings the terms of every voice in `resources/character_info/*/policy.md`.

- [No.7](https://voiceseven.com/#j0200) (`VOICEVOX:No.7`), preset, female.
- [玄野武宏](https://www.virvoxproject.com/voicevoxの利用規約) (`VOICEVOX:玄野武宏`), preset, male.

## Lyrics

`Alt+l` asks [lrclib.net](https://lrclib.net/). The lyrics belong to their authors; yomyomi keeps them beside your file, for you.

## Files in this repository

The code was written for yomyomi. It calls the programs and packages above, and holds no copies of their code.

The sentences in these files were written for yomyomi, except the beginnings of 吾輩は猫である by Natsume Sōseki and やまなし by Miyazawa Kenji. Both are in the public domain.

- `share/yomyomi/selftest/talk-ja.flac`: VOICEVOX:春日部つむぎ ([terms](https://tsumugi-official.studio.site/rule)) and VOICEVOX:玄野武宏 ([terms](https://www.virvoxproject.com/voicevoxの利用規約)). Whoever uses the sound keeps to their terms, and names them.
- `share/yomyomi/selftest/talk-he.flac`: made with [piper-he-noa](https://huggingface.co/thewh1teagle/piper-he-noa) by thewh1teagle, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). One of the two voices was lowered.
- `share/yomyomi/selftest/*.png`: in Noto and Arimo fonts; MIT, like the code.
- `share/yomyomi/selftest/cuts-ja.txt`: sentences written for it; MIT, like the code.
- `test/recorded/`: excerpts of JMdict, KANJIDIC2 and Kanjium (CC BY-SA 4.0) and of the [Dicta Unvocalized Hebrew Wordlist](https://huggingface.co/datasets/dicta-il/wordlist) by DICTA: The Israel Center for Text Analysis (**CC BY-NC 4.0**, not for commercial use), and answers of models. Its [README](test/recorded/README.md) names the licence of each file.
- `share/yomyomi/yomyomi.svg`: drawn for yomyomi, without a font; MIT, like the code.
- `docs/images/`: see its [README](docs/images/README.md).
