"""Set phrases of spoken Hebrew that a language model takes word by word. For the prompts of worker.py and translate.py."""

import re

TO = "(י|ך|ו|ה|נו|כם|הם)"
IDIOMS = {
    "he": [
        (re.compile(f"(?<![א-ת]){pattern}(?![א-ת])"), meaning)
        for pattern, meaning in (
            ("ו?איך ש(?=אני|אתה|את |הוא|היא|אנחנו|אתם|הם)[א-ת]+", "as soon as"),
            ("בחיים לא", "never ever"),
            (f"לא נראה ל{TO}", "I (you, he …) don't think so"),
            ("מה נראה ל(ך|כם)", "what do you think?"),
            ("אפשר לחשוב(?=[.!,]|$)", "big deal! (ironic)"),
            ("הייתי מתה? ל[א-ת]+", "I would love to"),
            ("(?:(?<=^)|(?<=[.?!] ))סתם(?=,)", "oh, nothing; just because; just kidding"),
            ("(?:(?<=^)|(?<=[.?!] ))אין(?=,)", "I'm telling you; no question"),
            ("קלוט(?=[,.!])", "get this!"),
            ("בכיף(?=[.,!]|$)", "gladly; with pleasure"),
            ("בקטנה", "no big deal"),
            ("סח[טת]א?ן", "well done!"),
            ("אין מה להגיד", "no question about it"),
            ("(?<!זה )לא בעניין(?! של)", "not into it"),
            ("מה (?:אתה|את) אומרת? על", "what do you think of"),
            ("אז זהו", "well, the thing is"),
            ("נו(?=[ ,.?!]|$)", "come on; so?"),
            (f"בא ל{TO}", "to feel like, to want"),
            (f"מתחשק ל{TO}", "to feel like, to want"),
            (f"נפלה? ל{TO}", "I (you, he …) dropped it"),
            ("עוד מעט", "soon, in a moment"),
            (
                "(?:(?<=היה )|(?<=היתה )|(?<=הייתה )|(?<=ממש )|(?<=זה )|(?<=אני )|(?<=הוא )|(?<=היא ))על הפנים(?=[.,!?]|$)",
                "awful; to feel awful",
            ),
            ("(?:ה|י|ת|נ|א|מ|לה)עי[פף](?:ו|ה|ים|תי|ת|נו)? (?:אות[א-ת]+|את)", "to throw somebody out, to fire"),
            *(
                (f"[בהלמשו]*יום {day}", english)
                for day, english in zip(
                    "ראשון שני שלישי רביעי חמישי שישי".split(),
                    "Sunday Monday Tuesday Wednesday Thursday Friday".split(),
                    strict=True,
                )
            ),
        )
    ]
}


def mark(sentences, lang):
    """The first word of a phrase gets its meaning as `idiom`, for when the language model knows none for the word."""
    for sentence in sentences:
        for words, meaning in (phrase.split(" = ") for phrase in idioms(lang, sentence["text"])):
            for token in sentence["tokens"]:
                if "n" in token and token["s"].strip(".,!?") == words.split()[0]:
                    token["idiom"] = meaning


def idioms(lang, text):
    """["phrase = meaning", ...]"""
    return [f"{m[0]} = {meaning}" for pattern, meaning in IDIOMS.get(lang, ()) if (m := pattern.search(text))]
