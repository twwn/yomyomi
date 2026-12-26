# Text on the screen

`yomyomi` lets you select an area of the screen and reads the text in it. The result appears in a window beside it.

## Start

Command | Does
--------|-----
`yomyomi` | select an area of the screen
`yomyomi -p` | the text marked with the mouse
`yomyomi -t TEXT` | this text
`yomyomi -i FILE` | an image file
`yomyomi -l ja` or `-l he` | sets the language instead of detecting it; only one that is [set up](settings.md#languages)
`yomyomi -d v`, `h` or `auto` | Japanese runs vertically, horizontally, or find out; kept for later
`yomyomi --version` | the version
`yomyomi --quit` | ends the background process, which otherwise stays for 15 minutes

Select one speech bubble or paragraph at a time, with a small margin.

The first `yomyomi` is the background process. In a terminal it keeps the prompt until it ends; later ones hand their text over to it and end.
`man yomyomi` has all options, exit statuses and files.

## What the window shows

From top to bottom: the text, its translation, the words, and notes on the grammar if there are any.

### Japanese

![The window with a Japanese sentence: furigana, the translation, and each word with pitch accent, meanings and kanji](images/window-japanese.avif)

- **Blue line over a reading:** the pitch accent. It runs over the high part, and the pitch falls where it bends down. No bend: the pitch does not fall.
- **"or" and a second reading:** another accent that is also used.
- **Bright meaning:** the one that fits the sentence. The others are dim.
- **"(here something else)":** the language model finds that no meaning of the dictionary fits.
- **Under the meanings:** the kanji of the word, with meanings and readings.
  - A meaning is left out when the word already says it.
  - Each kanji is explained once, at its first word.
- **Last row:** the particles, with a short meaning.

### Hebrew

![Hebrew text with nikud, its translation, and each word with transcription, dictionary form, meaning and grammar](images/window-hebrew.avif)

- **Under a word:** its dictionary form.
- **Turquoise:** prefixes (ה, ב, כש…), in the text and in the list.
- **Blue and pink:** the gender of nouns, masculine and feminine.
- **Orange:** the root. It is left out when the dictionary form has the same letters.
- **Transcription:** the accent marks the stress: `hayaldá`.
- **`?` in place of a meaning:** the language model finds none that fits. The grammar is then hidden, as it is a guess.

The voice reads modern Israeli pronunciation.

## Keys

Key | Does
----|-----
`Space` | speak, or stop
`v` | female or male voice
`t` | hide or show the translation: first try without it
`f` | hide or show the furigana
`k` | show the kanji of words written in kana, too: とても as 迚も【とても】
`e` | edit the text, when a character was read wrong; then `Ctrl+Enter` to analyse it, or `Escape` to leave it
`c` | copy the whole text
`Ctrl+c` | copy what the mouse has marked
`C` | copy with furigana for [Anki](https://docs.ankiweb.net/templates/fields.html#ruby-characters), as in ` 食[た]べた`: what is marked, else the whole text
`l` | read it as the other language
`d` | read Japanese in the other direction; press it until the button says "(auto)" to return
`r` | another answer of the language model: translation, chosen senses and grammar
`R` | go back through its answers; after the first comes the last again
`a` | ask the language model about the text: [Questions](#questions)
`m` | another language model, where a language has two: for Hebrew `./install.sh dictalm` installs DictaLM
`F`, `G` | smaller, larger
`Tab`, `Enter` | reach everything that can be clicked
`Escape`, `q` | close

- The buttons at the top do the same as their keys. The mouse on a button shows its key.
- Voice, direction, size, `t`, `f`, `k` and `m` are remembered.
- `c` and `Ctrl+c` copy the text as it is written, without furigana.
- With `k`, the kanji are grey where a word is usually written in kana. The words over a video follow `k`, too.

## Mouse

- A click on a word opens it in a dictionary. Preset is GoldenDict; [a website](settings.md#dictionaries) works too.
- ♪ speaks a word or a sentence.
- The mouse on a word in the text marks it in the list, and the other way round.
- The button "Updates" is there when the last look for [updates](install.md#updates) has found some.

## Questions

The field at the foot of the window takes questions about the grammar or the choice of words, in any language. `Enter` sends them.

![A question about the particle が, and the answer](images/window-question.avif)

- `a` goes to the field. The word under the mouse, or what is marked, comes along.
- While you write, a click on a word adds it to the question instead of opening the dictionary. A click on it in the field, or `Backspace`, takes it out again.
- `Enter` with a word and no question: what the word does here.
- The model knows the text, its words with their meanings, the translation and your earlier questions about this text.
- Words of the text are underlined in the answer: the mouse on them shows their row in the list.
- `Escape` leaves the field.

The language model can be wrong, and sounds just as certain then. It is best at explaining a form in its sentence, and worst at facts such as counters: look those up.

## Limits

- Printed letters only. Handwriting, and Hebrew comics lettered by hand, are not read.
- Japanese text on a busy background, or as a drawn sound effect, may come out wrong: select closer, or correct it with `e`.
- The translation, the grammar notes and the Hebrew meanings come from a language model. They are usually right, not always.
- In a fixed Hebrew phrase such as בית ספר (school), a single word can get the meaning of the whole.
- One word alone is shown as a dictionary entry, without a translation.
- In a long text the language model explains only the first 200 words. In Hebrew the others have no meaning beside them.
