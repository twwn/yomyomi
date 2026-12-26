# Troubleshooting

## Installation

### "command not found"

`~/.local/bin` is not in your `PATH`. Add it, or write `~/.local/bin/yomyomi`.

### "No manual entry for yomyomi"

`man` looks beside the folders in your `PATH`: add `~/.local/bin` there.
If you have set `MANPATH`, it has to begin or end with a colon, or name `~/.local/share/man`.
This works without either: `man ~/.local/share/man/man1/yomyomi.1`

### Nothing happens when I press the key

- In sway, load the new keys: `swaymsg reload`. Hyprland does that itself; `hyprctl configerrors` shows mistakes. So does `niri validate` in niri.
- Start `~/.local/bin/yomyomi` in a terminal. It prints what is wrong, or shows it as a notification.

### The installer cannot reach huggingface.co, but the browser can

A firewall that asks for each program, e.g. OpenSnitch, blocks the Python in `~/.local/share/yomyomi/venv`. Allow it there.

### "… is missing: run `yomyomi-update --fetch`"

A model has not been downloaded, e.g. after adding a language.

## The window

### The first text takes long

The models are loaded: a few seconds. The first Hebrew text ever takes up to 25, as the Hebrew word list is unpacked. The next texts are fast.

### "The worker process ended"

The process that reads and analyses has failed, or needed more than its 6 GB of memory. Select the text again: a new one starts.
If it happens again, `journalctl --user -n 50` tells whether it was the memory.

### A character was read wrong

`e` corrects it. Often it helps to select closer.

### The wrong language or direction

- `l` reads the text as the other language.
- `d` reads Japanese in the other direction. It is remembered; press it until the button says "(auto)" to return.

### "goldendict does not start"

GoldenDict is not installed. Install it, or [set a website](settings.md#dictionaries).

## Translation

### No translation: "Ollama does not answer"

Ollama is not installed or does not run: `systemctl status ollama`. Words, readings and voices work without it. Japanese words with several readings are then read wrongly more often.

### "Ollama does not have …"

The chosen language model is not installed. The message names the command for it.

### The first translation after a while takes some seconds longer

The language model leaves the graphics memory after 5 minutes, and loading it again takes 2 to 12 seconds. That begins while you select the area. [`llm_keep_alive`](settings.md#language-model) keeps it longer; it takes 8 GB there.

### The language model was unloaded early

Another program needed the graphics memory. This tells which one:

```bash
journalctl --user -u yomyomi-makeroom -o cat
```

### The translation is slow every time

The model does not fit into the graphics memory. `ollama ps` shows how much of it runs on the processor. Close other programs that use the card, or choose a [smaller model](settings.md#language-model).

## Voices

### The Japanese voice does not start

Without the section `voicevox` of the installer there is none.
`systemctl --user status voicevox-engine`. Its own output is [thrown away](settings.md#debugging), as it contains your texts.

## Videos

### `Ctrl+u` does nothing

Restart mpv once after the installation. `mpv -v FILE | grep yomyomi` in a terminal shows whether it loads the script.

### The text is not over mpv, but at the foot of the screen

Not every compositor tells where mpv's window is: [Other compositors](install.md#other-compositors). Use full screen.

### The wrong language was heard

`Alt+u` in mpv, `-l ja` or `-l he` for `yomyomi-subs`.

### "The sound is said to be in another language"

The file names another language for its sound. If that is wrong: `Alt+u` in mpv, `-l ja` or `-l he` for `yomyomi-subs`.

### "The graphics card has too little free memory"

The speech recognition has stopped. Another program uses the memory, often Ollama with a model of its own: `ollama ps`, `nvidia-smi`. `yomyomi-subs` needs less at a time.
[`speech_on = "processor"`](settings.md#processor-and-graphics-card) does without the card.

## The self-test

```bash
~/.local/share/yomyomi/venv/bin/python -I ~/.local/share/yomyomi/selftest.py
```

The last line should be `all right`. A line that begins with `WRONG` names what failed.

## Logs

- The window: start `yomyomi` from a terminal, after `yomyomi --quit`.
- Videos: `~/.local/state/yomyomi/video.log`, of the last video.
- `yomyomi-subs`: `~/.local/state/yomyomi/subs.log`.

They say what failed and at which line of the program, but hold none of your texts and no names of files.

If that is not enough, set [`debug = true`](settings.md#debugging) and try again. Then they can contain what you read, hear and ask: look through them before you post them.

## Still stuck

- A question: [Discussions](https://github.com/twwn/yomyomi/discussions).
- A bug: [the bug form](https://github.com/twwn/yomyomi/issues/new/choose).
