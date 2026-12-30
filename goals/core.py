"""What the app does, apart from showing it: goals, a week's amounts, a day's items, logging.

Rules (DESIGN.md, "Goal-setting rules"):
- A week gives each goal an amount, carried on from the week before by itself. Which day it's done, and when, is picked
  a day at a time (dayplan.py), and gives that day an item.
- Progress is the sum of a goal's entries in the week.
- An item not done by the end of its day is dropped: the goal can be picked again while its week isn't met.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta

from . import days as D

# --- goals -------------------------------------------------------------------------------------------------------


def goals(c: sqlite3.Connection, active_only: bool = True) -> list[sqlite3.Row]:
    """The tracked ones: not the one-offs typed into a +."""
    q = "SELECT * FROM goals WHERE kind != 'once'" + (" AND active = 1" if active_only else "") + " ORDER BY active DESC, position"
    return c.execute(q).fetchall()


def goal(c: sqlite3.Connection, goal_id: int) -> sqlite3.Row | None:
    return c.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()


def add_goal(c: sqlite3.Connection, *, name: str, kind: str, unit: str, weekly_amount: int, default_days: str = "",
             session_minutes: int | None = None) -> int:
    pos = c.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM goals").fetchone()[0]
    cur = c.execute("INSERT INTO goals (name, kind, unit, weekly_amount, default_days, session_minutes, position) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (name.strip(), kind, unit, weekly_amount, D.join_days(default_days.split(",")),
                     session_minutes, pos))
    return cur.lastrowid


def update_goal(c: sqlite3.Connection, goal_id: int, *, name: str, kind: str, unit: str, weekly_amount: int,
                default_days: str, session_minutes: int | None, active: bool) -> None:
    c.execute("UPDATE goals SET name = ?, kind = ?, unit = ?, weekly_amount = ?, default_days = ?, "
              "session_minutes = ?, active = ? WHERE id = ?",
              (name.strip(), kind, unit, weekly_amount, D.join_days(default_days.split(",")),
               session_minutes, int(active), goal_id))


def per_item(g: sqlite3.Row, amount: int) -> int:
    """What doing it once is worth: 1 time, or a session's minutes (the goal's own, else the week's split over its
    usual days, rounded to 5, else up to 30)."""
    if g["unit"] == "times":
        return 1
    if g["session_minutes"]:
        return g["session_minutes"]
    n = len(D.parse_days(g["default_days"]))
    return max(5, round(amount / n / 5) * 5 if n else min(amount, 30))


def amount_text(unit: str, n: int) -> str:
    if unit == "times":
        return f"{n}×"
    h, m = divmod(n, 60)
    return f"{h} h {m} min" if h and m else f"{h} h" if h else f"{m} min"


def mins_input(n: int) -> str:
    """Minutes as typed in a form: 300 -> '5h', 90 -> '1h30', 45 -> '45'."""
    h, m = divmod(n, 60)
    return f"{h}h{m:02d}" if h and m else f"{h}h" if h else str(m)


def mins_short(n: int) -> str:
    """On tokens: 75 -> '1h15', 60 -> '1h', 45 -> '45m'."""
    return mins_input(n) if n >= 60 else f"{n}m"


# --- weeks -------------------------------------------------------------------------------------------------------


def week_goals(c: sqlite3.Connection, start: date) -> list[sqlite3.Row]:
    return c.execute("SELECT wg.*, g.name, g.kind, g.unit, g.session_minutes, g.default_days FROM week_goals wg "
                     "JOIN goals g ON g.id = wg.goal_id WHERE wg.week_start = ? AND wg.amount > 0 ORDER BY g.position",
                     (start.isoformat(),)).fetchall()


def amount_for(c: sqlite3.Connection, g: sqlite3.Row, start: date) -> int:
    """A goal's amount in a week, set or not yet: the week's own, else the last week's that has one, else the goal's.
    0: left out."""
    r = c.execute("SELECT amount FROM week_goals WHERE goal_id = ? AND week_start <= ? ORDER BY week_start DESC LIMIT 1",
                  (g["id"], start.isoformat())).fetchone()
    return r["amount"] if r else g["weekly_amount"]


def _set_week(c: sqlite3.Connection, start: date, goal_id: int, amount: int) -> None:
    c.execute("INSERT INTO week_goals (week_start, goal_id, amount, days) VALUES (?, ?, ?, '') "
              "ON CONFLICT(week_start, goal_id) DO UPDATE SET amount = excluded.amount", (start.isoformat(), goal_id, amount))


def ensure_week(c: sqlite3.Connection, start: date) -> None:
    """Every goal in use has its amount this week, with nothing to approve. A sprint has none: it has its own days."""
    have = {r[0] for r in c.execute("SELECT goal_id FROM week_goals WHERE week_start = ?", (start.isoformat(),))}
    for g in goals(c):
        if g["kind"] != "sprint" and g["id"] not in have:
            _set_week(c, start, g["id"], amount_for(c, g, start))


# --- progress ----------------------------------------------------------------------------------------------------


def progress(c: sqlite3.Connection, goal_id: int, start: date) -> int:
    end = start + timedelta(days=6)
    return c.execute("SELECT COALESCE(SUM(amount), 0) FROM entries WHERE goal_id = ? AND date BETWEEN ? AND ?",
                     (goal_id, start.isoformat(), end.isoformat())).fetchone()[0]


def week_amount(c: sqlite3.Connection, goal_id: int, start: date) -> int | None:
    """The goal's amount this week, or None if it isn't in the week. With parts, it's only how many days it's on."""
    r = c.execute("SELECT amount FROM week_goals WHERE week_start = ? AND goal_id = ?",
                  (start.isoformat(), goal_id)).fetchone()
    return r["amount"] or None if r else None


def met(c: sqlite3.Connection, goal_id: int, start: date) -> bool:
    from . import parts   # it builds on this module
    if parts.of(c, goal_id):
        return parts.met(c, goal(c, goal_id), start)
    amount = week_amount(c, goal_id, start)
    return bool(amount) and progress(c, goal_id, start) >= amount


def _drop_rest_if_met(c: sqlite3.Connection, goal_id: int, d: date) -> None:
    start = D.week_start(d)
    if met(c, goal_id, start):   # with parts, another one can meet it while a session is going on: that stays
        c.execute("UPDATE items SET state = 'dropped' WHERE goal_id = ? AND state = 'todo' AND date >= ? AND date <= ? "
                  "AND test_id IS NULL AND NOT (goal_id IN (SELECT goal_id FROM parts) AND id IN (SELECT item_id FROM session_messages))", (goal_id, d.isoformat(), (start + timedelta(days=6)).isoformat()))


# --- items -------------------------------------------------------------------------------------------------------


def item(c: sqlite3.Connection, item_id: int) -> sqlite3.Row | None:
    return c.execute("SELECT i.*, g.name, g.kind, g.unit, g.session_minutes FROM items i "
                     "JOIN goals g ON g.id = i.goal_id WHERE i.id = ?", (item_id,)).fetchone()


def roll_over(c: sqlite3.Connection, today: date) -> None:
    """Items left open on earlier days are dropped. A lesson that was begun goes on where it was the next time one is opened
    (dayplan._open_item). Safe to run on every page load."""
    c.execute("UPDATE items SET state = 'dropped' WHERE state = 'todo' AND date < ? AND test_id IS NULL",
              (today.isoformat(),))   # tests stay due until taken (ladder.ensure_tests)


def complete(c: sqlite3.Connection, item_id: int, today: date, amount: int | None = None, source: str = "manual",
             note: str = "", minutes: int | None = None) -> None:
    """`minutes`: how long it took, if the app could tell."""
    it = item(c, item_id)
    if not it or it["state"] != "todo":
        return
    if amount is None:
        g = goal(c, it["goal_id"])
        amount = per_item(g, week_amount(c, g["id"], D.week_start(today)) or g["weekly_amount"])
    task = it["task"] or ("" if it["kind"] != "learning" else "test" if it["test_id"] else "lesson")
    c.execute("INSERT INTO entries (goal_id, date, amount, source, item_id, note, task, minutes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
              (it["goal_id"], today.isoformat(), amount, source, item_id, note, task, minutes))
    c.execute("UPDATE items SET state = 'done', done_at = datetime('now') WHERE id = ?", (item_id,))
    _drop_rest_if_met(c, it["goal_id"], today)


def undo(c: sqlite3.Connection, item_id: int, today: date) -> None:
    it = item(c, item_id)
    if not it or it["state"] != "done":
        return
    c.execute("DELETE FROM entries WHERE item_id = ?", (item_id,))
    c.execute("UPDATE items SET state = 'todo', done_at = NULL WHERE id = ?", (item_id,))
    if not it["task"]:
        _undrop(c, it["goal_id"], today)


def update_once(c: sqlite3.Connection, goal_id: int, name: str, minutes: int) -> None:
    """A one-off's name and length, also where it's been put on a day or done."""
    name = " ".join(name.split())
    c.execute("UPDATE goals SET name = ?, weekly_amount = ?, session_minutes = ? WHERE id = ?", (name, minutes, minutes, goal_id))
    c.execute("UPDATE items SET title = ? WHERE goal_id = ?", (name, goal_id))
    c.execute("UPDATE entries SET amount = ? WHERE goal_id = ?", (minutes, goal_id))


def remove_once(c: sqlite3.Connection, goal_id: int) -> None:
    """A one-off, gone altogether."""
    if (g := goal(c, goal_id)) and g["kind"] == "once":
        for table in ("entries", "items", "slots", "week_days"):
            c.execute(f"DELETE FROM {table} WHERE goal_id = ?", (goal_id,))
        c.execute("DELETE FROM goals WHERE id = ?", (goal_id,))


def _undrop(c: sqlite3.Connection, goal_id: int, today: date) -> None:
    """The goal's week isn't met any more: bring back what meeting it took off today."""
    if not met(c, goal_id, D.week_start(today)):
        c.execute("UPDATE items SET state = 'todo' WHERE goal_id = ? AND state = 'dropped' AND date = ?",
                  (goal_id, today.isoformat()))


def log_extra(c: sqlite3.Connection, goal_id: int, amount: int, today: date, note: str = "", part_id: int | None = None,
              source: str = "manual", task: str = "", minutes: int | None = None) -> None:
    """Logged without an item (an extra gym session, an evening of German nobody planned, one of a goal's parts)."""
    c.execute("INSERT INTO entries (goal_id, date, amount, note, part_id, source, task, minutes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
              (goal_id, today.isoformat(), amount, note, part_id, source, task, minutes))
    _drop_rest_if_met(c, goal_id, today)


def delete_entry(c: sqlite3.Connection, entry_id: int, today: date) -> None:
    e = c.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if not e:
        return
    if e["item_id"]:
        undo(c, e["item_id"], today)
    else:
        c.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
        _undrop(c, e["goal_id"], today)


# --- the day -----------------------------------------------------------------------------------------------------


def set_amount(c: sqlite3.Connection, goal_id: int, amount: int, today: date) -> None:
    """A new weekly target from this week on. A goal left out of the week is in it again."""
    start = D.week_start(today)
    _set_week(c, start, goal_id, amount)
    c.execute("UPDATE week_goals SET amount = ? WHERE goal_id = ? AND week_start > ?", (amount, goal_id, start.isoformat()))
    c.execute("UPDATE goals SET weekly_amount = ? WHERE id = ?", (amount, goal_id))


def day(c: sqlite3.Connection, today: date) -> dict:
    """Today's page: open items in the order they're planned (the first is "next"), then those without a time in goal
    order; what's done; and each goal's week so far."""
    from . import dayplan, ladder, sprint   # these build on this module
    start = D.week_start(today)
    ensure_week(c, start)
    roll_over(c, today)
    sprint.ensure_items(c, today)
    dayplan.fill(c, today)
    dayplan.settle(c, today)
    dayplan.make_items(c, today)
    ladder.ensure_tests(c, today)
    times = {(b["goal_id"], b["task"]): b["start"] for b in dayplan.blocks(c, today, today)}
    rows = c.execute("SELECT i.*, g.name, g.kind, g.unit, g.session_minutes, g.position FROM items i "
                     "JOIN goals g ON g.id = i.goal_id WHERE i.date = ? AND i.state IN ('todo', 'done') "
                     "ORDER BY g.position, i.id", (today.isoformat(),)).fetchall()
    weekly = {}
    for wg in week_goals(c, start):
        weekly[wg["goal_id"]] = {"amount": wg["amount"], "done": progress(c, wg["goal_id"], start),
                                 "per_item": per_item(wg, wg["amount"])}
    items = [dict(r) | {"week": weekly.get(r["goal_id"]), "start": times.get((r["goal_id"], sprint.RUN if r["task"] else "")),
                        "focus": ladder.week_focus(c, r["goal_id"], today) if r["kind"] == "learning" else ""}
             for r in rows]
    return {
        "todo": sorted((i for i in items if i["state"] == "todo"), key=lambda i: (i["start"] is None, i["start"] or 0)),
        "done": [i for i in items if i["state"] == "done"],
        "weekly": weekly,
    }


def entries(c: sqlite3.Connection, start: date) -> list[sqlite3.Row]:
    return c.execute("SELECT e.*, g.name, g.unit FROM entries e JOIN goals g ON g.id = e.goal_id "
                     "WHERE e.date BETWEEN ? AND ? ORDER BY e.date DESC, e.id DESC",
                     (start.isoformat(), (start + timedelta(days=6)).isoformat())).fetchall()


# --- learning goals ----------------------------------------------------------------------------------------------


def weak_points(c: sqlite3.Connection, goal_id: int, resolved: bool = False) -> list[sqlite3.Row]:
    return c.execute("SELECT * FROM weak_points WHERE goal_id = ? AND resolved_at IS " +
                     ("NOT NULL" if resolved else "NULL") + " ORDER BY hits DESC, last_seen DESC",
                     (goal_id,)).fetchall()


def short_label(text: str) -> str:
    """A weak point's name: what comes before any explanation, at most 8 words."""
    t = re.split(r":| — | - |\(|;", text.strip(), maxsplit=1)[0].strip(" .*_")
    words = t.split()
    return " ".join(words[:8]) + ("…" if len(words) > 8 else "")


def add_weak_point(c: sqlite3.Connection, goal_id: int, text: str) -> None:
    text = short_label(text)
    if not text:
        return
    same = c.execute("SELECT id FROM weak_points WHERE goal_id = ? AND resolved_at IS NULL AND lower(text) = lower(?)",
                     (goal_id, text.strip())).fetchone()
    if same:   # wrong again: it starts over towards the 3 separate sessions that close it
        c.execute("UPDATE weak_points SET hits = hits + 1, streak = 0, streak_item = NULL, last_seen = datetime('now') "
                  "WHERE id = ?", (same["id"],))
    else:
        c.execute("INSERT INTO weak_points (goal_id, text) VALUES (?, ?)", (goal_id, text.strip()))


def weak_point_right(c: sqlite3.Connection, wp_id: int, item_id: int) -> None:
    """Got right in a session: counts once per session; the third separate session in a row closes it
    (LEARNING.md, successive relearning)."""
    w = c.execute("SELECT * FROM weak_points WHERE id = ? AND resolved_at IS NULL", (wp_id,)).fetchone()
    if not w or w["streak_item"] == item_id:
        return
    c.execute("UPDATE weak_points SET streak = streak + 1, streak_item = ?, last_seen = datetime('now') WHERE id = ?",
              (item_id, wp_id))
    if w["streak"] + 1 >= 3:
        resolve_weak_point(c, wp_id)


# Words asked about in the news (sprint.py): kept like weak points, and closed after 3 days right in a row.


def words(c: sqlite3.Connection, goal_id: int) -> list[sqlite3.Row]:
    return c.execute("SELECT * FROM words WHERE goal_id = ? AND resolved_at IS NULL ORDER BY asked DESC, last_day DESC, id DESC",
                     (goal_id,)).fetchall()


def add_word(c: sqlite3.Connection, goal_id: int, word: str, meaning: str, today: date) -> bool:
    """One they had to ask about. Asked again, it starts over, even if it was closed."""
    word, meaning = " ".join(word.split())[:80], " ".join(meaning.split())[:80]
    if not word or not meaning:
        return False
    bare = lambda w: re.sub(r"^(der|die|das) ", "", w.lower())
    same = next((r for r in c.execute("SELECT * FROM words WHERE goal_id = ?", (goal_id,)) if bare(r["word"]) == bare(word)), None)
    if same:
        c.execute("UPDATE words SET meaning = ?, asked = asked + 1, streak = 0, last_day = ?, resolved_at = NULL WHERE id = ?",
                  (meaning, today.isoformat(), same["id"]))
    else:
        c.execute("INSERT INTO words (goal_id, word, meaning, last_day) VALUES (?, ?, ?, ?)",
                  (goal_id, word, meaning, today.isoformat()))
    return True


def due_words(c: sqlite3.Connection, goal_id: int, today: date) -> list[sqlite3.Row]:
    """The next to match: at most 5, not on the day they came up."""
    return c.execute("SELECT * FROM words WHERE goal_id = ? AND resolved_at IS NULL AND last_day < ? "
                     "ORDER BY last_day, streak, id LIMIT 5", (goal_id, today.isoformat())).fetchall()


def matched_word(c: sqlite3.Connection, word_id: int, right: bool, today: date) -> None:
    c.execute("UPDATE words SET streak = CASE WHEN ? THEN streak + 1 ELSE 0 END, last_day = ? WHERE id = ?",
              (right, today.isoformat(), word_id))
    c.execute("UPDATE words SET resolved_at = datetime('now') WHERE id = ? AND streak >= 3", (word_id,))


def resolve_weak_point(c: sqlite3.Connection, wp_id: int) -> None:
    c.execute("UPDATE weak_points SET resolved_at = datetime('now') WHERE id = ?", (wp_id,))
