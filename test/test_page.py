"""page.html and strip.html in WebKit, as the windows load them: what they show of the messages that they get, and what
they send for keys and clicks. The page is alone here: no window of yomyomi, no worker."""

import json
import subprocess
import sys

import pytest
from conftest import SHARE
from screen import needed, until
from yomi.desktop import for_page
from yomi.languages import KNOWN, Language

needed()

LOOKUP = {
    "ja": {"click": "GoldenDict", "shift": "Jisho", "kanji": "Kanji pages"},
    "he": {"click": "GoldenDict", "ctrl": "Pealim"},
}
# Each line is a page to load, or JavaScript: the answer is its value, what the page has sent since, and what went wrong
STAGE = """
import json, sys
sys.path.insert(0, sys.argv[1])
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk
from yomi.webpage import Page

sent = []


def take(_, result):
    sent.append(json.loads(result.get_js_value().to_string()))


def ask(source=sys.stdin, _=None):
    line = source.readline()
    if not line:
        Gtk.main_quit()
    elif "html" in (d := json.loads(line)):
        page.html = d["html"]
        page.load()
        GLib.timeout_add(1, loaded)
    else:
        page.view.evaluate_javascript(d["code"], -1, None, None, None, answer)
    return False


def loaded():
    if page.loaded:
        tell(value=None)
    return not page.loaded


def answer(view, result):
    try:
        tell(value=json.loads(view.evaluate_javascript_finish(result).to_json(0) or "null"))
    except GLib.Error as e:
        tell(error=e.message)


def tell(**found):
    print(json.dumps(found | {"sent": sent}), flush=True)
    sent.clear()
    GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, ask)


GLib.set_prgname("yomyomi")
page = Page("", take)
window = Gtk.Window(default_width=int(sys.argv[2]), default_height=900)
window.add(page.view)
window.show_all()
GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, ask)
Gtk.main()
"""
HELP = """<script>
const wrong = [];
addEventListener("error", e => wrong.push(e.message));
const press = (key, more = {}) => document.activeElement.dispatchEvent(
  new KeyboardEvent("keydown", {key, bubbles: true, cancelable: true, ...more}));
const click = (e, more = {}) => e.dispatchEvent(new MouseEvent("click", {bubbles: true, ...more}));
const all = s => [...document.querySelectorAll(s)];
const texts = s => all(s).filter(e => e.offsetParent).map(e => e.innerText);  // what can be seen
const plain = s => s.replace(/\\u200c/g, "");
const marks = p => [...p.children].map(e => e.className);
</script>"""


class Stage:
    """A window with a page. Called with JavaScript, it gives its value."""

    def __init__(self, screen, width):
        program = screen.folder / "stage.py"
        program.write_text(STAGE, encoding="utf-8")
        with open(screen.folder / "programs.log", "ab") as log:
            self.process = subprocess.Popen(
                [sys.executable, program, SHARE, str(width)],
                env=screen.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8",
            )  # fmt: skip
        screen.started.append(self.process)

    def load(self, html):
        self.ask(html=html)
        self.sent = []

    def ask(self, **what):
        self.process.stdin.write(json.dumps(what) + "\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def __call__(self, code):
        answer = self.ask(code=code)
        self.sent += answer["sent"]
        assert "error" not in answer, answer["error"]
        return answer["value"]

    def get(self, event, **data):
        self(f"receive({json.dumps({'event': event, **data})})")

    def posted(self, *ops):
        """What it has sent since the last time, of these kinds; else all but the size it wants to have."""
        self("0")
        found, self.sent = [d for d in self.sent if (d["op"] in ops if ops else d["op"] != "fit")], []
        return found

    def close(self):
        self.process.stdin.close()
        self.process.stdout.close()
        self.process.wait(10)


def filled(name, languages=("ja", "he")):
    html = (SHARE / name).read_text(encoding="utf-8")
    values = {"@LOOKUP@": json.dumps(LOOKUP), "@LANGUAGES@": json.dumps(for_page(languages)), "@FONT@": "Noto Sans"}
    for sign, value in values.items():
        html = html.replace(sign, value)
    return html


@pytest.fixture(scope="module")
def stages(screen):
    """{width: its window}. They stay for all tests, which load their page anew."""
    found = {}
    yield found
    for stage in found.values():
        stage.close()


@pytest.fixture
def stage(screen, stages):
    """Loads a page. Nothing may have gone wrong in it at the end of the test."""
    used = []

    def start(html, width=920):
        if width not in stages:
            stages[width] = Stage(screen, width)
        stages[width].load(html.replace("</header>", "</header>" + HELP))
        used.append(stages[width])
        return stages[width]

    yield start
    for page in used:
        assert page("wrong") == []


START = {
    "message": "Analysing …", "image": None, "left": False, "text": "", "lang": None, "updates": 0,
    "voice": "female", "translation": "shown", "size": 1, "models": {},
}  # fmt: skip


@pytest.fixture
def page(stage):
    return stage(filled("page.html"))


def word(n, s, lemma, gloss=(), **more):
    return {"n": n, "s": s, "lemma": lemma, "lookup": lemma.split(" ")[0], "say": s, "pos": "", "form": [], "minor": False,
            "gloss": list(gloss), **more}  # fmt: skip


def spoken(morae, *accents):
    return {"morae": list(morae), "accents": list(accents), "accent": accents[0]}


CHOPSTICKS = [
    word(1, "箸", "箸 【はし】", ["chopsticks"], ruby=[["箸", "はし"]], pos="noun", say="はし", pitch=spoken("はし", 1)),
    word(2, "で", "で", ["at", "with"], minor=True, short="by means of"),
    word(3, "魚", "魚 【さかな】", ["fish"], ruby=[["魚", "さかな"]], pos="noun", pitch=spoken("さかな", 0)),
    word(4, "を", "を", ["marks the object; also a way"], minor=True),
    word(5, "食べた", "食べる 【たべる】", ["to eat", "to live on"], ruby=[["食", "た"], ["べた", ""]], pos="verb",
         form=["past"], pitch=spoken("たべる", 2, 0, 1, 3)),
    {"s": "。"},
]  # fmt: skip
LONG = [
    word(6, "長い", "長い 【ながい】", ["long"]),
    word(7, "で", "で", ["at"], minor=True, short="by means of"),
    {"s": "。"},
]
KANJI = {
    "箸": {"meanings": "chopsticks", "ons": "チョ", "kuns": "はし"},
    "食": {"meanings": "eat (food)", "ons": "ショク ジキ ジ", "kuns": "く.う た.べる -は.む", "source": "Book 1"},
}
JAPANESE = {
    "lang": "ja", "text": "箸で魚を食べた。長いで。", "kanji": KANJI, "alone": False, "llm": True,
    "sentences": [{"text": "箸で魚を食べた。", "tokens": CHOPSTICKS}, {"text": "長いで。", "tokens": LONG}],
}  # fmt: skip
GIRL = [
    word(1, "הילדה", "יַלְדָּה", show="הַיַּלְדָּה", roman="hayaldá", prefix=[["ה", "the"]], form=["noun, feminine singular"]),
    {"s": " "},
    word(2, "ולכשתגידי", "הִגִּיד", show="וְלִכְשֶׁתַּגִּידִי", prefix=[["ו", "and"], ["לכש", "when"]], root="נ־ג־ד",
         form=["hif'il future, 2nd person"], idiom="speak up"),
    {"s": " "},
    word(3, "תפוח", "תַּפּוּחַ", show="תַּפּוּחַ", ipa="tapˈuaχ", form=["noun, masculine singular"], root="ת־פ־ח"),
    {"s": " "},
    word(4, "דנה", "דָּנָה", show="דָּנָה", form=["name"]),
    {"s": "?"},
]  # fmt: skip
HEBREW = {
    "lang": "he", "text": "הילדה ולכשתגידי תפוח דנה?", "kanji": {}, "alone": False, "llm": True,
    "sentences": [{"text": "הילדה ולכשתגידי תפוח דנה?", "tokens": GIRL}],
}  # fmt: skip


def one_word(analysis, token):
    return analysis | {"text": token["s"], "alone": True, "sentences": [{"text": token["s"], "tokens": [token]}]}


# --- the beginning ---
def test_what_a_new_text_shows(page):
    page.get("start", **START | {"text": "猫 が いる", "lang": "ja"})
    assert page("[lang, text, $('#text').dir, $('#text').lang]") == ["ja", "猫 が いる", "ltr", "ja"]
    assert page("texts('header button')") == ["Speak", "Female voice", "Edit", "Copy", "Read as Hebrew"]
    assert page("$('#status').textContent") == "Analysing …"
    page.get(
        "start",
        **START
        | {"text": "חתול", "lang": "he", "voice": "male", "updates": 3, "models": {"he": "DictaLM"}, "left": True},
    )
    assert page("[lang, $('#text').dir, $('#text').className, $('main').className]") == ["he", "rtl", "he", "left"]
    buttons = ["Speak", "Male voice", "Edit", "Copy", "Read as Japanese", "DictaLM", "Updates (3)"]
    assert page("texts('header button')") == buttons
    page.get("start", **START | {"text": "חתול", "lang": "ja"})  # as the user says
    assert page("[lang, $('main').className]") == ["ja", ""]


def test_a_picture(page):
    pixel = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    page.get("start", **START | {"image": pixel, "message": "Reading …", "left": True})
    assert page("[$('#shot').hidden, $('#dir').hidden, lang]") == [False, True, "ja"]
    until(lambda: page("$('#shot').naturalWidth") == 1)
    page.get("text", lang="he", text="חתול", left=False)
    assert page("[$('#dir').hidden, $('main').className, texts('#text')[0], $('#status').textContent]") == [
        True, "", "חתול", "Analysing …",
    ]  # fmt: skip
    page.get("start", **START | {"text": "猫", "lang": "ja"})
    assert page("$('#shot').hidden")


def test_a_language_without_anything_of_its_own(stage, monkeypatch):
    """What docs/development.md says that a token needs is enough."""
    monkeypatch.setitem(KNOWN, "xx", Language(name="Newish", codes=("xxn",), letters="\u10a0-\u10c5"))
    monkeypatch.setitem(LOOKUP, "xx", {"click": "Dictionary"})
    page = stage(filled("page.html", ["ja", "he", "xx"]))
    page.get("start", **START | {"text": "שלום", "lang": "he"})
    assert page("$('#lang').textContent") == "Read as Newish"
    page.get("start", **START | {"text": "ႠႡႢ.", "lang": "xx"})
    assert page("[$('#lang').textContent, $('#text').dir, $('#model').hidden]") == ["Read as Japanese", "ltr", True]
    tokens = [word(1, "ႠႡႢ", "ႠႡ"), {"s": " "}, word(2, "ႣႤ", "ႣႤ", minor=True), {"s": "."}]
    text = {"lang": "xx", "text": "ႠႡႢ ႣႤ.", "sentences": [{"text": "ႠႡႢ ႣႤ.", "tokens": tokens}], "kanji": {}}
    page.get("analysis", **text, alone=False, llm=True)
    says(page, "TRANSLATION\nHello\nWORDS\n1. hello\n")
    assert page("[$('#translation').textContent, $('#words .gloss').textContent]") == ["Hello", "hello"]
    page("press('l')")
    assert page.posted("other") == [{"op": "other", "lang": "ja", "text": "ႠႡႢ ႣႤ.", "edited": False}]


def test_with_one_language_there_is_no_other(stage):
    page = stage(filled("page.html", ["he"]))
    page.get("start", **START | {"text": "123", "lang": "he"})
    assert page("[lang, $('#lang').hidden]") == ["he", True]
    page("press('l')")
    assert page.posted() == []


@pytest.mark.parametrize(
    "found, fixed, says, then",
    [
        ("v", None, "Vertical (auto)", "h"),
        ("h", None, "Horizontal (auto)", "v"),
        (None, None, None, None),  # nothing was detected, nothing was chosen
        ("v", "v", "Vertical", None),
        ("v", "h", "Horizontal (looks vertical)", "v"),
        (None, "h", "Horizontal", None),
    ],
)
def test_the_direction_of_japanese(page, found, fixed, says, then):
    page.get("start", **START | {"image": "AAAA"})
    page.get("text", lang="ja", text="猫", left=True, direction=found, fixed=fixed)
    assert page("texts('#dir')") == ([says] if says else [])
    assert page("$('#dir').className") == ("fixed" if fixed else "")
    page("press('d')")
    assert page.posted() == ([{"op": "direction", "value": then}] if says else [])
    assert page("$('#status').textContent") == ("Reading …" if says else "Analysing …")


# --- the words ---
def test_japanese_words(page):
    page.get("start", **START | {"text": JAPANESE["text"], "lang": "ja"})
    page.get("analysis", **JAPANESE)
    assert page("$('#status').textContent") == "Asking the language model …"
    assert page("all('#text p').map(p => p.textContent)") == ["箸で魚を食べた。", "長いで。"]
    assert page("all('#text rt').map(e => [e.parentNode.firstChild.textContent, e.dataset.kana])") == [
        ["箸", "はし"], ["魚", "さかな"], ["食", "た"],
    ]  # fmt: skip
    # a line does not begin with a particle
    assert page("all('#text wbr').map(e => e.nextSibling.dataset.n)") == ["1", "3", "5", "6"]
    assert page("$('#text .w').title") == "chopsticks · click: GoldenDict · Shift: Jisho"
    rows = page(
        "[...$('#words table').rows].map(r => [...r.cells].map(c => c.innerText.split('\\n').filter(x => x.trim())))"
    )
    assert rows == [
        [["箸【はし】 noun"], ["chopsticks", "チョ"]],  # the word says already what the kanji means
        [["魚【さかな】 noun"], ["fish"]],
        [
            ["食べた", "食べる【たべる】or たべる, たべる verb", "past"],
            ["to eat", "to live on", "食", "eat (food)\u2002ショク、ジキ、く(う)、は(む)", "Book 1"],
        ],
        [["長い【ながい】"], ["long"]],
        [["でby means of" + "を" + "marks the object, also a way"]],  # each once, though で is there twice
    ]
    assert page("$('main').classList.contains('entry')") is False


def test_the_pitch_of_japanese_words(page):
    page.get("analysis", **JAPANESE)
    assert page("all('.pitch').map(marks)") == [
        ["high fall", ""], ["", "high", "high"], ["", "high fall", ""], ["", "high", "high"], ["high fall", "", ""],
    ]  # fmt: skip
    assert page("all('.pitch').map(e => e.title).slice(0, 2)") == [
        "pitch falls after mora 1 [1]",
        "pitch does not fall [0]",
    ]


def test_hebrew_words(page):
    page.get("start", **START | {"text": HEBREW["text"], "lang": "he"})
    page.get("analysis", **HEBREW)
    assert page("texts('#text .w').map(plain)") == ["הַיַּלְדָּה", "וְלִכְשֶׁתַּגִּידִי", "תַּפּוּחַ", "דָּנָה"]
    assert page("texts('#text .pre')") == ["הַ\u200c", "וְלִכְשֶׁ\u200c"]
    assert page("all('#text .play').length") == 0  # of a single sentence the button above speaks all
    rows = page("[...$('#words table').rows].map(r => [...r.cells].map(c => plain(c.textContent)))")
    assert rows == [
        ["הַיַּלְדָּה hayaldáיַלְדָּה", "\u00a0noun, feminine singular"],
        ["וְלִכְשֶׁתַּגִּידִיהִגִּידנ־ג־ד", "\u00a0ו and + לכש whenhif'il future, 2nd person"],
        ["תַּפּוּחַת־פ־ח", "\u00a0noun, masculine singular"],  # is its own dictionary form
        ["דָּנָה", "\u00a0name"],
    ]
    assert page("all('#words .lemma').map(e => e.className)") == [
        "lemma he feminine", "lemma he ", "lemma he masculine", "lemma he ",
    ]  # fmt: skip
    assert page("all('.form .feminine, .form .masculine').map(e => e.textContent)") == ["feminine", "masculine"]


def test_a_root_that_the_dictionary_form_shows(page):
    page.get("analysis", **one_word(HEBREW, word(1, "אכלה", "אָכַל", show="אָכְלָה", root="א־כ־ל")))
    assert page("[$('#words .lemma').textContent, all('.root').length]") == ["אָכַל", 0]


def test_prefixes_that_are_not_in_the_word_get_no_colour(page):
    token = word(1, "בבית", "בַּיִת", show="בַּבַּיִת", prefix=[["ב", "in"], ["(ה)", "the"]])
    other = word(2, "לאן", "לְאָן", show="לְאָן", prefix=[["ב", "in"]])
    page.get("analysis", **HEBREW | {"sentences": [{"text": "", "tokens": [token, other]}]})
    assert page("all('#text .w').map(e => [...e.querySelectorAll('.pre')].map(p => p.textContent))") == [
        ["בַּ\u200c"],
        [],
    ]
    assert page("texts('.notes bdi')") == ["ב", "(ה)"]


@pytest.mark.parametrize("analysis, token", [(JAPANESE, CHOPSTICKS[0]), (HEBREW, GIRL[2]), (JAPANESE, CHOPSTICKS[1])])
def test_one_word_alone_is_an_entry(page, analysis, token):
    page.get("start", **START | {"text": token["s"], "lang": analysis["lang"]})
    page.get("analysis", **one_word(analysis, token) | {"llm": False})
    assert page("[$('#text').hidden, $('main').className, $('#translation').hidden, $('#show').hidden]") == [
        True, "entry", True, True,
    ]  # fmt: skip
    assert page("$('#words table').rows.length") == 1 and page("$('#status').textContent") == ""
    height = until(lambda: page.posted("fit"))[-1]["height"]  # a small window is enough
    assert 60 < height < 400
    page.get("analysis", **analysis)
    assert until(lambda: page.posted("fit"))[-1]["height"] == 0  # a text gets the full one


# --- clicks and the mouse ---
def test_a_click_looks_the_word_up(page):
    page.get("analysis", **JAPANESE)
    page.posted()
    for code, asks in [
        ("click($('#text .w[data-n=\"5\"]'))", ("食べる", "click")),
        ("click($('#text .w'), {shiftKey: true})", ("箸", "shift")),
        ("click($('#text .w'), {ctrlKey: true})", ("箸", "click")),  # nothing is set for Ctrl
        ("click($('#words .lemma'))", ("箸", "click")),
        ("click($('.kanji.self'))", ("箸", "kanji")),
        ("click(all('.kanji b')[0])", ("食", "kanji")),
        ("click($('.few b'), {shiftKey: true})", ("で", "shift")),
        ("$('#text .w').focus(); press('Enter')", ("箸", "click")),
    ]:
        page(code)
        assert page.posted() == [{"op": "lookup", "word": asks[0], "lang": "ja", "key": asks[1]}], code
        assert page("$('#status').textContent") == f"{asks[0]} in {LOOKUP['ja'][asks[1]]}"
    page.get("analysis", **HEBREW)
    page.posted()
    page("click($('#words .lemma.masculine'), {ctrlKey: true})")
    assert page.posted() == [{"op": "lookup", "word": "תַּפּוּחַ", "lang": "he", "key": "ctrl"}]


def test_the_mouse_shows_which_row_a_word_has(page):
    page.get("analysis", **JAPANESE)
    on = "all('.on').map(e => [e.tagName, e.dataset.n])"
    for event, there in ("mouseenter", True), ("mouseleave", False), ("focusin", True), ("focusout", False):
        page(f"$('#text .w[data-n=\"3\"]').dispatchEvent(new Event('{event}'))")
        assert page(on) == ([["SPAN", "3"], ["TR", "3"]] if there else []), event
    page("$('tr[data-n=\"5\"]').dispatchEvent(new Event('mouseenter'))")
    assert page(on) == [["SPAN", "5"], ["TR", "5"]]


# --- voices ---
def test_speaking(page):
    page.get("start", **START | {"text": JAPANESE["text"], "lang": "ja"})
    page.get("analysis", **JAPANESE)
    page.posted()
    page("press(' ')")
    whole = {"op": "speak", "lang": "ja", "text": JAPANESE["text"]}
    assert page.posted() == [whole] and page("$('#speak').textContent") == "Stop"
    page.get("speech", state="playing")
    page.get("voice", voice="male")  # goes on with the other voice
    assert page.posted() == [whole] and page("$('#voice').textContent") == "Male voice"
    page("click($('#speak'))")
    assert page.posted() == [{"op": "hush"}] and page("$('#speak').textContent") == "Speak"
    page.get("speech", state="playing")  # comes late
    page.get("voice", voice="female")
    assert page.posted() == [] and page("$('#speak').textContent") == "Speak"
    page("click(all('#text .play')[1])")
    assert page.posted() == [{"op": "speak", "lang": "ja", "text": "長いで。"}]
    page.get("speech", state="done")
    assert page("$('#speak').textContent") == "Speak"
    page("click($('#words .play'))")
    assert page.posted() == [{"op": "speak", "lang": "ja", "text": "はし", "accent": 1, "written": "箸"}]
    page.get("speech", state="error", message="No sound")
    assert page("[$('#speak').textContent, $('#status').textContent, $('#status').className]") == [
        "Speak",
        "No sound",
        "error",
    ]


# --- keys ---
def test_the_keys(page):
    page.get("start", **START | {"text": HEBREW["text"], "lang": "he", "models": {"he": "Gemma"}})
    page.get("analysis", **HEBREW)
    page.posted()
    for key, sends in {
        "v": {"op": "voice"},
        "c": {"op": "copy", "text": HEBREW["text"]},
        "m": {"op": "model", "lang": "he", "again": True},
        "t": {"op": "translation", "value": "hidden"},
        "q": {"op": "close"},
        "Escape": {"op": "close"},
        "l": {"op": "other", "lang": "ja", "text": HEBREW["text"], "edited": False},
        "x": None,
        "d": None,  # there is no picture
    }.items():
        page(f"press('{key}', {{ctrlKey: true}}); press('{key}', {{altKey: true}}); press('{key}', {{metaKey: true}})")
        assert page.posted() == ([sends] * 3 if key == "Escape" else []), key
        page(f"press('{key}')")
        assert page.posted() == ([sends] if sends else []), key


def test_the_space_bar_presses_what_tab_has_reached(page, screen):
    page.get("start", **START | {"text": JAPANESE["text"], "lang": "ja"})
    page.get("analysis", **JAPANESE)
    until(lambda: "true" in screen.say("swaymsg", f"[pid={page.process.pid}] focus"))
    page.posted()
    stops = page("all('button, [tabindex]').filter(e => e.offsetParent).map(e => e.id || e.className)")
    with screen.keyboard(*["-k", "Tab"] * (stops.index("play") + 1), " "):
        until(lambda: page("$('#speak').textContent") == "Stop")
    assert page.posted() == [{"op": "speak", "lang": "ja", "text": "箸で魚を食べた。"}]
    page("document.activeElement.blur(); setPlaying(false)")
    with screen.keyboard(*["-k", "Tab"] * (stops.index("copy") + 1), " "):
        assert until(page.posted) == [{"op": "copy", "text": JAPANESE["text"]}]
    page.get("start", **START | {"text": "猫", "lang": "ja"})  # nothing of the text before keeps the focus
    assert page("document.activeElement.tagName") == "BODY"


def test_the_size_of_the_text(page):
    page.get("start", **START | {"size": 1.6})
    zoom = "$('#content').style.zoom"
    assert page(zoom) == "1.6"
    for key, size in [("G", 1.8), ("G", 1.8), ("F", 1.6), ("F", 1.4), *[("F", None)] * 9, ("F", 0.7)]:
        page(f"press('{key}')")
        if size:
            assert page(zoom) == str(size) and page.posted("size")[-1] == {"op": "size", "value": size}
    page.get("start", **START | {"size": 3})  # not one of them
    assert page(zoom) == "1"


def test_editing_the_text(page):
    page.get("start", **START | {"text": HEBREW["text"], "lang": "he"})
    page.get("analysis", **HEBREW)
    page.posted()
    page("press('e')")
    assert page("[$('#editor').hidden, $('textarea').value, $('textarea').className]") == [False, HEBREW["text"], "he"]
    assert page("document.activeElement.tagName") == "TEXTAREA"
    page(
        "press('t'); press('v'); press('Enter'); press('Escape')"
    )  # letters of the text, and Escape closes the editor alone
    assert page("$('#editor').hidden") and page.posted() == []
    page("press('e'); $('textarea').value = '  '; press('Enter', {ctrlKey: true})")
    assert page.posted() == [] and not page("$('#editor').hidden")
    page("$('textarea').value = ' חתול '; press('Enter', {ctrlKey: true})")
    assert page.posted() == [{"op": "analyze", "text": "חתול"}]
    assert page("[$('#editor').hidden, $('#words').hidden, $('#status').textContent]") == [True, True, "Analysing …"]
    page("document.activeElement.blur(); press('l')")
    assert page.posted() == [{"op": "other", "lang": "ja", "text": "חתול", "edited": True}]
    page.get("text", lang="ja", text="猫", left=False)  # read again from the picture
    page("press('l')")
    assert page.posted()[0]["edited"] is False


def test_an_editor_that_is_open_survives_an_answer(page):
    page.get("start", **START | {"text": HEBREW["text"], "lang": "he"})
    page("press('e')")
    page.get("analysis", **HEBREW)
    assert not page("$('#editor').hidden")
    page.get("start", **START | {"text": "猫", "lang": "ja"})
    assert page("$('#editor').hidden")


def test_the_button_for_updates(page):
    page.get("start", **START | {"updates": 2})
    page("click($('#updates'))")
    assert page.posted() == [{"op": "updates"}] and page("$('#updates').hidden")


# --- what the language model says ---
def says(page, *pieces, model="Gemma"):
    page.get("llm", state="loading", model=model)
    for piece in pieces:
        page.get("llm", state="text", model=model, delta=piece)


def test_the_answer_comes_in_pieces(page):
    page.get("start", **START | {"text": HEBREW["text"], "lang": "he", "models": {"he": "Gemma"}})
    page.get("analysis", **HEBREW)
    says(page)
    assert page("$('#status').textContent") == "Loading Gemma …"
    page.get("llm", state="thinking", model="Gemma")
    assert page("$('#status').textContent") == "Thinking …"
    page.get("llm", state="text", model="Gemma", delta="**TRANSLATION**\nThe girl\nand Dana?\nWOR")
    assert (
        page("$('#translation').textContent") == "The girl\nand Dana?"
        and page("$('#status').textContent") == "Writing …"
    )
    page.get("llm", state="text", model="Gemma", delta="DS\n1. The girl.\n2. ?\n3. תפוח\n")
    assert page("all('#words .gloss').map(e => e.textContent)") == ["the girl", "speak up", "\u00a0", "\u00a0"]
    page.get(
        "llm",
        state="text",
        model="Gemma",
        delta="3. תפוח = Apple\n4. ?\nGRAMMAR\n- SHORT | תגידי | for הגידי: a request",
    )
    assert page("$('#grammar').hidden")  # the line may go on
    page.get("llm", state="done", model="Gemma")
    assert page("all('#words .gloss').map(e => e.textContent)") == ["the girl", "speak up", "apple", "?"]
    assert page("all('tr.unknown').map(e => e.dataset.n)") == ["4"]
    assert page("$('#text .w').title") == "the girl · click: GoldenDict · Ctrl: Pealim"
    assert page("texts('#grammar li')") == ["תגידי: for הגידי: a request"]
    assert page("all('#grammar bdi').map(e => e.textContent)") == ["תגידי", "הגידי"]
    assert page("$('#status').textContent") == ""


def test_the_last_words_of_the_other_model_are_left_out(page):
    page.get("start", **START | {"text": HEBREW["text"], "lang": "he", "models": {"he": "Gemma"}})
    page("press('m')")
    assert page.posted() == [{"op": "model", "lang": "he", "again": False}]  # it has explained nothing yet
    page.get("analysis", **HEBREW)
    says(page, "TRANSLATION\nOne\nWORDS\n1. girl\nGRAMMAR\nUSE | תגידי | a request\n")
    status = page("$('#status').textContent")
    page.get("models", models={"he": "Gemma"}, again=False)
    assert page("$('#status').textContent") == status  # nothing is asked again
    page.get("models", models={"he": "DictaLM"}, again=True)
    assert page("[$('#model').textContent, $('#status').textContent]") == ["DictaLM", "Asking the language model …"]
    page.get("llm", state="loading", model="DictaLM")
    assert page("[$('#translation').textContent, $('#words .gloss').textContent, $('#grammar').hidden]") == [
        "",
        "\u00a0",
        True,
    ]
    page.get("llm", state="text", model="Gemma", delta="Two")
    page.get("llm", state="text", model="DictaLM", delta="TRANSLATION\nThree")
    assert page("$('#translation').textContent") == "Three"
    page.get("llm", state="error", model="DictaLM", message="No answer")
    assert page("[$('#status').textContent, $('#status').className]") == ["No answer", "error"]


def test_another_answer_and_back(page):
    shown = "[$('#translation').textContent, $('#status').textContent]"
    page.get("start", **START | {"text": JAPANESE["text"], "lang": "ja"})
    page("press('r')")
    assert page.posted() == [] and page("$('#retry').hidden")  # nothing to ask about yet
    page.get("analysis", **JAPANESE)
    page.posted()
    page("press('r')")
    assert page.posted() == [] and not page("$('#retry').hidden")  # the first one is still being written
    says(page, "TRANSLATION\nOne")
    page.get("llm", state="done", model="Gemma")
    page("press('R')")
    assert page(shown) == ["One", ""]
    page("press('r'); press('r')")
    assert page.posted() == [{"op": "explain", "earlier": "TRANSLATION\nOne"}]
    says(page, "TRANSLATION\nTwo")
    page.get("llm", state="done", model="Gemma")
    assert page(shown) == ["Two", "Answer 2. R: the one before"]
    page("press('R')")
    assert page(shown) == ["One", "Answer 1 of 2"]
    page("press('R')")
    assert page(shown) == ["Two", "Answer 2 of 2"]
    page("$('#retry').click()")
    assert page.posted() == [{"op": "explain", "earlier": "TRANSLATION\nTwo"}]
    says(page, "TRANSLATION\nOne")
    page.get("llm", state="done", model="Gemma")
    assert page(shown) == ["One", "The same answer again"]
    page("press('r')")
    says(page, "TRANSLATION\nThr")
    page.get("llm", state="error", model="Gemma", message="No answer")
    assert page(shown) == ["One", "No answer"]
    page.get("error", message="It ended", ended=True)
    page("press('r')")
    assert [d["op"] for d in page.posted()] == ["explain"]  # the one before the error only
    page.get("start", **START | {"text": JAPANESE["text"], "lang": "ja"})
    page.get("analysis", **JAPANESE)
    page("press('R')")
    assert page("$('#translation').textContent") == ""  # nothing of the text before


def test_which_sense_of_a_japanese_word_fits(page):
    page.get("analysis", **JAPANESE)
    says(page, "WORDS\n5. 2\n1. 1\n3. 0\n6. 9\n8. 1\n")
    classes = {n: page(f"$('tr[data-n=\"{n}\"] ol').className") for n in (1, 3, 5, 6)}
    assert classes == {1: "one", 3: "one none", 5: "picked", 6: "one"}  # a single sense needs no choice
    assert page("all('li.fits').map(e => e.textContent)") == ["chopsticks", "to live on"]


def test_the_words_may_be_counted_wrongly(page):
    page.get("analysis", **HEBREW)
    says(page, "WORDS\n1. הילדה = girl\n4. תפוח: apple\n5. דנה - Dana\n6. חתול = cat\n9. nothing\n")
    assert page("all('#words .gloss').map(e => e.textContent)") == ["girl", "\u00a0", "apple", "Dana"]


@pytest.mark.parametrize(
    "gloss, name, translation, becomes",
    [
        ("Began.", False, "", "began"),
        ("etc.", False, "", "etc."),
        ("Shabbat", False, "", "Shabbat"),
        ("Dana", True, "", "Dana"),
        ("The", True, "", "the"),  # no name begins with it
        ("Haifa", False, "I live in Haifa now", "Haifa"),
        ("House", False, "House by the sea", "house"),  # a sentence begins there
        ("I said", False, "", "I said"),
        ("USA", False, "", "USA"),
    ],
)
def test_meanings_look_like_those_in_a_dictionary(page, gloss, name, translation, becomes):
    assert page(f"tidy({json.dumps(gloss)}, {json.dumps(name)}, {json.dumps(translation)})") == becomes


@pytest.mark.parametrize(
    "line, shown",
    [
        ("- PHRASE | אין לי זמן | there is not to me", ["אין לי זמן: there is not to me"]),
        ("PHRASE | תפוח | a fruit", []),  # a single word has its row
        ("USE | תגידי לי | the future serves as a request", ["תגידי לי: the future serves as a request"]),
        ("USE | תגידי לי | the future", []),
        ("USE | תגידי לי | a request in the past tense", []),
        ("SHORT |食べとく | for 食べておく: eat beforehand", ["食べとく: for 食べておく: eat beforehand"]),
        ("SHORT | 食べる | for 食べる: eat", []),
        ("SHORT | 食べとく | eat beforehand", []),
        ("NONE", []),
    ],
)
def test_which_remarks_are_useful(page, line, shown):
    page.get("analysis", **HEBREW)
    assert page(f"remark({json.dumps(line)}, new Set())") == shown
    says(page, f"GRAMMAR\n{line}\n{line}\n{line}\n")
    page.get("llm", state="done", model="Gemma")
    assert page("texts('#grammar li')") == shown * 2  # two at most
    assert page("$('#grammar').hidden") == (not shown)


def test_a_word_that_means_something_else_here_may_be_a_phrase(page):
    page.get("analysis", **JAPANESE)
    says(page, "WORDS\n3. 0\nGRAMMAR\nPHRASE | 魚 | a nickname\n")
    page.get("llm", state="done", model="Gemma")
    assert page("texts('#grammar li')") == ["魚: a nickname"]


@pytest.mark.parametrize(
    "remark, pieces",
    [
        ("the word לא makes it", ["לא"]),
        ('"תשאלו: מה זה?" is a request', ["תשאלו: מה זה?"]),
        ("לא ... אלא: not this but that", ["לא ... אלא"]),
        ("ראש עיר, two words", ["ראש עיר"]),
        ("食べる means eat", ["食べる"]),
    ],
)
def test_hebrew_in_an_english_remark_stays_in_one_piece(page, remark, pieces):
    code = f"quoted({json.dumps(remark)})"
    assert page(f"{code}.filter(x => typeof x !== 'string').map(e => e.textContent)") == pieces
    assert page(f"{code}.map(x => x.textContent ?? x).join('')") == remark


def test_the_translation_can_wait(page):
    page.get("start", **START | {"text": HEBREW["text"], "lang": "he", "translation": "hidden"})
    page.get("analysis", **HEBREW)
    says(page, "TRANSLATION\nThe girl")
    seen = "[$('#translation').offsetParent !== null, $('#show').offsetParent !== null]"
    assert page(seen) == [False, True]
    page.posted()
    page("click($('#show'))")
    assert page(seen) == [True, False] and page.posted() == [{"op": "translation", "value": "shown"}]
    page("press('t')")
    assert page(seen) == [False, True] and page.posted() == [{"op": "translation", "value": "hidden"}]


def test_furigana_can_be_hidden(page):
    page.get("start", **START | {"text": JAPANESE["text"], "lang": "ja"})
    page.get("analysis", **JAPANESE)
    page.posted()
    seen = "all('#text rt').some(e => e.offsetParent !== null || e.getClientRects().length > 0)"
    assert page(seen)
    page("press('f')")
    assert not page(seen) and page.posted() == [{"op": "furigana", "value": "hidden"}]
    page.get("start", **START | {"text": JAPANESE["text"], "lang": "ja", "furigana": "hidden"})  # the next text
    page.get("analysis", **JAPANESE)
    assert not page(seen)
    page.posted()
    page("press('f')")
    assert page(seen) and page.posted() == [{"op": "furigana", "value": "shown"}]
    page.get("start", **START | {"text": HEBREW["text"], "lang": "he"})
    page.get("analysis", **HEBREW)
    page.posted()
    page("press('f')")
    assert page.posted() == []


@pytest.mark.parametrize("furigana", ["shown", "hidden"])
def test_what_the_mouse_marks_is_copied_without_furigana(page, screen, furigana):
    page.get("start", **START | {"text": JAPANESE["text"], "lang": "ja", "furigana": furigana})
    page.get("analysis", **JAPANESE)
    page.posted()
    written = [s["text"] for s in JAPANESE["sentences"]]
    page("press('c', {ctrlKey: true})")
    assert page.posted() == []
    until(lambda: "true" in screen.say("swaymsg", f"[pid={page.process.pid}] focus"))
    page("getSelection().selectAllChildren($('#text')); 0")
    with screen.keyboard("-M", "ctrl", "c"):
        (copied,) = until(page.posted)
        # again: only a window that has had some input may set it
        page("getSelection().removeAllRanges(); getSelection().selectAllChildren($('#text')); 0")
        marked = until(lambda: screen.say("wl-paste", "--primary", "--no-newline"))  # for the middle mouse button
    assert copied["op"] == "copy" and copied["text"].split() == marked.split() == written


ANKI = [" 箸[はし]で 魚[さかな]を 食[た]べた。", "長いで。"]


def test_the_text_with_furigana_for_anki(page):
    page.get("start", **START | {"text": "箸で魚を食べた。\n\n長いで。", "lang": "ja"})
    page.posted()
    page("press('C')")  # before it is analysed
    page.get("analysis", **JAPANESE | {"text": "箸で魚を食べた。\n\n長いで。"})
    page("press('C')")
    page("press('f'); press('C')")
    assert [c["text"] for c in page.posted("copy")] == ["箸で魚を食べた。\n\n長いで。", *["\n\n".join(ANKI)] * 2]
    page.get("start", **START | {"text": HEBREW["text"], "lang": "he"})
    page.get("analysis", **HEBREW)
    page("press('C')")
    assert page.posted("copy") == []


@pytest.mark.parametrize(
    "start, end, becomes",
    [
        (("rb0", 0), ("rb1", 1), " 箸[はし]で 魚[さかな]"),
        (("rb2", 0), ("rb2", 1), " 食[た]"),
        (("p0", 0), ("p1", 1), "\n".join([ANKI[0], "長い"])),
    ],
)
def test_what_is_marked_with_furigana_for_anki(page, start, end, becomes):
    page.get("start", **START | {"text": JAPANESE["text"], "lang": "ja"})
    page.get("analysis", **JAPANESE)
    page.posted()
    place = {f"rb{i}": f"all('#text ruby')[{i}].firstChild" for i in range(3)} | {
        f"p{i}": f"all('#text p')[{i}]" for i in range(2)
    }
    # of the second paragraph the first two nodes: a possible line break and 長い
    ends = [place[name] + f", {n + (name == 'p1')}" for name, n in (start, end)]
    page(
        f"(r => {{ r.setStart({ends[0]}); r.setEnd({ends[1]}); getSelection().addRange(r); }})(document.createRange())"
    )
    page("press('C')")
    assert [c["text"] for c in page.posted("copy")] == [becomes]


KANA = [
    word(1, "とても", "とても", ["very"], kanji="迚も", rare=True, pos="adverb", pitch=spoken("とても", 0)),
    word(2, "はし", "はし", ["chopsticks"], kanji="箸", rare=False, pos="noun"),
    word(3, "たべた", "たべる", ["to eat"], kanji="食べる", rare=False, form=["past"]),
    word(4, "食べた", "食べる 【たべる】", ["to eat"], ruby=[["食", "た"], ["べた", ""]]),
]


def test_the_kanji_of_words_written_in_kana(page):
    text = "とてもはしたべた食べた"
    signs = KANJI | {"迚": {"meanings": "very", "ons": "", "kuns": "とて.も"}}
    analysis = JAPANESE | {"text": text, "kanji": signs, "sentences": [{"text": text, "tokens": KANA}]}
    seen = "all('#words .lemma').map(e => e.innerText)"
    lines = "all('#words tr').map(tr => [...tr.querySelectorAll('.kanji')].filter(e => e.offsetParent).length)"
    page.get("start", **START | {"text": text, "lang": "ja"})
    page.get("analysis", **analysis)
    page.posted()
    assert page(seen) == ["とても", "はし", "たべる", "食べる【たべる】"] and page(lines) == [0, 0, 0, 1]
    page("press('k')")
    assert page(seen) == ["迚も【とても】", "箸【はし】", "食べる【たべる】", "食べる【たべる】"]
    assert page(lines) == [1, 1, 0, 1]  # 食 once, where the text has it
    assert page("all('#words .full.rare').map(e => e.textContent)") == ["迚も【", "】"]
    assert page.posted() == [{"op": "spelling", "value": "kanji"}]
    page.get("start", **START | {"text": text, "lang": "ja", "spelling": "kanji"})  # the next text
    page.get("analysis", **analysis)
    assert page(seen)[0] == "迚も【とても】"
    page.posted()
    page("press('k')")
    assert page(seen)[0] == "とても" and page.posted() == [{"op": "spelling", "value": "text"}]


def test_marking_a_part_of_a_word_opens_no_dictionary(page):
    page.get("start", **START | {"text": JAPANESE["text"], "lang": "ja"})
    page.get("analysis", **JAPANESE)
    page.posted()
    page("getSelection().selectAllChildren($('#text .w')); click($('#text .w'))")
    assert page.posted() == []
    page("getSelection().removeAllRanges(); click($('#text .w'))")
    assert page.posted("lookup")


def test_errors(page):
    page.get("start", **START | {"text": "猫", "lang": "ja"})
    page("press(' ')")
    page.get("failed", message="no program")
    assert page("[$('#status').textContent, $('#speak').textContent]") == ["no program", "Stop"]
    page.get("error", message="it ended", ended=True)
    assert page("[$('#status').textContent, $('#status').className, $('#speak').textContent]") == [
        "it ended",
        "error",
        "Speak",
    ]


# --- over a video ---
@pytest.fixture
def strip(stage):
    return stage(filled("page.html").replace("</body>", filled("strip.html") + "</body>"), 1500)


def line(id_, text, voice=None, **more):
    return {"id": id_, "text": text, "voice": voice, "past": False, "english": None, "awaits": False, **more}


def lines(*those, lang="he", translation="shown"):
    return {"lines": list(those), "lang": lang, "translation": translation}


GIRL_LINE = line(1, HEBREW["text"], 2, sentences=HEBREW["sentences"], english="The girl")


def test_lines_over_a_video(strip):
    strip.get("lines", **lines(GIRL_LINE, line(2, "חתול", past=True, awaits=True), line(-1, "no speech")))
    assert strip("all('.line').map(e => e.className.trim().split(/ +/).join(' '))") == [
        "line he v2",
        "line he past",
        "line he",
    ]
    assert strip("all('.line').map(e => [e.dir, e.lang])") == [["rtl", "he"]] * 3
    assert strip("texts('.line .en')") == ["The girl", "…", "\u00a0"] and strip("texts('.missed')") == ["no speech"]
    assert strip("texts('.line .w')").__len__() == 4
    # its words get no notes of their own, and no numbers: those belong to the line that is explained
    assert strip("all('.line .w').filter(e => e.title || e.dataset.n).length") == 0
    strip.get("lines", **lines(line(3, "猫", 0), lang="ja", translation="hidden"))
    assert strip("all('.line').map(e => [e.dir, e.className.trim()])") == [["ltr", "line ja v0"]]
    assert strip("all('.line .en').length") == 0
    strip.get("lines", **lines())
    assert strip("all('.line').length") == 0


def test_a_word_in_a_line_that_is_not_explained(strip):
    japanese = line(1, JAPANESE["text"], sentences=JAPANESE["sentences"])
    for lang, shown, word_ in ("he", GIRL_LINE, "יַלְדָּה"), ("ja", japanese, "箸"):  # as after Alt+u
        strip.get("lines", **lines(shown, lang=lang))
        strip("click($('.line .w'), {ctrlKey: true})")
        key = "ctrl" if lang == "he" else "click"
        assert strip.posted("lookup") == [{"op": "lookup", "word": word_, "lang": lang, "key": key}]


ROWS = """(() => {
  const line = $(".line").getBoundingClientRect(), range = document.createRange();
  const rows = s => all(s).flatMap(e => { range.selectNodeContents(e); return [...range.getClientRects()]; });
  const widest = r => Math.max(...r.map(x => x.right)) - Math.min(...r.map(x => x.left));
  const text = rows(".line p"), english = rows(".line .en");
  const count = r => new Set(r.map(x => x.top)).size;
  return [Math.round(line.width - widest([...text, ...english])), count(text), count(english)];
})()"""


@pytest.mark.parametrize(
    "text, english, rows", [("חתול " * 25, "A cat", 2), ("חתול " * 11, "A cat " * 9, 2), ("חתול", "A cat", 1)]
)
def test_a_line_is_as_wide_as_its_rows(strip, text, english, rows):
    """It covers no more of the picture."""
    strip.get("lines", **lines(line(1, text.strip(), english=english.strip())))
    beside, there, below = strip(ROWS)
    assert there >= rows and 30 <= beside <= 40 and below == 1
    assert bool(strip("$('.line').style.width")) == (rows > 1)


def test_the_size_over_a_video(strip):
    strip.get("lines", **lines(GIRL_LINE))
    height = strip("$('.line').offsetHeight")
    until(lambda: strip.posted("fit"))
    strip.get("size", height=500, size=1.5)
    assert strip("document.body.style.getPropertyValue('--size')") == "1.5"
    boxes = until(lambda: strip.posted("fit"))[-1]["boxes"]
    assert boxes[0][3] > height * 1.3 and strip("$('.line').offsetHeight + 6") == pytest.approx(boxes[0][3], abs=1)
    strip.get("details", id=1, **HEBREW)
    assert strip("[$('#panel').style.zoom, scale]") == ["1.3", 1.3]
    assert strip("$('#frame').getBoundingClientRect().height + $('#lines').offsetHeight") <= 500


def many(n):
    tokens = [word(i, f"語{i}", f"語{i}", ["a word"]) for i in range(1, n + 1)]
    return JAPANESE | {"sentences": [{"text": "", "tokens": tokens}]}


JAPANESE_LINE = line(1, "語")
PATTERN = "GRAMMAR\nPHRASE | 猫 が | a pattern\n"
TIGHT = "[panel.classList.contains('tight'), panel.style.zoom, area.lastElementChild === grammar]"
KEPT = "[grammar.hidden, grammar.className, panel.style.getPropertyValue('--room')]"


def test_large_lines_leave_the_room_to_the_words(strip):
    strip.get("lines", **lines(JAPANESE_LINE, lang="ja"))
    strip.get("size", height=900, size=1.5)
    strip.get("details", id=1, **many(12))
    assert strip(TIGHT) == [False, "1.3", False]
    says(strip, PATTERN)
    strip.get("llm", state="done", model="Gemma")
    strip.get("size", height=360, size=2)
    assert strip(TIGHT) == [True, "1", True]  # the notes come after the words
    assert strip("texts('#keys')") == [] and strip("texts('#grammar li')") == ["猫 が: a pattern"]
    strip.get("size", height=900, size=1.5)
    assert strip(TIGHT) == [False, "1.3", False] and strip("grammar.nextElementSibling === area")
    assert len(strip("texts('#keys')")) == 1


def test_the_kanji_of_words_written_in_kana_over_a_video(strip):
    strip.get("lines", **lines(JAPANESE_LINE, lang="ja"))
    said = {"id": 1, **JAPANESE, "sentences": [{"text": "とても", "tokens": KANA[:1]}]}
    for spelling, seen in ("kanji", "迚も【とても】"), ("text", "とても"):
        strip.get("details", **said, spelling=spelling)
        assert strip("$('#words .lemma').innerText") == seen


def test_the_words_stay_where_they_are_when_the_notes_come(strip):
    top = "$('#panel tr').getBoundingClientRect().top"
    strip.get("size", height=700, size=1)
    strip.get("lines", **lines(JAPANESE_LINE, lang="ja"))
    strip.get("details", id=1, **many(30))
    before = strip(top)
    assert strip(KEPT) == [False, "none", "84px"] and strip("getComputedStyle(grammar).visibility") == "hidden"
    says(strip, "WORDS\n3. 1\n")
    assert strip(top) == before and strip("grammar.className") == "none"
    strip.get("llm", state="text", model="Gemma", delta=PATTERN)
    strip.get("llm", state="done", model="Gemma")
    assert strip("texts('#grammar li')") == ["猫 が: a pattern"] and strip(top) == before
    assert strip("getComputedStyle(grammar).visibility") == "visible"
    strip.get("details", id=1, **many(30))
    assert strip(KEPT) == [False, "none", "84px"] and strip("all('#grammar li').length") == 0
    strip.get("size", height=200, size=2)  # then no room is kept
    assert strip(KEPT) == [True, "", ""]
    strip.get("llm", state="done", model="Gemma")
    assert strip(KEPT) == [True, "", ""]
    strip.get("size", height=700, size=1)
    strip.get("details", id=1, **many(30))
    strip.get("details", id=1, **many(2))
    assert strip(KEPT) == [True, "", ""]


def test_the_panel_grows_with_the_notes(strip):
    strip.get("size", height=900, size=1)
    strip.get("lines", **lines(JAPANESE_LINE, lang="ja"))
    strip.get("details", id=1, **many(3))
    before = until(lambda: strip.posted("fit"))[-1]["boxes"][0]
    says(strip, PATTERN)
    strip.get("llm", state="done", model="Gemma")
    until(lambda: (found := strip.posted("fit")) and found[-1]["boxes"][0][1] < before[1] - 20)


def test_the_mouse_on_a_word_shows_its_row(strip):
    words = many(30)
    strip.get("size", height=500, size=1)
    strip.get("lines", **lines(line(1, "語", sentences=words["sentences"]), lang="ja"))
    strip.get("details", id=1, **words)
    assert strip("area.scrollTop") == 0
    strip("all('.line .w')[20].dispatchEvent(new MouseEvent('mouseover', {bubbles: true}))")
    row = "all('#panel tr')[20].getBoundingClientRect()"
    assert strip(f"[area.scrollTop > 0, {row}.bottom <= area.getBoundingClientRect().bottom + 1]") == [True, True]


def test_a_note_over_a_video(strip):
    strip.get("note", message="Hearing …", error=False)
    assert 100 < strip("parseFloat(panel.style.maxHeight)") < 900  # before it was told a size
    assert strip("texts('#note')") == ["Hearing …"] and strip("$('#note').className") == ""
    (box,) = until(lambda: strip.posted("fit"))[-1]["boxes"]  # it catches the mouse
    assert box[2] > 50 and box[3] > 20
    strip.get("note", message="no network", error=True)
    assert strip("$('#note').className") == "error"
    strip.get("note", message="", error=False)
    assert strip("texts('#note')") == [] and until(lambda: strip.posted("fit"))[-1]["boxes"] == []


def test_the_words_of_a_line(strip):
    strip.get("lines", **lines(GIRL_LINE, line(2, "חתול")))
    boxes = until(lambda: strip.posted("fit"))[-1]["boxes"]
    assert len(boxes) == 2 and all(x > 0 and w < 1500 for x, _, w, _ in boxes)
    strip.get("details", id=1, **HEBREW)
    assert strip("texts('#panel tr').length") == 4 and strip("$('#words').className") == ""
    assert strip("all('.line.chosen').map(e => e.dataset.id)") == ["1"]
    assert strip("all('.line .w').map(e => e.dataset.n)") == ["1", "2", "3", "4"]
    keys = strip("$('#keys').textContent")
    assert keys.startswith("click: GoldenDict · Ctrl: Pealim · t translation") and "Alt+u other language" in keys
    boxes = until(lambda: strip.posted("fit"))[-1]["boxes"]  # the mouse can go from the line to the words
    assert len(boxes) == 2 and all(x == 0 and w == 1500 for x, _, w, _ in boxes)
    assert boxes[0][1] + boxes[0][3] == pytest.approx(boxes[1][1])
    strip.get("speech", state="error", message="No sound")
    strip.get("details", id=2, **one_word(HEBREW, GIRL[2]))
    assert strip("$('#state').textContent") == ""
    says(strip, "WORDS\n1. apple\n")
    strip.get("llm", state="done", model="Gemma")
    assert not [d for d in strip.posted("fit") if "height" in d]  # that is for the window
    assert (
        strip("texts('#panel tr').length") == 1
        and strip("$('#keys').textContent") == "click: GoldenDict · Ctrl: Pealim"
    )
    strip.get("plain")
    assert strip("[$('#frame').hidden, all('.chosen').length]") == [True, 0]
    strip.get("plain")


def test_many_hebrew_words_stand_in_two_columns(strip):
    tokens = [word(n, "חתול", "חָתוּל", show="חָתוּל") for n in range(1, 9)]
    strip.get("lines", **lines(GIRL_LINE))
    strip.get("details", id=1, **HEBREW | {"sentences": [{"text": "", "tokens": tokens}]})
    assert strip("$('#words').className") == "two rtl"
    first, second = strip("all('#words table').map(t => [...t.rows].map(r => +r.dataset.n))")
    assert first + second == list(range(1, 9)) and 3 <= len(first) <= 5
    strip.get(
        "details", id=1, **JAPANESE | {"sentences": [{"text": "", "tokens": [t | {"ruby": None} for t in tokens]}]}
    )
    assert strip("$('#words').className") == "" and strip("all('#words table').length") == 1


def test_words_that_have_no_room_are_counted(strip):
    tokens = [word(n, f"語{n}", f"語{n}", ["a word"]) for n in range(1, 31)]
    strip.get("size", height=420, size=1)
    strip.get("lines", **lines(line(1, "語"), lang="ja"))
    strip.get("details", id=1, **JAPANESE | {"sentences": [{"text": "", "tokens": tokens}]})
    more = strip("$('#more').textContent")
    count = int(more.split()[1])
    assert more == f"↓ {count} more" and 10 < count < 30 and not strip("$('#more').hidden")
    strip("$('#scroll').scrollTop = 99999; 0")
    until(lambda: strip("$('#more').hidden"))
    strip("$('#scroll').scrollTop = 0")
    until(lambda: strip("$('#more').textContent") == more)
    strip.get("details", id=1, **JAPANESE)
    assert strip("[$('#more').textContent, $('#scroll').scrollTop]") == ["↓ 3 more", 0]
    strip.get("details", id=1, **one_word(JAPANESE, CHOPSTICKS[0]))
    assert strip("$('#more').hidden")


def test_the_answer_of_the_language_model_over_a_video(strip):
    strip.get("lines", **lines(GIRL_LINE | {"english": None, "awaits": True}))
    strip.get("details", id=1, **HEBREW)
    says(strip, "TRANSLATION\nThe girl\nWORDS\n3. apple\n")
    assert strip("texts('.line .en')") == ["…"]
    assert strip("$('tr[data-n=\"3\"] .gloss').textContent") == "apple"
    strip.get("llm", state="done", model="Gemma")
    assert strip("texts('.line .en')") == ["The girl"]
    strip.get("details", id=1, **HEBREW)  # nothing of the last one stays
    assert strip("[llm, all('#grammar li').length]") == ["", 0]
    assert strip("$('tr[data-n=\"3\"] .gloss').textContent") == "\u00a0" and strip("texts('#grammar li')") == []
    says(strip, "TRANSLATION\nAnother girl")  # and nothing of its answer
    assert strip("$('#translation').textContent") == "Another girl"
    strip.get("speech", state="error", message="No sound")
    assert strip("[$('#state').textContent, $('#state').className]") == ["No sound", "error"]


def test_the_mouse_over_the_lines(strip):
    strip.get("lines", **lines(GIRL_LINE, line(2, "חתול")))
    strip.get("details", id=1, **HEBREW)
    assert strip("html.className") == "still"  # mpv hides the pointer as well
    move = "all('.line')[{}].dispatchEvent(new MouseEvent('mousemove', {{bubbles: true, screenX: {}, screenY: 9}}))"
    over = "all('.line')[{}].dispatchEvent(new MouseEvent('mouseover', {{bubbles: true}}))"
    strip.posted()
    strip(move.format(1, 5))
    strip(move.format(1, 5))  # something new was drawn under a mouse that lies still
    assert strip("html.className") == "still"
    strip(over.format(1))
    assert strip.posted("under") == [{"op": "under", "id": 2}]
    strip(move.format(1, 6))
    assert strip("html.className") == ""
    assert until(lambda: strip.posted("line")) == [{"op": "line", "id": 2}]  # it has rested there
    leave = "; all('.line')[1].dispatchEvent(new Event('mouseleave'))"
    strip("0" + leave)
    strip(move.format(0, 7))
    strip(move.format(1, 8) + leave)  # only passes over it
    strip("setTimeout(() => { rested = 1; }, 400); rested = 0")
    until(lambda: strip("rested"))
    assert strip.posted("line") == []  # and the first one is explained already
    strip(move.format(1, 9))
    assert until(lambda: strip.posted("line")) == [{"op": "line", "id": 2}]
    strip("$('#lines').dispatchEvent(new Event('mouseleave')); html.dispatchEvent(new Event('mouseleave'))")
    assert strip.posted("under") == [{"op": "under", "id": None}] and strip("html.className") == "still"


# --- questions ---
KEY = "window.key = (key, more) => $('#question').dispatchEvent(new KeyboardEvent('keydown', {key, bubbles: true, ...more})); 0"


@pytest.fixture
def asked(page):
    """A page with a Japanese text and its translation."""
    page.get("start", **START | {"text": JAPANESE["text"], "lang": "ja"})
    page.get("analysis", **JAPANESE)
    page.get("llm", state="loading", model="Gemma")
    page.get(
        "llm",
        state="text",
        model="Gemma",
        delta="TRANSLATION\nI ate.\nGRAMMAR\n- SHORT | 食べた | for 食べました: polite",
    )
    page.get("llm", state="done", model="Gemma")
    page.posted()
    page(KEY)
    return page


def test_a_question(asked):
    page = asked
    page("press('a'); $('#question').value = ' Why past? '; key('Enter')")
    seen = "I ate.\n食べた: for 食べました: polite"
    assert page.posted() == [{"op": "ask", "question": "Why past?", "turns": [], "seen": seen}]
    assert page("[document.activeElement.tagName, $('#question').value, $('#answers').hidden]") == ["BODY", "", False]
    page.get("answer", state="loading", model="Gemma")
    page.get("answer", state="text", model="Gemma", delta="It is **over**.\n\n- 食べる is")
    page.get("answer", state="text", model="Gemma", delta=" now, 犬 not.")
    assert page("all('.told p').map(e => e.textContent)") == ["It is over.", "– 食べる is now, 犬 not."]
    page("press('a'); $('#question').value = 'And?'; key('Enter')")  # one at a time
    assert page.posted() == []
    page.get("answer", state="done", model="Gemma")
    assert page("$('#status').textContent") == ""
    page("key('Enter')")
    (again,) = page.posted()
    assert again["question"] == "And?" and again["turns"] == [
        ["Why past?", "It is **over**.\n\n- 食べる is now, 犬 not."]
    ]
    page.get("answer", state="error", model="Gemma", message="Ollama does not answer")
    assert page("[$('#status').textContent, $('#status').className]") == ["Ollama does not answer", "error"]
    page("press('a'); $('#question').value = 'So?'; key('Enter')")
    assert len(page.posted()[0]["turns"]) == 1  # what had no answer is not told again


def test_words_of_the_text_in_an_answer_lead_to_it(asked):
    page = asked
    page("press('a'); $('#question').value = '?'; key('Enter')")
    page.get("answer", state="text", model="Gemma", delta="食べる, で and 犬")
    assert page("$('.told .w').className") == "ja w"  # with its font
    assert page("all('.told .w').map(e => e.textContent)") == [
        "食べる"
    ]  # neither a particle nor what is not in the text
    page("$('.told .w').dispatchEvent(new MouseEvent('mouseenter'))")
    assert page("$('#words tr.on .lemma').textContent") == "食べる【たべる】"
    page.posted()
    page("$('.told .w').click()")
    assert page.posted() == [{"op": "lookup", "word": "食べる", "lang": "ja", "key": "click"}]


def test_the_words_that_a_question_is_about(asked, screen):
    page = asked
    until(lambda: "true" in screen.say("swaymsg", f"[pid={page.process.pid}] focus"))
    word = "$('#text .w[data-n=\"{}\"]')"
    down = "{}.dispatchEvent(new MouseEvent('mousedown', {{bubbles: true, cancelable: true}})); {}.click()"
    chips = "all('.chip').map(e => e.textContent)"
    page(word.format(3) + ".dispatchEvent(new MouseEvent('mouseenter'))")
    with screen.keyboard("a"):  # only with a keyboard the field gets the focus
        assert until(lambda: page(chips)) == ["魚"]  # the one under the mouse
        until(lambda: page("$('#status').textContent") == "Click words to ask about them")
    until(lambda: page("$('#status').textContent") == "")
    for n in 5, 5, 1:
        page(down.format(word.format(n), word.format(n)))
    assert page(chips) == ["魚", "食べた", "箸"] and page("document.activeElement.id") == "question"
    page("all('.chip')[0].click()")
    page("key('Backspace', {isComposing: true})")
    assert page(chips) == ["食べた", "箸"]
    page("key('Backspace')")
    assert page(chips) == ["食べた"] and page.posted() == []  # no dictionary was opened
    page("key('Enter', {isComposing: true})")
    assert page.posted() == []
    page("key('Enter')")
    assert page.posted()[0]["question"] == "食べた: Explain this as it is used here."
    assert page(chips) == []
    page(down.format(word.format(1), word.format(1)))
    assert page.posted("lookup")  # as before


def test_what_is_marked_is_asked_about(asked):
    page = asked
    page("getSelection().selectAllChildren($('#text p')); press('a')")
    assert page("$('.chip').textContent") == "箸で魚を食べた。"
    page("key('Escape')")
    assert page.posted() == [] and page("document.activeElement.tagName") == "BODY"  # only the field is left
    page("press('a'); key('x')")
    page.get("start", **START | {"text": "猫", "lang": "ja"})
    assert page("[$('#ask').hidden, $('#answers').hidden, all('.chip').length]") == [True, True, 0]
    page("press('a')")
    assert page("document.activeElement.tagName") == "BODY"


def test_an_entry_has_room_for_the_question(page):
    page.get("start", **START | {"text": "箸", "lang": "ja"})
    page.get("analysis", **one_word(JAPANESE, CHOPSTICKS[0]))
    page(KEY)
    before = until(lambda: page.posted("fit"))[-1]["height"]
    assert before == page("$('header').offsetHeight + $('main').scrollHeight + $('#ask').offsetHeight")
    page("press('a'); $('#question').value = '?'; key('Enter')")
    until(lambda: page.posted("fit"))
    page.get("answer", state="text", model="Gemma", delta="A\n" * 12)
    page.get("answer", state="done", model="Gemma")
    assert until(lambda: page.posted("fit"))[-1]["height"] > before + 200


def test_a_question_after_the_worker_has_ended(asked):
    page = asked
    for _ in range(2):  # the second one does not wait for an answer to the first
        page("press('a'); $('#question').value = '?'; key('Enter')")
        assert [d["op"] for d in page.posted()] == ["ask"]
        page.get("error", message="ended", ended=True)


def test_no_questions_over_a_video(strip):
    assert strip("getComputedStyle($('#ask')).display") == "none"
