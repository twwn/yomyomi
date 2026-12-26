import pytest
from yomi import idioms


@pytest.mark.parametrize(
    "text, meaning",
    [
        ("הוא מרגיש ממש על הפנים.", "awful; to feel awful"),
        ("המים על הפנים שלה.", None),
        ("סתם, אני צוחק.", "oh, nothing; just because; just kidding"),
        ("זה סתם ספר.", None),
        ("אפשר לחשוב!", "big deal! (ironic)"),
        ("אפשר לחשוב על זה.", None),
        ("בא לי גלידה.", "to feel like, to want"),
        ("ניפגש ביום שלישי.", "Tuesday"),
    ],
)
def test_phrases_only_where_they_are_meant(text, meaning):
    found = idioms.idioms("he", text)
    assert [x.partition(" = ")[2] for x in found] == ([meaning] if meaning else [])


def test_the_first_word_gets_the_meaning():
    tokens = [{"n": 1, "s": "בחיים"}, {"s": " "}, {"n": 2, "s": "לא"}, {"s": "!"}]
    idioms.mark([{"text": "בחיים לא!", "tokens": tokens}], "he")
    assert tokens[0]["idiom"] == "never ever" and "idiom" not in tokens[2]
    assert idioms.idioms("ja", "猫") == []
