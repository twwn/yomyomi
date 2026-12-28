<img src="share/yomyomi/yomyomi.svg" width="96" align="right" alt="">

# yomyomi

**Reads Japanese and Hebrew with you: any text on the screen, and any video in mpv. For Linux with Wayland, on your own computer.**

*yomyomi*, יומיומי, is Hebrew for "everyday". *yomi*, 読み, is Japanese for "reading".
More languages are welcome, such as Chinese or Arabic: [what one needs](docs/development.md#another-language).

[![Tests](https://github.com/twwn/yomyomi/actions/workflows/tests.yml/badge.svg)](https://github.com/twwn/yomyomi/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/twwn/yomyomi?sort=date)](https://github.com/twwn/yomyomi/releases/latest)
[![Python 3.14+](https://img.shields.io/badge/python-3.14%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/twwn/yomyomi/badge)](https://scorecard.dev/viewer/?uri=github.com/twwn/yomyomi)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/18907/badge)](https://www.bestpractices.dev/projects/18907)

![A page of a Japanese book in vertical columns; beside it the window with the sentence, furigana, a translation and the words](docs/images/window-japanese.avif)

<sub>Shown: the beginning of やまなし by Miyazawa Kenji.</sub>

## Highlights

- **Reads the screen** – press a key, select an area: comics, scans, games, menus. Japanese runs vertically or horizontally, with or without furigana.
- **Readings** – furigana for Japanese, nikud and stress for Hebrew.
- **Every word** – dictionary form, meaning in this sentence, grammar. Japanese: pitch accent, the kanji and their readings. Hebrew: root, binyan, gender, prefixes in colour.
- **Translation and grammar notes** – from a language model on your computer.
- **Speaks** – a female and a male voice for each language, a word or the whole text.
- **Videos** – `Ctrl+u` in mpv shows what is said, ahead of time, with colours for the voices. Pause, and the words are explained.
- **Uses what is there** – subtitles, even as part of the picture, and the lyrics of songs.
- **Writes subtitles** – `yomyomi-subs` transcribes and translates whole videos before you watch them.
- **Stays local** – no account, no cloud, no history, no logs of your texts. [Privacy](docs/privacy.md) lists the few connections and what is on the disk.

![A paused video with the line that is spoken, its translation and its words](docs/images/video.avif)

<sub>Shown: The Great Wave off Kanagawa by Hokusai, with a talk made for yomyomi's self-test.</sub>

## What it needs

- Linux on x86-64 with PipeWire and systemd: Arch Linux, or a distribution as new as Ubuntu 26.04 or Fedora 44.
- **sway**, **Hyprland**, **niri** or **KDE Plasma 6**. GNOME and others work [with less comfort](docs/install.md#other-compositors).
- **Disk:** 33 GB for both languages, 26 GB for Japanese alone, 22 GB for Hebrew alone.
- **Memory:** 16 GB, or 32 GB without a graphics card.
- **Graphics card:** none for reading the screen. For translations and videos an NVIDIA card with 16 GB is best. Less works, slower.

Developed and tested on one computer, with an RTX 5070 Ti (16 GB).
[Requirements](docs/install.md#requirements) has the measured numbers, and what to expect of smaller cards.

## Install

First the [packages](docs/install.md#packages) for your distribution. Then:

```bash
git clone https://github.com/twwn/yomyomi
cd yomyomi
./install.sh
```

- For one language: `./install.sh --only ja` or `./install.sh --only he`.
- It needs no root, and tells you what is missing.
- It downloads 26 GB, or 18 to 19 GB for one language.

Then give it a key. [Hyprland](docs/install.md#hyprland), [niri](docs/install.md#niri), [labwc](docs/install.md#labwc), [KDE](docs/install.md#kde) and [GNOME](docs/install.md#gnome) have instructions of their own. In sway, add these to `~/.config/sway/config`, then `swaymsg reload`:

```
bindsym --no-repeat Mod4+u exec ~/.local/bin/yomyomi
for_window [app_id="^yomyomi(-update)?$"] floating enable
```

[Install](docs/install.md) has all the steps.

## Documentation

As a website: <https://twwn.github.io/yomyomi/>. In the terminal, after the installation: `man yomyomi`.

- [Install](docs/install.md) – requirements, packages, sections of the installer, updates, removal
- [Text on the screen](docs/window.md) – the window, its keys and colours, questions
- [Videos](docs/videos.md) – text over mpv, lyrics, live streams
- [Subtitle files](docs/subtitles.md) – `yomyomi-subs`
- [Settings](docs/settings.md) – dictionaries, languages, models, voices
- [Troubleshooting](docs/troubleshooting.md) – logs, common problems
- [Privacy](docs/privacy.md) – logs, what is on the disk, what goes over the network
- [Development](docs/development.md) – how it works, tests, versions
- [Changelog](ChangeLog.md)

## Similar programs

- [Yomitan](https://github.com/yomidevs/yomitan) – pop-up dictionary for text in the browser.
- [meikipop](https://github.com/rtr46/meikipop), [YomiNinja](https://github.com/matt-m-o/YomiNinja) – OCR with a pop-up dictionary, on Windows, macOS and Linux.
- [mokuro](https://github.com/kha-white/mokuro) – makes the text of whole manga volumes selectable.
- [owocr](https://github.com/AuroraWright/owocr) – OCR with many engines, for use with other tools.
- [SubMiner](https://github.com/ksyasuda/SubMiner), [asbplayer](https://github.com/asbplayer/asbplayer) – subtitles of videos with dictionary and Anki cards.
- [GameSentenceMiner](https://github.com/bpwhelan/GameSentenceMiner) – Anki cards from games.

yomyomi makes no Anki cards.
It is for Hebrew too, explains the grammar of a sentence, and hears videos that have no subtitles.

## Contributing

Issues and pull requests are welcome: see [Contributing](CONTRIBUTING.md).

## Credits

yomyomi joins the work of others: the models, dictionaries and voices are listed in [THIRD-PARTY.md](THIRD-PARTY.md), with their licences.
Above all: [Dicta](https://dicta.org.il/) and [Phonikud](https://github.com/phonikud/phonikud) for Hebrew, [EDRDG](https://www.edrdg.org/), [himotoki](https://github.com/moikdev/himotoki-py), [manga-ocr-charspot](https://github.com/muscgab/manga-ocr-charspot), [meikiocr](https://github.com/rtr46/meikiocr) and [VOICEVOX](https://voicevox.hiroshiba.jp/) for Japanese.

## License

[MIT](LICENSE) for the code in this repository. The test sounds and test data have [their own](THIRD-PARTY.md#files-in-this-repository).

yomyomi is a non-commercial project.
**The models and voices have licences of their own:**
Two parts for Hebrew are for non-commercial use only: the Hebrew word list and the male voice.
The preset female voice for Japanese has limits for commercial use.
See [THIRD-PARTY.md](THIRD-PARTY.md).
