"""What form of its dictionary entry a Japanese word has, in words, from himotoki's steps."""

import functools
import re

from .dictionaries import entries, himotoki_db, jmdict, root_of, senses_of, tags


def is_gap(w):
    """Whether himotoki does not know this word."""
    return w.type.name == "GAP"


def kana_of(w):
    return w.kana if isinstance(w.kana, str) else (w.kana or [""])[0]


def seq_of(w):
    return w.seq[0] if isinstance(w.seq, list) else w.seq


VOICE = {5: "Potential: can do", 6: "Passive: is done (to)", 7: "Causative: makes do"}

CAME = "くる: does so and comes (back) here; or has begun to, up to now"
BETTER = [
    (re.compile(pattern), to)
    for pattern, to in (
        (r"\(\(asking\) to do something for one\)", "(does it for me or us)"),
        (r"\(\(asking\) ", "("),
        (r"\(seem to want to\.\.\. \(tai\+sou\)\)", "(seems to want to; or, as た + そうだ: I hear that … did)"),
        (r"^(Imperative \(.*なさい\): do!)", r"\1 (a firm order, to a child or pupil)"),
        (r"^Conjunctive \(~te, progressive\) \([っんい]?(て|で)\)$", "ている: is doing, or the state after it"),
        (r"^とく \(.*", "とく, for ておく: in advance, or leaves it so"),
        (r"^(ちゃう|じゃう) \(.*", r"\1, for てしまう: completely, or to one's regret"),
        (r"^(なきゃ|なくちゃ) \(.*", r"\1, for なければ or なくては: must"),
        (r"^いく \(is becoming.*", "いく: away from here; or from now on"),
        (r"^Negative \(な\).*", "な: don't …!"),
        (r"^くる \(indicates.*", CAME),
        (r"^ん$", "ん, for ない"),
    )
]


@functools.lru_cache(5000)
def last_voice(seq, conjugations):
    """Whether this form is potential, passive or causative: himotoki leaves that out of 行けません."""
    marks = ", ".join(str(int(c)) for c in conjugations)
    row = jmdict(
        f"SELECT p.conj_type FROM conjugation c JOIN conj_prop p ON p.conj_id = c.id "  # noqa: S608  # numbers
        f"WHERE c.seq = :value AND c.id IN ({marks}) ORDER BY c.id, p.id LIMIT 1",
        seq,
    )
    return VOICE.get(row[0][0]) if row else None


def in_order(form, w):
    """himotoki's steps in their order: ます is polite before it is "not"; and the voice that it leaves out."""
    last = w
    while last.components:
        last = last.components[0 if last.alternative else -1]
    out = []
    for step in form:
        name, _, rest = step.partition(" (")
        if not (out and out[-1].startswith("Polite")):
            out.append(step)
        elif name in ("Potential", "Passive", "Causative"):  # not "polite, then can do"
            out.insert(-1, f"{name}: {rest.partition('): ')[2]}")
        elif name == "Imperative":  # なさい is not polite
            out[-1] = step
        else:
            if name == "Negative" and last.conjugations and last.conjugations != "root":
                voice = last_voice(seq_of(last), tuple(last.conjugations))
                if voice and not any(s.startswith(voice[:7]) for s in out):
                    out.insert(-1, voice)
            out.append(step)
    return out


def mended(form, w, pos, after):
    """The steps from the dictionary form to this one, in words: 行け is "can", ます polite, ん "not"."""
    out, text = in_order(form, w), w.text
    came = re.search("[てで](き|来)", text) and not re.search("[てで](いき|行き)", text)  # 買ってきました
    for i, step in enumerate(out):
        if step == VOICE[5] and "v1" in pos and "られ" in text:
            step = "Potential/Passive (られる): can do / is done (to)"
        elif step.startswith("Potential/Passive"):
            if "v1" in pos and "られ" in text:
                step = step.replace("(れ", "(られ")
            elif not {"v1", "vk"} & set(pos) or "られ" not in text:  # 帰れる, 食べれる
                step = step.replace("/Passive", "").replace("can do / is done (to)", "can do")
        if step.startswith("Continuative") and (i + 1 < len(out) or not after.startswith("、")):
            step = step.replace(": and (stem)", ": stem")
        step = step.replace(": and (stem)", ": and")
        for pattern, to in BETTER:
            step = pattern.sub(to, step)
        out[i] = CAME if came and step.startswith("いく:") else step
    return out


def copula(form):
    """だ in this form, in words: だった "was", じゃない "is not"."""
    said = " ".join(form)
    no = "Negative" in said
    if "Provisional" in said or "Conditional" in said:
        return "if it is not" if no else "if it is; as for"
    if "Volitional" in said:
        return "probably (is)"
    if "Conjunctive" in said:
        return "is not, and" if no else "is, and"
    return ("was" if "Past" in said else "is") + " not" * no


def meaning(w, main, seq, after):
    """(entry, its dictionary form if this is an inflected one, senses, form in words)."""
    from himotoki.output.conjugation_display import _get_conjugation_display

    if meant := getattr(w, "meant", None):  # from recut
        return meant[0], None, senses_of(meant[0]), meant[1]
    senses, text = senses_of(seq), w.text
    inflected = bool(main.conjugations) and main.conjugations != "root"
    form = [re.sub(r"^\s*└─ ", "", t).strip() for t in _get_conjugation_display(himotoki_db(), w) if "└─" in t]
    if inflected and senses and len(form) == 1 and form[0].startswith(("Continuative", "Potential", "Adjective Stem")):
        inflected, form = False, []  # 続ける, 切れる and 間違い are words of their own
    if (
        not senses
        and len(form) == 1
        and form[0].startswith("Potential")
        and re.search("[にをが]", text)
        and (own := next((e for e, _ in entries(text) if senses_of(e)), None))
    ):
        return own, None, senses_of(own), []  # 手に入れる, not "can" of 手に入る
    root = root_of(seq) if inflected or not senses else None
    # 見上げた: not only "admirable"; なりたい: not "promoted"
    if root and not (senses and text.endswith(("ください", "下さい"))):
        senses = senses_of(root) or senses
    # 月 is no form of 突く
    if (
        not root
        and (w.alternative or not w.components)
        and len(form) == 1
        and form[0].startswith(("Continuative", "Adjective Stem"))
    ):
        form = []
    return seq, root, senses, mended(form, w, tags(senses), after)
