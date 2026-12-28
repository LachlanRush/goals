"""A learning goal's parts (DESIGN.md "Parts"): its weekly time split by what it's spent on. One is the app's own sessions
and tests, the others are done elsewhere and logged here.

- The goal is still one thing on Today and Week. Its day is done when a day's share of the week is logged, whichever parts
  that went to, or when it's ticked.
- A part's minutes are kept as they were typed. What they come to in a week is worked out from that week's amount, so
  lowering the goal's time and putting it back gives the same parts again.
- What's logged says which part it was for (`entries.part_id`); nothing said is the app's part: sessions, tests, and all
  that was logged before there were parts."""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from . import core
from . import days as D

TICK = "tick"   # the source of what only a tick logged, so it can be taken back


def of(c: sqlite3.Connection, goal_id: int) -> list[sqlite3.Row]:
    """The app's part first. None for most goals."""
    return c.execute("SELECT * FROM parts WHERE goal_id = ? ORDER BY app DESC, id", (goal_id,)).fetchall()


def save(c: sqlite3.Connection, goal_id: int, rows: list[dict]) -> None:
    """All its parts, the app's first: {id (if it's there already), name, minutes}. Fewer than two: it has no parts."""
    have = {p["id"] for p in of(c, goal_id)}
    rows = rows if len(rows) > 1 else []
    for gone in have - {r.get("id") for r in rows}:
        c.execute("DELETE FROM parts WHERE id = ?", (gone,))
    for i, r in enumerate(rows):
        if r.get("id") in have:
            c.execute("UPDATE parts SET name = ?, minutes = ?, app = ? WHERE id = ?", (r["name"], r["minutes"], i == 0, r["id"]))
        else:
            c.execute("INSERT INTO parts (goal_id, name, minutes, app) VALUES (?, ?, ?, ?)", (goal_id, r["name"], r["minutes"], i == 0))


def scaled(parts: list[sqlite3.Row], amount: int) -> list[int]:
    """Each part's minutes when the goal's week is `amount`: in 5s, adding up to it."""
    base = [p["minutes"] for p in parts]
    if amount == sum(base):
        return base
    step = 1 if amount % 5 else 5
    exact = [amount * b / sum(base) / step for b in base]
    out = [int(x) for x in exact]
    short = amount // step - sum(out)
    for i in sorted(range(len(out)), key=lambda i: out[i] - exact[i])[:short]:
        out[i] += 1
    return [n * step for n in out]


def week(c: sqlite3.Connection, g: sqlite3.Row, start: date) -> list[dict]:
    """Each part's week, {id, name, app, minutes, done}, the one furthest behind first: the smallest share of its time done."""
    parts = of(c, g["id"])
    done = dict(c.execute("SELECT COALESCE(part_id, 0), SUM(amount) FROM entries WHERE goal_id = ? AND date BETWEEN ? AND ? GROUP BY 1",
                          (g["id"], start.isoformat(), (start + timedelta(days=6)).isoformat())).fetchall())
    out = [{"id": p["id"], "name": p["name"], "app": bool(p["app"]), "minutes": n, "done": done.get(0 if p["app"] else p["id"], 0)}
           for p, n in zip(parts, scaled(parts, core.amount_for(c, g, start)))]
    return sorted(out, key=lambda p: p["done"] / p["minutes"] if p["minutes"] else float("inf"))


def share(g: sqlite3.Row, amount: int, rest: int) -> int:
    """A day's part of a week of `amount`, with `rest` of it left when the day began: at most that, if there's any."""
    each = core.per_item(g, amount)
    return min(each, rest) if rest > 0 else each


def day(c: sqlite3.Connection, g: sqlite3.Row, d: date) -> dict:
    """A day's share of the week (at most what the week still had left), and how much of it is logged."""
    start = D.week_start(d)
    amount = core.amount_for(c, g, start)
    logged, ticked = c.execute("SELECT COALESCE(SUM(amount), 0), COALESCE(SUM(source = ?), 0) FROM entries WHERE goal_id = ? AND date = ?",
                               (TICK, g["id"], d.isoformat())).fetchone()
    n = share(g, amount, amount - (core.progress(c, g["id"], start) - logged))
    return {"share": n, "logged": logged, "left": max(0, n - logged), "done": logged >= n, "ticked": bool(ticked)}


def session_minutes(parts: list[sqlite3.Row], share: int) -> int:
    """How long a session is: the app's part of a day's share."""
    return max(5, round(share * parts[0]["minutes"] / sum(p["minutes"] for p in parts) / 5) * 5)


def log(c: sqlite3.Connection, part: sqlite3.Row, d: date, minutes: int) -> None:
    """Done elsewhere: how long it was that day, in place of what was said before. 0: not done after all."""
    with c:
        c.execute("BEGIN IMMEDIATE")   # so a second tap doesn't log it twice
        if e := said(c, part["id"], d):
            core.delete_entry(c, e["id"], d)
        if minutes:
            core.log_extra(c, part["goal_id"], minutes, d, part_id=part["id"])


def said(c: sqlite3.Connection, part_id: int, d: date) -> sqlite3.Row | None:
    """What Done logged for a part that day."""
    return c.execute("SELECT * FROM entries WHERE part_id = ? AND date = ? AND source = 'manual'", (part_id, d.isoformat())).fetchone()


def tick(c: sqlite3.Connection, g: sqlite3.Row, d: date) -> None:
    """The day is done: what's left of its share goes to the part furthest behind."""
    with c:
        c.execute("BEGIN IMMEDIATE")
        if left := day(c, g, d)["left"]:
            p = week(c, g, D.week_start(d))[0]
            core.log_extra(c, g["id"], left, d, part_id=None if p["app"] else p["id"], source=TICK)


def untick(c: sqlite3.Connection, g: sqlite3.Row, d: date) -> None:
    """Only what ticking logged goes."""
    for e in c.execute("SELECT id FROM entries WHERE goal_id = ? AND date = ? AND source = ?", (g["id"], d.isoformat(), TICK)).fetchall():
        core.delete_entry(c, e["id"], d)
