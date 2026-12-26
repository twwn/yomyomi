# Notes for coding agents

- Read [Development](docs/development.md) first: parts, checks, conventions.
- `bin/` and `share/` are copied to `~/.local` by `./install.sh program`. Edit here, never there.
- Try changes with `YOMYOMI_BASE` on a copy. Do not touch a yomyomi that somebody is using.
- Tests without models: `uv run --python 3.14 --with-requirements test/requirements.txt pytest test`. The other checks: [Checks](docs/development.md#checks).
- One model job at a time: speech recognition and the language model fill 16 GB of graphics memory together.
- The windows (`bin/yomyomi`, `strip.py`, `window.py`, `capture.py`, `compositor.py`, `desktop.py`, `webpage.py`, `settings.py`, `log.py`, `version.py`, `languages.py`, `subtitles.py`, `lyrics.py`) run in the system's Python: standard library, GTK, nothing from the venv.
- No text from films, books, songs or commercial dictionaries in the repository, and no paths or names of a computer.
- Options, keys, settings and files are also in the [man pages](docs/development.md#the-man-pages), options also in the [completions](docs/development.md#the-completions).
- Comments and docs: short, plain English, one fact per sentence.
