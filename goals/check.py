"""Checking a sentence the learner wrote in a language they're learning, with the local model.

The model only writes the corrected sentence; code compares it with the learner's. That caught far more than asking it
to list mistakes, and temperature 0 with no presence penalty matters (a penalty on repeated words garbles a repeated
sentence). A change that adds or swaps a content word gets a second look: really wrong, or only worded differently?
Tested on 100 sentences plus unseen sets, 2026-12-22. What the model tends to get wrong is in the app's data, not here:
`notes/<language>.md`, read into the prompt. Add to it when it slips."""
from __future__ import annotations

import difflib
import re

from . import db, llm

EXACT = {"temperature": 0, "presence_penalty": 0.0}

# Grammar words: changing one is grammar, not wording, so it never gets the second look.
SMALL = {"german": set("""der die das den dem des ein eine einen einem einer eines kein keine keinen keinem keiner
mein meine meinen meinem meiner ich du er sie es wir ihr mich dich ihn uns euch mir dir ihm ihnen sich in im ins an am
ans auf aus von vom zu zum zur nach bei beim mit für über um durch vor seit bis gegen ohne neben unter zwischen als wie
wenn ob dass weil denn deshalb trotzdem und aber bin bist ist sind seid war waren hatte hatten habe hast hat haben habt
werde wird werden wurde wurden wäre hätte würde könnte""".split())}


def norm(s: str) -> str:
    """For comparing: punctuation and spacing don't count."""
    return re.sub(r"\s+", " ", re.sub(r"[.,!?;:\"„“”‚‘*()–—]", " ", s)).strip()


def same(a: str, b: str) -> bool:
    """Right, going by the words. Capitals are only a slip (see `slips`), and ss for ß is fine."""
    return _plain(a) == _plain(b)


def _plain(s: str, umlauts: bool = True) -> str:
    s = norm(s).lower().replace("ß", "ss")
    return s if umlauts else s.translate(str.maketrans("äöü", "aou"))


def slips(mine: str, clean: str) -> list[str]:
    """Words right except for their capitals (nouns, mostly). The first word is let off."""
    a, b = norm(mine).split(), norm(clean).split()
    if len(a) != len(b):
        return []
    return [y for i, (x, y) in enumerate(zip(a, b)) if i and x != y and x.lower() == y.lower()]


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


def warm(language: str) -> None:
    """Read the check's instructions in ahead of the first sentence: the first reply after a while unused is slow."""
    fix(language, "Das ist gut.", "That is good.")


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
