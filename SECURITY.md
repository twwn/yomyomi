# Security

yomyomi opens pictures, videos and subtitles from anywhere, and downloads models and programs.
These are security issues:

- a picture, a video, a subtitle file or a lyrics file runs code, or makes yomyomi write outside its folders;
- text on the screen or in a video makes the window run a script, or load something from the network;
- a download is installed without the check that this page names;
- a model's update brings code without saying so first;
- another user of the computer can give commands to yomyomi, or to mpv through it;
- something is sent, stored or logged that [Privacy](docs/privacy.md) does not name.

These documented limits are not:

- what this page calls "not checked" or "not pinned" below;
- the code that pinned models bring;
- that Ollama and VOICEVOX answer every program on this computer.

## Report

Report privately: [open a security advisory](https://github.com/twwn/yomyomi/security/advisories/new).
Please don't open a public issue.

You get a first answer within a week at most.

## Disclosure

A confirmed vulnerability is fixed on `main`.
The advisory is published once the fix is there, naming the reporter if they wish.

## Supported versions

The current state of `main` only.

## What is checked

- Models from Hugging Face are pinned to a commit, VOICEVOX and Mecari's model to a SHA-256: `share/yomyomi/versions.json`.
- The language models come through Ollama by their name. Ollama compares what it gets with the checksums that its registry names.
- Mecari's program is WebAssembly from google.github.io, which has no versions: it is fetched over HTTPS and not checked further. It runs in node with `--permission`: it can read yomyomi's folder, but write nothing and start no programs. From Node.js 25 on it has no network either.
- Python packages are pinned to a version: `constraints.txt`.
- `dictabert-joint`, `dictabert-lex`, `dictabert-large-char-menaked` and `dicta-il/wordlist` bring Python code of their own, which runs. `manga-ocr-charspot` is a package from GitHub. All are pinned to a commit. An update that brings code shows this before you start it.
- JMdict, KANJIDIC2 and Kanjium change daily and are not pinned. They are data only, fetched over HTTPS.
