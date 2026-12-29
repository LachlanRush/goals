"""The local model's jobs (DESIGN.md "Models"): running a learning session live, noting afterwards what it covered and
which weak points came up, and marking block tests. How sessions run comes from LEARNING.md."""
from __future__ import annotations

import json
import random
import sqlite3
from datetime import date

from . import core, db, ladder, llm, parts, project
from . import days as D

START = "(Start the session, with the first review question.)"
START_NEW = ("(Start the session: one line on what today is about, then teach the first idea with its example, then ask one question that "
             "uses that same idea, and no term you haven't explained yet.)")

CODE = ("Put code, commands, config, policies and logs in a fenced Markdown block that names the language (```python), never loose in "
        "the text: a statement a line, indented the way that language is (4 spaces in Python). A name or a short expression in a "
        "sentence goes in `backticks`.")

RULES = f"""How to run the session. Where the plan's method says otherwise about how a session opens or how something new is
introduced, these rules win:
1. Open with one short line on what today is about. If there are review questions below, ask those first, one at a time.
   Open answers only: the learner writes, translates, explains or designs. No multiple choice.
2. Then this week's learning goal, one idea at a time, going on from what earlier sessions covered. You teach: explain the
   idea in a few plain sentences, define any term the first time you use it, and show one small concrete example. Only then ask
   one question that uses it. Never open with, or test, something that neither you nor an earlier session has taught.
3. Once an idea is taught, give similar problems with less and less help. There the learner tries first: never give an
   exercise's answer before they've tried it, and never a full solution in one go.
4. One question at a time, then stop and wait.
5. When an answer is wrong: point at the problem or the rule and let them try again. Give the answer, with the rule
   behind it, only on the second miss. When it's right, say so in a few words and sometimes ask why. If they say they don't
   know or are lost, don't press: explain it again more simply, with another example, and ask something easier.
6. Mix the confusable things in the skill map once each has been taught; don't mix vocabulary drills.
7. Keep it hard but doable: if they miss most answers, step down (smaller steps, an example); if it's easy, step up.
8. Keep each turn short, a few lines; a new idea with its example may take a little more. Markdown bold, italics and lists are
   fine; no tables, no headings. Follow the plan on which language explanations are in. {CODE}
9. Don't accept "I get it": check with a question.
10. The app keeps the time and the weak points: never mention either. When the session's time is about up or the learner wants
   to stop, give a 2-3 line recap: what went well, what comes next."""


def due_reviews(c: sqlite3.Connection, goal_id: int, today: date) -> list[str]:
    """2-3 review items: the open weak points least recently got right, then something from an earlier block or
    week. Not the diagnostic's until they've come up since: they're what the plan is there to teach. (A sprint that carried on
    as a learning goal has practised its own.)"""
    out = [f"weak point [{w['id']}]: {w['text']} (right in {w['streak']} of 3 sessions)"
           for w in c.execute("SELECT * FROM weak_points WHERE goal_id = ? AND resolved_at IS NULL "
                              "AND (last_seen > (SELECT approved_at FROM learning WHERE goal_id = weak_points.goal_id) "
                              "OR goal_id IN (SELECT goal_id FROM sprints)) ORDER BY streak, last_seen LIMIT 2", (goal_id,))]
    earlier = ladder.done_blocks(c, goal_id)
    b = ladder.current_block(c, goal_id)
    if b:
        earlier += [w["learning_goal"] for w in ladder.block_weeks(c, b["id"]) if w["week_start"] <
                    D.week_start(today).isoformat()]
    if earlier:
        out.append(f"earlier material: {random.choice(earlier)}")
    return out[:3]


def minutes_for(c: sqlite3.Connection, it: sqlite3.Row, today: date) -> int:
    amount = core.week_amount(c, it["goal_id"], D.week_start(today))
    if not amount:
        return 30
    share, split = core.per_item(core.goal(c, it["goal_id"]), amount), parts.of(c, it["goal_id"])
    return parts.session_minutes(split, share) if split else share


def messages(c: sqlite3.Connection, item_id: int) -> list[sqlite3.Row]:
    return c.execute("SELECT * FROM session_messages WHERE item_id = ? ORDER BY id", (item_id,)).fetchall()


BREAK = 10   # minutes: a longer wait between two messages counts as this


def spent(c: sqlite3.Connection, item_id: int) -> int:
    """How long a session has taken, from its messages, with long breaks cut short. 0 until they've answered something."""
    if not c.execute("SELECT 1 FROM session_messages WHERE item_id = ? AND role = 'user'", (item_id,)).fetchone():
        return 0
    r = c.execute("SELECT SUM(MIN(gap, ?)) FROM (SELECT (julianday(created_at) - julianday(LAG(created_at) OVER (ORDER BY id))) "
                  "* 1440 AS gap FROM session_messages WHERE item_id = ?) WHERE gap > 0", (BREAK, item_id)).fetchone()[0]
    return max(1, round(r or 0))


def is_session(it: sqlite3.Row) -> bool:
    return it["kind"] == "learning" and not it["task"] and not it["test_id"]


def finish(c: sqlite3.Connection, it: sqlite3.Row, day: date) -> bool:
    """Log a session with the time it took. False if nothing was answered: there's nothing to log."""
    n = spent(c, it["id"])
    if n:
        core.complete(c, it["id"], day, n, source="session")
    return bool(n)


def covered(c: sqlite3.Connection, it: sqlite3.Row) -> list[str]:
    """What the last sessions covered, oldest first, so this one goes on from there."""
    return [f"{n['date']}: {n['text']}" for n in c.execute(
        "SELECT date, text FROM notes WHERE goal_id = ? AND date < ? ORDER BY id DESC LIMIT 6", (it["goal_id"], it["date"]))][::-1]


BRIEF = """Brief for this week, written for you with its facts checked. Where it and your own memory differ, trust the brief; what it
doesn't cover, say you aren't sure of rather than guess. Use its worked example and exercises before making up your own.
The learner can't see any of it and doesn't know it exists. It has the exercises' answers: they're for you to check against.
Never show an exercise's answer, or part of it, before the learner has tried that exercise, even if they ask for it."""


def session_prompt(c: sqlite3.Connection, it: sqlite3.Row, today: date) -> list[dict]:
    reviews = c.execute("SELECT value FROM kv WHERE key = ?", (f"reviews:{it['id']}",)).fetchone()
    if reviews:
        reviews = json.loads(reviews[0])
    else:   # fixed for the session, so the prompt stays the same turn to turn (and cached)
        reviews = due_reviews(c, it["goal_id"], today)
        c.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (f"reviews:{it['id']}", json.dumps(reviews)))
    key = f"project_said:{it['id']}"   # fixed too, once the session has begun: a build may finish in the middle of it
    about = db.kv_get(c, key) if messages(c, it["id"]) else None
    if about is None:
        about = project.summary(c, it["goal_id"])
        db.kv_set(c, key, about)
    brief = ladder.week_brief(c, it["goal_id"], today)
    system = ("You are a tutor running one practice session in a learning plan.\n\n"
              f"{ladder.summary(c, it['goal_id'], today, about_project=about)}\n\n" + (f"{BRIEF}\n\n<brief>\n{brief}\n</brief>\n\n" if brief else "") +
              "Earlier sessions covered:\n" + ("\n".join(f"- {x}" for x in covered(c, it)) or "- (none yet: this is the first)") +
              f"\n\nThis session is about {minutes_for(c, it, today)} minutes.\n"
              "Review questions to open with:\n" + ("\n".join(f"- {r}" for r in reviews) or "- (none yet)") +
              f"\n\n{RULES}")
    out = [{"role": "system", "content": system}]
    for m in messages(c, it["id"]):
        out.append({"role": m["role"], "content": m["text"]})
    if len(out) == 1:
        out.append({"role": "user", "content": START if reviews else START_NEW})
    elif out[-1]["role"] == "user":   # the time, on the newest turn only (earlier turns stay as they were, cached)
        out[-1] = {"role": "user", "content": f"{out[-1]['content']}\n\n[{spent(c, it['id'])} of "
                                              f"{minutes_for(c, it, today)} minutes so far]"}
    return out


LABEL = {"type": "string",
         "description": "A short label for a kind of mistake (at most 6 words), not one instance: \"dative after "
                        "mit\", not \"wrote mit der Bus instead of mit dem Bus\""}

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string",
                    "description": "1-2 short sentences to the learner (\"you\"): what came up and what to watch. Nothing about "
                                   "weak points that didn't come up"},
        "missed": {"type": "array", "items": {"type": "integer"},
                   "description": "Ids of known weak points the learner got wrong again"},
        "right": {"type": "array", "items": {"type": "integer"},
                  "description": "Ids of known weak points the learner got right without help"},
        "new": {"type": "array", "items": LABEL, "maxItems": 3,
                "description": "Kinds of mistake that came up more than a slip. Never one that's a known weak point in other "
                               "words (its id goes in missed)"},
    },
    "required": ["summary", "missed", "right", "new"],
}


def review_session(c: sqlite3.Connection, item_id: int, today: date) -> None:
    """After a session: a note on what it covered; weak points missed again (their count of sessions right starts
    over) or new; weak points got right count toward the 3 separate sessions that close them."""
    it = core.item(c, item_id)
    said = messages(c, item_id)
    if not it or not any(m["role"] == "user" for m in said):
        return
    weak = core.weak_points(c, it["goal_id"])
    transcript = "\n\n".join(f"{'Learner' if m['role'] == 'user' else 'Tutor'}: {m['text']}" for m in said)
    ans = llm.json_answer([
        {"role": "system", "content": "You read a practice session and note what it covered, which known weak points "
                                      "the learner got right or wrong, and any new kind of mistake."},
        {"role": "user", "content": "Known weak points:\n" + ("\n".join(f"- [{w['id']}] {w['text']}" for w in weak)
                                                              or "(none)") + f"\n\nThe session:\n\n{transcript}"},
    ], REVIEW_SCHEMA, think=not it["task"])   # a sprint task's mistakes come with their reasons, and the next one waits
    c.execute("INSERT INTO notes (goal_id, item_id, date, text) VALUES (?, ?, ?, ?)",
              (it["goal_id"], item_id, today.isoformat(), ans["summary"].strip()))
    ids = {w["id"]: w for w in weak}
    missed = {i for i in ans["missed"] if i in ids}
    for i in missed:
        core.add_weak_point(c, it["goal_id"], ids[i]["text"])
    for label in ans["new"][:3]:
        core.add_weak_point(c, it["goal_id"], label)
    for i in set(ans["right"]) - missed:
        if i in ids:
            core.weak_point_right(c, i, item_id)


MARK_SCHEMA = {
    "type": "object",
    "properties": {
        "marks": {"type": "array", "items": {"type": "object", "properties": {
            "score": {"type": "number", "description": "0 to the question's points; part marks allowed"},
            "feedback": {"type": "string", "description": "What was right, what wasn't and the rule or reason, briefly"},
            "weak_point": {"anyOf": [LABEL, {"type": "null"}],
                           "description": "If marks were lost: the kind of mistake (a known weak point's exact "
                                          "wording when it's the same thing); else null"}},
            "required": ["score", "feedback", "weak_point"]}},
        "summary": {"type": "string", "description": "2-3 sentences: overall, and what to work on"},
    },
    "required": ["marks", "summary"],
}


def mark_prompt(c: sqlite3.Connection, t: dict, today: date) -> str:
    qs = [{"n": i + 1, "question": q["prompt"], "points": q.get("points", 1), "model_answer": q.get("answer", ""),
           "marking_guide": q.get("rubric", ""), "learner_answer": t["answers"].get(str(i), "")}
          for i, q in enumerate(t["questions"])]
    weak = core.weak_points(c, t["goal_id"])
    return (f"{ladder.summary(c, t['goal_id'], today, full=False)}\n\nKnown weak points:\n" +
            ("\n".join(f"- {w['text']}" for w in weak) or "(none)") +
            f"\n\nMark this {t['kind']} test, one mark object per question in order. Use the marking guide; give "
            f"part marks where the guide allows. A blank answer scores 0. Feedback is for the learner: what was "
            f"right, what wasn't, and the rule. {CODE}\n\n{json.dumps(qs, ensure_ascii=False, indent=1)}")


def warm(c: sqlite3.Connection, item_id: int, today: date) -> None:
    """Read a session's opening prompt into the model ahead of time: after a while unused, the model's weights have
    to come back from disk (a minute or two), and this way that happens while Today is open, not after Start."""
    it = core.item(c, item_id)
    if it and it["state"] == "todo" and not messages(c, item_id):
        llm.prefill(session_prompt(c, it, today))


def mark_test(c: sqlite3.Connection, test_id: int, today: date) -> None:
    """Block tests: marked here, against the answers and marking guide Claude wrote with the test."""
    t = ladder.test(c, test_id)
    ans = llm.json_answer([{"role": "system", "content": "You mark tests fairly and explain briefly."},
                           {"role": "user", "content": mark_prompt(c, t, today)}], MARK_SCHEMA, max_tokens=12000)
    ladder.save_marks(c, test_id, ans["marks"], ans["summary"], today)
