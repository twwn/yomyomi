"""How Hebrew is spoken: nikud and stress from phonikud, and all that it reads wrongly or
not at all: numbers, dates, prices, abbreviations, single letters, English words."""

import functools
import re
import subprocess
import unicodedata

from .core import once, snapshot
from .wordlist import word_options

MARKS = re.compile(r"[\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7]")


@once
def phonikud():
    import phonikud_onnx
    import phonikud_onnx.model as module
    from tokenizers import Tokenizer

    class LocalTokenizer:  # the package asks the Hub for the unpinned file
        @staticmethod
        def from_pretrained(repo):
            return Tokenizer.from_file(snapshot(repo) + "/tokenizer.json")

    module.Tokenizer = LocalTokenizer
    return phonikud_onnx.Phonikud(snapshot("Phonikud/phonikud-onnx") + "/phonikud-1.0.int8.onnx")


def plain_quotes(text):
    """צה״ל and צה”ל with ", ג׳ורג׳ and ג’ורג’ with ': the models know only these as one word."""
    text = re.sub("(?<=[א-ת])[”“״](?=[א-ת])", '"', text)
    return re.sub("(?<=[א-ת])[’‘׳]", "'", text)


def for_phonikud(text):
    """The same text, letter for letter, without what phonikud trips over: it drops
    ־, ׃, : and ; like nikud, does not speak a word after [, and reads the hyphen in ב-2010 as "minus"."""
    text = text.translate({0x5BE: "-", 0x5C3: ".", 0x5C0: " ", ord("|"): " ", ord("["): "(", ord("]"): ")"})
    text = re.sub(r"[:;](?=\s|$)", ",", text)
    return re.sub(r"(?<=[א-תA-Za-z])-(?=[\dA-Za-z])", " ", text)


WORD = re.compile("[א-ת][א-ת\u0591-\u05c7|'\"]*")
TO_YOU = re.compile("[ושכ]?(?:[לב]|של|אי?ת|אות)ך")  # לָךְ to a woman, but שְׁלוֹמֵךְ
NIKUD = dict(
    w.split("=")
    for w in """סבבה=סַבַּבָּה וואלה=וַואלָה ואללה=וַאלְלָה מניאק=מַנְיָאק באסה=בָּאסָה כפרה=כַּפָּרָה חבר'ה=חֶבְרֶ'ה בוא'נה=בּוֹא'נָה""".split()
)
HERE = re.compile("(?<![א-ת])([א-ת][^\\s]* )?(ה[^א-ת\\s]*נ[^א-ת\\s]*ה)(?![א-ת'\"])[^א-ת\\s,.!?]*")
# תראה לי: show me
SHOW = re.compile(
    "(?<![א-ת])((?:[ושכ][^א-ת\\s]*)?ת[^א-ת\\s]*)\u05b4\u05ab?(?=[^א-ת\\s]*ר[^א-ת\\s]*א[^א-ת\\s]*[היו][^א-ת\\s]* ל[^א-ת\\s]*(?:[יוה]|נ[^א-ת\\s]*ו|ה[^א-ת\\s]*ם)(?![א-ת\"'])[^א-ת\\s]*)"
)
# הנה after them: here, else "here is"
COMES = set("בוא בואי בואו לבוא תבוא תבואי תבואו בא באה באים באתי באת באנו הגיע הגיעה הגיעו עד".split())


def mended_nikud(marked):
    """What both nikud models get wrong."""
    marked = SHOW.sub(lambda m: m[1].replace("\u05ab", "") + "\u05b7", WORD.sub(mended_word, marked))
    return HERE.sub(lambda m: (m[1] or "") + ("הֵנָּה" if bare(m[1] or "") in COMES else "הִנֵּה"), marked)


def mended_word(m):
    word, plain = m[0], re.sub("[^א-ת'\"]", "", m[0])
    if plain in NIKUD:
        return NIKUD[plain]
    letters = LETTER.findall(word)
    if len(letters) > 3 and plain.endswith("ייך") and plain != "חייך":  # with two yods it is always a woman's: עָלַיִךְ
        accent = "\u05ab" * ("\u05ab" in word)
        return (
            "".join(letters[:-4]) + re.sub("[\u05ab\u05b0-\u05bb]", "", letters[-4]) + f"\u05b7{accent}יי\u05b4ך\u05b0"
        )
    # not two shvas
    word = re.sub("\u05b0(?=[^א-ת\\s]*ך\u05b0)", "\u05b8" if TO_YOU.fullmatch(plain) else "\u05b5", word)
    if (
        len(letters) == 4
        and plain[-1] in "יו"
        and "\u05b4" in letters[0]
        and "\u05bc" in letters[1]
        and "\u05b0" in letters[1]
        and any(
            not o.prefix and o.row["morph"].tense == "IMPERATIVE" and o.row["morph"].binyan == "PIEL"
            for o in word_options(plain)
        )
    ):
        word = word.replace("\u05b4", "\u05b7", 1)  # דַּבְּרוּ; "they spoke" is written דיברו
    return word


@functools.lru_cache(5000)
def native(word):
    """Whether the wordlist knows a root for it: loans like אנגלית have none."""
    return any(m.row["root"] and not m.row["loazi_word"] for m in word_options(word)[:3])


def as_spoken(m):
    """A word with its marks: what phonikud leaves out or puts in the wrong place."""
    word = m[0]
    prefix, bar, stem = word.rpartition("|")
    if bar:
        # the prefix is never stressed; be-, not b-
        prefix = re.sub("([בכל]\u05bc?\u05b0)$", "\\1\u05bd", prefix.replace("\u05ab", ""))
        if re.match("[אהחער]", stem):
            prefix = re.sub("מ\u05b4$", "מ\u05b5", prefix)  # me'ába, not mi'ába
        word = prefix + bar + stem
    letters = LETTER.findall(word)
    vowels = [i for i, letter in enumerate(letters) if re.search("[\u05b1-\u05bb\u05c7]|^ו\u05bc", letter)]
    if (
        len(vowels) > 1
        and len(letters) - vowels[-1] == 2
        and letters[-1][0] != "ה"
        and all("\u05b6" in letters[i] for i in vowels[-2:])
        and not any("\u05ab" in l for l in letters[:-2])
    ):
        letters[vowels[-1]] = letters[vowels[-1]].replace("\u05ab", "")  # soféret
        letters[vowels[-2]] = letters[vowels[-2]][0] + "\u05ab" + letters[vowels[-2]][1:]
    for i in range(len(LETTER.findall(prefix)) + 1, len(letters) - 1):  # of two shvas the second is spoken: nisgerá
        if (
            letters[i][-1:] != "\u05bd"
            and all("\u05b0" in letters[k] for k in (i - 1, i))
            and native(re.sub("[^א-ת]", "", word))
        ):
            letters[i] += "\u05bd"
    return "".join(letters)


def spoken_nikud(text):
    """phonikud's marks, without the one for a spoken shva where a letter has a full vowel:
    it makes "baerakevet" of ברכבת."""
    text = re.sub("(?<=[\u05b1-\u05bb\u05c7])\u05bd", "", mended_nikud(phonikud().add_diacritics(text)))
    text = WORD.sub(as_spoken, text)
    # "habriutá"
    return re.sub(
        "([בגדזטילמםןסףפץצקרש][\u05bc\u05c1\u05c2]*)[\u05b7\u05b8\u05ab|]+(?![א-ת\u0591-\u05c7\"'|])", r"\1", text
    )


TO_A_WOMAN = re.compile("(?<![א-ת])(?:[ושכ][^א-ת\\s]*)?א[^א-ת\\s]*\u05b7[^א-ת\\s]*ת(?![א-ת])[^א-ת\\s]*\u05b0")  # אַתְּ
TO_A_MAN = re.compile("(?<![א-ת])[ושכ]{0,2}אתה(?![א-ת])")
# who is spoken to
CALLED = re.compile("(?:^|[,.!?] ?)(?:גברתי?|חמודה|ילדה|נסיכה|מתוקה|יקירתי|אחותי|בובה|אימא|אמא|סבתא) ?(?=[,.!?]|$)")
COME = set("בואי לכי קחי תני שמעי תראי חכי צאי קומי רוצי הקשיבי".split())


def asks_a_woman(word):
    """תגידי and the like."""
    return word in COME or (
        len(word) > 3
        and word[0] == "ת"
        and word[-1] == "י"
        and all(o.row["morph"].tense == "FUTURE" for o in word_options(word)[:3])
        and bool(word_options(word))
    )


def as_to_a_woman(texts):
    """שלומך and אמרת in a text that speaks to a woman and nowhere says אתה: shlomékh, amárt. The models take them for a man's."""
    plain = MARKS.sub("", " ".join(texts)).replace("|", "")
    if TO_A_MAN.search(plain) or not (
        any(map(TO_A_WOMAN.search, texts))
        or CALLED.search(plain)
        or any(map(asks_a_woman, re.findall("[א-ת]+", plain)))
    ):
        return texts

    def word(m):
        *front, before, last = ["", "", *LETTER.findall(m[0])]
        if "\u05b8" not in last:
            return m[0]
        if last[0] == "ת":
            return "".join(front) + before + re.sub("\u05b8", "\u05b0", last)
        if last[0] != "ך":
            return m[0]
        accent = "\u05ab" * ("\u05ab" in last)
        if before == "י" and "\u05b6" in front[-1]:  # עָלַיִךְ
            return "".join(front).replace("\u05b6", "\u05b7") + "י\u05b4ך\u05b0"
        if before[0] in "יו" and "\u05b0" not in before:  # אָחִיךְ, כָּמוֹךְ
            return "".join(front) + before + "ך\u05b0"
        if re.search("[\u05b5\u05b8]", before):  # שְׁלוֹמֵךָ
            return "".join(front) + before + "ך\u05b0"
        if "\u05b0" not in before:
            return m[0]
        vowel = "\u05b8" if TO_YOU.fullmatch(bare(m[0])) else "\u05b5"
        return "".join(front) + before[0] + accent + re.sub("[\u05b0\u05bd]", "", before[1:]) + vowel + "ך\u05b0"

    return [WORD.sub(word, text) for text in texts]


# --- tables -------------------------------------------------------------------
LETTER = re.compile("[א-ת][^א-ת]*")  # with its marks
FINAL = {"ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ"}
LETTER_NAMES = dict(
    zip(
        "אבגדהוזחטיכלמנסעפצקרשת",
        (
            "ʔˈalef bˈet ɡˈimel dˈalet hˈej vˈav zˈajin χˈet tˈet jˈud kˈaf lˈamed mˈem nˈun sˈameχ ʔˈajin pˈej tsˈadi "
            "kˈuf ʁˈeʃ ʃˈin tˈav"
        ).split(),
    )
)
# English sounds as an Israeli says them: the voice knows only those of Hebrew
ENGLISH = [
    ("ɑː(?!ɹ)", "o"),
    ("ː|ˌ|ʲ|\u0329", ""),
    ("eɪ", "ej"),
    ("aɪ", "aj"),
    ("ɔɪ", "oj"),
    ("aʊ", "au"),
    ("oʊ|əʊ", "o"),
    ("ɚ|ɝ", "eʁ"),
    ("[æɛəɜ]", "e"),
    ("[ʌɐɑ]", "a"),
    ("[ɪᵻ]", "i"),
    ("ʊ", "u"),
    ("[ɔɒ]", "o"),
    ("ɹ|r", "ʁ"),
    ("ɾ|ʔ", "t"),
    ("θ", "t"),
    ("ð", "d"),
    ("ŋ(?=[kɡ])", "n"),
    ("ŋ", "nɡ"),
    ("ɫ", "l"),
    ("ˈ([^aeiou]+)", r"\1ˈ"),
]
UNITS = {"$": "דולר", "₪": "שקל", "€": "אירו", "%": "אחוז"}
# Abbreviations that are read in full, unlike צה"ל; a prefix may stand before them
IN_FULL = {
    'ד"ר': "דוקטור",
    "פרופ'": "פרופסור",
    "גב'": "גברת",
    "ר'": "רבי",
    'עו"ד': "עורך דין",
    'רו"ח': "רואה חשבון",
    'ח"כ': "חבר כנסת",
    'ע"י': "על ידי",
    'עפ"י': "על פי",
    'ע"פ': "על פי",
    'אח"כ': "אחר כך",
    'בד"כ': "בדרך כלל",
    'סה"כ': "סך הכול",
    'ע"ש': "על שם",
    'ש"ח': "שקל",
    "עמ'": "עמוד",
    "מס'": "מספר",
    'ק"מ': "קילומטר",
    'ק"ג': "קילוגרם",
    'ס"מ': "סנטימטר",
    'מ"ר': "מטר רבוע",
    'קמ"ש': "קילומטר לשעה",
    'ת"א': "תל אביב",
    'ארה"ב': "ארצות הברית",
    'ב"ש': "באר שבע",
    'ביה"ס': "בית הספר",
    'בי"ס': "בית ספר",
    'ביה"ח': "בית החולים",
    'בי"ח': "בית חולים",
    'בע"מ': "בערבון מוגבל",
    'מו"מ': "משא ומתן",
    'חו"ל': "חוץ לארץ",
    "רח'": "רחוב",
    "שד'": "שדרות",
    "קב'": "קבוצת",
    "אונ'": "אוניברסיטת",
    "חב'": "חברת",
    "נק'": "נקודות",
    "וכו'": "וכולי",
    "וגו'": "וגומר",
    "וכד'": "וכדומה",
    "טל'": "טלפון",
    "דק'": "דקות",
    'לפנה"ס': "לפני הספירה",
}
SHORT = re.compile(
    "(?<![א-ת\"'])([ושהבלמכ]{0,3}?)(" + "|".join(sorted(IN_FULL, key=len, reverse=True)) + ")(?![א-ת\"'])"
)
# prefixes before a number or English
ALONE = {"ו": "ve", "ה": "ha", "ב": "be", "כ": "ke", "ל": "le", "מ": "mi", "ש": "ʃe"}
# Several of them, with the hyphen: מה-iPhone. Without it, מה is "what"; של- is a word of its own
SEVERAL = re.compile("(?<![א-ת\"'])(?=[א-ת]{2})(ו?(?:ל?כש|ש)?(?:[בכל]|מ?ה?))(?<!של)[-\u05be](?=[\\dA-Za-z])")
# Numbers in IPA, masculine and feminine: phonikud knows only the feminine ones
ONES = {
    True: "ʔˈefes ʔeχˈad ʃnˈajim ʃloʃˈa ʔaʁbaʔˈa χamiʃˈa ʃiʃˈa ʃivʔˈa ʃmonˈa tiʃʔˈa ʔasaʁˈa".split(),
    False: "ʔˈefes ʔaχˈat ʃtˈajim ʃalˈoʃ ʔˈaʁba χamˈeʃ ʃˈeʃ ʃˈeva ʃmˈone tˈeʃa ʔˈeseʁ".split(),
}
TEENS = {
    True: "ʔaχˈad ʃnˈejm ʃloʃˈa ʔaʁbaʔˈa χamiʃˈa ʃiʃˈa ʃivʔˈa ʃmonˈa tiʃʔˈa".split(),
    False: "ʔaχˈat ʃtˈem ʃlˈoʃ ʔaʁbˈa χamˈeʃ ʃˈeʃ ʃvˈa ʃmonˈe tʃˈa".split(),
}
TENS = "ʔesʁˈim ʃloʃˈim ʔaʁbaʔˈim χamiʃˈim ʃiʃˈim ʃivʔˈim ʃmonˈim tiʃʔˈim".split()
HUNDREDS = "mˈeʔa matˈajim ʃlˈoʃ ʔaʁbˈa χamˈeʃ ʃˈeʃ ʃvˈa ʃmonˈe tʃˈa".split()
THOUSANDS = "ʔˈelef ʔalpˈajim ʃlˈoʃet ʔaʁbˈaʔat χamˈeʃet ʃˈeʃet ʃivʔˈat ʃmonˈat tiʃʔˈat ʔasˈeʁet".split()
MONTHS = "ינואר פברואר מרץ אפריל מאי יוני יולי אוגוסט ספטמבר אוקטובר נובמבר דצמבר".split()
COUNTED_NOT = set("עד ועד עם אם על כל את של אל בין אחרי כבר רק גם כי אין מתוך מול לכל או".split())  # also nouns
ORDINALS = "ראשון שני שלישי רביעי חמישי שישי שביעי שמיני תשיעי עשירי".split()
# Common words that phonikud stresses or reads wrongly
WORDS = dict(
    w.split("=")
    for w in """
habajtˈa=habˈajta haχutsˈa=haχˈutsa ʔaχoʁˈa=ʔaχˈoʁa hatsidˈa=hatsˈida jaminˈa=jamˈina semolˈa=smˈola tsafonˈa=tsafˈona
daʁomˈa=daʁˈoma mizʁaχˈa=mizʁˈaχa maʔaʁavˈa=maʔaʁˈava ʔaʁtsˈa=ʔˈaʁtsa baʔˈu=bˈaʔu kamˈu=kˈamu ʃaʁˈu=ʃˈaʁu sˈelet=salˈat
sˈalet=salˈat pitˈa=pˈita pitsˈa=pˈitsa limˈonda=limonˈada plafˈel=falˈafel malpfˈon=melafefˈon ʔˈotobˈus=ʔˈotobus
ɡitaʁˈa=ɡitˈaʁa psˈanteʁ=psantˈeʁ χefˈa=χˈejfa ʔameʁikˈa=ʔamˈeʁika ʔejʁopˈa=ʔejʁˈopa meʁˈets=mˈeʁts ʔuχˈel=ʔoχˈel
ʃlomeχˈa=ʃlomˈeχ kamˈa=kˈama ʔˈiʃa=ʔiʃˈa sabˈa=sˈaba knˈu=kanˈu kˈanu=kanˈu ʃχˈena=ʃχenˈa taχˈelet=tχˈelet betˈen=bˈeten
kovˈa=kˈova bimakˈom=bimkˈom tifχˈed=tifχˈad ʔuʁˈit=ʔoʁˈit kvsˈa=kivsˈa kavsˈa=kivsˈa kabasˈa=kivsˈa ɡeʁˈam=ɡʁˈam
septembˈeʁ=septˈembeʁ ʔoktobˈeʁ=ʔoktˈobeʁ novembˈeʁ=novˈembeʁ detsembˈeʁ=detsˈembeʁ savtˈa=sˈavta ʔabˈa=ʔˈaba dodˈa=dˈoda
majˈim=mˈajim ʔejfˈo=ʔˈejfo haʔelˈa=haʔˈele peʁofˈesoʁ=pʁofˈesoʁ ʃekˈel=ʃˈekel bejaχˈad=bejˈaχad talmidimˈa=talmidˈim
tˈafel=tafˈel noʔaχˈaʁ=neʔaχˈeʁ kˈoma=komˈa ʁˈaɡlo=ʁaɡlˈo ˈuʃnej=uʃnˈej kilˈoɡʁam=kiloɡʁˈam ˈuʃtej=uʃtˈej hafsekˈa=hafsakˈa kvesˈa=kivsˈa tavoʔˈi=tavˈoʔi tavoʔˈu=tavˈoʔu
javoʔˈu=javˈoʔu jadʔˈa=jadˈa χˈalon=χalˈon ʔunivˈeʁsitat=ʔuniveʁsˈitat ʔunivˈeʁesitat=ʔuniveʁsˈitat ʃlˈet=ʃˈelet tidʔˈu=tedʔˈu tidʔˈi=tedʔˈi bˈaʁaz=bˈeʁez ʃnˈem=ʃnˈejm hˈine=hinˈe henˈa=hˈena tsʁˈiχa=tsʁiχˈa ʃavˈi=ʃvˈi
""".split()
)
WORDS_WRONG = re.compile("(?<![^\\W])((?:[uv]e?|ha|ba|la|ka|be|le|ke|mi|me|ʃe)*?)(" + "|".join(WORDS) + ")(?![ˈ\\w])")
SPELLED = dict(
    w.split("=")
    for w in """
תשפ"ה=taʃpˈe תשפ"ו=taʃpˈav תשפ"ז=taʃpˈaz
אמא=ʔˈima אימא=ʔˈima אבא=ʔˈaba סבא=sˈaba סבתא=sˈavta דנה=dˈana ק"ג=kiloɡʁˈam אוניברסיטה=ʔuniveʁsˈita אוניברסיטת=ʔuniveʁsˈitat
מע"מ=maʔˈam ד"ש=dˈaʃ גאוגרפיה=ɡeʔoɡʁˈafja גיאוגרפיה=ɡeʔoɡʁˈafja קפיטריה=kafetˈeʁja המבורגר=hambˈuʁɡeʁ קטשופ=kˈetʃop
בייגלה=bˈejɡale שניצל=ʃnˈitsel פירה=piʁˈe טחינה=tχˈina חומוס=χˈumus ריבה=ʁibˈa מלפפון=melafefˈon מלפפונים=melafefonˈim
תפוח=tapˈuaχ אננס=ʔˈananas מנגו=mˈanɡo נענע=nˈaʔana יוגורט=jˈoɡuʁt מיונז=majonˈez פופקורן=pˈopkoʁn גרמניה=ɡeʁmˈanja
איטליה=ʔitˈalja רוסיה=ʁˈusja אנגליה=ʔˈanɡlija הונגריה=hunɡˈaʁja סוריה=sˈuʁja טורקיה=tˈuʁkija אוסטרליה=ʔostʁˈalja קנדה=kˈanada
אפריקה=ʔˈafʁika אוקראינה=ʔukʁaʔˈina לונדון=lˈondon מוסקבה=mˈoskva רומא=ʁˈoma ברצלונה=baʁtselˈona הולנד=hˈoland בלגיה=bˈelɡja
שוודיה=ʃvˈedja נורווגיה=noʁvˈeɡja מקסיקו=mˈeksiko קובה=kˈuba אתיופיה=ʔetjˈopja מרוקו=maʁˈoko נתניה=netˈanja
הרצליה=heʁtselˈija נצרת=natsˈeʁet עכו=ʔˈako צפת=tsfˈat צ'כיה=tʃˈeχja מדפסת=madpˈeset ברכיים=biʁkˈajim אצבע=ʔˈetsba
ג'ירפה=dʒiʁˈafa זברה=zˈebʁa נמלה=nemalˈa נהגת=nahˈeɡet פיזיקה=fˈizika יוגה=jˈoɡa סופרמרקט=supeʁmˈaʁket גרם=ɡʁˈam
משלוח=miʃlˈoaχ וואו=vˈau כובע=kˈova התחילה=hitχˈila סיימתי=sijˈamti ג'ינס=dʒˈins צ'יפס=tʃˈips פיג'מה=pidʒˈama ז'קט=ʒakˈet
ארטיק=ʔˈaʁtik קרטיב=kaʁtˈiv במבה=bˈamba ביסלי=bˈisli קורנפלקס=kˈoʁnfleks פלאפון=pˈelefon סטודיו=stˈudjo וילה=vˈila
ג'ונגל=dʒˈunɡel אמבולנס=ʔˈambulans טקסי=tˈaksi פנצר=pˈantʃeʁ ברקס=bʁˈeks טוסט=tˈost סושי=sˈuʃi ספגטי=spaɡˈeti בורקס=buʁˈekas
שווארמה=ʃavˈaʁma לאפה=lˈafa ממרח=mimʁˈaχ נוטלה=nutˈela וניל=vanˈil קקאו=kakˈau אפרסק=ʔafaʁsˈek אבוקדו=ʔavokˈado כרוב=kʁˈuv
שמפו=ʃˈampo דאודורנט=deʔodoʁˈant אמבטיה=ʔambˈatja מגהץ=maɡhˈets מיקסר=mˈikseʁ בלנדר=blˈendeʁ מיקרוגל=mikʁoɡˈal טוסטר=tˈosteʁ
סוויטה=svˈita קוסקוס=kˈuskus אאודי=ʔˈaudi ספייר=spˈejʁ ספיישלס=spˈejʃels ביי=bˈaj כזאתי=kazˈoti תומר=tˈomeʁ מיטל=mejtˈal
וילון=vilˈon סוללה=solelˈa אוזנייה=ʔoznijˈa דוור=davˈaʁ חנוכייה=χanukijˈa סופגנייה=sufɡanijˈa לולב=lulˈav
סבבה=sabˈaba וואלה=wˈala ואללה=wˈala מניאק=mˈanjak באסה=bˈasa כפרה=kapaʁˈa חבר'ה=χˈevʁe בוא'נה=bˈona
""".split()
)
SPELLED_WORD = re.compile("([ושהבלמכ]{0,3}?)(" + "|".join(SPELLED) + ")")


# --- single words and numbers -------------------------------------------------
def number_sounds(n, masculine):
    """For 0 to 999,999."""
    parts, rest = [], n % 1000
    if n >= 11000:
        parts += [number_sounds(n // 1000, True), "ʔˈelef"]
    elif n >= 1000:
        parts += [THOUSANDS[n // 1000 - 1]] + ["ʔalafˈim"] * (n >= 3000)
    if rest >= 100:
        parts += [HUNDREDS[rest // 100 - 1]] + ["meʔˈot"] * (rest >= 300)
        rest %= 100
    if rest > 20 and rest % 10:
        parts.append(TENS[rest // 10 - 2])
        rest %= 10
    elif rest >= 20:
        parts, rest = [*parts, ("ve" if parts else "") + TENS[rest // 10 - 2]], 0
    if rest > 10:
        last = f"{TEENS[masculine][rest - 11]} {'ʔasˈaʁ' if masculine else 'ʔesʁˈe'}"
    else:
        last = ONES[masculine][rest] if rest or not parts else ""
    if last:
        parts.append(("u" if last.startswith(("ʃn", "ʃt", "ʃlo", "ʃmo")) else "ve") * bool(parts) + last)
    return " ".join(parts)


# After a number these stay in the singular; other nouns in the singular are not what is counted: ב-9 שיעור
UNCHANGED = set(
    """איש נפש פעם יום שנה שעה דקה חודש אלף מיליון מיליארד אחוז שקל דולר אירו לירה פאונד ין קילו קילוגרם גרם טון
ליטר מטר קילומטר סנטימטר מילימטר מייל שבועות מעלות""".split()
)


def counted(number, noun):
    """The number before this noun in IPA, "" to leave it to phonikud."""
    if noun[:1] == "ב" and noun[1:] in MONTHS and 1 <= number <= 31:  # 3 בינואר
        return number_sounds(number, True)
    # years; an address: 25, Tel Aviv
    if number < 1 or number > 999999 or 1900 < number < 2100 or noun == "תל" or noun in COUNTED_NOT:
        return ""
    gender = (
        "MASCULINE"
        if noun in ("שבועות", "איש", "אלף")
        else next(
            (
                m.row["morph"].gender
                for m in word_options(noun)
                if not m.prefix
                and not m.row["aramaic"]
                and m.row["morph"].pos == "NOUN"
                and (number == 1 or noun in UNCHANGED or m.row["morph"].number in ("PLURAL", "DUAL"))
            ),
            None,
        )
    )
    if gender not in ("MASCULINE", "FEMININE"):
        return ""
    masculine = gender == "MASCULINE"
    if number == 1:
        return "ʔeχˈad" if masculine else ""
    if number == 2:
        return "ʃnˈej" if masculine else "ʃtˈej"
    return number_sounds(number, masculine)


def ordinal(m):
    """המקום ה-1, הקומה ה-5."""
    word, n = m[1], int(m[2])
    for k in range(1, len(word) - 1):  # הבן: ה and בן, not הב and ן
        if not re.fullmatch("[ושכמ]*[הבל]", word[:k]):
            continue
        for option in word_options(word[k:]):
            morph = option.row["morph"]
            if (
                not option.prefix
                and morph.pos == "NOUN"
                and option.row["lex_maleh"] == word[k:]
                and morph.gender in ("MASCULINE", "FEMININE")
            ):
                return f"{word} ה{ORDINALS[n - 1]}" + (
                    {1: "ה", 2: "יה"}.get(n, "ת") if morph.gender == "FEMININE" else ""
                )
    return m[0]


def several(prefixes):
    """The sounds of prefixes before a number or English: מה is "meha"."""
    return "".join(ALONE[c] for c in prefixes).replace("miha", "meha").replace("keʃe", "kʃe")


def is_infinitive(word):
    return any(m.row["morph"].tense == "TOINFINITIVE" and m.morph_anchor for m in word_options(word))


def spelled(marked):
    """The sounds of a word phonikud does not know, "" for others."""
    m = SPELLED_WORD.fullmatch(re.sub("[^א-ת'\"]", "", marked))
    if not m:
        return ""

    def prefix(letter):
        if letter.startswith("ו\u05bc"):
            return "u"
        if letter[0] == "מ" and m[2][0] in "אהחער":
            return "me"
        article = letter[0] in "בלכ" and re.search("[\u05b7\u05b8]", letter)  # hidden in the vowel
        return ALONE[letter[0]][:-1] + "a" if article else ALONE[letter[0]]

    return "".join(map(prefix, LETTER.findall(marked)[: len(m[1])])) + SPELLED[m[2]]


@functools.lru_cache(1000)
def english(word):
    try:
        run = subprocess.run(
            ["espeak-ng", "-q", "--ipa", "-v", "en-us", "--", word], capture_output=True, text=True, timeout=5
        )
    except OSError, subprocess.TimeoutExpired:
        return ""
    ipa = " ".join(run.stdout.split())
    for sound, ours in ENGLISH:
        ipa = re.sub(sound, ours, ipa)
    return re.sub("[^a-zʁʃʒɡˈ ]", "", ipa)


def letters_of(marked):
    """Letter by letter, for an abbreviation that phonikud reads without a vowel: מע"מ, י"א."""
    from phonikud import phonemize

    if re.search("[aeiou]", phonemize(marked)):
        return ""
    return " ".join(LETTER_NAMES[FINAL.get(c, c)] for c in re.findall("[א-ת]", marked))


def corrected(ipa):
    ipa = WORDS_WRONG.sub(lambda m: m[1] + WORDS[m[2]], ipa)
    ipa = re.sub("(?<=[^\\Wχk])ajˈim(?!\\w)", "ˈajim", ipa)  # shamáyim, but khayím
    ipa = re.sub("([uoi])ˈaχ(?!\\w)", r"ˈ\1aχ", ipa)  # tapúakh
    ipa = re.sub("(?<!\\w)laχˈa(?!\\w)", "leχˈa", ipa)  # to you
    ipa = re.sub("(^|[,.!?] )ʃavˈu(?= ʃnijˈa| ʁˈeɡa| pˈo| kˈan| beʃˈeket| bevakaʃˈa|[,.!?]|$)", r"\1ʃvˈu", ipa)  # sit
    return re.sub("(?<!\\w)ʁˈatsu(?! mahˈeʁ| habˈajta| ʔaχaʁˈej| ʔˈel| haχˈutsa| l)", "ʁatsˈu", ipa)  # wanted, not ran


# --- whole sentences ----------------------------------------------------------
def price(m):
    shekels, agorot, unit = m.groups()
    return f"{shekels} {unit}" + (f" ו-{int(agorot)}" if int(agorot) else "")


IN_WORDS = [
    (re.compile(pattern), to)
    for pattern, to in (  # one after the other, before the nikud
        (SHORT, lambda m: m[1] + IN_FULL[m[2]]),
        (SEVERAL, r"\1- "),  # the blank keeps the hyphen until the prefixes get their sounds
        (
            r"(?<![\d.])(\d{1,2})\.(1[0-2]|0?[1-9])\.(\d{4})(?![\d.]\d)",
            lambda m: f"{int(m[1])} ב{MONTHS[int(m[2]) - 1]} {m[3]}",
        ),
        ("[\u2044/](?=[24](?!\\d))", "/"),
        (r"(?<=\d) 1/2(?![\d/])", " וחצי"),
        (r"(?<![\d/])(?:1/2|1/4|3/4)(?![\d/])", lambda m: {"1/2": "חצי", "1/4": "רבע", "3/4": "שלושת רבעי"}[m[0]]),
        ("(?<=[א-ת]{2})/(?=[א-ת])", " "),
        (r"(?<![א-ת])([א-ת]+) ה-(10|[1-9])(?![\d:%]|[.,]\d)(?! [א-ת]+(?:ים|ות)(?![א-ת]))", ordinal),
        (r"(?<=\d),(?=\d{3}(?!\d))", ""),  # 5,000 is not spoken otherwise
        # 2:1, 25:99
        (r"(?<=\d),(?=\d)|(?<=\d):(?=\d(?!\d)|[6-9]\d|\d{3})|(?<=2[4-9]):(?=\d)|(?<=[3-9]\d):(?=\d)", ", "),
        (r"(?<!\d)(?<!\d\s)([$₪€])\s?(\d+(?:\.\d+)?(?: (?:אלף|מיליון|מיליארד)(?![א-ת]))?)", r"\2 \1"),
        (r"(?<![\d.])(\d+)\.(\d\d) ?([$₪€]|שקל(?:ים)?(?![א-ת]))", price),
        ("[$₪€%]", lambda m: f" {UNITS[m[0]]}"),  # phonikud knows them only without a comma behind
    )
]


def given(sounds):
    """phonikud's notation for sounds that are given: [word](/sounds/)."""
    return f" [x](/{sounds}/) " if sounds else " "


def known(sounds_of):
    """A replacement that leaves alone what `sounds_of` has no sounds for."""
    return lambda m: given(sounds) if (sounds := sounds_of(m)) else m[0]


def bare(marked):
    return re.sub("[^א-ת]", "", marked)


def digits(m):
    names = {"*": "koχavˈit", "-": ","}
    return given(" ".join(names.get(c) or ONES[False][int(c)] for c in m[0]).replace(" ,", ","))


def they_ran(m):
    """רצו is "wanted" before an infinitive, else "ran"."""
    return m[2] and ("ve" if m[1] else "") + ("ʁatsˈu" if is_infinitive(bare(m[2])) else "ʁˈatsu")


_latin = "[A-Za-z\u0300-\u036f]+"
_marks = rf"(?:\||{MARKS.pattern})*"
_start = rf"(?<![א-ת\"'|]|{MARKS.pattern})"
GIVEN = [
    (re.compile(pattern), to)
    for pattern, to in (  # the same, in the text with nikud
        (rf"{_latin}(?:['’.&-]{_latin})*", lambda m: given(english(unicodedata.normalize("NFC", m[0])))),
        (r"(?<![\d-])(\*\d{3,5}|0\d{1,2}-?\d{3}-?\d{4}|0\d{3}-\d{6}|1-?[578]00-?\d{3}-?\d{3})(?![\d-])", digits),
        # א.ב. יהושע and ת.ז., but not the end of a word; כיתה א'
        (
            rf"{_start}([א-ת]){_marks}(?:\.(?=\s?[א-ת])|'(?![א-ת]))|(?<=\.)([א-ת]){_marks}\.",
            known(lambda m: LETTER_NAMES.get(m[1] or m[2])),
        ),
        (
            rf"(?<![\d.,:/א-ת-])(\d{{1,6}}) +(?=((?:[א-ת]{_marks}){{2,}})(?![\"'א-ת]))",
            known(lambda m: counted(int(m[1]), bare(m[2]))),
        ),
        (
            rf"{_start}((?:[והבכלמש]{_marks}){{2,}})- +(?=\d|\[x\])",
            known(lambda m: several(bare(m[1])) if SEVERAL.match(bare(m[1]) + "-1") else ""),
        ),
        (rf"{_start}(ו?){_marks}([והבכלמש]){_marks} (?=\d| ?\[x\])", lambda m: given((m[1] and "ve") + ALONE[m[2]])),
        (
            rf"(?<![א-ת'\"|]|{MARKS.pattern})(?:[א-ת]{_marks}['\"]?)+",
            known(lambda m: spelled(m[0]) or ('"' in m[0] and letters_of(m[0]))),
        ),
        (rf"{_start}(ו?){_marks}ר{_marks}צ{_marks}ו{_marks} (?=(ל(?:[א-ת]|{_marks})+)?)", known(they_ran)),
    )
]


def hebrew_sounds(text):
    """What to say, in IPA. phonikud drops capital letters and speaks a single letter as a
    bare consonant."""
    from phonikud import phonemize

    text = plain_quotes(MARKS.sub("", unicodedata.normalize("NFKD", text)))
    for pattern, to in IN_WORDS:
        text = pattern.sub(to, text)
    (text,) = as_to_a_woman([spoken_nikud(for_phonikud(text))])
    for pattern, to in GIVEN:
        text = pattern.sub(to, text)
    ipa = corrected(phonemize(text))
    ipa = re.sub("ˈ?ʃˈ?tm(?= )", "ʃtˈem", ipa)  # phonikud's 12 lacks a vowel
    ipa = re.sub("(?<![^ ])((?:ve|ha|be|ke|le|m[ei]|k?ʃe){1,5}) +", r"\1", ipa)  # those from ALONE have no stress
    return re.sub(r" +(?=[ ,.?!])", "", ipa)
