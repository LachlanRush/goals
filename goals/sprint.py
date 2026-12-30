"""A sprint (DESIGN.md "Sprints"): a few weeks of set daily tasks up to a test. The plan is groups of related material,
weakest first, each with a number of days. A study day has up to four tasks. Each is an item, but Today and the day plan
show them as one run, done one after the other:

- cards: flashcards done elsewhere, ticked off here
- page:  grammar tables written from memory on paper, then checked against the book page
- write: a paragraph, one sentence at a time, then all of it from memory, then each sentence that was wrong on its own
- news:  the day's Tagesschau in Einfacher Sprache, and a question on each story

A light day has only cards and news. The days left are planned again from what's been done, so a missed day takes days
off the groups still to come rather than piling up."""
from __future__ import annotations

import json
import math
import random
import re
import sqlite3
import zlib
from datetime import date, timedelta

from . import check, claude, core, db, llm, news, pace
from . import days as D

NAMES = {"cards": "flashcards", "page": "grammar tables", "write": "paragraph", "news": "Tagesschau"}
STEPS = {"cards": "Flashcards", "page": "Tables", "write": "Paragraph", "news": "Tagesschau"}   # in a run's order
RUN = "run"              # the day's tasks together, as the day plan's `task`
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
        w = work(it)
        step = w.get("step")
        fresh = step == "lines" and not _started(w)   # got ready, nothing written yet
        if not step or fresh or step == "watch" and not get(c, goal_id)["news"]:   # a quiz is kept while there's news
            c.execute("DELETE FROM items WHERE id = ?", (it["id"],))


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
    """Tables not written yet: the group's, enough a day to get through them, then one at a time from the groups after it
    and before it. Once the whole plan's are done, the group's with the most missed last time, but not the last day's
    again if there's another; it has `again`: {date, missed} from that last time."""
    pages = group(S, topic)["pages"]
    seen, last = {}, set()   # title -> the last time it was done, the longest ago first; the last day's titles
    for it in c.execute("SELECT * FROM items WHERE goal_id = ? AND task = 'page' AND state = 'done' ORDER BY date, id",
                        (S["goal_id"],)):
        w = work(it)
        for p in w.get("pages", []):
            seen.pop(p["title"], None)
            seen[p["title"]] = {"date": it["date"], "missed": sum(1 for m in w.get("missed", []) if m["page"] == p["title"])}
        last = {p["title"] for p in w.get("pages", [])} or last
    if new := [p for p in pages if p["title"] not in seen]:
        return new[:1 if topic == MIXED else max(1, math.ceil(len(new) / max(1, days_left)))]
    at = next((i for i, g in enumerate(S["plan"]) if g["name"] == topic), 0)
    if new := [p for g in S["plan"][at:] + S["plan"][:at] for p in g["pages"] if p["title"] not in seen]:
        return new[:1]
    old = list(seen)
    again = sorted([p for p in pages if p["title"] not in last] or pages,
                   key=lambda p: (-seen[p["title"]]["missed"], old.index(p["title"])))
    return [p | {"again": seen[p["title"]]} for p in again[:1]]


def _due_text(c: sqlite3.Connection, goal_id: int, today: date) -> sqlite3.Row | None:
    """An old text to rewrite today: about once a week, the learner's own first, then a paragraph from days ago."""
    last = c.execute("SELECT MAX(used) FROM sprint_texts WHERE goal_id = ?", (goal_id,)).fetchone()[0]
    ago = (today - timedelta(days=REWRITE_EVERY)).isoformat()
    if last and last > ago:
        return None
    return c.execute("SELECT * FROM sprint_texts WHERE goal_id = ? AND used IS NULL AND (source = 'mine' OR added <= ?) "
                     "ORDER BY source = 'session', id LIMIT 1", (goal_id, ago)).fetchone()


def tasks_on(c: sqlite3.Connection, S: dict, d: date) -> list[str]:
    """Which tasks a day has, today or later. What's in them is only worked out on the day."""
    if not S["start_date"] <= d.isoformat() < S["test_date"]:
        return []
    topic = schedule(c, S, d)[0]["topic"]
    return [task for task, on in (("cards", S["cards"]), ("page", topic and group(S, topic)["pages"]),
                                  ("write", topic and S["language"]), ("news", S["news"])) if on]


def run(c: sqlite3.Connection, goal_id: int, d: date) -> list[dict]:
    """The day's tasks in order: [{id, task, name, detail, minutes, done}]. No news while there's no new episode."""
    rows = c.execute("SELECT * FROM items WHERE goal_id = ? AND date = ? AND task IS NOT NULL AND state IN ('todo', 'done')",
                     (goal_id, d.isoformat())).fetchall()
    return [{"id": r["id"], "task": r["task"], "name": STEPS[r["task"]], "detail": r["detail"], "minutes": pace.on(c, d, goal_id, r["task"]),
             "done": r["state"] == "done"} for r in sorted(rows, key=lambda r: list(STEPS).index(r["task"]))
            if not work(r).get("none")]


def after(steps: list[dict], item_id: int) -> dict | None:
    """The next one still to do further on in the run."""
    ids = [s["id"] for s in steps]
    return next((s for s in steps[ids.index(item_id) + 1:] if not s["done"]), None) if item_id in ids else None


def ensure_items(c: sqlite3.Connection, today: date) -> None:
    """Today's tasks for each running sprint, each made once a day."""
    for g in core.goals(c):
        S = get(c, g["id"]) if g["kind"] == "sprint" else None
        tasks = tasks_on(c, S, today) if S else []
        if not tasks:
            continue
        have = {r[0] for r in c.execute("SELECT task FROM items WHERE goal_id = ? AND date = ? AND task IS NOT NULL",
                                        (g["id"], today.isoformat()))}
        plan = schedule(c, S, today)
        topic = plan[0]["topic"]

        def item(task: str, detail: str, w: dict | None = None) -> None:
            c.execute("INSERT INTO items (date, goal_id, title, detail, task, topic, work) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (today.isoformat(), g["id"], f"{g['name']}: {NAMES[task]}", detail, task, topic or "",
                       json.dumps(w, ensure_ascii=False) if w else ""))

        for task in tasks:
            if task in have:
                continue
            if task == "cards":
                item(task, S["cards"])
            elif task == "page":
                pages = _pick_pages(c, S, topic, sum(1 for p in plan if p["topic"] == topic))
                item(task, "; ".join(p["title"] + (f" ({p['ref']})" if p["ref"] else "") for p in pages), {"pages": pages})
            elif task == "write":
                t = _due_text(c, g["id"], today)
                item(task, "Rewrite an old text" if t else topic, {"text": t["id"]} if t else None)
            elif task == "news":
                item(task, "Watch it and answer the questions")


# --- how far a task has got --------------------------------------------------------------------------------------------


def work(it: sqlite3.Row | dict) -> dict:
    return json.loads(it["work"]) if it["work"] else {}


def put(c: sqlite3.Connection, item_id: int, w: dict) -> None:
    c.execute("UPDATE items SET work = ? WHERE id = ?", (json.dumps(w, ensure_ascii=False), item_id))


def keep(it: sqlite3.Row) -> str:
    """What's being answered now: what was typed is kept under this name, here and in the browser (task.js). '' for nothing."""
    w, i = work(it), it["id"]
    if it["state"] != "todo":
        return ""
    if it["task"] == "news" and w.get("quiz") and w.get("step") != "done":
        return f"news-{i}-{zlib.crc32(json.dumps(w['quiz']).encode()):x}"   # other questions, another name
    name = f"write-{i}" + ("-new" if w.get("cleared") else "")   # what a browser still has from before isn't put back in
    if it["task"] == "write" and w.get("step") in ("lines", "fix"):
        line = current(w)
        return "" if "de" in line else f"{name}-{place(w)}-{len(line['tries'])}"
    return name if it["task"] == "write" and w.get("step") == "memory" else ""


def kept(c: sqlite3.Connection, it: sqlite3.Row) -> dict:
    """What's typed and not checked yet: {key, at (ms, the browser's clock), said: {box: text}, earlier: what was typed
    for questions a news quiz no longer has}."""
    d = json.loads(db.kv_get(c, f"draft:{it['id']}") or "{}")
    key = keep(it)
    if d.get("key") == key:
        return d
    return {"key": key, "at": 0, "said": {}, "earlier": _earlier(d.get("said", {}), d) if it["task"] == "news" else []}


def _earlier(said: dict, d: dict) -> list[str]:
    old = d.get("earlier", [])
    return old + [x for x in said.values() if x.strip() and not x.isdigit() and x not in old]   # a number: a choice


def save_draft(c: sqlite3.Connection, item_id: int, key: str, at: int, said: dict) -> bool:
    """Whether it was for what's being answered now. If not, what was typed for a news quiz is still kept, to be shown."""
    with c:
        c.execute("BEGIN IMMEDIATE")
        it = core.item(c, item_id)
        d = kept(c, it)
        ok = bool(key) and key == d["key"]
        if ok:
            d |= {"at": at, "said": said}
        elif it["task"] == "news" and it["state"] == "todo":
            d["earlier"] = _earlier(said, d)
        else:
            return False
        db.kv_set(c, f"draft:{item_id}", json.dumps(d, ensure_ascii=False))
        return ok


def _said(c: sqlite3.Connection, item_id: int, role: str, text: str) -> None:
    """Kept as a session's messages, so what comes up is noted and becomes weak points (tutor.review_session)."""
    c.execute("INSERT INTO session_messages (item_id, role, text) VALUES (?, ?, ?)", (item_id, role, text))


def _said_checked(c: sqlite3.Connection, item_id: int, checked: list[dict]) -> None:
    for s in checked:
        _said(c, item_id, "user", s["mine"])
        off = ", ".join(f"{x['mine']} should be {x['right']}" for x in s.get("slight", []))
        _said(c, item_id, "assistant", f"Should be: {s['clean']} ({s['why']})" if not s["right"] else
              f"Right, only slightly off: {off}." if off else "Right.")


def _finish(c: sqlite3.Connection, it: sqlite3.Row, today: date) -> None:
    took = pace.take(c, f"item:{it['id']}")
    core.complete(c, it["id"], today, pace.on(c, today, it["goal_id"], it["task"]), source="session", note=NAMES[it["task"]],
                  minutes=None if it["task"] in pace.AWAY else took)


# --- page: tables from memory --------------------------------------------------------------------------------------------


def label(page: dict, part: str) -> str:
    return core.short_label(f"{part}, {page['title']}")


def finish_page(c: sqlite3.Connection, it: sqlite3.Row, missed: list[str], today: date) -> None:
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


HARD = re.compile(r"\b(could|would|should|might|must)(n't| not)? have \w+|\b(was|were) \w+(ed|made|built|written|given) "
                  r"(by|in|until|from|at|on)\b|[äöüß]", re.I)


# A past verb in an English line, however German would say it (drove, have visited). Not after is or was (is made, was closed: the
# passive, or an adjective), and not what only looks like one or is mostly an adjective.
PAST = re.compile(
    r"\b(?:was|were|had|did)(?:n't)?\b|\b(?:I|you|he|she|we|they) left\b|(?<!\bis )(?<!\bare )(?<!\bam )(?<!\bbe )(?<!\bwas )(?<!\bwere )\b(?:"
    r"went|came|became|drove|rode|flew|ran|swam|walked|took|gave|got|forgot|ate|drank|slept|woke|sat|stood|understood|saw|heard|felt|found|"
    r"lost|won|met|spoke|said|told|thought|knew|wrote|chose|bought|brought|sold|paid|spent|sent|lent|built|made|broke|fell|kept|held|"
    r"caught|taught|learnt|began|sang|rang|grew|drew|threw|wore|stole|hid|hung|led|"
    r"been|gone|done|seen|eaten|taken|given|written|driven|ridden|flown|spoken|forgotten|chosen|broken|fallen|"
    r"(?!(?:need|bleed|breed|exceed|feed|seed|speed|weed|indeed|hundred|tired|bored|excited|interested|worried|married|surprised|scared|relaxed|"
    r"crowded|closed|used|fried|baked|boiled|grilled|smoked|furnished)\b)\w{2,}ed)\b", re.I)
# What makes the past hard: the verb at the end after bis, als or während, and "was swimming", which German has no form for.
PAST_HARD = re.compile(r"\b(?:was|were)(?:n't)?(?: (?:not|already|still|just|always|all|both))? (?!(?:interesting|boring|exciting|amazing|surprising|relaxing|"
                       r"tiring|annoying|charming|disappointing|nothing|something|everything|anything)\b)\w+ing\b", re.I)
CLAUSE = re.compile(r"\b(?:until|when|while)\b([^,;.]*)", re.I)
PAST_GROUP = re.compile(r"\bthe past\b|\bpast tense|\bperfekt|\bpräteritum", re.I)   # in a group's name or `use`
PAST_LINES = 2           # how many sentences may be in the past before the plan gets to it


def _too_hard(line: str) -> bool:
    """An English line that needs grammar above A2 (hätte gemacht, wurde gemacht), or more than one simple verb in the past, or has
    German in it."""
    return bool(HARD.search(line) or PAST_HARD.search(line) or len(PAST.findall(line)) > 1
                or any(PAST.search(m) for m in CLAUSE.findall(line)))


def _hard(text: dict, past_later: bool = False) -> int:
    """How many English lines are too hard; and with the past still to come in the plan, how many too many are in it."""
    over = sum(1 for x in text["lines"] if PAST.search(x)) - PAST_LINES if past_later else 0
    return sum(1 for x in text["lines"] if _too_hard(x)) + max(0, over)


def _past_later(S: dict, topic: str) -> bool:
    """Whether the past is a later group's in the plan, so it isn't what a paragraph should be hard for yet."""
    has = [bool(PAST_GROUP.search(f"{g['name']} {g['use']}")) for g in S["plan"]]
    at = next((i for i, g in enumerate(S["plan"]) if g["name"] == topic), len(has))   # a mixed day: after all of them
    return any(has[at + 1:]) and not any(has[:at + 1])


def prepare_writing(c: sqlite3.Connection, item_id: int, today: date) -> None:
    """In the background, as soon as the day starts: the English lines, on an everyday topic that needs the day's
    grammar; or an old text's."""
    it = core.item(c, item_id)
    S, w = get(c, it["goal_id"]), work(it)
    if w.get("step"):
        return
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
        title, english = "An old text", [x["en"] for x in lines]
    else:
        g = group(S, it["topic"])
        weak = [x["text"] for x in core.weak_points(c, it["goal_id"])]
        weak = weak[:2] + random.sample(weak[2:], min(2, len(weak[2:])))   # the most frequent, and the older ones come round too
        before = [t for r in c.execute("SELECT * FROM items WHERE goal_id = ? AND task = 'write' ORDER BY id DESC LIMIT 10",
                                       (it["goal_id"],)) if (t := work(r).get("title"))]
        later = _past_later(S, it["topic"])
        kinds = "a message, a plan, a description or an opinion" if later else "a message, a story or an opinion"
        ask = [
            {"role": "system", "content":
                f"You plan a short text that an A2 {L} learner will write in {L}, one sentence at a time. Write it in "
                f"English, 5 to 7 sentences that follow on from each other: {kinds} on one topic "
                f"from everyday life. No {L} in it. Plain English, at most 12 "
                f"words a sentence, everyday A2 words, and nothing that needs grammar above A2 (never 'could have' or "
                f"'would have'; passive only in the present, like 'is made'). Most sentences must "
                f"need this grammar in {L}, in different forms: {g['use'] or g['name']}. Don't mention the grammar."
                + (f" Where it fits, also use: {'; '.join(weak)}." if weak else "")
                + (f" Write in the present or about plans; at most {PAST_LINES} sentences may be in the past." if later else "")
                + " Never more than one verb in the past in a sentence, and a simple, common one; no 'was doing', and nothing in "
                "the past after 'until', 'when' or 'while'. The hardest a sentence may be: 'I drove home through the village along the "
                "river.' or 'I spent a wonderful day and I want to go again.' Too hard: 'We swam and read books until the sun went "
                "down.' These only show how hard; don't use them."},
            {"role": "user", "content": f"Pick a topic for me. Idea number {random.randint(1, 500)}."
                + (f" Something different from: {'; '.join(before)}." if before else "")}]
        tries = []
        for _ in range(3):   # the model slips into harder sentences all the same: the first text without any, or the easiest
            tries.append(llm.json_answer(ask, LINES, think=False, max_tokens=800, presence_penalty=0.0))
            if not _hard(tries[-1], later):
                break
        got = min(tries, key=lambda t: _hard(t, later))
        title, english = got["title"], [x.strip() for x in got["lines"] if x.strip()]
        easy = [x for x in english if not _too_hard(x)]
        english = easy if len(easy) >= 4 else english
    w |= {"step": "lines", "title": title, "i": 0, "lines": [{"en": en, "tries": []} for en in english]}
    put(c, it["id"], w)


def current(w: dict) -> dict:
    """The sentence they're on: an English line, or after the whole text one of those to fix."""
    return w["fixes" if w["step"] == "fix" else "lines"][w["i"]]


def place(w: dict) -> str:
    """Which sentence a form is for, so that one from an old page doesn't count for another."""
    return ("fix" if w["step"] == "fix" else "") + str(w["i"])


def _started(w: dict) -> bool:
    return bool(w["i"] or w["lines"][0]["tries"] or "de" in w["lines"][0])


def _begun(c: sqlite3.Connection, it: sqlite3.Row, w: dict) -> None:
    """With the first try, not when it's got ready: the session starts, and an old text counts as used."""
    if _started(w):
        return
    _said(c, it["id"], "assistant", f"We're writing: {w['title']}. The first sentence: {w['lines'][0]['en']}")
    if w.get("text"):
        c.execute("UPDATE sprint_texts SET used = ? WHERE id = ?", (it["date"], w["text"]))


def answer_line(c: sqlite3.Connection, it: sqlite3.Row, mine: str) -> None:
    """One try at the current sentence, of as many as they need: right, or a hint and they go again (a word
    still wrong after a hint is written out). A sentence with its `de` is finished: the correct one stays on the page, to look
    at and ask about, until `next_line`."""
    w, lang = work(it), get(c, it["goal_id"])["language"]
    line = current(w)
    mine = " ".join(mine.split())
    got = check.line(lang, line["en"], mine, line["tries"], w["lines"][line["line"]]["de"] if "line" in line else "",
                     line.get("slight", []))
    if work(core.item(c, it["id"])) != w:   # they pressed something else while it was being checked
        return
    _begun(c, it, w)
    _said(c, it["id"], "user", mine)
    if got["right"]:
        line |= {"de": got["clean"], "right": True, "slips": got["slips"]}
        _said(c, it["id"], "assistant", "Right.")
    else:
        _said(c, it["id"], "assistant", got["hint"])
        line["tries"].append({"mine": mine} | got)
    put(c, it["id"], w)


def show_line(c: sqlite3.Connection, it: sqlite3.Row) -> None:
    """They'd rather see the answer: their last try, corrected, and why."""
    w = work(it)
    line = current(w)
    t = line["tries"][-1]
    line |= {"de": t["clean"], "right": False, "why": t["why"].replace("*", "")}
    _said(c, it["id"], "assistant", f"They asked for the answer: {t['clean']} ({t['why']})")
    put(c, it["id"], w)


def next_line(c: sqlite3.Connection, it: sqlite3.Row, today: date) -> None:
    w = work(it)
    w["i"] += 1
    if w["i"] < len(w["fixes" if w["step"] == "fix" else "lines"]):
        _said(c, it["id"], "assistant", f"Next: {current(w)['en'] or current(w)['tries'][0]['mine']}")
    elif w["step"] == "fix":
        _end_writing(c, it, w, today)
        return
    else:
        w["step"] = "memory"
    put(c, it["id"], w)


def clear_writing(c: sqlite3.Connection, it: sqlite3.Row) -> None:
    """Back to the first of the same sentences, with nothing written, logged or noted. Weak points it brought up stay."""
    w = work(it)
    for table in ("entries", "session_messages", "notes"):
        c.execute(f"DELETE FROM {table} WHERE item_id = ?", (it["id"],))
    if w["step"] == "done" and not w.get("text"):   # it's kept again when it's finished again
        c.execute("DELETE FROM sprint_texts WHERE goal_id = ? AND source = 'session' AND lines = ?",
                  (it["goal_id"], json.dumps([{"en": x["en"], "de": x["de"]} for x in w["lines"]], ensure_ascii=False)))
    db.kv_set(c, f"draft:{it['id']}", None)
    new = {"step": "lines", "title": w["title"], "i": 0, "lines": [{"en": x["en"], "tries": []} for x in w["lines"]],
           "cleared": True}
    put(c, it["id"], new | ({"text": w["text"]} if w.get("text") else {}))
    c.execute("UPDATE items SET state = 'todo', done_at = NULL WHERE id = ?", (it["id"],))


def ask(c: sqlite3.Connection, it: sqlite3.Row, question: str, today: date, before: str = "", i: int = 0, at: float = 0) -> tuple[str, bool]:
    """A side question: (a one-line answer, whether a word was kept for later). While writing, never the whole sentence they're
    on. In the news, while watching, `at` is how far the video was (seconds) when they began to type; after it, it's on question
    `i`. The words they ask about there are kept (`core.words`)."""
    w, lang, on_news = work(it), get(c, it["goal_id"])["language"] or "german", it["task"] == "news"
    about = _text_so_far(w, lang) if not on_news else _news_so_far(w, i) if w.get("result") else _watching(w, at)
    said, new = check.question(lang, question.strip(), about, before, note=on_news)
    return said, any([core.add_word(c, it["goal_id"], x["word"], x["meaning"], today) for x in new])


def _text_so_far(w: dict, lang: str) -> str:
    out = ["They're writing a text, sentence by sentence, and it's usually about the sentence they're on or the one before. "
           "The text so far, the last sentence at the end:"]

    def tried(x: dict) -> list[str]:
        return [f"   They wrote: {t['mine']}\n   Hint: {t['hint']}" for t in x["tries"]] + (
            [f"   Correct: {x['de']}" + (f" ({x['why']})" if x.get("why") else "")] if x.get("de") else [])

    for i, x in enumerate(w["lines"][:w["i"] + 1] if w["step"] == "lines" else w["lines"]):
        out += [f"{i + 1}. English: {x['en']}", *tried(x)]
    if w["step"] == "fix":
        x = current(w)
        out += ["\nThen they wrote it all from memory, and now they fix what was wrong, one sentence at a time. The one they're on, which "
                "it's usually about:", f"English: {x['en']}", *tried(x)]
        if "de" in x:
            out.append("It's finished, and they're looking at the correct one.")
        else:
            out += [f"   Correct, which they can't see, so don't give it whole: {t['clean']} ({t['why']})" for t in x["tries"][-1:]]
    elif w["step"] == "lines" and "de" in current(w):
        out.append("\nThe last sentence is finished, and they're looking at the correct one.")
    elif w["step"] == "lines":
        out.append(f"\nThe sentence they're putting into {lang.capitalize()} now, so don't translate it whole: "
                   f"\"{w['lines'][w['i']]['en']}\"")
    return "\n".join(out)


def _watching(w: dict, at: float) -> str:
    heard = " ".join(x["text"] for x in captions(w) if at - 20 <= x["start"] <= at + 1).replace("\n", " ")
    return "\n".join(
        ["They're watching the news, and it's usually about a word they've just heard, maybe misspelled the way it sounded.",
         *(f"Story {n}: {s}" for n, s in enumerate(w["stories"], 1))] + [f"What was just said: {heard}"] * bool(heard) +
        ["They still have to answer the questions below on their own. What a word or a sentence means you always tell them, but if they "
         "ask for the answer to one of these, or what happened, say only: Listen again, that's one of the questions."] +
        [f"- {q['question']}" for q in w["quiz"]])


def _news_so_far(w: dict, i: int) -> str:
    q, r = w["quiz"][i], w["result"][i]
    out = [f"They've watched a news story and answered a question on it. It's usually about the answer, the corrections or a word "
           f"in the story.\nThe story: {w['stories'][i]}\nThe question: {q['question']}"]
    if q["kind"] == "choice":
        out += [f"The choices: {' / '.join(q['options'])}",
                f"They chose: {q['options'][r['choice']] if r['choice'] >= 0 else 'nothing'}", f"Right: {q['options'][q['right']]}"]
    else:
        out += [f"They wrote: {s['mine']}\nCorrect: {s['clean']}" + (f" ({s['why']})" if s["why"] else "") for s in r["sentences"]]
        out += [f"A note they got: {r['note']}"] * bool(r["note"]) + [f"A possible answer: {q['answer']}"]
    return "\n".join(out)


def finish_writing(c: sqlite3.Connection, it: sqlite3.Row, text: str, today: date) -> None:
    """All of it from memory: checked as a whole, and what was left out. A word only slightly off is shown with the right form, and
    isn't wrong (`check.ease`). Then only the sentences that need it, one at a time like the English lines (`answer_line`),
    starting from where each is wrong and what kind of mistake it is, or the hint the same mistake got before."""
    S = get(c, it["goal_id"])
    w, lang = work(it), S["language"]
    got = check.together(lang, [{"meant": " ".join(x["en"] for x in w["lines"]),
                                 "practised": " ".join(x["de"] for x in w["lines"]), "learner": text}])[0]["sentences"]
    if work(core.item(c, it["id"])) != w:   # sent twice
        return
    rows, left = _matched(got, [x["de"] for x in w["lines"]])
    rows = [check.ease(lang, x, _past_later(S, it["topic"])) for x in rows]
    _said_checked(c, it["id"], rows)
    fixes, at = [], 0
    for n, s in enumerate(rows):
        at = at if s["line"] is None else s["line"]   # in the story's order, with what was left out where it belongs
        if x := check.clues(s, [] if s["line"] is None else w["lines"][at]["tries"]):
            hint = "\n".join(f"{i}. {clue}" for i, clue in enumerate(x["clues"], 1))
            fixes.append((at, {"en": "" if s["line"] is None else w["lines"][at]["en"], "row": n, "slight": s["slight"], "tries": [
                {"mine": s["mine"], "clean": s["clean"], "why": s["why"], "hint": hint, "marked": x["marked"]}]}))
    fixes += [(i, {"en": w["lines"][i]["en"], "line": i, "tries": []}) for i in left]
    w |= {"step": "fix", "i": 0, "checked": rows, "fixes": [x for _, x in sorted(fixes, key=lambda x: x[0])]}
    if not fixes:
        _end_writing(c, it, w, today)
        return
    _said(c, it["id"], "assistant", "Now each sentence that was wrong or left out, one at a time.")
    put(c, it["id"], w)


def _matched(got: list[dict], lines: list[str]) -> tuple[list[dict], list[int]]:
    """The checked sentences, each with the `line` it's for (None: none of them), and the lines nobody wrote. A line written as two
    sentences is one again, to be fixed as one."""
    rows, left = [], list(range(len(lines)))
    for x in got:
        last = rows[-1]["line"] if rows else None
        best = max(left + [last] * (last is not None), key=lambda i: _alike(x["clean"], lines[i]), default=None)
        if best is not None and _alike(x["clean"], lines[best]) < 0.45:
            best = None
        if best is not None and best == last:
            a = rows[-1]
            a |= {k: " ".join(filter(None, (a[k], x[k]))) for k in ("mine", "clean", "why")}
            a |= {"right": a["right"] and x["right"], "slips": a["slips"] + x["slips"],
                  "mistakes": a.get("mistakes", []) + x.get("mistakes", [])}
            continue
        rows.append(x | {"line": best})
        if best is not None:
            left.remove(best)
    return rows, left


def _end_writing(c: sqlite3.Connection, it: sqlite3.Row, w: dict, today: date) -> None:
    """What they wrote from memory, against the sentences they ended up with; and the text is kept, to rewrite another day."""
    rows = w.pop("checked")
    for x in w["fixes"]:
        if "row" in x:
            row, has = rows[x["row"]], check.norm(x["de"]).split()   # maybe worded another way in the end
            row["clean"] = x["de"]
            if "slight" in row:
                row["slight"] = [s for s in row["slight"] if s["right"] in has]
    w |= {"step": "done", "final": rows, "missing": [x["de"] for x in w["fixes"] if "line" in x]}
    put(c, it["id"], w)
    if not w.get("text"):
        c.execute("INSERT INTO sprint_texts (goal_id, source, lines, added) VALUES (?, 'session', ?, ?)",
                  (it["goal_id"], json.dumps([{"en": x["en"], "de": x["de"]} for x in w["lines"]], ensure_ascii=False),
                   today.isoformat()))
    _finish(c, it, today)


def final(S: dict, it: sqlite3.Row, w: dict) -> list[dict]:
    """The finished text's sentences, to show. One from before slight mistakes counted as right is marked that way now; those from
    before the kinds of mistakes were kept stay as they were."""
    return [check.ease(S["language"], x, _past_later(S, it["topic"]), old=True) if "mistakes" in x else x for x in w.get("final", [])]


def _alike(a: str, b: str) -> float:
    a, b = set(check.norm(a).lower().split()), set(check.norm(b).lower().split())
    return len(a & b) / max(1, min(len(a), len(b)))


def add_text(c: sqlite3.Connection, goal_id: int, text: str, today: date) -> None:
    lines = [{"en": "", "de": s} for s in check.sentences(text)]
    if lines:
        c.execute("INSERT INTO sprint_texts (goal_id, source, lines, added) VALUES (?, 'mine', ?, ?)",
                  (goal_id, json.dumps(lines, ensure_ascii=False), today.isoformat()))


# --- news: the Tagesschau quiz ------------------------------------------------------------------------------------------

_LINE = {"type": "string", "description": "The transcript sentence with the answer, copied exactly"}
QUIZ = {   # a question's kind -> what the model writes for it
    "choice": {"type": "object", "properties": {
        "question": {"type": "string", "description": "At most 12 words"},
        "right": {"type": "string", "description": "The right answer, at most 10 words"},
        "wrong": {"type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "string"},
                  "description": "Two answers made of other things the story really mentions, so that only someone who "
                                 "followed it knows they're wrong; clearly false, each about something different, as long "
                                 "as the right one"},
        "line": _LINE}, "required": ["question", "right", "wrong", "line"]},
    "short": {"type": "object", "properties": {
        "question": {"type": "string", "description": "Answerable in one short sentence, at most 12 words"},
        "answer": {"type": "string", "description": "A model answer, at most 12 words"},
        "line": _LINE}, "required": ["question", "answer", "line"]},
    "write": {"type": "object", "properties": {
        "about": {"type": "string", "description": "The story as a short noun phrase (Das Foto des Jahres), at most 6 words, "
                                                   "without saying what happened (Ein berühmter Sänger, not: ist gestorben)"},
        "answer": {"type": "string", "description": "What's new, so why it's in the news today: two simple sentences"}},
        "required": ["about", "answer"]}}


def kinds(n: int) -> list[str]:
    """One question a story: the last is told in their own words, one is a short answer, the rest a choice."""
    out = ["choice"] * n
    out[-1] = "write"
    if n > 1:
        out[min(1, n - 2)] = "short"
    return out


def make_quiz(stories: list[str], lang: str = "german") -> list[dict]:
    """A question on each story, in their order: [{kind, question, answer or options and right, line}]."""
    return [_question(kind, s, lang) for kind, s in zip(kinds(len(stories)), stories)]


def _question(kind: str, story: str, lang: str) -> dict:
    for attempt in range(3):
        q = llm.json_answer([
            {"role": "system", "content": "You write one question for a listening quiz on a news programme in simple German, "
                                          "for an A2 learner to answer while watching. Ask one concrete thing about the news itself: "
                                          "what happened, why, or what someone wants or says. Name the topic in the question "
                                          "(Warum sind die Arbeiter bei VW wütend?), and never ask what the story is about. "
                                          "Not about numbers or names. The question mustn't give its answer away. It mustn't be "
                                          "guessable without watching. The answer must be in the transcript.\n\n"
                                          "Write everything in German, for someone who has just finished A2: only everyday "
                                          "words and words from the transcript, in the wrong answers too; no names of people "
                                          "in questions; short main clauses, at most one simple weil, dass or wenn clause; no "
                                          "Genitiv, no Konjunktiv I, no long compound nouns. Correct, natural German. Say du "
                                          "to the learner."},
            {"role": "user", "content": f"The story:\n{story}"}], QUIZ[kind], think=False, max_tokens=500,
            temperature=0.3 + 0.2 * attempt, presence_penalty=0.0)
        if kind == "write" or check.norm(q["line"]).lower() in check.norm(story).lower():   # the quoted line is really there
            break
    else:
        raise llm.Unavailable("The questions didn't come out right. Try again.")
    if kind == "write":
        q["question"] = f"{q.pop('about')}: Was ist passiert?"
    if kind == "choice":
        options = [q["right"], *q.pop("wrong")]
        random.shuffle(options)
        q |= {"options": options, "right": options.index(q["right"])}
    else:   # its own German slips too
        q["answer"] = " ".join(check.fix(lang, x) for x in check.sentences(q["answer"]))
    return {"kind": kind} | q


def needs_news(c: sqlite3.Connection, it: sqlite3.Row) -> bool:
    """No quiz yet, or one from before Claude separated the articles (#179), which could be short a question. Never once
    something's been answered in it."""
    w = work(it)
    return not w.get("quiz") or ("titles" not in w and not any(x.strip() for x in kept(c, it)["said"].values()))


def prepare_news(c: sqlite3.Connection, item_id: int, today: date) -> None:
    """In the background, as soon as the day starts: the newest episode not done yet, and its quiz."""
    it = core.item(c, item_id)
    w = work(it)
    if not needs_news(c, it):
        return
    for k in ("none", "captions", "late", "words"):   # those are the episode's (prepare_help)
        w.pop(k, None)
    seen = {work(r).get("episode", {}).get("date") for r in
            c.execute("SELECT * FROM items WHERE goal_id = ? AND task = 'news' AND state = 'done'", (it["goal_id"],))}
    e = news.latest(seen)
    if not e:
        put(c, item_id, w | {"none": True})
        return
    stories, titles = e.pop("stories"), e.pop("titles")
    del e["subtitles"]
    quiz = make_quiz(stories, get(c, it["goal_id"])["language"] or "german")
    with c:   # one it replaces was there to be answered meanwhile
        c.execute("BEGIN IMMEDIATE")
        it = core.item(c, item_id)
        if it["state"] == "todo" and needs_news(c, it):
            put(c, item_id, w | {"step": "watch", "episode": e, "stories": stories, "titles": titles, "quiz": quiz})


KEY_WORDS = {"type": "object", "properties": {"articles": {"type": "array", "items": {"type": "object", "properties": {
    "words": {"type": "array", "maxItems": 5, "items": {"type": "object", "properties": {
        "seen": {"type": "string", "description": "The word as it is in the article, copied exactly (a separable verb: only its main part)"},
        "word": {"type": "string", "description": "As in a dictionary: a noun in the singular with its article (die Behörde), or the plural if "
                                                          "it's only used that way (die Trümmer), a verb in the infinitive, with sich if it needs it here"},
        "meaning": {"type": "string", "description": "In English, 1 to 4 words, as it's used here"}},
        "required": ["seen", "word", "meaning"]}}}, "required": ["words"]}}}, "required": ["articles"]}


def key_words(stories: list[str], quiz: list[dict], lang: str) -> list[list[dict]]:
    """For each story, up to 5 words to know before it: [{word, meaning}]. By Claude, held to the story by `seen`."""
    asked = [q["question"] for q in quiz]
    got, _ = claude.run(
        "\n\n".join(f"Article {n}: {s}" for n, s in enumerate(stories, 1)) + "\n\nThe questions they'll answer while watching:\n" +
        "\n".join(f"- {x}" for x in asked), schema=KEY_WORDS, model=claude.MARKER, timeout=120, system=(
            f"A learner who has just finished A2 {lang.capitalize()} is about to watch these news articles, and gets lost because they miss "
            "words. For each article, in order, give the words to look at first: 3 to 5 that they probably don't know and "
            "that the article can't be followed without, in the order they come. Leave out names, words the article itself explains, words that are "
            "nearly the same in English, and everyday A2 words. No word twice, also not in another article."))
    if len(got["articles"]) != len(stories):
        raise claude.Failed("The words didn't match the articles")
    return [[{"word": x["word"].strip(), "meaning": x["meaning"].strip()} for x in a["words"]
             if x["seen"].strip().lower() in s.lower() and x["word"].strip() and x["meaning"].strip()][:5]
            for a, s in zip(got["articles"], stories)]


def needs_help(it: sqlite3.Row) -> bool:
    """Its quiz is ready, but not its subtitles, how late they are, or its words."""
    w = work(it)
    return bool(w.get("quiz")) and not {"captions", "late", "words"} <= w.keys()


def prepare_help(c: sqlite3.Connection, item_id: int, today: date) -> None:
    """In the background, after the quiz: what makes the video easier, its subtitles, in time with it, and the words to know first. The quiz
    works without them, so each is added when it's there and a failure is tried again later (jobs.tick)."""
    w = work(core.item(c, item_id))
    lang, episode = get(c, core.item(c, item_id)["goal_id"])["language"] or "german", w["episode"]
    failed = None
    for key, make in (("captions", lambda: news.subtitles(episode["date"])),
                      ("late", lambda: news.late(episode["video"], w["captions"]) if w["captions"] and episode["video"] else 0.0),
                      ("words", lambda: key_words(w["stories"], w["quiz"], lang))):
        if key in w or key == "late" and "captions" not in w:
            continue
        try:
            got = w[key] = make()
        except (news.Unavailable, claude.Failed, OSError) as e:
            failed = failed or e
            continue
        with c:   # only this is added: the quiz may be in use
            c.execute("BEGIN IMMEDIATE")
            it = core.item(c, item_id)
            if it["state"] == "todo" and work(it).get("quiz") == w["quiz"]:
                put(c, item_id, work(it) | {key: got})
    if failed:
        raise failed


def captions(w: dict) -> list[dict]:
    """The subtitles, in time with the video."""
    late = w.get("late", 0)
    return [x | {"start": max(0, x["start"] - late), "end": x["end"] - late} for x in w.get("captions", []) if x["end"] > late]


def before_news(c: sqlite3.Connection, it: sqlite3.Row, today: date) -> dict | None:
    """What comes before the video, besides the day's words: {match: words from earlier news, meanings: theirs, shuffled}.
    Fewer than 3 due are joined by others from earlier news, or a lone one would match itself; those don't count.
    None once they've started, or if there's nothing to show."""
    w = work(it)
    if it["state"] != "todo" or not w.get("quiz") or w.get("started") or any(x.strip() for x in kept(c, it)["said"].values()):
        return None
    match = core.due_words(c, it["goal_id"], today)
    if not match and not any(w.get("words", [])):
        return None
    shuffle = random.Random(it["id"])   # the same each time the page loads
    if 0 < len(match) < 3:
        due = {x["meaning"] for x in match}
        others = [x for x in c.execute("SELECT * FROM words WHERE goal_id = ? ORDER BY id", (it["goal_id"],)) if x["meaning"] not in due]
        match += shuffle.sample(others, min(3 - len(match), len(others)))
    meanings = [x["meaning"] for x in match]
    shuffle.shuffle(meanings)
    return {"match": match, "meanings": meanings}


def start_news(c: sqlite3.Connection, it: sqlite3.Row, right: list[str], missed: list[str], today: date) -> None:
    """On to the video. right, missed: ids of the matched words; one that was skipped stays due."""
    with c:
        c.execute("BEGIN IMMEDIATE")
        w = work(core.item(c, it["id"]))
        if w.get("started"):
            return
        for x in core.due_words(c, it["goal_id"], today):
            if str(x["id"]) in missed or str(x["id"]) in right:
                core.matched_word(c, x["id"], str(x["id"]) not in missed, today)
        put(c, it["id"], w | {"started": True})


def understood(c: sqlite3.Connection, goal_id: int) -> list[dict]:
    """Each quiz that was answered, newest first: {date, right, of, subtitles: whether they were on}."""
    out = []
    for r in c.execute("SELECT date, work FROM items WHERE goal_id = ? AND task = 'news' AND state = 'done' ORDER BY date DESC, id DESC",
                       (goal_id,)):
        w = work(r)
        if w.get("result"):
            out.append({"date": r["date"], "right": sum(1 for x in w["result"] if x["ok"]), "of": len(w["result"]),
                        "subtitles": w.get("subtitles")})
    return out


def finish_news(c: sqlite3.Connection, it: sqlite3.Row, said: list[str], today: date, subtitles: bool = False) -> None:
    """`said`: an answer to each question; a choice's is its number. The result has the same order. `subtitles`: they were on."""
    w, lang = work(it), get(c, it["goal_id"])["language"] or "german"
    asked = {i: {"question": q["question"], "story": story, "learner": x}
             for i, (q, story, x) in enumerate(zip(w["quiz"], w["stories"], said)) if q["kind"] != "choice" and check.norm(x)}
    marked = dict(zip(asked, check.together(lang, list(asked.values())) if asked else []))
    w["result"] = []
    for i, (q, x) in enumerate(zip(w["quiz"], said)):
        if q["kind"] == "choice":
            n = int(x) if x.isdigit() and int(x) < len(q["options"]) else -1
            w["result"].append({"choice": n, "ok": n == q["right"]})
        else:
            m = marked.get(i, {"sentences": [], "understood": False, "note": ""})
            w["result"].append({"sentences": m["sentences"], "ok": m["understood"], "note": m["note"]})
            _said_checked(c, it["id"], m["sentences"])
    w |= {"step": "done", "subtitles": subtitles}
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
        ([f"- {x['text']} ({x['hits']}×)" for x in core.weak_points(c, goal_id)] or ["- none"]) +
        (["Words they had to ask about in the news, and don't know yet:"] + [f"- {x['word']}: {x['meaning']}" for x in core.words(c, goal_id)[:20]]
         if core.words(c, goal_id) else []) +
        (["Questions on the daily news (listening) they got right, newest first: " +
          ", ".join(f"{x['right']} of {x['of']}" for x in heard)] if (heard := understood(c, goal_id)) else []))


def carry_on(c: sqlite3.Connection, goal_id: int, name: str) -> int:
    """After the sprint: a learning goal that starts with its open weak points and, in the setup, its results."""
    from . import ladder
    new = core.add_goal(c, name=name, kind="learning", unit="times", weekly_amount=0)
    c.execute("UPDATE goals SET active = 0 WHERE id = ?", (new,))
    ladder.ensure(c, new)
    t = c.execute("SELECT * FROM tests WHERE goal_id = ? AND state = 'marked' ORDER BY id DESC", (goal_id,)).fetchone()
    db.kv_set(c, f"after_sprint:{new}", summary(c, goal_id) +
              (f"\nFinal test: {round(t['score'] * 100)}%. {t['summary']}" if t else ""))
    for w in core.weak_points(c, goal_id):
        c.execute("INSERT INTO weak_points (goal_id, text, hits) VALUES (?, ?, ?)", (new, w["text"], w["hits"]))
    c.execute("UPDATE goals SET active = 0 WHERE id = ?", (goal_id,))
    return new
