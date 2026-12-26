"""Known examples of what the analysis says about words and sentences. selftest.py asks the models themselves;
test/test_examples.py asks them with recorded answers, on any computer."""

import difflib

from yomi import mecari
from yomi.core import BASE
from yomi.hebrew import analyze_he, names_in
from yomi.japanese import analyze_ja
from yomi.languages import detect
from yomi.lyrics import fit, parse_lrc
from yomi.mecari import phrases
from yomi.ocr import op_ocr
from yomi.pronounce import hebrew_sounds
from yomi.speech import in_kana


def words(text, field):
    sentences = analyze_he(text) if detect(text) == "he" else analyze_ja(text)
    return [t.get(field) for s in sentences for t in s["tokens"] if t.get("n")]


def spoken(text):
    """Mecari's reading, after the analysis has corrected it."""
    analyze_ja(text)
    return "".join(m for phrase, _ in phrases(text) for m in phrase)


def kanji_of(text, *starts):
    """(kanji, whether they are rare), or only the kanji of the words with these beginnings."""
    found = [t for s in analyze_ja(text) for t in s["tokens"] if "kanji" in t]
    return (
        [t["kanji"] for t in found if t["s"].startswith(starts)] if starts else [(t["kanji"], t["rare"]) for t in found]
    )


def cards(text, *which):
    """{word: what the window says of it} for these words of a text, a word that comes twice with a 2 behind it."""
    found = {}
    for s in analyze_he(text) if detect(text) == "he" else analyze_ja(text):
        for t in s["tokens"]:
            if t.get("n"):
                found[t["s"] + "2" * (t["s"] in found)] = t
    return [found[word] for word in which]


def senses(text, *which):
    return [(t["gloss"] or [""])[0].split(";")[0] for t in cards(text, *which)]


def wrong_cuts():
    """The rules of yomi/recut.py: what comes out wrong of the sentences in cuts-ja.txt."""
    with open(f"{BASE}/selftest/cuts-ja.txt", encoding="utf-8") as f:
        lines = f.read().splitlines()
    wrong, ask = [], mecari.ask
    try:
        for line in lines:
            if line.startswith("#"):
                if "Mecari" in line:
                    mecari.ask = lambda lines: [None] * len(lines)
                continue
            cut, _, says = line.partition("\t")
            tokens = [t for s in analyze_ja(cut.replace("|", "")) for t in s["tokens"]]
            got = "|".join(t["s"] for t in tokens)
            word = says.partition(" = ")[0]
            entry = next((f"{word} = {t['lookup']}" for t in tokens if says and t["s"] == word), "")
            if (got, entry) != (cut, says):
                wrong.append(f"{got} {entry}")
    finally:
        mecari.ask = ask
    return wrong


def moved(by):
    """Where lyrics belong whose text is heard this much later, for which part of them, and their first lines."""
    texts = parse_lrc("""[ar:nobody][offset:+500]
[00:10.50][00:30.50]猫が魚を食べた
[00:15.50]犬は公園で眠る
[00:20.50]鳥が空を飛んでいく
[00:20.50]the bird flies away
[00:25.50]""")
    lines, english = texts["ja"], texts["en"]
    # a line is not sung up to the next one
    at, part, _ = fit(lines, [(a + by, a + by + (b - a) / 1.5, text) for a, b, text in lines])
    return [x[2] for x in lines], [x[0] for x in lines], [x[2] for x in english], round(at, 1), part


def read(picture, direction=None):
    lang, text = op_ocr({"id": 0, "path": f"{BASE}/selftest/{picture}.png", "direction": direction})
    return lang, text


def near(lang, text):
    """At most one wrong character in 30, and commas may be missing: the recognisers are not perfect."""

    def plain(text):
        return text.replace("\n", "").replace("、", "")

    return lambda got: (
        got[0] == lang and difflib.SequenceMatcher(None, plain(got[1]), plain(text), autojunk=False).ratio() > 0.97
    )


# (name, what to do, the right result or whether a result is right)
# These need the language model of yomi/readings.py; without it the more frequent reading comes out
READINGS = [
    (
        "Japanese words with several readings, by the sentence",
        lambda: [
            t["say"]
            for t in cards(
                "駅前の市場で大根を買った。新聞が株の市場の動きを伝える。お茶と一緒に最中を出した。試験の最中に眠くなった。"
                "子供が風車で遊ぶ。丘の上の風車が電気を作る。大家に鍵を返した。",
                *("市場", "市場2", "最中", "最中2", "風車", "風車2", "大家"),
            )
        ],
        ["いちば", "しじょう", "もなか", "さいちゅう", "かざぐるま", "ふうしゃ", "おおや"],
    ),
    (
        "Japanese words with several readings, in the voice",
        lambda: [spoken("寒気がして早退した。"), spoken("冷たい寒気が流れこむ。")],
        ["サムケガシテソオタイシタ", "ツメタイカンキガナガレコム"],
    ),
]
PICTURES = [
    (
        "Japanese, speech bubbles with furigana and a title",
        lambda: read("bubbles"),
        near(
            "ja",
            "雨の日の約束明日は雨が降るそうだから、傘を忘れないで。大丈夫です。駅まで近いし、走れば五分で着きますよ。",
        ),
    ),
    (
        "Japanese, the direction as chosen",
        lambda: [read("square", d) for d in "vh"],
        [("ja", "春の夜の夢の中で花が散る音を聞く"), ("ja", "音花夢春をがのの聞散中夜くるでの")],
    ),
    (
        "Hebrew picture, numbers in a line",
        lambda: read("hebrew-line"),
        near(
            "he",
            "החנות פתוחה בימים א'-ה' בין 8:30-17:00, טלפון 03-6123456. ביום שישי סוגרים כבר ב-13:15 ומחיר הכניסה 49.90 ש\"ח.",
        ),
    ),
    ("Japanese, vertical with furigana", lambda: read("vertical"), near("ja", "彼女は黙って頷くと、扉を開けた。")),
    (
        "Japanese, horizontal",
        lambda: read("horizontal"),
        near("ja", "昨日は雨だったので、家で本を読んでいた。夕方になってようやく晴れ、散歩に出かけた。"),
    ),
    (
        "Japanese, long columns with digits side by side",
        lambda: read("columns"),
        ("ja", "平成12年の25日に東京で会った彼は毎朝早く起きて散歩に出かける第10回の大会は中止となった"),
    ),
    (
        "Hebrew picture",
        lambda: read("hebrew"),
        near("he", "הילדים שיחקו בחצר בית הספר כשהגשם התחיל לרדת, ואמא שלהם קראה להם להיכנס הביתה."),
    ),
    (
        "Hebrew picture, menu and opening hours",
        lambda: read("hebrew-numbers")[1],
        "סלט ירקות 32 ₪\nמרק היום 28 ₪\nחומוס עם פיתה 25 ₪\nימים א'-ה' 8:30-17:00",
    ),
]
EXAMPLES = [
    (
        "Japanese words with several readings, by their neighbours",
        lambda: [
            t["say"]
            for text in (
                "十年続けた仕事を止めた。",
                "自転車を門の前に止めた。",
                "三か月も辛い日々が続いた。",
                "湯が沸くまで十分待った。",
                "眠る時間は十分ある。",
                "一寸だけ手伝って。",
                "客は何人来ますか。",
                "姉は毎晩、猫の絵を描いた。",
            )
            for t in cards(text, next(w for w in ("止めた", "辛い", "十分", "一寸", "何人", "絵を描いた") if w in text))
        ],
        ["やめた", "とめた", "つらい", "じゅっぷん", "じゅうぶん", "ちょっと", "なんにん", "えをかいた"],
    ),
    ("Japanese twilight, where himotoki stumbles", lambda: words("たそがれの町を歩く。", "say")[:1], ["たそがれ"]),
    (
        "Japanese words that change with their neighbours",
        lambda: [
            t["lemma"]
            for t in cards(
                "変な臭いがする。この部屋は臭いよ。頭が痛い。お腹が空いた。この席、空いてる？空の箱を捨てた。青い空。"
                "鹿の角は硬い。次の角を右に曲がる。ようやく晴れ、散歩に出た。",
                *("臭いがする", "臭い", "頭が痛い", "お腹が空いた", "空いてる", "空", "空2", "鹿の角", "角", "晴れ"),
            )
        ],
        [
            *(
                "臭いがする 【においがする】",
                "臭い 【くさい】",
                "頭が痛い 【あたまがいたい】",
                "お腹が空く 【おなかがすく】",
            ),
            *(
                "空く 【あく】",
                "空 【から】",
                "空 【そら】",
                "鹿の角 【しかのつの】",
                "角 【かど】",
                "晴れる 【はれる】",
            ),
        ],
    ),
    (
        "Japanese 人気, of people and of places",
        lambda: (
            [
                t["say"]
                for s in analyze_ja(
                    "人気のない駐車場に車を止めた。人気のない曲を集めた。夜の体育館には人気がない。この味は人気がない。"
                    "倉庫で人気を感じた。"
                )
                for t in s["tokens"]
                if t["s"].startswith("人気")
            ]
            + [spoken("人気のない夜道は寒い。")]
        ),
        ["ひとけ", "にんき", "ひとけ", "にんきがない", "ひとけ", "ヒトケノナイヨミチワサムイ"],
    ),
    (
        "Japanese kanji that are no words of their own",
        lambda: [
            [t["lemma"], t["gloss"][:1]]
            for text in ("妖", "古い妖の話だ。", "檎。")
            for s in analyze_ja(text)
            for t in s["tokens"]
            if t.get("n") and t["s"] in "妖檎"
        ],
        [*[["妖 【あやかし】", ["supernatural being; spirit; yokai"]]] * 2, ["檎", []]],
    ),
    (
        "Japanese names",
        lambda: words("佐藤さんは大阪の遠藤先生に会った。拓哉が来た。田中一郎と申します。", "lemma"),
        [
            *(
                "佐藤 【さとう】",
                "さん",
                "は",
                "大阪 【おおさか】",
                "の",
                "遠藤 【えんどう】",
                "先生 【せんせい】",
                "に",
            ),
            *("会う 【あう】", "拓哉 【たくや】", "が", "来る 【くる】", "田中 【たなか】", "一郎 【いちろう】", "と"),
            "申す 【もうす】",
        ],
    ),
    (
        "Japanese words with another sense at the start of a sentence",
        lambda: senses(
            "いえ、違います。おい、待て。ああ、そうか。なあ、聞いて。あの、すみません。いや、だめだ。",
            *("いえ", "おい", "ああ", "なあ", "あの", "いや"),
        ),
        ["no", "hey!", "ah!", "hey", "um", "no"],
    ),
    (
        "Japanese words by the word before them",
        lambda: senses(
            "行くなら早く。雨みたいだ。お茶でも飲もう。雪が降るそうだ。私はそう思う。山田くん、居場所なんてない。時間がかかる。",
            *("なら", "みたい", "でも", "そう", "そう2", "くん", "なんて"),
        ),
        ["if", "-like", "even", "I hear that", "in that way", "Mr", "things like"],
    ),
    (
        "must and may not",
        lambda: [
            t["gloss"][0].split(" (")[0]
            for t in cards(
                "働かなければいけない。入ってはいけない。行かなくてはならなかった。入ってはならなかった。",
                *("いけない", "いけない2", "ならなかった", "ならなかった2"),
            )
        ],
        ["must, have to", "must not, may not", "had to", "was not allowed to"],
    ),
    (
        "short notes on Japanese particles",
        lambda: [
            t["short"]
            for t in cards(
                "多くの人が好きなの？早く寝な。それは事実である。泣くとは！寒いじゃん。いいじゃない。",
                *("の", "の2", "な2", "で", "とは", "じゃん", "じゃない"),
            )
        ],
        [
            *("of", "ends a question or explanation", "soft command: do …", "with ある: is (written style)"),
            *("to think that …!", "isn't it?, short for じゃないか", "isn't it?"),
        ],
    ),
    (
        "readings that himotoki has wrongly",
        lambda: words("行ってきます。七時半に起きた。九時半だ。四時半まで。早すぎた。行きたがる。", "say"),
        [
            *(
                "いってきます",
                "しちじはん",
                "に",
                "おきた",
                "くじはん",
                "だ",
                "よじはん",
                "まで",
                "はやすぎた",
                "いきたがる",
            )
        ],
    ),
    (
        "Hebrew commands",
        lambda: [
            (t["lookup"], t["roman"])
            for t in cards(
                "משוך את החבל ופתח את הדלת. פנה ימינה. שתוק! וזרוק את זה. שבו בשקט. סגרי את החלון. הראי לי.",
                *("משוך", "ופתח", "פנה", "שתוק", "וזרוק", "שבו", "סגרי", "הראי"),
            )
            if "imperative" in t["form"][0]
        ],
        [
            *(("משך", "meshókh"), ("פתח", "uftákh"), ("פנה", "pne"), ("שתק", "shtok"), ("זרק", "uzrók")),
            *(("ישב", "shvu"), ("סגר", "sigrí"), ("הראה", "har'í")),
        ],
    ),
    (
        "Hebrew requests in the future",
        lambda: [
            t["form"][0].partition("; ")[2]
            for t in cards("אל תדאג. תבדוק את זה. אתה תבדוק. היא תכתוב לך.", "תדאג", "תבדוק", "תבדוק2", "תכתוב")
        ],
        ["אל + future: don't …!", "often a request: do …!", "", ""],
    ),
    (
        "Hebrew words that the wordlist or the parser has wrongly",
        lambda: [
            (t["lookup"], t["form"][0])
            for t in cards(
                "ההורים שלי נשואים. רבותי, שקט! סבתי גרה בחיפה. הוא התעורר מוקדם. שמחתי מאוד. רק שנייה. השנייה הגיעה.",
                *("ההורים", "נשואים", "רבותי", "סבתי", "התעורר", "שמחתי", "שנייה", "השנייה"),
            )
        ],
        [
            ("הורים", "noun, masculine plural"),
            ("נשוי", "adjective, masculine plural"),
            ("רבותיי", "noun, masculine plural + “my”"),
            ("סבתא", "noun, feminine singular + “my”"),
            ("התעורר", "hitpa'el past, 3rd person masculine singular"),
            ("שמח", "pa'al past, 1st person singular"),
            ("שנייה", "noun, feminine singular"),
            ("שני", "adjective, feminine singular"),
        ],
    ),
    (
        "they ran or they wanted, and numbers with their nouns",
        lambda: [
            t["roman"]
            for t in cards(
                "הילדים רצו הביתה. הם רצו גלידה. קניתי 3 תפוחים ו-1,200 גרם קמח.", "רצו", "רצו2", "3", "1,200"
            )
        ],
        ["rátsu", "ratsú", "shloshá", "élef matáyim"],
    ),
    ("Japanese words", lambda: words("猫が魚を食べた。", "lookup"), ["猫", "が", "魚", "を", "食べる"]),
    (
        "pitch accent",
        lambda: [p and p["accents"][0] for p in words("猫が魚を食べた。", "pitch")],
        [1, None, 0, None, 2],
    ),
    ("Hebrew words", lambda: words("הילדים אכלו תפוחים.", "lookup"), ["ילד", "אכל", "תפוח"]),
    (
        "Hebrew with maqaf and numbers",
        lambda: [bool(i) for i in words("הוא נולד ב-2010 בתל־אביב.", "ipa")],
        lambda all_: len(all_) > 3 and all(all_),
    ),
    (
        "Hebrew with English and initials",
        lambda: hebrew_sounds("א.ב. יהושע קנה 12 ספרים ב-Google."),
        "ʔˈalef bˈet jehoʃˈua kanˈa ʃnˈejm ʔasˈaʁ sfaʁˈim beɡˈuɡel.",
    ),
    (
        "Hebrew abbreviations and prefixes",
        lambda: hebrew_sounds("ד\"ר כהן, עמ' 3, כיתה א', ה-90."),
        "dˈoktoʁ kohˈen, ʔamˈud ʃalˈoʃ, kitˈa ʔˈalef, hatiʃʔˈim.",
    ),
    (
        "Hebrew prefixes before English",
        lambda: hebrew_sounds("קיבלתי הודעה מה-iPhone, וכשה-iPhone נפל, מה Google אמרה?"),
        "kibˈalti hodaʔˈa mehaˈaj fˈon, vekʃehaˈaj fˈon nafˈal, mˈa ɡˈuɡel ʔamʁˈa?",
    ),
    ("Hebrew word of prefix letters before a hyphen", lambda: hebrew_sounds("זה הכל- 100"), "zˈe hakˈol mˈeʔa"),
    (
        "Hebrew prefixes in the word list",
        lambda: [w for w in words("זה מה-Google.", "prefix") if w],
        [[["מ", "from, than"], ["ה", "the"]]],
    ),
    ("Hebrew verb by its vowels", lambda: words("ידיה רעדו כשפתחה את המעטפה.", "lookup")[2], "פתח"),
    ("Hebrew word with a geresh", lambda: words("הג'ירפה אכלה צ'יפס.", "lookup"), ["ג'ירפה", "אכל", "צ'יפס"]),
    (
        "Japanese homograph, name and counter",
        lambda: words("空の下で田中さんと3月に行くんだ。", "say"),
        ["そら", "の", "した", "で", "たなか", "さん", "と", "さんがつ", "に", "いく", "ん", "だ"],
    ),
    ("Japanese verb of its own", lambda: words("彼の話を続ける。", "lookup"), ["彼", "の", "話", "を", "続ける"]),
    ("Japanese verb with two readings", lambda: words("昨日、子供が生れた。", "say")[-1], "うまれた"),
    (
        "Hebrew numbers and stress",
        lambda: hebrew_sounds("אבא קנה 103 ספרים והלך הביתה."),
        "ʔˈaba kanˈa mˈeʔa uʃloʃˈa sfaʁˈim vehalˈaχ habˈajta.",
    ),
    (
        "Hebrew names and construct",
        lambda: words("דני גר בקצה הכפר, והבנים קטנים.", "lookup"),
        ["דני", "גר", "קצה", "כפר", "בן", "קטן"],
    ),
    (
        "Hebrew phone, price, ordinal",
        lambda: hebrew_sounds("טל' 03-6123456, 49.90 ₪, בקומה ה-3, כולל מע\"מ."),
        lambda text: all(x in text for x in ("ʔˈefes ʃalˈoʃ, ʃˈeʃ", "ʃˈekel vetiʃʔˈim", "haʃliʃˈit", "maʔˈam")),
    ),
    (
        "Hebrew prefixes, shva and stress",
        lambda: hebrew_sounds("את יודעת שיש לך מכתב מאבא, והדלת נפתחה."),
        lambda text: all(x in text for x in ("meʔˈaba", "nifteχˈa", "lˈaχ")),
    ),
    (
        "Hebrew person and gender",
        lambda: [f[0] for f in words("קראתי ספר אצל חברות שלך. את כתבת לו.", "form")],
        [
            "pa'al past, 1st person singular",
            "noun, masculine singular",
            "preposition",
            "noun, feminine plural",
            "preposition + “your”",
            "pronoun, 2nd person feminine singular",
            "pa'al past, 2nd person feminine singular",
            "preposition + “him”",
        ],
    ),
    ("Hebrew possessives", lambda: words("אמו חיכתה לו, ושני הבנים רצו לגן.", "lookup")[0::3][:2], ["אם", "שניים"]),
    (
        "Japanese names, numbers, cuts",
        lambda: words("鈴木さんは時間がないので、美咲と5,000円の本を買った。", "s"),
        ["鈴木", "さん", "は", "時間", "が", "ない", "ので", "美咲", "と", "5,000円", "の", "本", "を", "買った"],
    ),
    (
        "Japanese name after a comma, polite request",
        lambda: words("もしもし、佐々木です。お下がりください。お越しください。", "lookup"),
        ["もしもし", "佐々木", "だ", "下がる", "くださる", "お越し", "くださる"],
    ),
    ("Japanese ① and な", lambda: words("①静かな部屋。", "gloss")[1][0][:12], "form of だ be"),
    (
        "Japanese: rare words, endings, large numbers",
        lambda: words("むかし神田さんは五千万円をたくさんの交渉者に配った。", "say"),
        [
            "むかし",
            "かんだ",
            "さん",
            "は",
            "ごせんまんえん",
            "を",
            "たくさん",
            "の",
            "こうしょう",
            "しゃ",
            "に",
            "くばった",
        ],
    ),
    (
        "Japanese set phrases",
        lambda: words("お待ちください。言ったとおり、明日までに学生だから行かなければならない。", "s"),
        ["お待ち", "ください", "言った", "とおり", "明日", "までに", "学生", "だ", "から", "行かなければ", "ならない"],
    ),
    (
        "Japanese forms in words",
        lambda: [f for w in words("雪が降ったそうだ。来てもいいですか。食べられない。", "form") for f in w],
        lambda forms: any("Negative" in f for f in forms) and not any("Continuative" in f for f in forms),
    ),
    (
        "Japanese in everyday talk",
        lambda: words("いや、しゅんさんのごはんは時間がかかりますから。", "lemma"),
        ["いや", "さん", "の", "ごはん", "は", "時間がかかる 【じかんがかかる】", "から"],
    ),
    (
        "Japanese in everyday talk, meanings",
        lambda: [g[0].split(";")[0] for g in words("いや、ごはんは時間がかかる。", "gloss")],
        lambda got: got[:2] == ["no", "cooked rice"] and got[-1].startswith("to take"),
    ),
    (
        "Japanese spoken short forms",
        lambda: words("まだ入っとらん。何してんの。ほっとけ。水しか出てこん。", "lemma"),
        [
            "まだ",
            "入る 【はいる】",
            "何 【なに】",
            "する",
            "の",
            "ほっとく",
            "水 【みず】",
            "しか",
            "出てくる 【でてくる】",
        ],
    ),
    (
        "Hebrew future as a request",
        lambda: words("תרשמי את זה.", "form")[0][0],
        lambda form: "future" in form and "request" in form,
    ),
    ("Japanese pitch in a sentence", lambda: phrases("箸を使う。")[0], (["ハ", "シ", "オ"], 1)),
    (
        "Japanese voice says what is shown",
        lambda: [
            spoken(t) for t in ("俺おなか空いたんですけど。", "何だって言うの？", "金もない。", "実は、鉛筆を数十回。")
        ],
        ["オレオナカスイタンデスケド", "ナンダッテユウノ", "カネモナイ", "ジツワエンピツオスウジュッカイ"],
    ),
    (
        "Japanese kanji of words written in kana",
        lambda: kanji_of("とてもかわいいねこがいる。おいくつですか。友だちだけやっぱり早い。"),
        [("迚も", True), ("可愛い", True), ("猫", False), ("居る", True), ("幾つ", True), ("矢っ張り", True)],
    ),
    (
        "Japanese words that sound alike",
        lambda: kanji_of(
            "お手紙をかく。おはしをください。はしをわたる。ずっとまってるよ。何いってんの。ほっといて。",
            "いって",
            "はし",
            "か",
            "ま",
            "わ",
            "ほ",
        ),
        "書く 箸 橋 渡る 待つ 言う 放っとく".split(),
    ),
    (
        "Japanese words that sound like a particle",
        lambda: kanji_of("雨かな。そうかも。俺より早い。急にでた。", "か", "より", "で"),
        ["出る"],
    ),
    (
        "Japanese readings that need the neighbours",
        lambda: words("三千円と八千円。何だ、頭がいてえ。隣の人、勝ったって。", "say"),
        "さんぜんえん と はっせんえん なん だ あたま が いてえ となり の ひと かった って".split(),
    ),
    (
        "voiceless vowels after a pause",
        lambda: in_kana(
            [(["ハ", "イ"], 1), ([], 0), (["ス", "キ"], 2)],
            [{"text": t, "vowel": v} for t, v in (("ハ", "a"), ("イ", "i"), ("ス", "U"), ("キ", "i"))],
            "はい、好き。",
        ),
        "ハ'イ、_スキ'",
    ),
    (
        "Hebrew to a woman",
        lambda: words("את באה איתי? אני אבוא איתך, מה שלומך?", "roman"),
        ["at", "ba'á", "ití", "aní", "avó", "itákh", "ma", "shlomékh"],
    ),
    (
        "Hebrew forms that fit the word",
        lambda: [f[0] for f in words("היא יכולה. עזבו אותו! הוא עושה 15 שקלים.", "form")],
        [
            "pronoun, 3rd person feminine singular",
            "pa'al modal, feminine singular",
            "pa'al imperative, 2nd person masculine plural",
            "object marker + “him”",
            "pronoun, 3rd person masculine singular",
            "pa'al present, masculine singular",
            "number, masculine",
            "noun, masculine plural",
        ],
    ),
    ("Hebrew names that are words", lambda: names_in(["סער, תביא לארז את הספר.", "יש סערה בים."]), ["סער", "ארז"]),
    (
        "Japanese names and places in talk",
        lambda: words("はなちゃんと上野で会って、市ヶ谷に行く。", "say"),
        ["はな", "ちゃん", "と", "うえの", "で", "あって", "いちがや", "に", "いく"],
    ),
    (
        "Japanese slang and soft commands",
        lambda: words("すげえ！もう帰りな。", "lemma"),
        ["すごい", "もう", "帰る 【かえる】", "な"],
    ),
    (
        "Japanese stressed words",
        lambda: words("っつーわけで、本っ当に最っ高。", "lemma"),
        ["というわけ", "で", "本当 【ほんとう】", "に", "最高 【さいこう】"],
    ),
    (
        "Japanese furigana of a word with kana in it",
        lambda: next(w["ruby"] for w in analyze_ja("吾輩は猫である。")[0]["tokens"] if w["ruby"]),
        [["吾輩", "わがはい"], ["は", ""], ["猫", "ねこ"], ["である", ""]],
    ),
    (
        "Japanese names, houses and wishes",
        lambda: words("ゆいちゃんと田中さんち。ごはんちゃんと。いいな。空いてる?行かないで。", "lemma"),
        [
            "ゆい 【ゆい】",
            "ちゃん",
            "と",
            "田中 【たなか】",
            "さん",
            "んち",
            "ごはん",
            "ちゃんと",
            "いい",
            "な",
            "空く 【あく】",
            "行く 【いく】",
        ],
    ),
    ("Japanese sentences that himotoki cuts wrongly", wrong_cuts, []),
    (
        "lyrics",
        lambda: moved(3),
        (
            ["猫が魚を食べた", "犬は公園で眠る", "鳥が空を飛んでいく", "猫が魚を食べた"],
            [10, 15, 20, 30],
            ["the bird flies away"],
            3.0,
            1.0,
        ),
    ),
]
