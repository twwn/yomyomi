import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("budoux")
from yomi import lines


class Voices:
    """The answers of the model for the voices: `turns` = [(start, end, voice), ...], in steps of 0.1 s."""

    def __init__(self, *turns):
        self.shares = np.zeros((2000, 8))
        for start, end, voice in turns:
            self.shares[round(start * 10) : round(end * 10), voice] = 1

    def part(self, a, b):
        return self.shares[max(0, round(a * 10)) : max(round(a * 10) + 1, round(b * 10))]

    def spoken(self, a, b):
        return a, b


def texts(found):
    return [(x["text"], x["voice"]) for x in found]


def test_two_voices():
    words = [(0, 0.5, " שלום,"), (0.5, 1, " מה"), (1, 1.5, " שלומך?"), (2, 2.5, " טוב,"), (2.5, 3, " תודה.")]
    assert texts(lines.make_lines(words, Voices((0, 1.5, 0), (2, 3, 1)), "he")) == [
        ("שלום, מה שלומך?", 0),
        ("טוב, תודה.", 1),
    ]


def test_a_pause_ends_a_line():
    words = [(0, 1, " הלכתי הביתה"), (3, 4, " ואז ישנתי")]
    assert texts(lines.make_lines(words, Voices((0, 1, 0), (3, 4, 0)), "he")) == [("הלכתי הביתה", 0), ("ואז ישנתי", 0)]


def test_what_nobody_says_is_left_out():
    words = [(0, 1, " שלום לכולם."), (10, 11, " תודה שצפיתם!")]
    assert texts(lines.make_lines(words, Voices((0, 1, 0)), "he")) == [("שלום לכולם.", 0)]


@pytest.mark.parametrize("times, kept", [(3, 3), (5, 2), (40, 2)])
def test_a_word_that_the_model_repeats_without_end(times, kept):
    words = [(i, i + 1, "はい、") for i in range(times)] + [(times, times + 1, "そう。")]
    assert [w[2] for w in lines.without_loops(words)] == ["はい、"] * kept + ["そう。"]


def test_nothing_was_said():
    assert lines.make_lines([], Voices(), "he") == []


@pytest.mark.parametrize(
    "text, right",
    [("「行くよ", "行くよ"), ("行く」と", "行くと"), ("「行く」と", "「行く」と"), ("（笑）", "（笑）"), (")(", "")],
)
def test_half_a_bracket(text, right):
    assert lines.paired(text) == right


@pytest.mark.parametrize(
    "text, right",
    [
        ("יואוווווווו", "יואווו"),
        (" -שלום", " שלום"),
        ("はい、、。", "はい、"),
        ("1000000", "1000000"),
        ("\u200fשלום", "שלום"),
    ],
)
def test_clean(text, right):
    assert lines.clean(text) == right


def test_a_voice_has_to_be_clear():
    voices = Voices((0, 1, 0), (1, 2, 0), (1, 2, 1))
    assert (
        lines.voice_of(voices, 0, 1) == 0
        and lines.voice_of(voices, 1, 2) is None
        and lines.voice_of(voices, 5, 6) is None
    )


@pytest.mark.parametrize(
    "words, turns, right",
    [
        # the voice changes one word too late, in three ways, and one too early
        (
            [(0, 1, "猫だ。"), (1, 1.4, "この"), (1.5, 2, "人は")],
            [(0, 1.4, 0), (1.5, 2, 1)],
            [("猫だ。", 0), ("この人は", 1)],
        ),
        ([(0, 0.6, " מה"), (0.7, 1.5, " קורה?")], [(0, 0.6, 0), (0.7, 1.5, 1)], [("מה קורה?", 1)]),
        (
            [(0, 1, " למה?"), (1.1, 1.5, " הוא"), (1.6, 2.5, " יצטרף.")],
            [(0, 1.5, 0), (1.6, 2.5, 1)],
            [("למה?", 0), ("הוא יצטרף.", 1)],
        ),
        (
            [(0, 1, " אתה"), (1.1, 1.5, " בא?"), (1.6, 2.5, " כן,"), (2.6, 3.5, " בטח.")],
            [(0, 1, 0), (1.1, 3.5, 1)],
            [("אתה בא?", 0), ("כן, בטח.", 1)],
        ),
    ],
)
def test_a_voice_that_changes_a_word_too_late_or_too_early(words, turns, right):
    lang = "ja" if words[0][2] == "猫だ。" else "he"
    assert texts(lines.make_lines(words, Voices(*turns), lang)) == right


def test_a_short_answer_keeps_its_voice():
    words = [(0, 1, " אתה בא?"), (1.1, 1.3, " כן."), (1.4, 2.5, " יופי, אז בוא.")]
    turns = (0, 1, 0), (1.1, 1.35, 1), (1.4, 2.5, 0)
    assert texts(lines.make_lines(words, Voices(*turns), "he")) == [("אתה בא?", 0), ("כן.", 1), ("יופי, אז בוא.", 0)]


def test_a_breath_ends_a_long_line_unless_the_word_leans_on_the_next():
    voices = Voices((0, 6, 0))
    pause = [(0, 2, "昨日は公園で友達と遊んだ"), (2.6, 4, "楽しかったよ")]
    assert len(lines.make_lines(pause, voices, "ja")) == 2
    leaning = [(0, 2, "昨日は公園で友達と遊んだから"), (2.6, 4, "楽しかったよ")]
    assert len(lines.make_lines(leaning, voices, "ja")) == 1


def one_after_the_other(text, seconds=0.3):
    return [(i * seconds, (i + 1) * seconds, word) for i, word in enumerate(text.split("|"))]


@pytest.mark.parametrize(
    "lang, words, right",
    [
        # at the comma, although it is not in the middle
        (
            "ja",
            "昨日は|友達と|一緒に|大きな|公園へ|行って、|お弁当を|食べてから|夕方まで|ずっと|野球を|して|遊んだよ。",
            ["昨日は友達と一緒に大きな公園へ行って、", "お弁当を食べてから夕方までずっと野球をして遊んだよ。"],
        ),
        # not after של, which is nearer to the middle
        (
            "he",
            " אתמול| בערב| הלכנו| ברגל| עד| החוף| הנמצא| ליד| הבית| של| המשפחה| הגדולה| ואכלנו| גלידה| טעימה| מאוד| עם| חברים.",
            ["אתמול בערב הלכנו ברגל עד החוף הנמצא ליד הבית", "של המשפחה הגדולה ואכלנו גלידה טעימה מאוד עם חברים."],
        ),
    ],
)
def test_where_a_long_line_is_cut(lang, words, right):
    found = lines.make_lines(one_after_the_other(words), Voices((0, 9, 0)), lang)
    assert [x["text"] for x in found] == right


@pytest.mark.parametrize(
    "words, right",
    [
        ([(0, 1, "はい。"), (1.1, 2, "そうだね。")], ["はい。そうだね。"]),  # short ones share a line
        ([(0, 1, "はい。"), (1.7, 2.5, "そうだね。")], ["はい。", "そうだね。"]),
        ([(0, 1, "今日はいい天気ですね。"), (1.1, 2, "そうだね。")], ["今日はいい天気ですね。", "そうだね。"]),
        # あんな leans on what comes after the breath
        ([(0, 2, "昨日公園で見たのは"), (2, 2.4, "あんな"), (2.9, 3.5, "猫だ。")], ["昨日公園で見たのはあんな猫だ。"]),
        # a pause inside of what the parser takes for one phrase
        ([(0, 1, "行かなければ"), (2.2, 3, "ならない。")], ["行かなければ", "ならない。"]),
    ],
)
def test_where_a_line_ends(words, right):
    assert [x["text"] for x in lines.make_lines(words, Voices((0, 4, 0)), "ja")] == right


def test_a_number_and_what_it_counts_are_not_parted():
    words = [(0, 0.5, "もう"), (0.5, 1, "一万"), (1, 2, "円くらいで")]
    assert [w[2] for w in lines.phrases(words)] == ["もう", "一万円くらいで"]


@pytest.mark.parametrize(
    "lang, words, right",
    [
        ("ja", [(0, 0.3, "ご視聴ありがとうございました。")], []),  # faster than anybody speaks
        ("ja", [(0, 3, "あ")], []),  # a letter that lasts for seconds
        ("ja", [(0, 1, "あ")], ["あ"]),
        ("he", [(0, 1, " Thank you.")], []),
        ("he", [(0, 1, " 12.")], ["12."]),
        ("he", [(0, 1, " של\ufffd"), (1, 1.5, "ום.")], ["שלום."]),  # half a letter
    ],
)
def test_what_was_heard_but_not_said(lang, words, right):
    assert [x["text"] for x in lines.make_lines(words, Voices((0, 4, 0)), lang)] == right


def test_a_word_that_the_model_has_torn():
    words = [(0, 1, " חבר"), (2, 2.2, "'ה,"), (2.2, 3, " בואו.")]
    assert texts(lines.make_lines(words, Voices((0, 3, 0)), "he")) == [("חבר'ה, בואו.", 0)]


def test_a_word_of_an_uncertain_voice_goes_to_the_nearer_one():
    words = [(0, 1, " אני בא"), (1.1, 1.5, " מחר"), (2.1, 3, " בסדר")]
    both = (1.1, 1.5, 0), (1.1, 1.5, 1)
    assert texts(lines.make_lines(words, Voices((0, 1, 0), (2.1, 3, 1), *both), "he")) == [
        ("אני בא מחר", 0),
        ("בסדר", 1),
    ]


def test_a_word_of_an_uncertain_voice_at_the_beginning_goes_to_the_next():
    words = [(0, 0.5, " אז"), (0.6, 1.5, " אני בא"), (3, 3.4, " מחר"), (3.5, 4.5, " בסדר")]
    both = (0, 0.5, 0), (0, 0.5, 1), (3, 3.4, 0), (3, 3.4, 1)
    assert texts(lines.make_lines(words, Voices((0.6, 1.5, 0), (3.5, 4.5, 1), *both), "he")) == [
        ("אז אני בא", 0),
        ("מחר בסדר", 1),
    ]


def test_after_a_pause_the_last_word_stays_with_its_voice():
    words = [(0, 1, "猫だ。"), (1, 1.4, "この"), (2.2, 3, "人は")]
    assert texts(lines.make_lines(words, Voices((0, 1.4, 0), (2.2, 3, 1)), "ja")) == [("猫だ。この", 0), ("人は", 1)]


def test_a_hebrew_line_begins_when_somebody_speaks():
    class Late(Voices):
        def spoken(self, a, b):
            return max(a, 4), b  # the model lets a word begin in the silence before it

    assert lines.make_lines([(0, 5, " שלום.")], Late((4, 5, 0)), "he")[0]["start"] == 4
