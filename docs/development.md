# Development

## Set up

```bash
git clone https://github.com/twwn/yomyomi
cd yomyomi
```

For most changes that is enough: the [checks](#checks) need no models and no installation.
To see a change in the window, [install](install.md) yomyomi.

To try changes without touching the installed copy, give yomyomi another folder:

```bash
cp -r --reflink=auto ~/.local/share/yomyomi ~/yomyomi-trial    # 9 GB, unless the file system shares them
tar -C share/yomyomi -c --exclude=versions.json . | tar -x -C ~/yomyomi-trial    # its models may be newer
YOMYOMI_BASE=~/yomyomi-trial bin/yomyomi
```

`./install.sh program` installs your changes.

## Checks

```bash
uv run --python 3.14 --with-requirements test/requirements.txt pytest test
/usr/bin/python3 -m pytest test
uv run --with-requirements .github/requirements/lint.txt ruff check
uv run --with-requirements .github/requirements/lint.txt ruff format
uv run --with-requirements .github/requirements/lint.txt mypy
shellcheck install.sh bin/yomyomi-subs .github/scripts/*.sh
```

They need no models and run on GitHub too.
The first command is for the parts with models, the second for the two windows. That one needs the system's GTK and pytest (Arch Linux: `python-pytest`, Ubuntu and Fedora: `python3-pytest`).
What a computer lacks is left out, and named at the end of the run.
The code has no type annotations, on purpose: the tests notice wrong types, and annotations would be much to maintain for little.
mypy finds names that do not exist and calls that do not fit. It does not follow types from one function to the next.
Ruff has the rules of bandit, too. A `noqa` says why it is right there.

### Everything at once, with coverage

An environment that has both the system's GTK and the packages from pip:

```bash
uv venv --system-site-packages --python /usr/bin/python3 ~/yomyomi-tests
uv pip install --python ~/yomyomi-tests --requirements test/requirements.txt
YOMYOMI_TEST_ALL=1 ~/yomyomi-tests/bin/python -m coverage run -m pytest -n 6 --dist loadfile
~/yomyomi-tests/bin/python -m coverage combine
~/yomyomi-tests/bin/python -m coverage report --show-missing
```

- With `YOMYOMI_TEST_ALL` a test that is left out is a failure.
- `.coveragerc` has the lowest coverage that passes. Programs that the tests start count, too.
- Coverage counts Python only. The other languages have tests of their own: `test_page.py` (`page.html` and `strip.html`, in WebKit), `test_mpv.py` (`yomyomi.lua`, in mpv), `test_install.py` (`install.sh`).
- `test_screen.py` opens the real windows and mpv in a sway that has no monitor, `test_page.py` the pages alone. Your own screen shows nothing of it.
- `test_kwin.py` needs KDE's KWin (Arch Linux: `kwin`, Ubuntu: `kwin-wayland`). It starts one without a monitor.
- Hyprland, niri and the desktop portal have only stand-ins, in `test_compositor.py`. KDE has one for more cases: `kde.py`.
- `test_properties.py` lets Hypothesis look for texts that break the code. More tries: `pytest --hypothesis-profile=long test/test_properties.py`.

### Fuzzing

`fuzz/fuzz_files.py` lets [Atheris](https://github.com/google/atheris) look for lyrics and subtitles that yomyomi cannot read. Two minutes of it:

```bash
mkdir -p /tmp/yomyomi-fuzz
uv run --python 3.14 --with-requirements .github/requirements/fuzz.txt python fuzz/fuzz_files.py /tmp/yomyomi-fuzz fuzz/corpus -dict=fuzz/files.dict -max_total_time=120 -timeout=10 -artifact_prefix=/tmp/yomyomi-fuzz/
```

- What it finds is a file in that folder: `crash-…`, or `timeout-…` for one that takes longer than 10 seconds. On GitHub it is in the artifact `found` of the run. With its path instead of the two folders, only that file is read.
- A finding becomes a test in `test_lyrics.py` or `test_subtitles.py`, and a small file in `fuzz/corpus`: `test_fuzz.py` reads them all, without Atheris.

### Examples

`share/yomyomi/examples.py` has sentences and pictures with what has to come out.
The self-test asks the real models, `test_examples.py` replays what they answered.
After a new example, or an update that changes what the models say:

```bash
~/.local/share/yomyomi/venv/bin/python -I test/recorded/record.py
```

### With the models

The self-test, with the Japanese voice and the language model. It needs an installation:

```bash
~/.local/share/yomyomi/venv/bin/python -I ~/.local/share/yomyomi/selftest.py --voicevox --llm gemma4:12b-it-qat-drafted
```

### On GitHub

Workflow | Does
---------|-----
Tests | everything with coverage; the parts with models alone, also in the newest Python; the windows alone; ruff, mypy, shellcheck
Install | the installation without models and voices, on a new Ubuntu with the packages that [Install](install.md#packages) names, every Monday too
Fuzzing | [Atheris](#fuzzing), for two minutes
CodeQL, Scorecard | security of the code and of the workflows
Pages | the [website](#the-website); for a pull request only whether it can be built
Release | a new tag becomes a [release](#release)
Workflows | actionlint and zizmor

In a private repository CodeQL, Scorecard and the publishing of the website are skipped.

What they install with pip is pinned with hashes. After a change to `test/requirements.in`, in `test/`:

```bash
uv pip compile --universal --python-version 3.14 --generate-hashes --output-file requirements.txt requirements.in
```

In `.github/requirements/` the same with `fuzz`, `lint` or `zizmor` in place of `requirements`.
The `requirements.in` at the top has [a command of its own](#versions).

## How it works

```
yomyomi (GTK window) ──JSON lines──> worker.py ──> OCR, analysis, voices (processor)
                                          └───────> Ollama: translation, Japanese readings (graphics card)
mpv ─ yomyomi.lua ─> strip.py (GTK) ─> worker.py
                          └───────────> listener.py ─> speech recognition (graphics card)
makeroom.py ─────> has Ollama unload the models when another program needs the graphics memory
yomyomi-subs = prepare.py ───────────> listener.py, Ollama
```

- The windows run in the system's Python, which has GTK. Everything with models runs in the venv.
- The processes talk in JSON, one object per line. Each file says at its top what it understands.
- `page.html` is the content of the window, `strip.html` what a video adds to it.
- Hebrew: four models read each sentence, then the Hebrew word list gives root and binyan.
- Japanese: himotoki cuts the sentence and knows the forms, Mecari hears how it is read. Rules decide where they differ.
- For words with several readings (市場: いちば, しじょう), jasmine-yomi, a small language model in Ollama, reads the whole sentence. The rules in `homographs.py` come first, and JMdict has to know the reading. Without the model the rules and Mecari decide.
- For words in kana that sound alike (かく: 書く, 欠く), zenz, the small language model of an input method, tells which one fits the sentence.

File in `share/yomyomi/yomi/` | Does
-----|-----
`settings.py` | presets, and the user's `settings.toml`
`window.py` | the window for text on the screen; `strip.py`, one folder up, is the one over videos
`desktop.py`, `webpage.py` | what both windows share
`compositor.py` | sway, Hyprland, niri and KDE: where windows are, and moving them
`capture.py` | the picture of an area: `grim`, Spectacle or the desktop portal
`languages.py` | what is known of each language
`log.py` | errors for the logs, without texts
`version.py` | what `--version` tells
`core.py` | events, loading of models, sentences
`ocr.py`, `ocr_japanese.py`, `ocr_hebrew.py`, `picture.py` | text from pictures
`japanese.py`, `mecari.py` | Japanese: words, readings, accents
`homographs.py`, `readings.py` | words with several readings: rules for their neighbours; the language model for the rest
`homophones.py` | words in kana that sound alike
`cuts.py`, `recut.py` | where a word ends; `recut.py` has a rule for each kind of wrong cut
`forms.py`, `dictionaries.py` | what form a word has; JMdict, kanji, accents
`hebrew.py`, `dicta.py` | Hebrew: words; the four models
`rows.py`, `wordlist.py` | which row of the Hebrew word list a word is
`grammar.py`, `idioms.py` | grammar in words, corrections of the parser; idioms
`nikud.py`, `pronounce.py` | vowel signs, stress, sounds
`translate.py` | the language model
`speech.py` | voices
`ears.py`, `lines.py`, `card.py` | who says what, and when; whether the graphics card hears it
`burned_in.py`, `subtitles.py`, `lyrics.py` | text that comes with a video

One folder up there are also:

File | Does
-----|-----
`build-himotoki.py`, `build-japanese.py` | build the Japanese dictionaries, for `yomyomi-update --dictionaries`
`mecari.js` | runs Mecari in Node.js, for `mecari.py`
`examples.py`, `selftest.py` | the [self-test](#with-the-models)

## Another language

yomyomi knows Japanese and Hebrew. Others are welcome, such as Chinese or Arabic. Open an issue before you start.

A first version can be small: marked text, its words, a translation. It needs three entries:

1. `languages.py`: a `Language` in `KNOWN`. Name, codes and letters are enough. What is left out gets a neutral value.
2. `settings.py`: its language model in `LLM`.
3. `worker.py`: its analysis in `ANALYZE`, a function that takes a text and returns its sentences.

The windows, the keys, the settings and `--only` of the installer then know it. `test_languages.py` tries this with a made-up language.

The analysis returns `[{"text": "...", "tokens": [...]}, ...]`. A token is a word, or what stands between words:

Field | What it is
------|-----
`s` | as it stands in the text; blanks and punctuation have only this one
`n` | its number, counted through the whole text
`lemma` | the dictionary form, with a reading as in `箸 【はし】`
`lookup`, `say` | what the dictionary gets, what the voice gets
`pos`, `form` | part of speech; a list of notes on the grammar
`gloss` | a list of meanings; empty if the language model shall give them
`minor` | whether it is a particle, which needs no row of its own

`japanese.py` and `hebrew.py` add more, such as pitch, root and prefixes.

What can follow, each on its own. Until then yomyomi says that it is missing:

What | Where
-----|-----
Text from pictures | `readers` in `ocr.py`; `READS` in `burned_in.py` for subtitles in the picture
A voice | `op_speak` in `speech.py`
Speech recognition | `ear` in `ears.py`
Words that end no line over a video | `TO_NEXT` in `lines.py`
Set phrases | `idioms.py`
Its font and size | `.ja` and `.he` in `page.html` and `strip.html`
Models, dictionaries | `versions.json`, `install.sh`, `yomyomi-update`

- Languages are told apart by their letters. Some share them, such as Chinese and Japanese, or Arabic and Persian. `own` in `languages.py` helps videos; `detect` takes the first language in the settings.
- Pictures are looked at as Japanese first: `op_ocr` in `ocr.py`.
- Everything runs on the user's computer. The licences of the models have to allow that, and go into [THIRD-PARTY.md](../THIRD-PARTY.md).
- `examples.py` gets sentences with what is right for them. Somebody who knows the language well has to check them.

## Writing code

- Python 3.14, in the venv and in the windows. The windows run in the system's Python, which may be newer: the tests run in the newest one, too.
- A rule about language gets the example that it is for, as a comment or docstring: `# 帰りな`.
- A new rule for a wrong cut goes into `recut.py`, and its sentence into `selftest/cuts-ja.txt`. The order of the rules matters.
- A refactoring changes nothing: compare the whole analysis of some hundred sentences before and after, not only the tests.
- A test has to fail when the code it is for is broken. Try it.
- Measure before you make something faster. Nearly all of the time for Japanese is himotoki's; for Hebrew it is the models'.
- `OMP_WAIT_POLICY=PASSIVE` in `core.py` has to be set before PyTorch is loaded. Without it the analysis of Hebrew takes five times the processor time.
- Tests for everything that can be tested without a model, in `test/`. For the rest, an example in `examples.py`.
- Text for tests is written for them. No lines from films, books, songs or dictionaries, unless their licence allows it; then name it.
- A new model or package goes into [THIRD-PARTY.md](../THIRD-PARTY.md); a test looks for it there.
- What the user reads is short: one fact per sentence.
- Errors go through `log.wrong`, never through `print` or `traceback`: no text of the user may get into a log. Words for `log.note` hold none either.

## Versions

- `share/yomyomi/versions.json` pins every model to a commit, and VOICEVOX and Mecari's model to a version and SHA-256. Its `date` tells the installer whether the installed versions are newer.
- `"lang"` marks what only one language needs.
- `requirements.in` lists the Python packages, the same as `packages` in `versions.json`. `constraints.txt` has the versions that were tested together. After an update that passed the self-test:

```bash
V=~/.local/share/yomyomi/venv/bin/python
uv pip freeze --python $V | grep == > /tmp/installed.txt
uv pip compile requirements.in -c /tmp/installed.txt --python-version 3.14 --python-platform x86_64-manylinux_2_28 --no-header --no-annotate -o constraints.txt
```

Then put back the comment in its first line.

## Release

Releases are named after the month: `26.12`, a second one in the same month `26.12.1`.
Nothing is built: `git pull` and `./install.sh` bring users the state of `main`.

1. Run the self-test with the models, as [above](#with-the-models).
2. Give the release its section in `ChangeLog.md`. Users read it: one fact per line. `install.sh` takes the number for `--version` from its first heading.
3. Commit, and wait for the workflows.
4. Tag it:

```bash
git tag -a 26.12 -m "yomyomi 26.12"
git push origin 26.12
```

The tag starts the workflow Release: it makes the release on GitHub, with the section of `ChangeLog.md` as its text.
To read that text before: `.github/scripts/release-notes.py 26.12`.

Its files are the source as `.tar.xz`, `SHA256SUMS`, and the attestation of the archive (`.sigstore.json`, the same again as `.intoto.jsonl`).

## Packages for distributions

There is none that we know of. What a packager has to know:

- `install.sh` installs for one user, below the home folder. There is no installation for the whole system.
- One reason: `yomyomi-update` writes into the folder of the program. It holds the Python packages, the dictionaries and the versions in use.
- The installer only reads the folder that it is in. So a package can bring this repository and [its dependencies](install.md#packages), and leave `./install.sh` to the user. Nobody has tried that.
- The windows start with `/usr/bin/python3`, and need the GTK of that one.
- Each [release](https://github.com/twwn/yomyomi/releases) has the source as `.tar.xz`, with an attestation.
- Nothing has to be compiled. The man pages are in `share/man`, the completions for shells in `share/completions`.
- The models, voices and dictionaries are not in the repository. Some are for non-commercial use only: [THIRD-PARTY.md](../THIRD-PARTY.md).

## The man pages

`share/man` has one for each command, and `yomyomi.5` for the settings. They are written by hand in [mdoc](https://man.openbsd.org/mdoc.7), so nothing has to be built.

- They are a reference: options, keys, settings, files. Explanations and pictures stay in `docs/`.
- `test_man.py` compares options, keys, presets, variables and files with the code. It cannot compare the words around them.
- After a change, `.Dd` gets the date.
- Only ASCII: `\-` for a minus, `\(ti` for `~`, `\(dq` for `"`. Words that people copy need it.

To see one, and to look for mistakes:

```bash
man -l share/man/man1/yomyomi.1
groff -mdoc -Tutf8 -ww -z share/man/man1/yomyomi.1
```

## The completions

`share/completions` has them for bash, zsh, fish and Nushell, written by hand. A new option goes into each. `test_completions.py` asks every shell that is installed what it offers.

## The website

<https://twwn.github.io/yomyomi/> shows these pages with the theme [Just the Docs](https://just-the-docs.com/).

- The pages stay plain Markdown. `.github/pages/_config.yml` has their order in the sidebar: a new page gets a line there, and one in `docs/README.md` and in the README. A test looks for them.
- `.github/scripts/pages.sh` copies what belongs to the website. `pages.yml` builds it after every change on `main`.
- Once, in the settings of the repository: Pages, Source, "GitHub Actions".

To see it before (`docker` or `podman`): delete `/tmp/pages` if it is there, run this, then open <http://127.0.0.1:8000/yomyomi/>:

```bash
.github/scripts/pages.sh /tmp/pages/site
docker run --rm -v /tmp/pages:/w -e GITHUB_WORKSPACE=/w -e GITHUB_REPOSITORY=twwn/yomyomi \
    -e INPUT_SOURCE=site -e INPUT_DESTINATION=www/yomyomi ghcr.io/actions/jekyll-build-pages:v1.0.13
python3 -m http.server --bind 127.0.0.1 --directory /tmp/pages/www
```
