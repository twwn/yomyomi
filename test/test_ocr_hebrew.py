"""Hebrew text recognition without its model: numbers, columns, spacing, and which reader reads a line."""

import sys
import types

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")
from yomi import ocr_hebrew as ocr


@pytest.mark.parametrize(
    "said, tidy", [(",8:30", "8:30,"), ("19: 00", "19:00"), ("17:000", "17:00"), ("-32.", "32."), ("3.5", "3.5")]
)
def test_tidy_numbers(said, tidy):
    assert ocr.tidy_number(said) == tidy


@pytest.mark.parametrize(
    "old, new, best",
    [
        ("8: 17: 17: 00.", "8:30-17:00", "8:30-17:00."),
        ("10: 4", "4:10", "4:10"),  # read in the wrong direction
        ("5", "17", "5"),
        ("31", "3", "31"),
        ("3.", "0.3", "3."),
        ("03-12345", "03-1234567", "03-1234567"),
        ("-15: 0", "15:00", "-15:00"),
    ],
)
def test_the_second_reading_of_a_number(old, new, best):
    assert ocr.better(old, new) == best


def group(letters="", said=""):
    return ocr.Group(bool(said), 0, 0, letters, said)


def test_numbers_find_their_place_by_the_letters_around_them():
    groups = [group("פתוח"), group(said="8:30-17:00"), group("יוםא")]
    assert ocr.placed(groups, "פתוח 8: 17: 00 יום א") == {4: "8:30-17:00"}
    assert ocr.placed([group("פתוח"), group(said="8::"), group("יום")], "פתוח 8 יום") == {}  # no number
    assert ocr.placed(groups, "פתזח 8: 17: 00 יום א") == {4: "8:30-17:00"}  # a letter misread


def test_numbers_are_put_back_into_the_line(monkeypatch):
    monkeypatch.setattr(ocr, "in_groups", lambda _: [group("פתוח"), group(said="8:30-17:00"), group("יוםא")])
    assert ocr.numbers_again(None, "פתוח 8: 17: 17: 00. יום א") == "פתוח 8:30-17:00. יום א"


def box(x1, x2, text="מילים ארוכות מאוד", y=0):
    return {"bbox": (x1, y, x2, y + 20), "text": text}


def columns(right, left):
    return [[box(400, 700, a, y=30 * i), box(0, 300, b, y=30 * i)] for i, (a, b) in enumerate(zip(right, left))]


def test_columns_of_running_text_are_read_one_after_the_other():
    text = ["שורה ראשונה של הטור", "שורה שנייה של הטור", "שורה שלישית של הטור"]
    blocks = ocr.he_blocks(columns(text, text))
    assert [table for _, table in blocks] == [False, False]
    assert [row[0]["bbox"][0] for row in blocks[0][0]] == [400] * 3  # the right one first


def test_a_menu_stays_in_rows():
    rows = columns(["חומוס:", "פלאפל:", "סלט:"], ["32", "28", "24"])
    ((block, table),) = ocr.he_blocks(rows)
    assert table and block == rows


def test_boxes_grow_up_to_their_neighbours():
    alone, left, right = ocr.with_margin([(100, 100, 200, 120), (100, 200, 200, 220), (204, 200, 300, 220)], 400, 310)
    assert alone == (90, 99, 210, 122)
    assert left[2] == 203 and right[0] == 201 and right[2] == 309


@pytest.mark.parametrize(
    "wrong, right",
    [
        ("כיתה א '", "כיתה א'"),
        ("א ' - ה '", "א'-ה'"),
        ("ב -24 במאי", "ב-24 במאי"),
        ("של -24", "של -24"),
        ("רח 'הרצל", "רח' הרצל"),
        ("₪ 32", "32 ₪"),
        ("₪ 32 ₪ 45", "32 ₪ 45 ₪"),
        ("32 ₪", "32 ₪"),
        ("בשעה 8: 30", "בשעה 8:30"),
        ("% 20", "20%"),
        ("2407 *", "*2407"),
        (".45 שקלים", "45. שקלים"),
        ("בין , 8:30-17:00, טלפון", "בין 8:30-17:00, טלפון"),  # the comma named twice
        ("היו שם , 5 ילדים, וכלב", "היו שם , 5 ילדים, וכלב"),  # that of the word before
    ],
)
def test_spacing(monkeypatch, wrong, right):
    post = types.SimpleNamespace(
        cluster_rows=lambda boxes: [[b] for b in boxes],
        fix_geresh_yod_text=lambda text: text,
        order_row=lambda row, _: row,
        row_directions=lambda block: ["rtl"] * len(block),
    )
    monkeypatch.setitem(sys.modules, "paddleocr_hebrew", types.SimpleNamespace())
    monkeypatch.setitem(sys.modules, "paddleocr_hebrew.heb_postprocess", post)
    monkeypatch.setattr(ocr, "numbers_again", lambda _, text: text)
    reader = types.SimpleNamespace(read_array=lambda _: {"words": [{"bbox": (0, 0, 300, 20), "text": wrong}]})
    monkeypatch.setattr(ocr, "hebrew_ocr", lambda: reader)
    assert ocr.he_text(np.zeros((20, 300, 3), np.uint8)) == right


@pytest.fixture
def reader(monkeypatch):
    """The reader that hebrew_ocr() makes of paddleocr-hebrew's, with these answers of its two models."""
    said = {"quick": {}, "slow": {}, "long": []}

    class PlanECascade:
        split_long = 40

        def rec_crops(self, crops, _mode):
            return [self._ctc_text(crop) for crop in crops]

        def _tensor(self, crop):
            return crop

        def _ctc_text(self, crop):
            return said["quick"][crop.shape[1]]

        def _nrtr_infer(self, crop):
            return said["slow"][crop.shape[1]]

        def _nrtr_read(self, crop, tensor, quick, level=0):
            said["long"].append((self.split_long, level))
            return quick

    pipeline = types.SimpleNamespace(detect_words=None, PlanECascade=PlanECascade)
    package = types.SimpleNamespace(
        pipeline=pipeline, HebrewOCR=types.SimpleNamespace(line=lambda *_, **__: pipeline.PlanECascade())
    )
    plan = types.SimpleNamespace(
        PlanECascade=PlanECascade,
        split_column=lambda crop: crop.shape[1] // 2 + 10,
        join_halves=lambda left, right: f"{right} {left}",
    )
    monkeypatch.setitem(sys.modules, "paddleocr_hebrew", package)
    monkeypatch.setitem(sys.modules, "paddleocr_hebrew.plan_e_rec", plan)
    monkeypatch.setattr(ocr, "snapshot", lambda _: "")
    return ocr.hebrew_ocr.__wrapped__(), said


def line(width):
    return np.zeros((20, width, 3), np.uint8)


def test_the_slow_model_decides_unless_it_leaves_out_a_word(reader):
    read, said = reader
    said["quick"] = {100: "שללום", 200: "שלום לכם ילדים", 110: "שלום", 90: "לכם ילדים", 300: "חדר 12", 50: "אב"}
    said["slow"] = {100: "שלום", 200: "שלום", 110: "שלום", 90: "לכם ילדים", 50: ""}
    assert read.rec_crops([line(100), line(300), line(50)]) == ["שלום", "חדר 12", "אב"]
    assert read.rec_crops([line(200)]) == ["לכם ילדים שלום"]  # in halves


def test_lines_with_many_digits_are_cut_shorter(reader):
    read, said = reader
    read._nrtr_read(line(100), None, "03-1234567")
    read._nrtr_read(line(100), None, "חדר 12")
    assert said["long"] == [(20, 0), (40, 0)] and read.split_long == 40  # and only for that line
