"""Checking a sentence the learner wrote in a language they're learning, with the local model.

The model only writes the corrected sentence; code compares it with the learner's. That caught far more than asking it
to list mistakes, and temperature 0 with no presence penalty matters (a penalty on repeated words garbles a repeated
sentence). A change that adds or swaps a content word gets a second look: really wrong, or only worded differently?
Tested on 100 sentences plus unseen sets, 2026-12-22. What the model tends to get wrong is in the app's data, not here:
`notes/<language>.md`, read into the prompt. Add to it when it slips."""
from __future__ import annotations

import difflib
import itertools
import json
import re

from . import claude, db, llm

EXACT = {"temperature": 0, "presence_penalty": 0.0}

# Grammar words: changing one is grammar, not wording, so it never gets the second look.
SMALL = {"german": set("""der die das den dem des ein eine einen einem einer eines kein keine keinen keinem keiner
mein meine meinen meinem meiner ich du er sie es wir ihr mich dich ihn uns euch mir dir ihm ihnen sich in im ins an am
ans auf aus von vom zu zum zur nach bei beim mit für über um durch vor seit bis gegen ohne neben unter zwischen als wie
wenn ob dass weil denn deshalb trotzdem und aber bin bist ist sind seid war waren hatte hatten habe hast hat haben habt
werde wird werden wurde wurden wäre hätte würde könnte""".split())}
JOINED = set("am im ans ins zum zur vom beim".split())   # a preposition with its article


def norm(s: str) -> str:
    """For comparing: punctuation and spacing don't count."""
    return re.sub(r"\s+", " ", re.sub(r"[.,!?;:\"„“”‚‘*()–—]", " ", s)).strip()


def same(a: str, b: str) -> bool:
    """Right, going by the words. Capitals, umlauts and ss for ß are only spelling (shown, but not marked wrong), unless the umlaut makes
    another verb form: hatte/hätte."""
    return _plain(a) == _plain(b)


def _plain(s: str, umlauts: bool = True) -> str:
    """`umlauts`: keep the ones that make another verb form."""
    s = norm(s).lower().replace("ß", "ss")
    return " ".join(w if umlauts and re.match("hätt|würd|könnt|müsst", w) else w.translate(str.maketrans("äöü", "aou"))
                    for w in s.split())


def _judge(mine: str, clean: str, spelling: list[str]) -> dict:
    """{right, slips}: right if nothing but spelling is off, and then the words that were misspelled."""
    known = {x.lower() for x in spelling}
    a, b = norm(mine).split(), norm(clean).split()
    right = same(mine, clean) or len(a) == len(b) and all(same(x, y) or y.lower() in known for x, y in zip(a, b))
    return {"right": right, "slips": [y for i, (x, y) in enumerate(zip(a, b)) if (x != y if i else x.lower() != y.lower())]
            if right and len(a) == len(b) else []}


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if norm(s)]


def _notes(language: str) -> str:
    p = db.DATA_DIR / "notes" / f"{language.lower()}.md"
    return "\n\n" + p.read_text() if p.exists() else ""


def _reworded(language: str, mine: str, clean: str) -> bool:
    small = SMALL.get(language.lower(), set())
    a, b = norm(mine).lower().split(), norm(clean).lower().split()
    gone, new = [w for w in a if w not in b], [w for w in b if w not in a and w not in small]
    return any(all(difflib.SequenceMatcher(None, w, v).ratio() < 0.5 for v in gone) for w in new)


def fix(language: str, mine: str, english: str = "") -> str:
    """The learner's sentence, corrected; the same sentence when nothing is wrong."""
    mine = " ".join(mine.split())
    L = language.capitalize()
    line = f"English: {english}\n" if english else ""
    system = (f"You check one {L} sentence from an A2 learner{', who wrote it from an English line' if english else ''}. "
              f"Reply with their sentence in correct {L} and nothing else. Change only what is actually wrong: word "
              "order, case, endings, verb forms, wrong words, spelling. Keep correct alternatives, informal words and "
              f"other phrasings as they are. If nothing is wrong, repeat it unchanged.{_notes(language)}")
    got = llm.answer([{"role": "system", "content": system},
                      {"role": "user", "content": f"{line}Learner: {mine}"}],
                     max_tokens=40 + 3 * len(mine.split()) * 2, **EXACT).split("\n")[0].strip()
    got = re.sub(r"^Learner:\s*", "", got)
    if not set(norm(mine).lower().split()) & set(norm(got).lower().split()):   # a remark, not the sentence
        return mine
    if same(mine, got) or not _reworded(language, mine, got):
        return got
    system = (f"You are a fair {L} teacher. A learner wrote a sentence{' from an English line' if english else ''}, and "
              "a checker changed it. Decide whether the learner's sentence has a real mistake (grammar, case, ending, "
              "word order, verb form, spelling, wrong word order after denn/weil/dass, mehr + gern, or a word with the "
              f"wrong meaning), or is correct {L} that the checker only worded differently. Short forms, other words "
              "with a similar meaning, and leaving out small words like \"schon\" or \"gut\" are correct. Answer with "
              "one word: WRONG or FINE.")
    said = llm.answer([{"role": "system", "content": system},
                       {"role": "user", "content": f"{line}Learner: {mine}\nChecker: {got}"}], max_tokens=4, **EXACT)
    return mine if "FINE" in said.upper() else got


def hint(language: str, mine: str, clean: str, english: str, again: bool) -> str:
    """Point at the spot and ask, without giving the answer. The second hint is plainer."""
    system = (f"You help an A2 {language.capitalize()} learner fix their own sentence. You're given their sentence and "
              "the correct one, which they can't see. Give one short hint in English, at most 25 words. If one thing "
              "is wrong, quote the wrong words and ask a question that leads to the rule. If several are, name each "
              "spot in a few words. A wrong word: say what it means. Never write the correct word or form."
              + (" They've had one hint and still have it wrong, so now state the rule plainly." if again else ""))
    text = llm.answer([{"role": "system", "content": system},
                       {"role": "user", "content": f"English: {english}\nLearner: {mine}\nCorrect: {clean}"}],
                      max_tokens=90, **EXACT)
    return re.sub(r"^\W*Hint\W+", "", text)


def reason(language: str, mine: str, clean: str) -> str:
    if _plain(mine, umlauts=False) == _plain(clean, umlauts=False):
        return "Umlaut: " + ", ".join(y for x, y in zip(norm(mine).split(), norm(clean).split()) if not same(x, y))
    system = (f"A learner's {language.capitalize()} sentence was corrected. Say why in one line of plain English, at "
              "most 20 words: the rule behind the change. No praise, and don't repeat the sentence.")
    return llm.answer([{"role": "system", "content": system},
                       {"role": "user", "content": f"Learner: {mine}\nCorrect: {clean}"}], max_tokens=70, **EXACT)


LINE = {"type": "object", "properties": {
    "clean": {"type": "string"},
    "spelling": {"type": "array", "items": {"type": "object", "properties": {
        "mine": {"type": "string"}, "right": {"type": "string"}}, "required": ["mine", "right"]}},
    "hint": {"type": "array", "items": {"type": "object", "properties": {
        "words": {"type": "array", "items": {"type": "string"}}, "text": {"type": "string"}}, "required": ["words", "text"]}},
    "why": {"type": "string"}},
        "required": ["clean", "spelling", "hint", "why"]}


def line(language: str, english: str, mine: str, tries: list[dict] = (), practised: str = "", slight: list[dict] = ()) -> dict:
    """One try at an English line: {clean, right, slips, hint, marked, why}. The hint's points are numbered, and `marked` has
    the try with those numbers on the words they're about (`_marked`). `tries`: the ones before it; a word still wrong after a
    hint is written out (`_write_out`). What an earlier try was corrected to is right without asking again. `practised`: the
    correct sentence they worked out before, if they're writing it from memory. `slight`: what was only slightly off in it then (`ease`):
    they've been told, so it isn't wrong now either. By Claude; `fix`, `hint` and `reason` above if it can't."""
    eased = put_right(mine, slight)
    if clean := next((t["clean"] for t in reversed(tries) if same(eased, t["clean"])), None):
        return {"clean": clean, "spelling": [], "hint": "", "why": ""} | _judge(eased, clean, [])
    L = language.capitalize()
    past = (" If they need a past form and haven't written a correct one, make it the Perfekt (bin gefahren, habe gewartet), in the hints "
            "too, but war, hatte and the modal verbs (musste, konnte) stay in the Präteritum. A correct Präteritum of theirs is right: leave it."
            if language.lower() == "german" else "")
    system = f"""An A2 {L} learner is writing an English sentence in {L}. Check their try.

- clean: their sentence, correct and saying what the English says. Change only what is wrong: wrong words, word order, \
case, endings, verb forms, spelling. Keep other wordings that work, informal ones too, and don't be strict about nuances. \
If it's right, repeat it unchanged. Always write ß where it belongs (große, not grosse). If you're given their last try, keep \
to the wording it was corrected to wherever that still fits this one; what that correction left as they had it is right, so leave it \
now too. If you're given the sentence they practised, they're writing it from memory: other correct wordings are right, but correct \
towards its wording.{past}
- spelling: every word they know but misspelled, even by one letter (gelessen for gelesen): mine as they wrote it, and right. If a word looks or sounds like the one they need, it's a \
misspelling, even if it happens to be another {L} word (Statt for Stadt, den for denn). A wrong ending, case, article or \
verb form is not a misspelling. If a misspelled word also has a wrong ending, give its basic form.
- hint: if you changed anything besides spelling, what they need to get it right on the next try: 1 to 3 separate points in plain English, \
each one full, simple sentence of at most 20 words, the most important first. No questions, no brackets, no grammar jargon \
beyond case names, verb and article. Put every {L} word you mention in *asterisks*, but no case names and no English words.
  - A wrong or missing word: give the {L} word, because they can't guess it. For a verb give the infinitive, for a noun its article.
  - Grammar: say where it goes wrong and the rule that fixes it, but leave the finished form for them to write. If a noun's \
gender matters, give its article.
  - A form no rule gives them, because it has to be known by heart: a noun's plural, an irregular verb's past or participle, a \
vowel that changes. Write it out straight away (the plural of *das Buch* is *die Bücher*), and never only say that it's irregular \
or needs another ending.
  - A word their last hint was about that's still wrong: write it out as it belongs in the sentence, with the rule.
  - words: the words of theirs that point is about, copied exactly, each on its own: every one that's wrong and no others. For a \
missing word, the one before the gap.
  - Never mention misspelled words or what they would mean: they are shown from the spelling list.
  Example, for "Ich will mit mein Freund in das Kino treffen gestren": [{{"words": ["treffen"], "text": "To meet \
someone is *sich treffen*, so a word for myself is missing."}}, {{"words": ["mein"], "text": "After *mit* the article is in the \
Dativ, so *mein* needs an ending."}}], with spelling [{{"mine": "gestren", "right": "gestern"}}]
- why: if you changed something, the rule behind it in one line of plain English, at most 20 words.
Leave hint and why empty if it's right. Capitals and punctuation alone are not mistakes."""
    last = "Their last try: {mine}\nCorrected to: {clean}\nThe hint they got: {hint}\n".format(**tries[-1]) if tries else ""
    given = (f"English: {english}\n" if english else "") + (f"Practised: {practised}\n" if practised else "") + last
    try:
        got, _ = claude.run(f"{given}Learner: {mine}", system=system, schema=LINE, model=claude.MARKER, timeout=30)
        if not norm(got["clean"]):
            raise claude.Failed("no answer")
    except (claude.Failed, OSError):
        clean = fix(language, mine, english)
        got = {"clean": clean, "spelling": [], "hint": "", "why": ""}
        if not same(mine, clean):
            got |= {"hint": hint(language, mine, clean, english, again=bool(tries)) or "Something here isn't right yet.", "why": reason(language, mine, clean)}
    bare = lambda s: norm(s).lower().replace("ß", "ss")
    got["spelling"] = [x for x in got["spelling"] if not bare(x["mine"]).startswith(bare(x["right"]))]   # ss for ß is fine
    judged = _judge(eased, got["clean"], [x["right"] for x in got["spelling"]])
    if isinstance(got["hint"], list):
        got["spelling"].sort(key=lambda x: _first(mine, [x["mine"]]))
        spelled = {"words": [x["mine"] for x in got["spelling"]],
                   "text": "Spelling: " + ", ".join(f"*{x['right']}*" for x in got["spelling"])}
        points = got["hint"] + [spelled] * bool(got["spelling"])
        if not judged["right"]:
            points = _write_out(mine, got["clean"], points, tries)
        points = sorted(points, key=lambda p: _first(mine, p["words"]))   # numbered in the sentence's order
        got |= {"hint": "\n".join(f"{n}. {p['text']}" for n, p in enumerate(points, 1)),
                "marked": _marked(mine, [p["words"] for p in points])}
    elif got["hint"] and (words := _still_wrong(mine, got["clean"], tries)):
        got["hint"] += f" Write {', '.join(f'**{w}**' for w in words)}."
    return got | judged


def _wrong(mine: str, clean: str) -> list[tuple[str, str]]:
    """The correct words they don't have, each with the word of theirs it replaces: the one most like it, or the one in its place;
    "" if there's neither. Words that only moved, capitals and umlauts don't count."""
    left, need = norm(mine).split(), []
    for w in norm(clean).split():
        if (had := next((x for x in left if same(x, w)), None)) is not None:
            left.remove(had)
        else:
            need.append(w)
    a, b = norm(mine).split(), norm(clean).split()
    blocks = difflib.SequenceMatcher(None, [_plain(x) for x in a], [_plain(x) for x in b], False).get_opcodes()
    place = {y: x for _, i, i2, j, j2 in blocks if i2 - i == j2 - j for x, y in zip(a[i:i2], b[j:j2])}
    theirs = []
    for w in need:
        like = lambda x: difflib.SequenceMatcher(None, _plain(x), _plain(w)).ratio()
        best = max(left, key=like, default="")
        theirs.append(best if best and like(best) >= 0.5 else "")
        if theirs[-1]:
            left.remove(best)
    for n, w in enumerate(need):
        if not theirs[n] and place.get(w) in left:
            theirs[n] = place[w]
            left.remove(place[w])
    return list(zip(need, theirs))


def _still_wrong(mine: str, clean: str, tries: list[dict]) -> list[str]:
    """The correct words they don't have and didn't have in an earlier try either, so a hint wasn't enough."""
    before = {_plain(w) for t in tries for w, _ in _wrong(t["mine"], t["clean"])}
    return [w for w, _ in _wrong(mine, clean) if _plain(w) in before]


def _write_out(mine: str, clean: str, points: list[dict], tries: list[dict]) -> list[dict]:
    """The hint's points, with the correct word added where one hint wasn't enough, and a point for a wrong word the model
    changed without saying so. There's always at least one."""
    points = [p | {"words": list(p["words"])} for p in points if p["text"].strip()]
    still = _still_wrong(mine, clean, tries)
    told = " ".join(p["text"] for p in points)
    for word, theirs in _wrong(mine, clean):
        if re.search(rf"\*(\w+ )?{re.escape(word)}\*", told):   # *Bücher* or *die Bücher*
            continue
        about = next((p for p in points if theirs and _plain(theirs) in _plain(" ".join(p["words"])).split()), None)
        if about and word in still:
            about["text"] = f"{about['text'].rstrip(' .')}. Write **{word}**."
        elif not about and (word in still or theirs and word.lower() not in JOINED):   # its article has the hint
            points.append({"words": [theirs] if theirs else [], "text": f"Write **{word}**" + (f", not *{theirs}*." if theirs else ".")})
    return points or [{"words": [w for w, new in changed(clean, mine) if new], "text": "Something here is in the wrong place, missing or not needed."}]


def _first(mine: str, words: list[str]) -> int:
    """Where in the sentence the first of these words is; its end if none is there."""
    at = [norm(w).lower() for w in mine.split()]
    return min((at.index(w) for w in norm(" ".join(words)).lower().split() if w in at), default=len(at))


def _marked(mine: str, points: list[list[str]], off: list[bool] | None = None) -> list[dict]:
    """The sentence in pieces, [{text, n}]: n the numbers of the points a piece is about ("1", "1, 2"), "" for the rest.
    `off`: which words the correction changed, so that of two the same, the wrong one is marked."""
    words = mine.split()
    plain = [norm(w).lower() for w in words]
    ns = [[] for _ in words]
    for n, about in enumerate(points, 1):
        for w in norm(" ".join(about)).lower().split():
            i = min((i for i, x in enumerate(plain) if x == w and n not in ns[i]), key=lambda i: bool(off) and not off[i], default=None)
            if i is not None:
                ns[i].append(n)
    return [{"text": " ".join(w for w, _ in run), "n": ", ".join(map(str, k))}
            for k, run in itertools.groupby(zip(words, ns), key=lambda x: x[1])]


ASKED = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}


NOTED = {"type": "object", "properties": ASKED["properties"] | {
    "words": {"type": "array", "maxItems": 5, "description": "Each German word or fixed phrase whose meaning they asked for, or "
              "that they asked how to say. Empty for any other question (grammar, what happened, a whole sentence), and for names",
              "items": {"type": "object", "properties": {
                  "word": {"type": "string", "description": "As in a dictionary, spelled right: a noun in the singular with its "
                                                            "article (die Behörde), or the plural if it's only used that way (die Trümmer), a verb in the infinitive (horchen)"},
                  "meaning": {"type": "string", "description": "In English, 1 to 4 words, as it's used here"}},
                  "required": ["word", "meaning"]}}}, "required": ["answer", "words"]}


def question(language: str, asked: str, about: str, before: str = "", note: bool = False) -> tuple[str, list[dict]]:
    """A side question: (the answer, with `note` the words they didn't know: [{word, meaning}]). By Claude; the local model if
    it can't. `about`: what they're working on, with their tries and the corrections; `before`: the last question and its answer."""
    schema = NOTED if note else ASKED
    L = language.capitalize()
    system = (f"An A2 {L} learner has a side question while practising. Answer only what they asked, in plain English, in "
              "one short sentence of at most 15 words (25 for a why). For how to say a word, just the word, with its article "
              f"if it's a noun; for what a {L} word means, just the English. For a choice between two "
              "forms, the right one together with the word that decides it (mit dir, not only dir). For a why, the actual "
              "reason in their sentence, naming the word that causes it. They may leave out umlauts (fur is für). No example, "
              f"no alternatives, nothing extra. Never guess or say probably.\n\n{about}")
    if before:
        system += f"\n\nJust before this, they asked and were told:\n{before}"
    try:
        got, _ = claude.run(asked, system=system, schema=schema, model=claude.MARKER, timeout=30)
        if not got["answer"].strip():
            raise claude.Failed("no answer")
    except (claude.Failed, OSError):
        got = llm.json_answer([{"role": "system", "content": system}, {"role": "user", "content": asked}], schema, think=False,
                              max_tokens=300, **EXACT)
    return got["answer"].strip(), got.get("words", [])


# What a mistake in a whole text from memory is called before they fix it: the model only picks a kind, so it can't give the answer away.
KINDS = {"spelling": "Misspelled", "ending": "Wrong ending", "article": "Wrong article", "case": "Wrong case",
         "verb": "Wrong verb form", "past": "Wrong past form", "word": "Wrong word", "order": "Wrong place in the sentence",
         "missing": "Word missing after this", "extra": "Not needed"}


def _answers(**more: dict) -> dict:
    """The schema for marked texts; `more`: extra fields for each sentence."""
    sentence = {"mine": {"type": "string"}, "clean": {"type": "string"},
                "spelling": {"type": "array", "items": {"type": "string"}}, "why": {"type": "string"}} | more
    return {"type": "object", "properties": {"answers": {"type": "array", "items": {"type": "object", "properties": {
        "understood": {"type": "boolean"},
        "note": {"type": "string"},
        "sentences": {"type": "array", "items": {"type": "object", "properties": sentence, "required": list(sentence)}}},
        "required": ["understood", "note", "sentences"]}}}, "required": ["answers"]}


TOGETHER = _answers()
RECALLED = _answers(mistakes={"type": "array", "items": {"type": "object", "properties": {
    "words": {"type": "array", "items": {"type": "string"}}, "kind": {"type": "string", "enum": list(KINDS)}},
    "required": ["words", "kind"]}})


def together(language: str, answers: list[dict]) -> list[dict]:
    """Finished texts, read whole and with what they're about: [{question, story, meant, practised, learner}] (all but
    `learner` optional) -> [{understood, note, sentences: [{mine, clean, right, why}]}]. One sentence alone can be good
    German and still say the wrong thing (danken for denken). `practised`: the correct text they're writing from memory;
    each sentence then has its `mistakes` too, for `clues`. By Claude, in about 5 seconds; the local model if Claude can't."""
    L = language.capitalize()
    recalled = any(a.get("practised") for a in answers)
    schema = RECALLED if recalled else TOGETHER
    system = f"""You mark what an A2 {L} learner wrote. Read each answer whole, with its question, story or intended meaning.

- understood: does it answer the question? First work out what they meant, through any mistakes: this is never about \
their {L}. True if what they meant is true by the story and answers the question, even if short or only part of it. \
False if it answers a different question (why, when it asks what). Without a question, true.
- note: if not understood, what's missing or untrue, in one short sentence of simple A2 {L}, to them as du. Otherwise empty.
- sentences: every sentence they wrote, in order. mine: copied unchanged. clean: corrected so that it says what they \
meant: wrong words, word order and sentence structure, case, endings, verb forms, spelling, articles. Change only what is \
wrong; keep their words and style wherever they work, and don't swap a correct word for a better one. If it's right, \
repeat it.
- spelling: the words they know but misspelled, spelled right, even if the misspelling happens to be another word (Statt \
for Stadt). A wrong ending, case, article or verb form is not a misspelling.
- why: if you changed something, the one or two most important reasons, in plain English, at most 30 words in all, \
simple enough for A2. For a wrong word, say what it means ("danken = to thank, denken = to think"). Don't mention capitals \
or commas unless nothing else is wrong. If nothing changed, empty."""
    if recalled:
        system += f"""

practised is the correct text they worked out sentence by sentence just before, and are now writing from memory. Another \
wording that is correct {L} is right: repeat it. But when a sentence has a mistake, correct it to the practised wording and \
word order wherever theirs doesn't work, never to a third version, and don't move words that can stay where they put them.

- mistakes: for each sentence you changed, every mistake on its own, in the sentence's order. words: their wrong words, \
copied exactly from mine, each on its own, and no others; for a missing word, the one before the gap. kind: spelling (a word \
they know, misspelled), ending (wrong ending on an adjective or noun), article (wrong article or gender), case (right article \
or pronoun, wrong case), past (the right verb, but the wrong past form of it, or not put in the past), verb (any other wrong form of \
the right verb), word (wrong word or preposition, or another verb: sein for haben, bekommen for ankommen), order (in the wrong place), missing (a word \
is missing), extra (doesn't belong). Empty if nothing changed."""
    prompt = json.dumps(answers, ensure_ascii=False, indent=1)
    whole = lambda d: (len(d["answers"]) == len(answers) and
                       all(a["sentences"] or not norm(x["learner"]) for a, x in zip(d["answers"], answers)))
    try:
        got, _ = claude.run(prompt, system=system, schema=schema, model=claude.MARKER, timeout=60)
        if not whole(got):
            raise claude.Failed("some answers weren't marked")
    except (claude.Failed, OSError):
        got = llm.json_answer([{"role": "system", "content": system}, {"role": "user", "content": prompt}], schema,
                              think=False, max_tokens=2500, **EXACT)
        if not whole(got):
            raise llm.Unavailable("Some answers weren't marked")
    for a in got["answers"]:
        for x in a["sentences"]:
            x |= _judge(x["mine"], x["clean"], x.get("spelling", []))
            x["why"] = "" if x["right"] else x["why"]
    return got["answers"]


HELPERS = {"german": [{"bin", "bist", "ist", "sind", "seid", "war", "warst", "waren"},
                      {"habe", "hast", "hat", "haben", "habt", "hatte", "hattest", "hatten"}]}   # one for the other is another verb


def _letters(a: str, b: str) -> int:
    """How many letters apart two words are: each one wrong, missing or too many, or two swapped, is 1."""
    two, one = [], list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(one[j] + 1, row[-1] + 1, one[j - 1] + (x != y)))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                row[-1] = min(row[-1], two[j - 2] + 1)
        two, one = one, row
    return one[-1]


def _slight(language: str, kind: str, mine: str, right: str, past: bool) -> bool:
    """Whether a wrong word is the right one, only slightly off: misspelled, an ending or verb form one letter out, or with `past`
    any wrong past form of the right verb. Never one small word for another (den/dem, ein/einen, hatte/hätte): that's grammar."""
    a, b = _plain(mine), _plain(right)
    if kind == "past" and past:
        return not any(a in x and b in y or a in y and b in x for x, y in [HELPERS.get(language.lower(), [(), ()])])
    small = SMALL.get(language.lower(), set())
    if kind not in ("spelling", "ending", "verb", "past") or norm(mine).lower() in small and norm(right).lower() in small:
        return False
    return kind == "spelling" or _letters(a, b) <= 1


def put_right(mine: str, slight: list[dict]) -> str:
    """The sentence with the words that were only slightly off put right."""
    words = mine.split()
    for x in slight:
        i = next((i for i, w in enumerate(words) if norm(w) == x["mine"]), None)
        if i is not None:
            words[i] = words[i].replace(x["mine"], x["right"])
    return " ".join(words)


def ease(language: str, s: dict, past: bool, old: bool = False) -> dict:
    """A sentence from memory, marked on what matters: words only slightly off (`_slight`) go to `slight`, [{mine, right}], shown with
    the right form, and it's right if nothing else is wrong. `mistakes` are then the ones to fix. `past`: wrong past forms are slight
    too, until the plan gets to them. `old`: checked before a past form was its own kind of mistake."""
    if "slight" in s:
        return s
    mine, clean = s["mine"], s["clean"]
    a, b = norm(mine).split(), norm(clean).split()
    if s["right"]:
        return s | {"slight": [{"mine": x, "right": y} for x, y in zip(a, b) if x != y and y in s["slips"]], "mistakes": []}
    slight, wrong, pairs = [], [], _wrong(mine, clean)
    for m in s.get("mistakes", []):
        kind, left = "past" if old and m["kind"] == "verb" else m["kind"], []
        for w in norm(" ".join(m["words"])).split():
            theirs = next((x for x in a if x.lower() == w.lower()), "")
            right = next((y for y, x in pairs if x and x == theirs), None) or next((y for y in b if same(theirs, y) and y != theirs), None)
            if theirs and right and _slight(language, kind, theirs, right, past):
                slight += [{"mine": theirs, "right": right}] * ({"mine": theirs, "right": right} not in slight)
            else:
                left.append(w)
        if left or not m["words"]:
            wrong.append(m | {"words": left})
    right = not wrong and _judge(put_right(mine, slight), clean, s.get("spelling", []))["right"]
    return s | {"right": right, "slight": slight, "mistakes": wrong}


def clues(s: dict, tries: list[dict] = ()) -> dict | None:
    """An eased sentence before they fix it: {marked, clues}, where it's wrong and what kind of mistake each is, numbered, without the
    right form. A mistake they also made in `tries`, when they first worked the sentence out, has the hint it got then. None if
    there's nothing to fix."""
    if s["right"]:
        return None
    mine, clean = s["mine"], s["clean"]
    eased = put_right(mine, s["slight"])
    points = [p for p in s["mistakes"] if _first(mine, p["words"]) < len(mine.split())]
    off = [new for _, new in changed(clean, eased)]
    if not points:   # the model didn't say: the words its correction changed
        points = [{"words": [w for w, new in zip(mine.split(), off) if new], "kind": ""}]
    points.sort(key=lambda p: _first(mine, p["words"]))
    return {"marked": _marked(mine, [p["words"] for p in points], off),
            "clues": [_before(p["words"], mine, clean, tries) or
                      KINDS.get(p["kind"], "Not right yet" if p["words"] else "A word is missing") for p in points]}


def _before(words: list[str], mine: str, clean: str, tries: list[dict]) -> str:
    """The hint the same mistake got in an earlier try: the same word, wrong for the same one."""
    about = {norm(w).lower() for w in words}
    now = {(_plain(x), _plain(y)) for y, x in _wrong(mine, clean) if x.lower() in about}
    for t in tries:
        if not now & {(_plain(x), _plain(y)) for y, x in _wrong(t["mine"], t["clean"]) if x}:
            continue
        ns = {n for x in t.get("marked", []) for w in norm(x["text"]).lower().split() if w in about for n in x["n"].split(", ") if n}
        told = [m[2] for m in re.finditer(r"^(\d+)\. (.+)$", t["hint"], re.M) if m[1] in ns]
        if told:
            return " ".join(told)
    return ""


def changed(mine: str, clean: str, slight: list[dict] = ()) -> list[tuple[str, bool]]:
    """The corrected sentence's words, and whether each is new or different, to show what changed: not what was only `slight`."""
    a, b = [norm(w) for w in put_right(mine, slight or ()).split()], clean.split()
    kept = {j + n for _, j, size in difflib.SequenceMatcher(None, a, [norm(w) for w in b], False).get_matching_blocks()
            for n in range(size)}
    return [(w, i not in kept) for i, w in enumerate(b)]
