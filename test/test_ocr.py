"""What is decided around the text recognition: which language it is, which way the text runs. The recognisers themselves
have stand-ins; what they say of real pictures is recorded for test_examples.py."""

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")
from yomi import ocr
from yomi import ocr_japanese as ja


def line(text, box, conf=0.9, sure=True):
    return {"text": text, "box": list(box), "conf": conf, "sure": sure}


# --- the language ---
@pytest.fixture
def seen(monkeypatch, tmp_path):
    """Runs op_ocr on a picture in which meikiocr finds these lines and the Hebrew reader this text."""
    told = []
    monkeypatch.setattr(ocr, "emit", lambda _, event, **d: told.append(d))
    monkeypatch.setattr(ocr, "ocr_ja", lambda img, lines, *_: "".join(l["text"] for l in lines))

    def run(lines=(), hebrew="", size=(90, 200), **request):
        path = str(tmp_path / "x.png")
        cv2.imwrite(path, np.full((*size, 3), 255, np.uint8))
        monkeypatch.setattr(ocr, "ja_lines", lambda img: list(lines))
        monkeypatch.setattr(ocr, "ocr_he", lambda img: hebrew)
        warm = []
        result = ocr.op_ocr({"id": 1, "path": path, **request}, warm.append)
        return result, warm, told[-1]["direction"]

    return run


def test_what_language_a_picture_is_in(seen):
    row = line("今日は雨です", (5, 5, 150, 30))
    assert seen([row]) == (("ja", "今日は雨です"), ["ja"], "h")
    katakana = line("ロワノ", (5, 5, 90, 30), conf=0.7)  # what meikiocr makes of Hebrew
    assert seen([katakana], "שלום") == (("he", "שלום"), ["he"], None)
    unsure = line("雨です", (5, 5, 90, 30), conf=0.6)
    assert seen([unsure], "xyz")[0] == ("ja", "雨です")
    assert seen([row], "שלום", lang="he")[0] == ("he", "שלום")


def test_dots_are_an_ellipsis(seen):
    assert seen([line("まあ．．．", (5, 5, 150, 30))])[0] == ("ja", "まあ…")


def test_what_cannot_be_read(seen, monkeypatch):
    with pytest.raises(RuntimeError, match="No Japanese or Hebrew text"):
        seen()
    with pytest.raises(RuntimeError, match="too small"):
        seen(size=(3, 200))
    with pytest.raises(RuntimeError, match="could not be read"):
        ocr.op_ocr({"id": 1, "path": "/nowhere.png"})
    monkeypatch.setattr(ocr, "LANGUAGES", ["ja"])
    monkeypatch.setattr("yomi.languages.LANGUAGES", ["ja"])
    with pytest.raises(RuntimeError, match="No Japanese text"):
        seen()


def test_large_letters_are_looked_at_in_half_the_size(monkeypatch):
    big, sizes = np.zeros((400, 600, 3), np.uint8), []

    def lines(img):
        sizes.append(img.shape[:2])
        return [line("猫", (10, 20, 110, 120))] if img.shape[0] == 200 else [line("ノ", (0, 0, 9, 9), 0.2)]

    monkeypatch.setattr(ocr, "ja_lines", lines)
    assert ocr.quick_look(big)[0]["box"] == [20, 40, 220, 240] and sizes == [(400, 600), (200, 300)]
    monkeypatch.setattr(ocr, "ja_lines", lambda img: [line("ノ", (0, 0, 9, img.shape[0]), 0.2)])
    assert ocr.quick_look(big)[0]["box"][3] == 400


# --- the direction ---
def ink_of(*boxes, size=(200, 200)):
    mask = np.zeros(size, bool)
    for x1, y1, x2, y2 in boxes:
        mask[y1:y2, x1:x2] = True
    return mask


def grid(columns, rows, step_x, step_y, char=20):
    return [
        (10 + i * step_x, 10 + j * step_y, 10 + i * step_x + char, 10 + j * step_y + char)
        for i in range(columns)
        for j in range(rows)
    ]


@pytest.mark.parametrize(
    "boxes, direction",
    [
        (grid(1, 1, 0, 0), None),
        (grid(5, 1, 24, 0), "h"),
        (grid(1, 5, 0, 24), "v"),
        (grid(4, 5, 40, 23), "v"),  # the columns are further apart than the characters in them
        (grid(5, 4, 23, 40), "h"),
        ([*grid(3, 1, 24, 0), (10, 32, 40, 40)], "h"),  # hardly more than one row
        ([*grid(1, 3, 0, 24), (32, 10, 40, 40)], "v"),
    ],
)
def test_the_direction_by_the_ink(boxes, direction):
    assert ja.gap_direction(ink_of(*boxes)) == direction


def test_rows_that_are_widely_spaced_columns():
    # 春の夜 / 夢の中: the characters of a "row" are further apart than the rows are
    rows = [line("夢春", (10, 10 + 24 * i, 100, 30 + 24 * i)) for i in range(4)]
    assert ja.ja_direction(rows, None) == "v"
    assert ja.ja_direction([line("夢春の夜を", (10, 10 + 40 * i, 110, 30 + 40 * i)) for i in range(4)], None) == "h"


def test_where_rows_and_columns_are_mixed_the_longer_text_decides():
    column, row = line("春の夜の夢のように", (150, 10, 170, 190)), line("第一章", (10, 10, 70, 30))
    assert ja.ja_direction([column, column, row, row], None) == "v"


def test_full_stops_and_furigana_go_to_their_lines():
    lines = [line("今日は雨", (50, 10, 70, 90)), line("。", (62, 92, 69, 99)), line("きょう", (72, 10, 80, 48))]
    ((only,),) = ja.ja_blocks(lines, "v")
    assert only["text"] == "今日は雨。" and only["box"] == [50, 10, 70, 99]


def test_furigana_may_be_misread_as_kanji():
    column = line("青じろい水", (50, 10, 86, 200))
    furigana, note = line("あ走", (86, 10, 99, 40)), line("魔法薬", (90, 100, 112, 170))  # a third, and 0.6 as thick
    assert ja.furigana([column, furigana, note], "v") == [furigana["box"]]


def test_the_ink_is_read_where_the_recogniser_is_unsure(monkeypatch):
    read = []
    monkeypatch.setattr(ja, "read_block", lambda img, block, way: read.append((len(block), way)) or "春")
    mask, clean = ink_of(*grid(3, 4, 40, 23)), np.zeros((200, 200, 3), np.uint8)
    doubtful = [line("ノワ", (10, 10, 100, 30), 0.1, False)]
    assert ja.ocr_ja(clean, doubtful, mask, clean, "v", None) == "春"
    assert ja.ocr_ja(clean, doubtful, mask, clean, "v", "h") == "春"  # the user knows better
    assert read == [(3, "v"), (4, "h")]
    assert ja.ocr_ja(clean, [], None, None, None, None) == ""
    monkeypatch.setattr(ja, "spot", lambda img: [{"char": "春"}])
    assert ja.ocr_ja(clean, [], mask, clean, None, None) == "春"


def test_hatching_is_no_text():
    noise = [line("ミミ", (10, 10, 40, 30), 0.2, False)]
    assert ja.block_text(None, noise, "h") == ""


def test_long_blocks_are_read_in_parts(monkeypatch):
    seen = []

    def spot(img, box):
        seen.append(box)
        x1, y1, x2, y2 = box
        middle = (x1 + x2) / 2
        chars = [{"char": "春", "box": [middle - 9, y1 + 9, middle + 9, y1 + 27], "score": 0.9}]
        beside = [{"char": "夏", "box": [x1 - 60, y1, x1 - 42, y1 + 18], "score": 0.9}]  # of another block
        comma = [{"char": "、", "box": [middle - 9, y2 - 27, middle + 9, y2 - 9], "score": 0.1}]
        return chars + beside + comma

    monkeypatch.setattr(ja, "spot", spot)
    block = [line("あ" * 40, (300 - 60 * i, 10, 320 - 60 * i, 810)) for i in range(2)]
    assert ja.read_block(None, block, "v") == "春春" and len(seen) == 2


def test_digits_side_by_side_in_a_column():
    chars = [
        {"char": "2", "box": [22, 40, 30, 58]},
        {"char": "1", "box": [10, 40, 18, 58]},
        {"char": "月", "box": [10, 62, 30, 80]},
        {"char": "日", "box": [10, 10, 30, 30]},
    ]
    assert [c["char"] for c in ja.in_lines(chars, "v")] == ["日", "12", "月"]


# --- the models are asked in one go ---
def test_meikiocr_detects_only_once(monkeypatch):
    calls = []

    class MeikiOCR:
        def __init__(self, provider):
            assert provider == "CPUExecutionProvider"

        def _preprocess_for_detection(self, img):
            return img, 1

        def _run_detection_inference(self, img, scale):
            calls.append(scale)
            return "raw"

        def _postprocess_detection_results(self, raw, img, least):
            return [{"bbox": "a"}] if least == 0.5 else [{"bbox": "a"}, {"bbox": "b"}]

        def run_ocr(self, img):
            return [{"text": b["bbox"]} for b in self.run_detection(img)]

    import sys
    import types

    monkeypatch.setitem(sys.modules, "meikiocr", types.SimpleNamespace(MeikiOCR=MeikiOCR))
    assert ja.meiki.__wrapped__().look("img") == (["a"], ["a", "b"], [{"text": "a"}, {"text": "b"}]) and calls == [1]
    options = {}
    charspot = types.SimpleNamespace(MangaOcrCharspot=lambda *_, **more: options.update(more) or "model")
    monkeypatch.setitem(sys.modules, "manga_ocr_charspot", charspot)
    monkeypatch.setattr(ja, "snapshot", lambda repo: f"/hub/{repo}")
    assert ja.manga.__wrapped__() == "model" and options["model_dir"].startswith("/hub/")  # nothing is downloaded


def test_a_line_that_was_read_clearly_is_not_read_again(monkeypatch):
    monkeypatch.setattr(ja, "read_block", lambda *_: "read again")
    box = (10, 10, 90, 30)
    assert ja.block_text(None, [line("春の夜", box, 0.9, sure=False)], "h") == "春の夜"
    assert ja.block_text(None, [line("春の夜", box, 0.3)], "h") == "read again"
    assert ja.block_text(None, [line("春の夜", box, 0.9)], "v") == "read again"


def test_the_columns_by_their_ink():
    ink = ink_of((10, 10, 30, 190), (40, 10, 48, 60), (70, 20, 90, 100))  # the thin one: furigana
    assert [l["box"] for l in ja.ink_lines(ink, "v")] == [[70, 20, 90, 100], [10, 10, 30, 190]]
    assert [l["box"] for l in ja.ink_lines(ink.T, "h")] == [[10, 10, 190, 30], [20, 70, 100, 90]]


def test_blocks_that_cannot_be_parted_are_read_from_their_side():
    """They overlap both ways: columns from the right, rows from the top."""
    left, right = [line("左", (0, 0, 60, 60))], [line("右", (40, 30, 100, 90))]
    assert ja.reading_order([left, right], "v") == [right, left]
    assert ja.reading_order([right, left], "h") == [left, right]
