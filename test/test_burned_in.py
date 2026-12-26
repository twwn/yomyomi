"""Subtitles in the picture of a video, with drawn pictures instead of a video and a model."""

import json
import shutil
import subprocess
import time
import types

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")
from yomi import burned_in as b

HIGH = 200


def picture(text="", x=None, y=150, brightness=60, size=1.2):
    """White letters with a black rim on a grey ground, around the middle unless `x` is given."""
    out = np.full((HIGH, b.WIDTH, 3), brightness, np.uint8)
    if text:
        font = cv2.FONT_HERSHEY_SIMPLEX
        (w, _), _ = cv2.getTextSize(text, font, size, 3)
        at = ((b.WIDTH - w) // 2 if x is None else x, y)
        cv2.putText(out, text, at, font, size, (0, 0, 0), 11)
        cv2.putText(out, text, at, font, size, (255, 255, 255), 3)
    return out


def boxes_of_the_letters(img):
    """Instead of the model: the rows of what is bright."""
    bright = cv2.dilate((img.max(2) > 200).astype(np.uint8), np.ones((5, 45), np.uint8))
    stats = cv2.connectedComponentsWithStats(bright)[2][1:]
    return [(int(x), int(y), int(x + w), int(y + h)) for x, y, w, h, _ in stats]


def finder(pictures, lang="he"):
    frames = types.SimpleNamespace(height=HIGH, read=lambda *_: iter(pictures))
    return b.BurnedIn(frames, lang, 150, 30, np.array([1.0, 1.0, 1.0]), 255)


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    monkeypatch.setattr(b, "look", boxes_of_the_letters)


def test_each_subtitle_from_its_first_to_its_last_picture():
    none, one, two = picture(), picture("first words"), picture("the second one")
    found = list(finder([none] * 8 + [one] * 16 + [none] * 8 + [two] * 8).standing(100, 5))
    assert [(start, end) for start, end, _ in found] == [(101, 103), (104, 105)]
    assert np.array_equal(found[0][2], one)


def test_one_subtitle_after_the_other_without_a_gap():
    one, two = picture("first words"), picture("quite another")
    found = list(finder([one] * 8 + [two] * 8).standing(0, 2))
    assert len(found) == 2 and abs(found[0][1] - 1) <= 1 / b.RATE


def test_what_moves_or_stands_aside_is_no_subtitle():
    for pictures in ([picture("ship", x=300 + 30 * i) for i in range(10)], [picture("station 5", x=20)] * 10):
        some = finder(pictures)
        some.text = lambda _: "שלום"
        assert some.read(0, 2) == []


def test_only_bright_letters_with_a_dark_rim_count():
    letters = b.strokes(picture("words"))
    assert 250 < b.pixels(letters) < 5000
    snow = np.full((HIGH, b.WIDTH, 3), 250, np.uint8)
    assert b.pixels(b.strokes(snow)) == 0


def test_only_the_colour_of_the_subtitles():
    img = picture("words")
    yellow = img.copy()
    yellow[..., 0] = np.minimum(yellow[..., 0], 40)
    assert finder([]).only_letters(img).sum() > 250 and finder([]).only_letters(yellow).sum() == 0


def read(texts, lang="he"):
    """What BurnedIn.read() makes of [(start, end, what is recognized), ...]."""
    some = finder([], lang)
    some.standing = lambda *_: [(start, end, text) for start, end, text in texts]
    some.text = lambda text: text
    return some.read(0, 100)


def test_one_text_that_was_lost_for_a_moment_stays_one():
    assert read([(1, 2, "שלום לכם ילדים"), (2.2, 4, "שלום לכם ילדימ")]) == [(1, 4, "שלום לכם ילדימ")]
    assert len(read([(1, 2, "שלום לכם ילדים"), (3, 4, "שלום לכם ילדים")])) == 2  # said twice
    assert len(read([(1, 3, "אני רוצה לבוא"), (3.1, 5, "אתה רוצה לשבת")])) == 2


def test_what_is_no_text_is_left_out():
    assert read([(1, 2, "BBC 24"), (3, 4, "כן"), (5, 5.2, "לא")]) == [(3, 4, "כן")]
    assert read([(1, 2, "שלום ם")]) == [(1, 2, "שלום")]  # the end of the word read twice


@pytest.mark.parametrize(
    "lang, texts, right",
    [
        ("he", ["שלום", "מה נשמע", "בוא הנה", "לא", "כן", "תודה"], True),
        ("he", ["שלום"] * 12, False),  # a sign in the picture
        ("he", ["שלום", "מה נשמע", "hello", "one", "two", "three"], False),
        ("ja", ["これは", "そうだ", "食べる", "行くよ", "はい", "猫がいる"], True),
        ("ja", ["你好", "我们走吧", "他是谁", "不知道", "再见", "谢谢你"], False),  # Chinese
    ],
)
def test_the_language_of_the_subtitles(lang, texts, right):
    assert b.are_in(lang, texts) == right


def test_the_place_where_most_of_them_stand():
    sub, two_rows, sign = (400, 100, 600, 130), (380, 60, 640, 90), (450, 20, 560, 50)
    found = [("a", [sub]), ("b", [two_rows, sub]), ("c", [sign]), ("d", [sub])]
    there, lowest, height = b.place(found)
    assert [p for p, _ in there] == ["a", "b", "d"] and (lowest, height) == (130, 30)
    assert b.place([]) == ([], 0, 0)


def test_rows_of_boxes():
    # the sign on the right does not part the two pieces on the left
    assert b.rows_of([(200, 0, 300, 30), (100, 2, 190, 31), (100, 40, 300, 70), (600, 0, 700, 30)]) == [
        (600, 0, 700, 30),
        (100, 0, 300, 31),
        (100, 40, 300, 70),
    ]


def test_three_dots_at_the_left_end():
    bright = np.zeros((40, 200), np.uint8)
    bright[5:35, 60:180] = 1
    for x in (30, 38, 46):
        bright[30:33, x : x + 3] = 1
    assert b.with_ellipsis("שלום.", bright, (55, 5, 180, 35)) == "שלום..."
    bright[:, :44] = 0
    assert b.with_ellipsis("שלום.", bright, (55, 5, 180, 35)) == "שלום."


def test_white_in_hdr_is_white():
    pq, hlg = b.brightness("smpte2084"), b.brightness("arib-std-b67")
    assert b.brightness("bt709") is None
    assert abs(int(pq[round(0.58 * 255)]) - 255) < 4 and abs(int(hlg[round(0.75 * 255)]) - 255) < 4
    assert all((np.diff(t.astype(int)) >= 0).all() and t[0] == 0 and t[-1] == 255 for t in (pq, hlg))


@pytest.mark.parametrize(
    "stream, size",
    [
        ({"width": 1920, "height": 1080}, (1920, 1080)),
        ({"width": 720, "height": 576, "sample_aspect_ratio": "16:15"}, (768, 576)),
        ({"width": 1920, "height": 1080, "side_data_list": [{"rotation": -90}]}, (1080, 1920)),
        ({"width": 720, "height": 576, "sample_aspect_ratio": "0:1"}, (720, 576)),
    ],
)
def test_the_shape_of_a_video(monkeypatch, stream, size):

    answer = json.dumps({"streams": [stream], "format": {"duration": "60.5"}})
    monkeypatch.setattr(b.subprocess, "run", lambda *_, **__: types.SimpleNamespace(stdout=answer))
    assert b.shape_of("x.mkv") == (size, 60.5, None)
    monkeypatch.setattr(b.subprocess, "run", lambda *_, **__: types.SimpleNamespace(stdout=""))
    assert b.shape_of("x.txt") is None


# --- with a real video ---
WORDS = "one two three four five six seven eight nine ten eleven twelve".split()


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    """A minute, with other words every five seconds in the lower part."""
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg")
    path = tmp_path_factory.mktemp("video") / "film.mkv"
    above = np.full((244, b.WIDTH, 3), 60, np.uint8)
    size = f"{b.WIDTH}x{244 + HIGH}"
    command = f"ffmpeg -v error -f rawvideo -pix_fmt bgr24 -s {size} -r 4 -i - -c:v mpeg4 -q:v 1".split()
    with subprocess.Popen([*command, "-pix_fmt", "yuv420p", path], stdin=subprocess.PIPE) as ffmpeg:
        for word in WORDS:
            frame = np.vstack([above, picture(f"{word} of them", brightness=60)]).tobytes()
            for _ in range(20):
                ffmpeg.stdin.write(frame)
        ffmpeg.stdin.close()
    return str(path)


def test_the_subtitles_of_a_video(video, monkeypatch):
    texts = iter(range(1000))
    monkeypatch.setattr(b.BurnedIn, "text", lambda self, picture: f"שלום {next(texts)}")
    assert b.shape_of(video) == ((1024, 444), pytest.approx(60, abs=0.3), None)
    found = b.BurnedIn.find(video)
    assert found.lang == "he" and found.light > 240 and abs(found.bottom - 160) < 20
    monkeypatch.setattr(b.BurnedIn, "text", lambda self, picture: "always the same")
    assert b.BurnedIn.find(video) is None


def test_the_times_of_the_subtitles_of_a_video(video, monkeypatch):
    monkeypatch.setattr(b.BurnedIn, "text", lambda self, picture: "שלום")
    found = b.BurnedIn(b.Frames(video, (1024, 444)), "he", 155, 30, np.array([1.0, 1.0, 1.0]), 255)
    starts = [start for start, _, _ in found.standing(8, 14)]
    assert starts == [pytest.approx(t, abs=0.2) for t in (8, 10, 15, 20)]


def test_a_video_without_subtitles(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg")
    path = str(tmp_path / "x.mkv")
    grey = "color=c=gray:s=320x180:r=8:d=20"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", grey, "-preset", "ultrafast", path], check=True)
    assert b.BurnedIn.find(path) is None
    (tmp_path / "text.txt").write_text("no video", encoding="utf-8")
    assert b.shape_of(str(tmp_path / "text.txt")) is None and b.BurnedIn.find(str(tmp_path / "text.txt")) is None


def test_the_search_ends_as_soon_as_there_seem_to_be_none(monkeypatch):
    looked = []
    monkeypatch.setattr(b, "standing", lambda frames, t: looked.append(t) or time.sleep(0.005) or (None, []))
    assert b.samples(None, 1000, 1) == [] and len(looked) < b.SAMPLES
    looked.clear()
    row = (400, 100, 624, 130)
    monkeypatch.setattr(b, "standing", lambda frames, t: looked.append(t) or ("picture", [row]))
    assert len(b.samples(None, 1000, 1)) == len(looked) == b.SAMPLES and 0 < min(looked) < max(looked) < 1000


def test_what_the_recogniser_gets_to_see(monkeypatch):
    """Only the letters, unless they cannot be told from what is behind them."""
    seen = []
    monkeypatch.setattr(b, "he_text", lambda part, its_words: seen.append(part) or "")
    finder([]).text(picture("some words", brightness=90))
    assert (seen[0] == 90).all(-1).mean() < 0.2 and seen[0].max() > 250
    finder([]).text(picture(brightness=90))
    assert (seen[1] == 90).all(-1).mean() > 0.5


def test_words_beside_the_subtitle_are_not_read(monkeypatch):
    middle, wide = b.WIDTH // 2, 100
    words = [
        {"text": "שלום", "bbox": (middle - wide, 40, middle + wide, 75)},
        {"text": "small", "bbox": (middle - wide, 90, middle + wide, 100)},
        {"text": "ABC", "bbox": (middle - wide, 40, middle + wide, 75)},  # letters of another script
        {"text": "תחנה", "bbox": (10, 100, 90, 135)},  # aside
    ]
    read_ = []
    monkeypatch.setattr(b, "he_text", lambda part, its_words: read_.append(its_words([dict(w) for w in words])) or "")
    monkeypatch.setattr(b, "with_ellipsis", lambda text, *_: text)
    finder([]).text(picture(brightness=90))
    assert [w["text"] for w in read_[0]] == ["שלום"]
