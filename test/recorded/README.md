# What the models and dictionaries answered

`test_examples.py` replays these answers, so that the examples of the self-test run without models.
`record.py` writes them; it needs an installed yomyomi.

They are not under the MIT licence of the code:

File | From | Licence
-----|------|--------
`ja-jmdict.json.xz` | an excerpt of [JMdict](https://www.edrdg.org/jmdict/j_jmdict.html), as [himotoki](https://github.com/moikdev/himotoki-py) stores it | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)
`ja-kanjidic2.xml` | an excerpt of [KANJIDIC2](https://www.edrdg.org/wiki/index.php/KANJIDIC_Project) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)
`ja-kanjium.txt` | an excerpt of [Kanjium](https://github.com/mifunetoshiro/kanjium) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)
`he-words.json` | an excerpt of the [Dicta Unvocalized Hebrew Wordlist](https://huggingface.co/datasets/dicta-il/wordlist) | [**CC BY-NC 4.0**](https://creativecommons.org/licenses/by-nc/4.0/), not for commercial use
`he-parsed.json`, `he-lemmas.json`, `he-nikud.json` | answers of [Dicta's models](https://huggingface.co/dicta-il) | made with models under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
`he-stress.json` | answers of [phonikud-onnx](https://huggingface.co/Phonikud/phonikud-onnx) | made with a model under MIT
`he-english.json` | sounds from [eSpeak NG](https://github.com/espeak-ng/espeak-ng) | what the program printed
`ja-mecari.json` | answers of [Mecari](https://github.com/google/mecari) | made with a model under Apache-2.0
`ja-readings.json` | answers of [jasmine-yomi](https://huggingface.co/pakutoma/jasmine-yomi-0.8b) | made with a model under Apache-2.0
`ja-zenz.json` | answers of [zenz](https://huggingface.co/Miwa-Keita/zenz-v3.2-xsmall) | made with a model under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)
`pictures.json` | answers of the text recognition to our own pictures | made with models under Apache-2.0 and LGPL-3.0

JMdict and KANJIDIC2 are the property of the [Electronic Dictionary Research and Development Group](https://www.edrdg.org/), and are used in conformance with the Group's [licence](https://www.edrdg.org/edrdg/licence.html).
Kanjium's pitch accents were provided by Uros O. through his free database.
Changed for yomyomi: only the words and kanji of the examples. The kanji are without code points, radicals and the numbers of other dictionaries.

The Dicta Unvocalized Hebrew Wordlist (`dicta-il/wordlist`) was made by [DICTA: The Israel Center for Text Analysis](https://huggingface.co/dicta-il).
Changed for yomyomi: only the words of the examples, without the columns that nothing here reads, as JSON.
Who uses this repository commercially has to leave `he-words.json` out. Only the tests need it.
