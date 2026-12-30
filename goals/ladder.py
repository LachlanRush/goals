"""A learning goal's plan, as LEARNING.md lays it out: goal, starting point, skill map, method, stages with checkpoint
tests, blocks of 2-4 weeks with a learning goal for each week. This module stores and reads it; Claude writes it
(coach.py) and the local model runs the sessions and marks block tests (tutor.py)."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, timedelta

from . import core, pace, parts, project, python
from . import days as D

KINDS = {"diagnostic": "Diagnostic", "block": "Block test", "stage": "Stage test", "sprint": "Final test"}
PASS = 0.8   # LEARNING.md "Checkpoint tests": mastery programmes use 80-90%; 80% is the default


def learning(c: sqlite3.Connection, goal_id: int) -> sqlite3.Row | None:
    return c.execute("SELECT * FROM learning WHERE goal_id = ?", (goal_id,)).fetchone()


def ensure(c: sqlite3.Connection, goal_id: int) -> sqlite3.Row:
    c.execute("INSERT OR IGNORE INTO learning (goal_id) VALUES (?)", (goal_id,))
    return learning(c, goal_id)


def set_state(c: sqlite3.Connection, goal_id: int, state: str) -> None:
    c.execute("UPDATE learning SET state = ? WHERE goal_id = ?", (state, goal_id))


def skills(c: sqlite3.Connection, goal_id: int) -> list[sqlite3.Row]:
    return c.execute("SELECT * FROM skills WHERE goal_id = ? ORDER BY position", (goal_id,)).fetchall()


def stages(c: sqlite3.Connection, goal_id: int) -> list[sqlite3.Row]:
    return c.execute("SELECT * FROM stages WHERE goal_id = ? ORDER BY n", (goal_id,)).fetchall()


def blocks(c: sqlite3.Connection, goal_id: int) -> list[sqlite3.Row]:
    return c.execute("SELECT * FROM blocks WHERE goal_id = ? ORDER BY id", (goal_id,)).fetchall()


def current_block(c: sqlite3.Connection, goal_id: int) -> sqlite3.Row | None:
    return c.execute("SELECT * FROM blocks WHERE goal_id = ? AND state = 'current' ORDER BY id DESC LIMIT 1",
                     (goal_id,)).fetchone()


def current_stage(c: sqlite3.Connection, goal_id: int) -> sqlite3.Row | None:
    return c.execute("SELECT * FROM stages WHERE goal_id = ? AND state = 'current' ORDER BY n LIMIT 1",
                     (goal_id,)).fetchone()


def block_weeks(c: sqlite3.Connection, block_id: int) -> list[sqlite3.Row]:
    return c.execute("SELECT * FROM block_weeks WHERE block_id = ? ORDER BY week_start", (block_id,)).fetchall()


def _week(c: sqlite3.Connection, goal_id: int, d: date) -> sqlite3.Row | None:
    """The block's week that d is in. Approved late in a week, before the block starts: its first."""
    r = c.execute("SELECT bw.* FROM block_weeks bw JOIN blocks b ON b.id = bw.block_id "
                  "WHERE b.goal_id = ? AND bw.week_start = ? ORDER BY b.id DESC LIMIT 1", (goal_id, D.week_start(d).isoformat())).fetchone()
    if r:
        return r
    b = current_block(c, goal_id)
    return next(iter(block_weeks(c, b["id"])), None) if b and d.isoformat() < b["start_date"] else None


def week_focus(c: sqlite3.Connection, goal_id: int, d: date) -> str:
    """The learning goal for d's week. After the block's last week, until its test is taken: review for the test."""
    if w := _week(c, goal_id, d):
        return w["learning_goal"]
    b = current_block(c, goal_id)
    if not b:
        return ""
    return b["focus"] if d.isoformat() < b["start_date"] else f"Review for the test: {b['focus']}"


def week_brief(c: sqlite3.Connection, goal_id: int, d: date) -> str:
    """What the tutor is told about the week's subject (coach.BLOCK). Never for a page: it has the exercises' answers."""
    w = _week(c, goal_id, d)
    return w["brief"] if w else ""


# --- writing the plan (from Claude's answers, coach.py) -------------------------------------------------------------


def save_plan(c: sqlite3.Connection, goal_id: int, plan: dict, today: date) -> None:
    """The whole plan from setup: goal, starting point, skill map, method, stages, the first block. Waits for approval
    (state review)."""
    c.execute("BEGIN")
    try:
        c.execute("UPDATE learning SET aim = ?, deadline = ?, proof = ?, start_level = ?, method = ?, state = 'review' "
                  "WHERE goal_id = ?", (plan["aim"], plan["deadline"], plan["proof"], plan["start_level"],
                                        plan["method"], goal_id))
        for t in ("block_weeks",):
            c.execute(f"DELETE FROM {t} WHERE block_id IN (SELECT id FROM blocks WHERE goal_id = ?)", (goal_id,))
        c.execute("DELETE FROM tests WHERE goal_id = ? AND kind != 'diagnostic'", (goal_id,))
        for t in ("blocks", "stages", "skills"):
            c.execute(f"DELETE FROM {t} WHERE goal_id = ?", (goal_id,))
        for i, s in enumerate(plan["skills"], 1):
            c.execute("INSERT INTO skills (goal_id, position, name, gap, confusable) VALUES (?, ?, ?, ?, ?)",
                      (goal_id, i, s["name"], s.get("gap", ""), s.get("confusable") or ""))
        for i, s in enumerate(plan["stages"], 1):
            c.execute("INSERT INTO stages (goal_id, n, title, covers, end_date, checkpoint, state) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)", (goal_id, i, re.sub(r"(?i)^\s*(stage\s*)?\d+\s*[.:)\-–]\s*", "", s["title"]), s.get("covers", ""), s["end_date"],
                                                       s.get("checkpoint", ""), "current" if i == 1 else "upcoming"))
        split = [p for p in plan.get("parts") or [] if p["name"].strip() and p["times"] > 0]
        parts.save(c, goal_id, [{"name": p["name"].strip(), "times": p["times"]} for p in sorted(split, key=lambda p: not p["lessons"])])
        c.execute("UPDATE goals SET kind = 'learning', unit = 'times', weekly_amount = ?, default_days = ? "
                  "WHERE id = ?", (parts.most(c, goal_id) or plan["lessons"], D.join_days(plan["days"]), goal_id))
        c.execute("UPDATE learning SET weekly_minutes = ? WHERE goal_id = ?", (plan["weekly_minutes"], goal_id))
        project.from_plan(c, goal_id, plan.get("milestones") or [])
        add_block(c, goal_id, plan["first_block"], start=D.week_start(today) if today.weekday() < 4
                  else D.week_start(today) + timedelta(days=7))
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise


def add_block(c: sqlite3.Connection, goal_id: int, block: dict, start: date, retake: bool = False) -> int:
    """A block: its weeks from `start` (a Monday), each with its learning goal and brief, and its test on the last week.
    The test is the stage test when the block is the stage's last."""
    stage = current_stage(c, goal_id)
    n = c.execute("SELECT COUNT(*) FROM blocks WHERE goal_id = ?", (goal_id,)).fetchone()[0] + 1
    weeks = [w if isinstance(w, dict) else {"learning_goal": w} for w in block["weeks"]]
    weeks = [w for w in weeks if w["learning_goal"].strip()][:4] or [{"learning_goal": block["focus"]}]
    end = start + timedelta(days=7 * len(weeks) - 1)
    c.execute("UPDATE blocks SET state = 'done' WHERE goal_id = ? AND state = 'current'", (goal_id,))
    cur = c.execute("INSERT INTO blocks (goal_id, stage_id, n, focus, start_date, end_date, retake) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)", (goal_id, stage["id"], n, block["focus"], start.isoformat(),
                                                     end.isoformat(), int(retake)))
    bid = cur.lastrowid
    for i, w in enumerate(weeks):
        c.execute("INSERT INTO block_weeks (block_id, week_start, learning_goal, brief) VALUES (?, ?, ?, ?)",
                  (bid, (start + timedelta(days=7 * i)).isoformat(), w["learning_goal"].strip(), (w.get("brief") or "").strip()))
        set_lessons(c, bid, start + timedelta(days=7 * i), w.get("lessons") or [], bool(w.get("light")))
    t = block["test"]
    kind = "stage" if t.get("stage_test") else "block"
    c.execute("INSERT INTO tests (goal_id, kind, block_id, date, minutes, questions) VALUES (?, ?, ?, ?, ?, ?)",
              (goal_id, kind, bid, test_day(c, goal_id, end).isoformat(), 40 if kind == "stage" else 20,
               json.dumps(t["questions"])))
    return bid


def set_lessons(c: sqlite3.Connection, block_id: int, start: date, lessons: list[dict], light: bool) -> None:
    lessons = [{"topic": x["topic"].strip(), "teach": x["teach"].strip(), "checks": [{"question": q["question"], "answer": q["answer"]} for q in x["checks"]]}
               for x in lessons if x["checks"]]
    c.execute("UPDATE block_weeks SET lessons = ?, light = ? WHERE block_id = ? AND week_start = ?",
              (json.dumps(lessons, ensure_ascii=False) if lessons else "", int(light), block_id, start.isoformat()))


def without_lessons(c: sqlite3.Connection, goal_id: int, today: date) -> list[sqlite3.Row]:
    """The current block's weeks, from this one on, that aren't split into lessons."""
    b = current_block(c, goal_id)
    return [w for w in block_weeks(c, b["id"]) if not w["lessons"] and w["week_start"] >= D.week_start(today).isoformat()] if b else []


def too_many(c: sqlite3.Connection, goal_id: int, today: date) -> int:
    """How many of the block's lessons don't fit any more in the days before its test, at the usual number a week."""
    from . import tutor
    b, g = current_block(c, goal_id), core.goal(c, goal_id)
    if not b or without_lessons(c, goal_id, today) or today.isoformat() > b["end_date"]:
        return 0
    first, room, p = D.week_start(today), 0, parts.find(c, goal_id, "lesson")
    for w in block_weeks(c, b["id"]):
        if w["week_start"] >= first.isoformat():
            start = date.fromisoformat(w["week_start"])
            week = (parts.times(c, g, p, start) if p else core.amount_for(c, g, start)) - (0 if w["week_start"] > first.isoformat() else sum(
                r[0] for r in c.execute("SELECT amount FROM entries WHERE goal_id = ? AND part_id IS NULL AND date >= ?", (goal_id, first.isoformat()))))
            room += min(max(0, week), 7 - today.weekday() if start == first else 7)
    test = c.execute("SELECT 1 FROM tests WHERE block_id = ? AND state IN ('due', 'error')", (b["id"],)).fetchone()
    return max(0, len(tutor.left(c, goal_id)) - max(0, room - bool(test)))


def test_day(c: sqlite3.Connection, goal_id: int, end: date) -> date:
    """The goal's last usual day in the block's final week (else its Friday)."""
    days = D.parse_days(core.goal(c, goal_id)["default_days"])
    for d in reversed(D.week_dates(D.week_start(end))):
        if D.day_key(d) in days:
            return d
    return D.week_start(end) + timedelta(days=4)


def approve(c: sqlite3.Connection, goal_id: int, today: date) -> None:
    """The plan goes live: the goal gets its weekly time, from this week on."""
    c.execute("UPDATE learning SET state = 'active', approved_at = datetime('now') WHERE goal_id = ?", (goal_id,))
    c.execute("UPDATE goals SET active = 1 WHERE id = ?", (goal_id,))
    core.set_amount(c, goal_id, core.goal(c, goal_id)["weekly_amount"], today)


# --- tests -----------------------------------------------------------------------------------------------------------


def test(c: sqlite3.Connection, test_id: int) -> dict | None:
    r = c.execute("SELECT * FROM tests WHERE id = ?", (test_id,)).fetchone()
    if not r:
        return None
    out = dict(r)
    out["questions"] = json.loads(r["questions"])
    out["answers"] = json.loads(r["answers"]) if r["answers"] else {}
    out["marks"] = json.loads(r["marks"]) if r["marks"] else []
    return out


def tests(c: sqlite3.Connection, goal_id: int) -> list[sqlite3.Row]:
    return c.execute("SELECT * FROM tests WHERE goal_id = ? ORDER BY id", (goal_id,)).fetchall()


def add_diagnostic(c: sqlite3.Connection, goal_id: int, questions: list[dict], minutes: int = 20) -> int:
    c.execute("DELETE FROM tests WHERE goal_id = ? AND kind = 'diagnostic' AND state != 'marked'", (goal_id,))
    return c.execute("INSERT INTO tests (goal_id, kind, date, minutes, questions) VALUES (?, 'diagnostic', ?, ?, ?)",
                     (goal_id, D.today().isoformat(), minutes, json.dumps(questions))).lastrowid


def submit(c: sqlite3.Connection, test_id: int, answers: dict[str, str]) -> None:
    c.execute("UPDATE tests SET answers = ?, state = 'marking' WHERE id = ? AND state IN ('due', 'error')",
              (json.dumps(answers), test_id))


def save_marks(c: sqlite3.Connection, test_id: int, marks: list[dict], summary: str, today: date) -> None:
    """Marks in: the score, pass or not, and the missed areas into the weak points."""
    t = test(c, test_id)
    qs = t["questions"]
    marks = (marks + [{"score": 0, "feedback": "Not marked."}] * len(qs))[:len(qs)]
    total = sum(max(1, int(q.get("points") or 1)) for q in qs)
    got = sum(min(max(float(m.get("score") or 0), 0), max(1, int(q.get("points") or 1))) for m, q in zip(marks, qs))
    score = got / total if total else 0
    passed = score >= PASS
    c.execute("UPDATE tests SET marks = ?, score = ?, passed = ?, summary = ?, state = 'marked', "
              "marked_at = datetime('now') WHERE id = ?", (json.dumps(marks), score, int(passed), summary, test_id))
    for m in marks:
        if m.get("weak_point"):
            core.add_weak_point(c, t["goal_id"], m["weak_point"])
    it = c.execute("SELECT id FROM items WHERE test_id = ? AND state = 'todo'", (test_id,)).fetchone()
    if it:
        mins = t["minutes"]
        if t["started_at"]:
            r = c.execute("SELECT (julianday('now') - julianday(?)) * 1440", (t["started_at"],)).fetchone()[0]
            mins = max(5, min(int(r or mins), 120))
        learning_goal = core.goal(c, t["goal_id"])["kind"] == "learning"   # counted in what's done
        core.complete(c, it["id"], today, 1 if learning_goal else mins, source="test", note=f"{t['kind']} test: {round(score * 100)}%", minutes=mins)
    if t["kind"] == "stage" and passed:
        st = current_stage(c, t["goal_id"])
        if st:
            c.execute("UPDATE stages SET state = 'passed' WHERE id = ?", (st["id"],))
            c.execute("UPDATE stages SET state = 'current' WHERE id = (SELECT id FROM stages WHERE goal_id = ? AND "
                      "state = 'upcoming' ORDER BY n LIMIT 1)", (t["goal_id"],))


def ensure_tests(c: sqlite3.Connection, today: date) -> None:
    """Checkpoint tests that are due show on today's list in place of that goal's session, and stay due until
    taken: an open test item from an earlier day moves to today."""
    for t in c.execute("SELECT * FROM tests WHERE kind != 'diagnostic' AND state IN ('due', 'error') AND date <= ?",
                       (today.isoformat(),)).fetchall():
        c.execute("UPDATE items SET state = 'moved' WHERE test_id = ? AND state = 'todo' AND date < ?",
                  (t["id"], today.isoformat()))
        if c.execute("SELECT 1 FROM items WHERE test_id = ? AND date = ?", (t["id"], today.isoformat())).fetchone():
            continue
        title = f"{core.goal(c, t['goal_id'])['name']}: {KINDS[t['kind']].lower()}"
        it = c.execute("SELECT id FROM items WHERE goal_id = ? AND date = ? AND state = 'todo' AND test_id IS NULL "
                       "AND task IS NULL",
                       (t["goal_id"], today.isoformat())).fetchone()
        if it:
            c.execute("UPDATE items SET test_id = ?, title = ? WHERE id = ?", (t["id"], title, it["id"]))
        else:
            c.execute("INSERT INTO items (date, goal_id, title, test_id) VALUES (?, ?, ?, ?)",
                      (today.isoformat(), t["goal_id"], title, t["id"]))


def needs_next_block(c: sqlite3.Connection, goal_id: int) -> sqlite3.Row | None:
    """The current block's test has been marked and no newer block exists: the test, for planning the next block."""
    b = current_block(c, goal_id)
    if not b or not current_stage(c, goal_id):   # no stage left: the goal is reached
        return None
    return c.execute("SELECT * FROM tests WHERE block_id = ? AND state = 'marked'", (b["id"],)).fetchone()


def next_block_start(c: sqlite3.Connection, goal_id: int, today: date) -> date:
    """The Monday after the current block's last week, or this week's Monday if that has passed (a late test)."""
    b = current_block(c, goal_id)
    after = date.fromisoformat(b["end_date"]) + timedelta(days=1) if b else today
    this = D.week_start(today)
    if after <= this:
        return this if today.weekday() < 4 else this + timedelta(days=7)
    return after


# --- what the tutor and Claude are told ------------------------------------------------------------------------------


def summary(c: sqlite3.Connection, goal_id: int, today: date, full: bool = True,
            about_project: str | None = None) -> str:
    """The plan as text, for prompts. `about_project`: what to say of the goal's project, when that mustn't change."""
    g = core.goal(c, goal_id)
    L = learning(c, goal_id)
    out = [f"Goal: {g['name']}"]
    if L:
        out += [f"Aim: {L['aim']}", f"Deadline: {L['deadline']}", f"How it's proven: {L['proof']}",
                f"Starting point: {L['start_level']}"]
        if full:
            out.append("Method:\n" + L["method"])
        if full and (split := parts.of(c, goal_id)):
            out.append("Each week:\n" + "\n".join(
                f"- {p['name']}, {p['times']} times: {parts.ABOUT[parts.kind(p)]} Each about {pace.minutes(c, goal_id, parts.key(p))} min" for p in split))
        elif full and g["weekly_amount"]:
            out.append(f"Each week: {g['weekly_amount']} lessons, each about {pace.minutes(c, goal_id, 'lesson')} min")
        if full and L["weekly_minutes"]:
            out.append(f"Time they have for it: about {core.amount_text('minutes', L['weekly_minutes'])} a week")
        if full and (learnt := python.summary(c, goal_id)):
            out.append(learnt)
    sk = skills(c, goal_id)
    if sk and full:
        out.append("Skill map (in order):\n" + "\n".join(
            f"- {s['name']}" + (f" (gap: {s['gap']})" if s["gap"] else "") +
            (f" [mix with: {s['confusable']}]" if s["confusable"] else "") for s in sk))
    st = stages(c, goal_id)
    if st:
        out.append("Stages:\n" + "\n".join(f"- {s['n']}. {s['title']} (to {s['end_date']}, {s['state']}): "
                                            f"{s['covers']}" for s in st))
    b = current_block(c, goal_id)
    if b:
        out.append(f"Current block: {b['focus']} ({b['start_date']} to {b['end_date']})" +
                   "".join(f"\n- week of {w['week_start']}: {w['learning_goal']}" for w in block_weeks(c, b["id"])))
    if full and (theirs := project.summary(c, goal_id) if about_project is None else about_project):
        out.append(theirs)
    focus = week_focus(c, goal_id, today)
    if focus:
        out.append(f"This week's learning goal: {focus}")
    return "\n\n".join(out)


def done_blocks(c: sqlite3.Connection, goal_id: int) -> list[str]:
    return [r["focus"] for r in c.execute("SELECT focus FROM blocks WHERE goal_id = ? AND state = 'done' ORDER BY id",
                                          (goal_id,))]
