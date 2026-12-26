# Privacy

What you read, hear, look up and ask stays on your computer. yomyomi keeps no history of it. There is no account and no telemetry.

- [Logs](#logs)
- [What is on the disk](#what-is-on-the-disk)
- [What other programs keep](#what-other-programs-keep)
- [Network](#network)

## Logs

Logs hold no text, no translation, no question, no answer and no name of a file. This is also true for error messages: a log says what failed and at which line of the program.

- Libraries can print the text that they fail on. Their output is thrown away.
- VOICEVOX, the program on your computer that speaks Japanese, would log every text that it speaks. yomyomi starts it with its output thrown away.
- When another program needs the graphics card, the journal gets the name of that program.
- An error message in the window can show a text or a name. It is not stored.

[`debug = true`](settings.md#debugging) switches this off: then logs can hold all of it.

## What is on the disk

What | Where | How long
-----|-------|---------
Picture of the area that you selected | in memory, not on the disk: `$XDG_RUNTIME_DIR` | until the next picture, or at most 15 minutes after the window closes
Voice, text size, direction, language model and whether translation, furigana and kanji are shown | `~/.local/state/yomyomi` | until you change them
Height of the text, for folders of videos in which you moved it with `r` or `R`. The folder is stored as a hash (SHA-256), not by name. Who guesses its path can check the guess | `~/.local/state/yomyomi/heights.json` | until you delete the file
Logs of the last video and of the last `yomyomi-subs`: errors, loading times | `video.log`, `subs.log` in the same folder | until the next one
Result of the last look for updates | `updates.json` in the same folder | until the next one
Subtitle files of `yomyomi-subs`; lyrics of `Alt+l` | beside the video; you asked for them | until you delete them
Your settings | `~/.config/yomyomi` | until you delete them

Recognised texts, words, translations, notes, questions and answers are only in memory. They are gone when the next text comes or the background process ends.

`yomyomi --quit` ends the background process at once.

## What other programs keep

- Your dictionary program can have a history. GoldenDict's is in `~/.goldendict/history` or `~/.local/share/goldendict/history`, and can be switched off in its preferences.
- A clipboard manager stores what you copy with `c`, `C` or `Ctrl+c`.
- mpv and the shell have histories of their own, with names of files and `yomyomi -t TEXT`.
- Ollama logs when it was asked, not what. This changes if you set `OLLAMA_DEBUG` or `OLLAMA_DEBUG_LOG_REQUESTS` for it.
- A VOICEVOX that you installed yourself logs what it speaks, unless you stop that: see [Debugging](settings.md#debugging) for the two lines.
- In GNOME, its own tool takes the picture and saves it in your folder for pictures. yomyomi moves it from there. A copy stays in the clipboard, and the name of the file in the list of recent files.

## Network

yomyomi uses the network for this:

When | To | What is sent
-----|----|-------------
`install.sh`, updates that you start | huggingface.co, github.com, google.github.io, raw.githubusercontent.com, pypi.org, files.pythonhosted.org, download.pytorch.org, ollama.com, registry.ollama.ai, edrdg.org, releases.astral.sh (Python 3.14, unless `uv` has it already) | requests for the files; these sites may send them from other servers
`yomyomi-update`, and weekly if you enable its timer | huggingface.co, api.github.com, pypi.org, files.pythonhosted.org, registry.ollama.ai; without an NVIDIA card also download.pytorch.org | requests for the newest version numbers
`Ctrl+u` in a video from the network | the site of the video | its sound and its subtitles are requested a second time; not for a live stream, whose sound comes from mpv
`Alt+l` in a video | lrclib.net | title and singer: from the tags or the name of the file, or the title and channel at the site
A click on a word | only if you have set a website for it, in the settings or in GoldenDict | the word

- The language model, VOICEVOX and all other models run on your computer. VOICEVOX and Ollama listen on 127.0.0.1.
- If you set `ollama` or `voicevox` to another computer, the texts go there, without encryption.
- onnxruntime's telemetry is switched off (`ORT_DISABLE_TELEMETRY`).
