"""A sprint (DESIGN.md "Sprints"): a few weeks of set daily tasks up to a test. The plan is groups of related material,
weakest first, each with a number of days. A study day has up to four tasks, each an item on Today:

- cards: flashcards done elsewhere, ticked off here
- page:  grammar tables written from memory on paper, then checked against the book page
- write: a paragraph, one sentence at a time, then all of it from memory
- news:  the day's Tagesschau in Einfacher Sprache, and three questions on it

A light day has only cards and news. The days left are planned again from what's been done, so a missed day takes days
off the groups still to come rather than piling up."""
from __future__ import annotations

import json
import math
import random
import re
import sqlite3
from datetime import date, timedelta

from . import check, core, db, llm, news
from . import days as D

MINUTES = {"cards": 10, "page": 15, "write": 35, "news": 15}
NAMES = {"cards": "flashcards", "page": "grammar tables", "write": "paragraph", "news": "Tagesschau"}
MIXED = "Mixed review"   # study days left over once every group has had its days
REWRITE_EVERY = 6        # days between rewrites of an old text

# --- the plan, as typed in the app -----------------------------------------------------------------------------------


def parse_plan(text: str) -> list[dict]:
    """'## Group (4 days)', a 'use:' line saying what the paragraphs should need, then '- title | ref | image | part; part'."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("##"):
            m = re.match(r"##\s*(.+?)\s*(?:\((\d+)\s*days?\))?$", line)
            out.append({"name": m[1], "days": int(m[2] or 1), "use": "", "pages": []})
        elif line and not out:
            raise ValueError("Start with a group: ## Name (3 days)")
        elif line.lower().startswith("use:"):
            out[-1]["use"] = line[4:].strip()
        elif line.startswith("-"):
            f = [x.strip() for x in line[1:].split("|")] + ["", "", ""]
            out[-1]["pages"].append({"title": f[0], "ref": f[1], "image": f[2],
                                     "parts": [p.strip() for p in f[3].split(";") if p.strip()]})
        elif line:
            raise ValueError(f"Couldn't read this line: {line[:60]}")
    if len({g["name"] for g in out}) != len(out):
        raise ValueError("Two groups have the same name")
    return out


def format_plan(plan: list[dict]) -> str:
    return "\n\n".join("\n".join(
        [f"## {g['name']} ({g['days']} day{'s' if g['days'] != 1 else ''})"] + ([f"use: {g['use']}"] if g["use"] else []) +
        ["- " + " | ".join([p["title"], p["ref"], p["image"], "; ".join(p["parts"])]).rstrip(" |") for p in g["pages"]])
        for g in plan)


def get(c: sqlite3.Connection, goal_id: int) -> dict | None:
    r = c.execute("SELECT * FROM sprints WHERE goal_id = ?", (goal_id,)).fetchone()
    return dict(r) | {"plan": json.loads(r["plan"]), "light": json.loads(r["light"])} if r else None


def add(c: sqlite3.Connection, name: str, start: date, test: date, language: str = "", cards: str = "",
        with_news: bool = False, light: list[str] = (), plan: list[dict] = ()) -> int:
    gid = core.add_goal(c, name=name, kind="sprint", unit="minutes", weekly_amount=0)
    c.execute("INSERT INTO sprints (goal_id, language, start_date, test_date, light, cards, news, plan) "
              "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (gid, language.strip().lower(), start.isoformat(), test.isoformat(),
                                                  json.dumps(list(light)), cards, int(with_news), json.dumps(list(plan))))
    return gid


def save(c: sqlite3.Connection, goal_id: int, today: date, **cols) -> None:
    """New settings or plan. Today's tasks that haven't been started are made again from them."""
    for k in ("light", "plan"):
        if k in cols:
            cols[k] = json.dumps(cols[k], ensure_ascii=False)
    c.execute(f"UPDATE sprints SET {', '.join(k + ' = ?' for k in cols)} WHERE goal_id = ?", (*cols.values(), goal_id))
    for it in c.execute("SELECT * FROM items WHERE goal_id = ? AND date = ? AND task IS NOT NULL AND state = 'todo'",
                        (goal_id, today.isoformat())).fetchall():
        step = work(it).get("step")
        if not step or step == "watch" and not get(c, goal_id)["news"]:   # a prepared quiz is kept while there's news
            c.execute("DELETE FROM items WHERE id = ?", (it["id"],))


def move_group(c: sqlite3.Connection, goal_id: int, i: int, step: int, today: date) -> None:
    plan = get(c, goal_id)["plan"]
    if 0 <= i < len(plan) and 0 <= i + step < len(plan):
        plan[i], plan[i + step] = plan[i + step], plan[i]
        save(c, goal_id, today, plan=plan)


# --- the days --------------------------------------------------------------------------------------------------------


def _dates(a: date, b: date) -> list[date]:
    return [a + timedelta(days=i) for i in range((b - a).days)]


def schedule(c: sqlite3.Connection, S: dict, today: date) -> list[dict]:
    """[{date, topic, light, test}] from today (or the start) to the test. Topic None on light days."""
    first, test = max(today, date.fromisoformat(S["start_date"])), date.fromisoformat(S["test_date"])
    done: dict[str, set] = {}
    for r in c.execute("SELECT topic, date FROM items WHERE goal_id = ? AND task IN ('page', 'write') AND state = 'done' "
                       "AND date < ?", (S["goal_id"], today.isoformat())):
        done.setdefault(r["topic"], set()).add(r["date"])
    ahead = _dates(first, test)
    study = [d for d in ahead if d.isoformat() not in S["light"]]
    left = [[g["name"], max(0, g["days"] - len(done.get(g["name"], ())))] for g in S["plan"]]
    while sum(n for _, n in left) > len(study):   # too few days: the longest group gives one up, the later on a tie
        max(reversed(left), key=lambda x: x[1])[1] -= 1
    topics = [name for name, n in left for _ in range(n)] if S["plan"] else []
    topics += [MIXED] * (len(study) - len(topics)) if S["plan"] else [None] * len(study)
    by_date = dict(zip(study, topics))
    out = [{"date": d, "topic": by_date.get(d), "light": d not in by_date, "test": False} for d in ahead]
    return out + ([{"date": test, "topic": None, "light": False, "test": True}] if today <= test else [])


def group(S: dict, topic: str) -> dict:
    """The plan's group; for a mixed day, everything together."""
    for g in S["plan"]:
        if g["name"] == topic:
            return g
    return {"name": MIXED, "days": 1, "use": "; ".join(g["use"] or g["name"] for g in S["plan"]),
            "pages": [p for g in S["plan"] for p in g["pages"]]}


def _pick_pages(c: sqlite3.Connection, S: dict, topic: str, days_left: int) -> list[dict]:
    """Tables not written yet, enough a day to get through them; after that, the one with the most missed last time."""
    g = group(S, topic)
    seen = {}   # title -> how much was missed the last time
    for it in c.execute("SELECT * FROM items WHERE goal_id = ? AND task = 'page' AND state = 'done' ORDER BY date, id",
                        (S["goal_id"],)):
        w = work(it)
        for p in w.get("pages", []):
            seen.pop(p["title"], None)
            seen[p["title"]] = sum(1 for m in w.get("missed", []) if m["page"] == p["title"])
    new = [p for p in g["pages"] if p["title"] not in seen]
    if new and topic != MIXED:
        return new[:max(1, math.ceil(len(new) / max(1, days_left)))]
    old = list(seen)
    return sorted(g["pages"], key=lambda p: (-seen.get(p["title"], 99), old.index(p["title"])
                                             if p["title"] in seen else -1))[:1]


def _due_text(c: sqlite3.Connection, goal_id: int, today: date) -> sqlite3.Row | None:
    """An old text to rewrite today: about once a week, the learner's own first, then a paragraph from days ago."""
    last = c.execute("SELECT MAX(used) FROM sprint_texts WHERE goal_id = ?", (goal_id,)).fetchone()[0]
    ago = (today - timedelta(days=REWRITE_EVERY)).isoformat()
    if last and last > ago:
        return None
    return c.execute("SELECT * FROM sprint_texts WHERE goal_id = ? AND used IS NULL AND (source = 'mine' OR added <= ?) "
                     "ORDER BY source = 'session', id LIMIT 1", (goal_id, ago)).fetchone()


def ensure_items(c: sqlite3.Connection, today: date) -> None:
    """Today's tasks for each running sprint, each made once a day."""
    for g in core.goals(c):
        S = get(c, g["id"]) if g["kind"] == "sprint" else None
        if not S or not S["start_date"] <= today.isoformat() < S["test_date"]:
            continue
        have = {r[0] for r in c.execute("SELECT task FROM items WHERE goal_id = ? AND date = ? AND task IS NOT NULL",
                                        (g["id"], today.isoformat()))}
        plan = schedule(c, S, today)
        topic = plan[0]["topic"]

        def item(task: str, detail: str, w: dict | None = None) -> None:
            c.execute("INSERT INTO items (date, goal_id, title, detail, task, topic, work) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (today.isoformat(), g["id"], f"{g['name']}: {NAMES[task]}", detail, task, topic or "",
                       json.dumps(w, ensure_ascii=False) if w else ""))

        if S["cards"] and "cards" not in have:
            item("cards", S["cards"])
        if topic and "page" not in have:
            pages = _pick_pages(c, S, topic, sum(1 for p in plan if p["topic"] == topic))
            if pages:
                item("page", "; ".join(p["title"] + (f" ({p['ref']})" if p["ref"] else "") for p in pages),
                     {"pages": pages})
        if topic and S["language"] and "write" not in have:
            t = _due_text(c, g["id"], today)
            item("write", "Rewrite an old text" if t else topic, {"text": t["id"]} if t else None)
        if S["news"] and today.weekday() < 5 and "news" not in have:
            item("news", "Watch it and answer three questions")


# --- how far a task has got --------------------------------------------------------------------------------------------


def work(it: sqlite3.Row | dict) -> dict:
    return json.loads(it["work"]) if it["work"] else {}


def put(c: sqlite3.Connection, item_id: int, w: dict) -> None:
    c.execute("UPDATE items SET work = ? WHERE id = ?", (json.dumps(w, ensure_ascii=False), item_id))


def _said(c: sqlite3.Connection, item_id: int, role: str, text: str) -> None:
    """Kept as a session's messages, so what comes up is noted and becomes weak points (tutor.review_session)."""
    c.execute("INSERT INTO session_messages (item_id, role, text) VALUES (?, ?, ?)", (item_id, role, text))


def _said_checked(c: sqlite3.Connection, item_id: int, checked: list[dict]) -> None:
    for s in checked:
        _said(c, item_id, "user", s["mine"])
        _said(c, item_id, "assistant", "Right." if s["right"] else f"Should be: {s['clean']} ({s['why']})")


def _finish(c: sqlite3.Connection, it: sqlite3.Row, today: date) -> None:
    core.complete(c, it["id"], today, MINUTES[it["task"]], source="session", note=NAMES[it["task"]])


# --- page: tables from memory --------------------------------------------------------------------------------------------


def label(page: dict, part: str) -> str:
    return core.short_label(f"{part}, {page['title']}")


def finish_page(c: sqlite3.Connection, it: sqlite3.Row, missed: list[str], note: str, today: date) -> None:
    """missed: 'page index:part index'. Missed parts become weak points; parts right count towards closing one."""
    w = work(it)
    w["missed"] = []
    open_ = {p["text"].lower(): p["id"] for p in core.weak_points(c, it["goal_id"])}
    for i, p in enumerate(w["pages"]):
        for j, part in enumerate(p["parts"]):
            if f"{i}:{j}" in missed:
                w["missed"].append({"page": p["title"], "part": part})
                core.add_weak_point(c, it["goal_id"], label(p, part))
            elif label(p, part).lower() in open_:
                core.weak_point_right(c, open_[label(p, part).lower()], it["id"])
    for line in note.splitlines():
        if line.strip():
            w["missed"].append({"page": w["pages"][0]["title"], "part": line.strip()})
            core.add_weak_point(c, it["goal_id"], line)
    w["step"] = "done"
    put(c, it["id"], w)
    _finish(c, it, today)


# --- write: a paragraph, a sentence at a time ------------------------------------------------------------------------

LINES = {"type": "object", "properties": {
    "title": {"type": "string", "description": "What the text is, 2-6 words, in English"},
    "lines": {"type": "array", "minItems": 5, "maxItems": 7, "items": {"type": "string"}}},
    "required": ["title", "lines"]}
ENGLISH = {"type": "object", "properties": {"lines": {"type": "array", "items": {"type": "string"}}},
           "required": ["lines"]}


def start_writing(c: sqlite3.Connection, it: sqlite3.Row, idea: str) -> None:
    """The English lines: from what the learner wants to say, needing the day's grammar; or an old text's."""
    S, w = get(c, it["goal_id"]), work(it)
    L = S["language"].capitalize()
    if w.get("text"):
        t = c.execute("SELECT * FROM sprint_texts WHERE id = ?", (w["text"],)).fetchone()
        lines = json.loads(t["lines"])
        if not all(x["en"] for x in lines):
            got = llm.json_answer([
                {"role": "system", "content": f"Translate each {L} sentence into plain, natural English, one for one, "
                                              "in order."},
                {"role": "user", "content": json.dumps([x["de"] for x in lines], ensure_ascii=False)}],
                ENGLISH, think=False, max_tokens=1500, **check.EXACT)["lines"]
            if len(got) != len(lines):
                raise llm.Unavailable("The translation didn't match the text. Try again.")
            lines = [x | {"en": en} for x, en in zip(lines, got)]
            c.execute("UPDATE sprint_texts SET lines = ? WHERE id = ?",
                      (json.dumps(lines, ensure_ascii=False), t["id"]))
        c.execute("UPDATE sprint_texts SET used = ? WHERE id = ?", (it["date"], t["id"]))
        title, english = "An old text", [x["en"] for x in lines]
    else:
        g = group(S, it["topic"])
        weak = [x["text"] for x in core.weak_points(c, it["goal_id"])[:4]]
        got = llm.json_answer([
            {"role": "system", "content":
                f"You plan a short text that an A2 {L} learner will write in {L}, one sentence at a time. Write it in "
                "English, 5 to 7 sentences that follow on from each other: a message, a story, an opinion, whatever "
                "suits their idea. Keep what they want to say and add only small details. Plain English, at most 12 "
                f"words a sentence, everyday A2 words, and nothing that needs grammar above A2. Most sentences must "
                f"need this grammar in {L}, in different forms: {g['use'] or g['name']}. Don't mention the grammar."
                + (f" Where it fits, also use: {'; '.join(weak)}." if weak else "")},
            {"role": "user", "content": idea.strip() or
                f"Pick a topic from everyday life for me. Idea number {random.randint(1, 500)}."}],
            LINES, think=False, max_tokens=800, presence_penalty=0.0)
        title, english = got["title"], [x.strip() for x in got["lines"] if x.strip()]
    w |= {"step": "lines", "title": title, "i": 0, "lines": [{"en": en, "tries": []} for en in english]}
    _said(c, it["id"], "assistant", f"We're writing: {title}. In {L}: {english[0]}")
    put(c, it["id"], w)


def _next_line(c: sqlite3.Connection, it: sqlite3.Row, w: dict, said: str) -> None:
    w["i"] += 1
    if w["i"] >= len(w["lines"]):
        w["step"] = "memory"
        _said(c, it["id"], "assistant", said)
    else:
        _said(c, it["id"], "assistant", f"{said}\nNext: {w['lines'][w['i']]['en']}")


def answer_line(c: sqlite3.Connection, it: sqlite3.Row, mine: str) -> None:
    """One try at the current sentence: right and on to the next, or a hint; after the second miss, the answer."""
    w, lang = work(it), get(c, it["goal_id"])["language"]
    line = w["lines"][w["i"]]
    mine = " ".join(mine.split())
    clean = check.fix(lang, mine, line["en"])
    if check.same(mine, clean):
        line |= {"de": clean, "right": True, "slips": check.slips(mine, clean)}
        _said(c, it["id"], "user", mine)
        _next_line(c, it, w, "Right.")
    else:
        second = len(line["tries"]) >= 1
        said = (check.reason(lang, mine, clean) if second else
                check.hint(lang, mine, clean, line["en"], again=False))
        line["tries"].append({"mine": mine, "hint": "" if second else said})
        _said(c, it["id"], "user", mine)
        if second:
            line |= {"de": clean, "right": False, "why": said}
            _next_line(c, it, w, f"Not quite. The answer: {clean} ({said})")
        else:
            _said(c, it["id"], "assistant", said)
    put(c, it["id"], w)


def show_line(c: sqlite3.Connection, it: sqlite3.Row) -> None:
    """The learner asked for the answer."""
    w, lang = work(it), get(c, it["goal_id"])["language"]
    line = w["lines"][w["i"]]
    if line["tries"]:
        mine = line["tries"][-1]["mine"]
        line["de"] = check.fix(lang, mine, line["en"])
        line["why"] = check.reason(lang, mine, line["de"])
    else:
        line["de"] = llm.answer([{"role": "system", "content": f"Translate into simple A2 {lang.capitalize()}. Only the "
                                                               "sentence."},
                                 {"role": "user", "content": line["en"]}], max_tokens=80, **check.EXACT).split("\n")[0]
    line["right"] = False
    _next_line(c, it, w, f"The learner asked for the answer: {line['de']}")
    put(c, it["id"], w)


def ask(c: sqlite3.Connection, it: sqlite3.Row, question: str) -> None:
    """A side question: at most three lines, and never the sentence they're on."""
    w, lang = work(it), get(c, it["goal_id"])["language"]
    now = w["lines"][w["i"]]["en"] if w["step"] == "lines" else ""
    said = llm.answer([
        {"role": "system", "content": f"An A2 {lang.capitalize()} learner is writing a text and has a side question. "
                                      "Answer in plain English in at most 3 short lines, with one example if it helps. "
                                      + (f"They're working on this sentence, so don't translate it: \"{now}\"" if now
                                         else "")},
        {"role": "user", "content": question.strip()}], max_tokens=160, **check.EXACT)
    w["asked"] = {"q": question.strip(), "a": said}
    put(c, it["id"], w)


def finish_writing(c: sqlite3.Connection, it: sqlite3.Row, text: str, today: date) -> None:
    """All of it from memory: each sentence checked against the English line it matches, and what was left out."""
    w, lang = work(it), get(c, it["goal_id"])["language"]
    left, final = list(range(len(w["lines"]))), []
    for mine in check.sentences(text):
        best = max(left, key=lambda i: _alike(mine, w["lines"][i]["de"]), default=None)
        if best is not None and _alike(mine, w["lines"][best]["de"]) >= 0.45:
            left.remove(best)
        else:
            best = None
        clean = check.fix(lang, mine, w["lines"][best]["en"] if best is not None else "")
        ok = check.same(mine, clean)
        final.append({"mine": mine, "clean": clean, "right": ok, "why": "" if ok else check.reason(lang, mine, clean)})
    _said_checked(c, it["id"], final)   # all at once: a model failure part-way leaves nothing behind
    w |= {"step": "done", "final": final, "missing": [w["lines"][i]["de"] for i in left]}
    put(c, it["id"], w)
    if not w.get("text"):
        c.execute("INSERT INTO sprint_texts (goal_id, source, lines, added) VALUES (?, 'session', ?, ?)",
                  (it["goal_id"], json.dumps([{"en": x["en"], "de": x["de"]} for x in w["lines"]], ensure_ascii=False),
                   today.isoformat()))
    _finish(c, it, today)


def _alike(a: str, b: str) -> float:
    a, b = set(check.norm(a).lower().split()), set(check.norm(b).lower().split())
    return len(a & b) / max(1, min(len(a), len(b)))


def add_text(c: sqlite3.Connection, goal_id: int, text: str, today: date) -> None:
    lines = [{"en": "", "de": s} for s in check.sentences(text)]
    if lines:
        c.execute("INSERT INTO sprint_texts (goal_id, source, lines, added) VALUES (?, 'mine', ?, ?)",
                  (goal_id, json.dumps(lines, ensure_ascii=False), today.isoformat()))


# --- news: the Tagesschau quiz ------------------------------------------------------------------------------------------

QUIZ = {"type": "object", "properties": {
    "choice": {"type": "object", "properties": {
        "story": {"type": "integer"},
        "question": {"type": "string", "description": "In English, on the story's main point"},
        "right": {"type": "string", "description": "The right answer, in English, at most 12 words"},
        "wrong": {"type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "string"},
                  "description": "Two answers that sound likely but are clearly false by the transcript, as long as the "
                                 "right one"},
        "line": {"type": "string", "description": "The transcript sentence that proves it, copied exactly"}},
        "required": ["story", "question", "right", "wrong", "line"]},
    "short": {"type": "object", "properties": {
        "story": {"type": "integer"},
        "question": {"type": "string", "description": "In simple German (A2), answerable in one short sentence"},
        "answer": {"type": "string", "description": "A model answer in simple German, at most 12 words"},
        "line": {"type": "string", "description": "The transcript sentence with the answer, copied exactly"}},
        "required": ["story", "question", "answer", "line"]},
    "write": {"type": "object", "properties": {
        "story": {"type": "integer"},
        "about": {"type": "string", "description": "Which story, in English, at most 8 words, without saying what "
                                                   "happened"},
        "words": {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "string", "maxLength": 24},
                  "description": "Three useful A2 German words from the story for saying what happened: first one or "
                                 "two nouns in the singular with their article (die Leitung), then one or two verbs in the "
                                 "infinitive (reparieren). Single words, never phrases or sentences"},
        "answer": {"type": "string", "description": "A model answer: two simple German sentences using the words"}},
        "required": ["story", "about", "words", "answer"]}},
    "required": ["choice", "short", "write"]}
JUDGE = {"type": "object", "properties": {
    "short_ok": {"type": "boolean"},
    "short_note": {"type": "string", "description": "If not ok: what's wrong, to the learner as \"you\", in English, at "
                                                    "most 15 words"},
    "write_ok": {"type": "boolean"},
    "write_note": {"type": "string", "description": "The same for the two sentences"},
    "used": {"type": "array", "items": {"type": "string"}, "description": "Which of the three words the two sentences use "
                                                                          "in any form, copied from the list"}},
    "required": ["short_ok", "short_note", "write_ok", "write_note", "used"]}


def _uses(word: str, text: str) -> bool:
    """Whether a word is in a text in some regular form, by its first letters."""
    stem = re.sub(r"^(der|die|das|sich)\s+", "", word.lower())
    return stem[:max(3, len(stem) - 3)] in check.norm(text).lower()


def used_words(w: dict) -> list[tuple[str, bool]]:
    """The three words asked for, and whether each was used (the model spots the irregular forms)."""
    if not w.get("result"):
        return []
    text = " ".join(s["mine"] for s in w["result"]["write"])
    return [(x, _uses(x, text) or x in w["result"].get("used", [])) for x in w["quiz"]["write"]["words"]]


def make_quiz(stories: list[str], lang: str = "german") -> dict:
    """Three questions on (where there are enough) three stories. The quoted lines must really be in the transcript."""
    everything = check.norm(" ".join(stories)).lower()
    prompt = "\n\n".join(f"Story {i}:\n{s}" for i, s in enumerate(stories, 1))
    for attempt in range(3):
        q = llm.json_answer([
            {"role": "system", "content": "You write a three-question listening quiz on a news programme in simple German, "
                                          "for an A2 learner to answer while watching. Use a different story for each question. "
                                          "Ask about the main point of a story, not numbers or names. Every answer must be "
                                          "in the transcript. A question mustn't give away another's answer."},
            {"role": "user", "content": prompt}], QUIZ, think=False, max_tokens=1200, temperature=0.3 + 0.2 * attempt,
            presence_penalty=0.0)
        if all(check.norm(q[k]["line"]).lower() in everything for k in ("choice", "short")) and all(
                len(x.split()) <= 2 for x in q["write"]["words"]):
            # It sometimes invents a word (stoppieren); its own check of the model answer then takes it out.
            mine, q["write"]["answer"] = q["write"]["answer"], " ".join(
                check.fix(lang, s) for s in check.sentences(q["write"]["answer"]))
            if not any(_uses(x, mine) and not _uses(x, q["write"]["answer"]) for x in q["write"]["words"]):
                break
    else:
        raise llm.Unavailable("The quiz didn't come out right. Try again.")
    for k in ("choice", "short"):   # where the line really is: the questions are shown in the stories' order
        q[k]["story"] = next((i for i, s in enumerate(stories, 1) if check.norm(q[k]["line"]).lower() in
                              check.norm(s).lower()), q[k]["story"])
    options = [q["choice"]["right"], *q["choice"]["wrong"]]
    random.shuffle(options)
    q["choice"] |= {"options": options, "right": options.index(q["choice"]["right"])}
    del q["choice"]["wrong"]
    return q


def prepare_news(c: sqlite3.Connection, item_id: int, today: date) -> None:
    """In the background, as soon as the day starts: the newest episode not done yet, and its quiz."""
    it = core.item(c, item_id)
    w = work(it)
    if w.get("quiz"):
        return
    w.pop("none", None)
    seen = {work(r).get("episode", {}).get("date") for r in
            c.execute("SELECT * FROM items WHERE goal_id = ? AND task = 'news' AND state = 'done'", (it["goal_id"],))}
    e = news.latest(seen)
    if not e:
        put(c, item_id, w | {"none": True})
        return
    stories = e.pop("stories")
    del e["subtitles"]
    quiz = make_quiz(stories, get(c, it["goal_id"])["language"] or "german")
    put(c, item_id, w | {"step": "watch", "episode": e, "stories": stories, "quiz": quiz})


def finish_news(c: sqlite3.Connection, it: sqlite3.Row, choice: int, short: str, text: str, today: date) -> None:
    w, lang = work(it), get(c, it["goal_id"])["language"] or "german"
    q, stories = w["quiz"], w["stories"]
    story = lambda k: stories[min(max(1, q[k]["story"]), len(stories)) - 1]
    j = llm.json_answer([
        {"role": "system", "content": "You judge whether an A2 learner understood the news: only the meaning, never the "
                                      "German. A short, simple or partly wrong-spelled answer is fine if what it says "
                                      "is true by the story and answers the question. An empty answer isn't ok."},
        {"role": "user", "content": json.dumps({
            "short": {"story": story("short"), "question": q["short"]["question"], "model_answer": q["short"]["answer"],
                      "learner": short},
            "write": {"story": story("write"), "task": "Say in two sentences what happened", "learner": text,
                      "words": q["write"]["words"]}},
            ensure_ascii=False)}], JUDGE, think=False, max_tokens=300, **check.EXACT)

    def fixed(t: str) -> list[dict]:
        out = []
        for mine in check.sentences(t):
            clean = check.fix(lang, mine)
            ok = check.same(mine, clean)
            out.append({"mine": mine, "clean": clean, "right": ok, "why": "" if ok else check.reason(lang, mine, clean)})
        return out

    w["result"] = {"choice": choice, "short": fixed(short), "short_ok": bool(short.strip()) and j["short_ok"],
                   "short_note": j["short_note"], "write": fixed(text), "write_ok": bool(text.strip()) and j["write_ok"],
                   "write_note": j["write_note"], "used": j["used"]}
    w["step"] = "done"
    _said_checked(c, it["id"], w["result"]["short"] + w["result"]["write"])
    put(c, it["id"], w)
    _finish(c, it, today)


# --- the end ------------------------------------------------------------------------------------------------------------


def needs_test(c: sqlite3.Connection, S: dict, today: date) -> bool:
    """Written two days ahead, so it covers what's come up; the test shows on Today on its date."""
    return (bool(S["plan"]) and today >= date.fromisoformat(S["test_date"]) - timedelta(days=2)
            and not c.execute("SELECT 1 FROM tests WHERE goal_id = ?", (S["goal_id"],)).fetchone())


def summary(c: sqlite3.Connection, goal_id: int) -> str:
    """The sprint as text, for Claude."""
    S, g = get(c, goal_id), core.goal(c, goal_id)
    return "\n".join(
        [f"Sprint: {g['name']}" + (f" ({S['language'].capitalize()})" if S["language"] else "") +
         f", {S['start_date']} to {S['test_date']}", "Covered:"] +
        [f"- {x['name']}: {x['use']} (tables: {'; '.join(p['title'] for p in x['pages'])})" for x in S["plan"]] +
        ["Mistakes still coming up:"] +
        ([f"- {x['text']} ({x['hits']}×)" for x in core.weak_points(c, goal_id)] or ["- none"]))


def carry_on(c: sqlite3.Connection, goal_id: int, name: str) -> int:
    """After the sprint: a learning goal that starts with its open weak points and, in the setup, its results."""
    from . import ladder
    new = core.add_goal(c, name=name, kind="learning", unit="minutes", weekly_amount=0)
    c.execute("UPDATE goals SET active = 0 WHERE id = ?", (new,))
    ladder.ensure(c, new)
    t = c.execute("SELECT * FROM tests WHERE goal_id = ? AND state = 'marked' ORDER BY id DESC", (goal_id,)).fetchone()
    db.kv_set(c, f"after_sprint:{new}", summary(c, goal_id) +
              (f"\nFinal test: {round(t['score'] * 100)}%. {t['summary']}" if t else ""))
    for w in core.weak_points(c, goal_id):
        c.execute("INSERT INTO weak_points (goal_id, text, hits) VALUES (?, ?, ?)", (new, w["text"], w["hits"]))
    c.execute("UPDATE goals SET active = 0 WHERE id = ?", (goal_id,))
    return new
