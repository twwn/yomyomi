# Settings

yomyomi works without a settings file. Only a click on a word needs GoldenDict then.
Your own settings go into `~/.config/yomyomi/settings.toml` ([example](../examples/settings.toml)).

- Write only what differs from the preset.
- Single settings, such as `font`, stand above the first line in brackets, such as `[lookup.ja]`. TOML would take them for a part of it.
- A wrong value is ignored. To see the message, start `yomyomi` in a terminal, after `yomyomi --quit`.
- A change works from the next start. `yomyomi --quit` ends the process that waits in the background.

## Dictionaries

What a click on a word opens. Preset is GoldenDict. `{word}` is replaced by the word, in an address percent-encoded.

Without GoldenDict, websites:

```toml
[lookup.ja]
click = {name = "Jisho", run = ["xdg-open", "https://jisho.org/search/{word}"]}
kanji = {name = "Jisho", run = ["xdg-open", "https://jisho.org/search/{word}%20%23kanji"]}

[lookup.he]
click = {name = "Pealim", run = ["xdg-open", "https://www.pealim.com/search/?q={word}"]}
```

GoldenDict for a click, as preset, and a website with Shift:

```toml
[lookup.ja]
shift = {name = "Jisho", run = ["xdg-open", "https://jisho.org/search/{word}"]}
```

- `click`, `shift` and `ctrl`: a click alone, with Shift, with Ctrl.
- `kanji`: a click on one of the kanji beside a word.
- `name` appears in the hints of the window.
- GoldenDict shows the dictionaries that you have added to it. yomyomi brings none for it.
- With groups of your own in GoldenDict-ng: `["goldendict", "-p", "GROUP", "-s", "{word}"]`, with the name of the group for `GROUP`. Each kind of click can have another group.

## Languages

```toml
languages = ["ja"]
```

`["ja"]`, `["he"]` or both. Where a text could be either, the first one is taken.
After adding a language: `./install.sh`. What is there already is not downloaded or built again.
After removing one, its models stay on the disk. `uvx --from huggingface_hub hf cache ls` lists them, `hf cache rm` removes them in the same way.

## Font

```toml
font = "Inter"
```

For everything in Latin letters.

## Language model

```toml
[llm.ja]
Gemma = ["gemma4:12b-it-qat-drafted", false]

[llm.he]
Gemma = ["gemma4:12b-it-qat-drafted", false]
DictaLM = ["dicta-il/DictaLM-3.0-24B-Thinking:iq4_xs", true]
```

- `Gemma` is the name on the button. Choose any.
- Then comes the name of the model in Ollama. Every model that [Ollama](https://ollama.com/library) has can stand here.
- `true`: the model thinks before it answers. `false`: it answers at once.
- `[llm.he]` replaces all preset models for Hebrew: leave a line out, and that model is not offered.
- The first model is preset. `m` in the window takes the next. It offers only those that Ollama has.
- `gemma4:12b-it-qat-drafted` is Gemma 4 12B together with a small model that writes ahead: the same answers, 2.5 times as fast. `yomyomi-update --join` makes it.
- DictaLM was made for Hebrew, but is about ten times slower: `./install.sh dictalm`.

For a smaller graphics card there are Gemma 4 E4B (6.1 GB) and E2B (4.3 GB). How good they are here, nobody has tried:

```bash
ollama pull gemma4:e4b-it-qat
```

```toml
[llm.ja]
"Gemma E4B" = ["gemma4:e4b-it-qat", false]
```

- For Hebrew the same under `[llm.he]`.
- To do without the large model, write this before the installation, for every language you use.

Setting | Preset | Meaning
--------|--------|--------
`reading_model` | `"jasmine-yomi:0.8b"` | chooses the reading of a Japanese word that fits the sentence: 市場 as いちば or しじょう
`llm_keep_alive` | `"5m"` | how long the model stays loaded after its last answer
`context` | 8192 | how much it can read and write at once, in tokens
`llm_answer` | 4000 | the longest answer, in tokens, with the thinking
`ollama` | `"http://127.0.0.1:11434"` | where Ollama answers: `http://`, computer and port

- `reading_model = ""` does without that model. It saves 1 GB of graphics memory, and such words are read wrongly more often. `yomyomi-update --join` makes it, too.
- `llm_keep_alive = "30m"` saves you the loading, but keeps 8 GB of graphics memory occupied.
  - On an NVIDIA card the model is unloaded earlier when another program, such as a game, needs the room: when less than 2 GB are free.
  - A program that wants more at once than is free can still fail. Before it: `ollama stop gemma4:12b-it-qat-drafted`.
  - While the text over a video is on, the model stays loaded for up to 30 minutes after its last answer. It is unloaded when you switch the text off.
- A long text gets twice the `context`, for which the model is loaded again.
- "The text is too long for the language model" appears when `llm_answer` was not enough. Raise it then.

## Voices

```toml
voicevox_voices = {female = 8, male = 11}
```

`v` in the window changes between the female and the male voice.
The numbers are those of VOICEVOX. Preset are 30 (No.7, announcer) and 11 (Kurono Takehiro). 8 is Kasukabe Tsumugi, free for commercial use with a credit.

- Listen to the voices at [voicevox.hiroshiba.jp](https://voicevox.hiroshiba.jp/).
- Each voice has its own terms: [THIRD-PARTY.md](../THIRD-PARTY.md#voices-of-voicevox).

This lists all numbers. It needs `jq`, and VOICEVOX has to run: let the window speak Japanese first.

```bash
curl -s http://127.0.0.1:50021/speakers | jq -r '.[] | .name as $n | .styles[] | "\(.id) \($n) \(.name)"'
```

`voicevox = "http://127.0.0.1:50021"` is where VOICEVOX answers.

The Hebrew voices cannot be replaced, only adjusted:

Setting | Preset | Meaning
--------|--------|--------
`hebrew_syllable` | 165 | milliseconds; words with shorter syllables are slowed down towards it
`hebrew_gap` | `[45, 90]` | milliseconds, shortest and longest gap between words
`hebrew_pause` | `[250, 380]` | milliseconds, at a comma and after a sentence
`hebrew_noise` | 0.4 | variation of the sound
`loudness` | -20 | dB, of all voices

## Processor and graphics card

```toml
speech_on = "processor"
```

Where videos are heard. `"auto"`, the preset, takes the graphics card if it has 6 GB or more.
`"processor"` leaves the card to the language model, which helps on one with 8 GB.

`threads` is the number of processor cores for each model. Preset: the fast cores, at most 8.

## Debugging

```toml
debug = true
```

Preset is `false`: logs hold nothing of what you read, hear or ask. [Privacy](privacy.md#logs) says more.

- With `true`, logs also hold the messages of errors, the output of the libraries and the names of videos. **These can contain your texts.**
- It counts from the next start: `yomyomi --quit`, then try again.
- [Troubleshooting](troubleshooting.md#logs) says where the logs are. Switch it off afterwards, and delete them.

VOICEVOX has its own switch, in its unit for systemd:

```ini
StandardOutput=null
StandardError=null
```

To see its output, run `systemctl --user edit voicevox-engine` and write under `[Service]` the same lines with `journal` for `null`. It then logs every text that it speaks. `systemctl --user revert voicevox-engine` undoes it.

## Your own accents and kanji meanings

Two files beside `settings.toml`, in UTF-8, with tabs between the columns. The last column, the source, can be left out:

- `kanji.tsv`: kanji, meanings, source. They take the place of KANJIDIC's, for example with the keywords of your course. Kanji that are not in the file keep KANJIDIC's.
- `accents.tsv`: word, reading in kana, accents, source. They come before Kanjium's.
  - An accent is the number of the mora after which the pitch falls, 0 for none. A mora is one kana; きゃ counts as one.
  - Several accents stand with commas, the usual one first.
  - An empty word stands for all words with this reading that Kanjium does not have.
  - Afterwards: `yomyomi-update --dictionaries`. It builds all Japanese dictionaries again, in about ten minutes.

```
漢	Chinese	My course
箸	はし	1	My dictionary
```

Both files stay on your computer.
The accents are also built into `~/.local/share/yomyomi/dictionaries/japanese.db`.
If they come from a commercial dictionary or course, pass none of these files on.
