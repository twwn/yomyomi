# Changelog

## 26.12

First public version.

**The window**

* Reads Japanese and Hebrew text from an area of the screen, marked text or an image file.
* Shows furigana, nikud, stress and pitch accent, each word with meaning and grammar, a translation and grammar notes.
* Tells from the sentence how a Japanese word with several readings is read (市場: いちば, しじょう).
* Asks the language model again (`r`) and keeps its earlier answers (`R`).
* Answers questions about the text, such as why a form or a word was chosen (`a`).
* Speaks words, sentences and whole texts, with a female and a male voice for each language.
* Keeps no history, and logs nothing of your texts unless `debug = true` is set.
* Gives the graphics memory back when another program needs it.

**Videos**

* `Ctrl+u` in mpv shows what is said as text over the picture, ahead of time, with a colour for each voice.
* Uses subtitles of the video, subtitles that are part of the picture, and lyrics from `.lrc` files and lrclib.net.
* `yomyomi-subs` writes subtitle files with voices and translation.

**Installation**

* `install.sh` sets up both languages or one, with pinned versions.
* Works in sway, Hyprland, niri and KDE; GNOME and [other compositors](docs/install.md#other-compositors) with less comfort.
* Man pages for the three commands and the settings: `man yomyomi`.
* Completions for bash, zsh, fish and Nushell.
* `yomyomi-update` updates models, packages and dictionaries, tests them, and goes back if something is wrong.
