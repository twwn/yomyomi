# Videos

`Ctrl+u` in [mpv](https://mpv.io/) shows what is said in a Japanese or Hebrew video as text over the picture.
`Ctrl+u` again turns it off.

![A paused video: the line in the colour of its voice, the translation, and above them the words](images/video.avif)

- Every voice has its colour. From the fifth on the four colours come again, with a bar under the text. White: it is not certain who speaks.
- yomyomi listens ahead of the picture, so whole sentences are there when they are spoken.
- At the start the video waits until the first lines are ready. `Space` goes on at once.
- Pause, or move the mouse onto the text: the words of the line are explained as in [the window for text on the screen](window.md).
- A click on a word opens it in the dictionary. The video then waits. It goes on when the mouse has come back to the text and left it.

## Where the text comes from

1. Japanese or Hebrew **subtitles** of the video. The sound then only tells the voices apart.
2. Such subtitles as **part of the picture**, in files.
3. Otherwise, the **sound**.

The translation comes from English subtitles if there are any, otherwise from the language model.

Not used:

- subtitles stored as pictures (DVD, Blu-ray)
- YouTube's automatic captions
- tracks with only signs or songs
- tracks inside a file that comes from the network

## Keys

While the text is on:

Key | Does
----|-----
`Ctrl+Left`, `Ctrl+Right` | the line before, the line after
`Ctrl+Up` | this line again
`t` | translation on or off
`r`, `R` | text higher, lower; kept for the videos of a folder
`F`, `G` | text smaller, larger; kept for all videos
`z`, `Z` | mpv's own keys: subtitles and lyrics earlier, later
`Alt+u` | the other language, if the wrong one was heard
`Alt+l` | the lyrics of a song

Another key instead of `Ctrl+u`, in `~/.config/mpv/input.conf`:

```
Ctrl+j script-binding yomyomi/toggle
```

## Songs

Speech recognition is poor at singing.
`Alt+l` looks for the lyrics at [lrclib.net](https://lrclib.net/), compares them with what is sung, and shifts them into place.
They are kept beside the file as `.lrc`. An `.lrc` file that is there already is used without asking anybody.
It works up to 15 minutes of length, and not with live streams.

## Streams

- Most of what mpv plays works, also through [yt-dlp](https://github.com/yt-dlp/yt-dlp). Where it fails, yomyomi says so.
- yomyomi opens a video from the network a second time to hear ahead.
- For a live stream it takes the sound from mpv's buffer: nothing is downloaded twice. Some streams are opened again once at the beginning.
- A live stream is held back by about 15 seconds at the beginning, so that whole sentences are known.

## Before watching

[`yomyomi-subs`](subtitles.md) does the hearing and translating beforehand.
The speech recognition then needs no graphics memory while you watch.
The language model is still loaded, to explain the words when you pause.

## With other mpv scripts

yomyomi sends the script message `yomyomi-active` with `yes` when it starts and `no` when it ends.
A script that fills the graphics memory, such as an upscaler, can pause meanwhile:

```lua
mp.register_script_message("yomyomi-active", function(active) … end)
```
