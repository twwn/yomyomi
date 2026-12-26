# Subtitle files

`yomyomi-subs` writes down what is said in Japanese or Hebrew videos, before you watch them.

```bash
yomyomi-subs episode.mkv
```

Several at once: `yomyomi-subs *.mkv`.

This gives, beside the video:

- `episode.ja.ass` (or `.he.ass`) – the lines, with a colour for each voice
- `episode.en.ass` – their translation

mpv finds both by their names, and `Ctrl+u` uses them: nothing has to be heard or translated while you watch.
Other players show them as ordinary subtitles.

Option | Does
-------|-----
`-l ja`, `-l he` | the language that is spoken; otherwise as the file says, and heard if it does not
`-n` | no translation
`-f` | write the files of the last time again
`--mkv` | instead a copy of the video that contains them: `episode.subs.mkv`
`--version` | the version of yomyomi
`--srt` | plain SRT files, without voices; `Ctrl+u` then listens for the voices while you watch

- An episode of 52 minutes takes 90 seconds on an RTX 5070 Ti. Without a graphics card it is much slower: [Requirements](install.md#graphics-card).
- `-f` leaves SRT files alone, as they do not tell who made them. Delete those first.
- The translation needs Ollama. Without it, use `-n`.
- Japanese or Hebrew subtitles that the video has stay the text; only the voices are heard. With English ones, nothing is translated.
- Subtitles that are part of the picture are read from it. A song's `.lrc` file is used, too.
- The translation knows the lines before and after each one. It is better than while watching.
- A second run adds only what is missing, such as the translation after `-n`.
- It ends with status 1 if a video failed. The others are done all the same.
- Videos are never changed, nor subtitle files that somebody else has made.

## Subtitles that are there already

They count if they are in the video, or in a file beside it. The name of the file is that of the video, then a language if you like:

- `episode.srt`, `episode.ja.srt`, `episode.en.srt`
- `.ass`, `.ssa`, `.srt`, `.vtt` or `.lrc`
- `sdh`, `cc` and `hi` in the name do not matter: `episode.en.sdh.srt`

[Not used](videos.md#where-the-text-comes-from) are subtitles stored as pictures, and tracks with only signs or songs.
