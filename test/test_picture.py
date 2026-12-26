import pytest

pytest.importorskip("cv2")
from yomi.ocr_japanese import ja_blocks, ja_direction
from yomi.picture import join_lines


def lines(*texts, height=20, left=0):
    """Lines below one another, 10 pixels for each letter, as Japanese is set."""
    return [(t, (left, i * 30, left + 10 * len(t), i * 30 + height)) for i, t in enumerate(texts)]


def test_a_wrapped_sentence_becomes_one():
    assert (
        join_lines(lines("昨日は雨だったので家で", "本を読んでいた。"), "") == "昨日は雨だったので家で本を読んでいた。"
    )


def test_a_full_stop_ends_a_paragraph():
    assert join_lines(lines("昨日は雨だった。", "家で本を読んだ。"), "") == "昨日は雨だった。\n家で本を読んだ。"


def test_a_name_above_a_subtitle_stays_alone():
    name, said = ("נועה לוי", (700, 0, 860, 30)), ("שלום, מה שלומך היום?", (100, 60, 500, 90))
    assert join_lines([name, said], " ") == "נועה לוי\nשלום, מה שלומך היום?"


def bubble(*texts):
    """The same, centred."""
    return [(t, (100 - 5 * len(t), i * 30, 100 + 5 * len(t), i * 30 + 20)) for i, t in enumerate(texts)]


def test_centred_text_is_one_sentence():
    assert (
        join_lines(bubble("明日の朝に", "あの坂道から", "港の写真を撮って"), "")
        == "明日の朝にあの坂道から港の写真を撮って"
    )
    assert (
        join_lines(bubble("待って！", "まだ熱いのに", "食べちゃだめだよ"), "")
        == "待って！\nまだ熱いのに食べちゃだめだよ"
    )


def test_a_polite_verb_ends_a_sentence():
    assert (
        join_lines(bubble("隣の町から", "引っ越してきました", "皆さんと働くことが", "できてうれしいです"), "")
        == "隣の町から引っ越してきました\n皆さんと働くことができてうれしいです"
    )
    assert (
        join_lines(bubble("雨が降っています", "が、散歩に", "出かけました"), "")
        == "雨が降っていますが、散歩に出かけました"
    )


def test_a_short_line_ends_a_paragraph_unless_it_ends_with_a_comma():
    assert join_lines(lines("今日は雨", "だから、家で本を読んでいる"), "") == "今日は雨\nだから、家で本を読んでいる"
    assert join_lines(lines("今日は、", "家で本を読んでいる"), "") == "今日は、家で本を読んでいる"


@pytest.mark.parametrize(
    "second",
    [
        "しかしまだ若い",
        "わたしは家にいた",
        "とても寒かった",
        "かなり遅かった",
        "がんばって走った",
        "なんでそうなるの",
        "ところで彼は",
        "よく眠れた",
        "ねえ聞いて",
        "ですから行かない",
    ],
)
def test_a_new_sentence_after_a_polite_verb(second):
    assert join_lines(bubble("昨日は町へ行きました", second), "") == f"昨日は町へ行きました\n{second}"


@pytest.mark.parametrize(
    "second",
    [
        "が、雨だった",
        "けど雨だった",
        "から疲れた",
        "ので疲れた",
        "し、買い物もした",
        "と言った",
        "ら店は休みだった",
        "か？",
        "かもしれない",
        "よね",
        "っけ",
    ],
)
def test_what_belongs_to_a_polite_verb(second):
    assert join_lines(bubble("昨日は町へ行きました", second), "") == f"昨日は町へ行きました{second}"


def column(text, x, top=0, size=30):
    return {"text": text, "box": (x, top, x + size, top + size * len(text)), "conf": 0.9, "sure": True}


def blocks(*columns):
    return [[l["text"] for l in b] for b in ja_blocks(list(columns), "v")]


def test_furigana_do_not_part_the_columns():
    first, second = column("彼女は黙って", 78), column("頷くと扉を開けた", 12)
    assert blocks(first, second) == [["彼女は黙って"], ["頷くと扉を開けた"]]  # that far apart: two bubbles
    assert blocks(first, second, column("うなず", 48, size=13)) == [["彼女は黙って", "頷くと扉を開けた"]]


def test_furigana_do_not_hide_the_direction():
    """One column, as meikiocr finds it: the furigana touch it, and are no column of their own."""
    column = [
        {"text": t, "box": b, "conf": 0.7, "sure": True}
        for t, b in (
            ("わがはい", [38, 12, 50, 70]),
            ("なまえ", [38, 258, 50, 314]),
            ("吾輩は猫である。名前はまだ", [7, 13, 38, 478]),
        )
    ]
    assert ja_direction(column, None) == "v"
    assert (
        ja_direction(
            [{**l, "box": [500 - l["box"][3], 55 - l["box"][2], 500 - l["box"][1], 55 - l["box"][0]]} for l in column],
            None,
        )
        == "h"
    )


def test_kana_without_kanji_are_no_furigana():
    """Small lines on the side where furigana never stand."""

    def row(text, box):
        return {"text": text, "box": box, "conf": 0.9, "sure": True}

    def read(*rows, direction="h"):
        return [l["text"] for b in ja_blocks(list(rows), direction) for l in b]

    assert read(row("東京物語", (0, 0, 240, 60)), row("はじめに", (0, 75, 100, 100))) == ["東京物語", "はじめに"]
    assert read(row("東京物語", (0, 30, 240, 90)), row("とうきょうものがたり", (0, 5, 240, 27))) == ["東京物語"]
    assert "えっ" in read(row("彼女は黙って", (100, 0, 130, 180)), row("えっ", (80, 0, 95, 30)), direction="v")


@pytest.mark.parametrize(
    "first, second",
    [
        ("そんなものはどこにもありません", "でした。それから私たちは"),
        ("これは本当のことではありません", "でしょうか。私はそう思い"),
        ("雨の日がますます", "多くなってきたようだ"),
        ("みんなで彼をいつも励ます", "人になりたいと思っている"),
        ("昨日は彼をいつものように励ました", "人になりたいと思っている"),
    ],
)
def test_a_sentence_goes_on_after_what_looks_like_its_end(first, second):
    assert join_lines(lines(first, second), "") == first + second


def test_nothing():
    assert join_lines([], "") == ""
