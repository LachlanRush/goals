"""A learning goal's parts (DESIGN.md "Parts"): what its week is made of, each so many times a week. Lessons with the tutor, and
Python and the project if it has them. A day has some of them, one after the other, and is done when they are.

- What a day has is worked out when it begins (`day_tasks`): what the week still has, spread over the days it's on. A missed day's
  move on; a day never gets more than its usual ones.
- What's logged says which part it was for (`entries.part_id`), 1 each. None is the lessons' part: lessons, tests, and all that
  was logged before there were parts."""
from __future__ import annotations

import math
import sqlite3
from datetime import date, timedelta
from itertools import combinations

from . import core, pace
from . import days as D

TICK = "tick"   # the source of what only a tick logged, so it can be taken back
KINDS = ("lesson", "python", "project", "other")
ABOUT = {"lesson": "lessons with the tutor, and tests, in the app.", "python": "lessons and exercises in the app.",
         "project": "settling a decision or finishing a milestone, in the app.", "other": "done outside the app, ticked off there."}


def kind(p: sqlite3.Row | dict) -> str:
    """What the app does for a part: by its name, but for the lessons'."""
    name = p["name"].lower()
    return "lesson" if p["app"] else "python" if "python" in name else "project" if "project" in name else "other"


def key(p: sqlite3.Row | dict) -> str:
    k = kind(p)
    return f"part{p['id']}" if k == "other" else k


def of(c: sqlite3.Connection, goal_id: int) -> list[sqlite3.Row]:
    """In the order a day has them, the lessons first. None for most goals."""
    return sorted(c.execute("SELECT * FROM parts WHERE goal_id = ? ORDER BY id", (goal_id,)), key=lambda p: KINDS.index(kind(p)))


def find(c: sqlite3.Connection, goal_id: int, k: str) -> sqlite3.Row | None:
    return next((p for p in of(c, goal_id) if kind(p) == k), None)


def most(c: sqlite3.Connection, goal_id: int) -> int:
    """How many days a week it's on: what the goal's own amount is."""
    return min(7, max((p["times"] for p in of(c, goal_id)), default=0))


def save(c: sqlite3.Connection, goal_id: int, rows: list[dict]) -> None:
    """All its parts, the lessons' first: {id (if it's there already), name, times}. Fewer than two: it has no parts."""
    have = {p["id"] for p in of(c, goal_id)}
    rows = rows if len(rows) > 1 else []
    for gone in have - {r.get("id") for r in rows}:
        c.execute("DELETE FROM parts WHERE id = ?", (gone,))
    for i, r in enumerate(rows):
        if r.get("id") in have:
            c.execute("UPDATE parts SET name = ?, times = ?, app = ? WHERE id = ?", (r["name"], r["times"], i == 0, r["id"]))
        else:
            c.execute("INSERT INTO parts (goal_id, name, minutes, times, app) VALUES (?, ?, 0, ?, ?)", (goal_id, r["name"], r["times"], i == 0))


def light(c: sqlite3.Connection, goal_id: int, start: date) -> bool:
    """A week the plan has at about half."""
    return bool(c.execute("SELECT 1 FROM block_weeks w JOIN blocks b ON b.id = w.block_id WHERE b.goal_id = ? AND w.week_start = ? AND w.light",
                          (goal_id, start.isoformat())).fetchone())


def times(c: sqlite3.Connection, g: sqlite3.Row, p: sqlite3.Row, start: date) -> int:
    if not core.amount_for(c, g, start):
        return 0
    return math.ceil(p["times"] / 2) if light(c, g["id"], start) else p["times"]


def week(c: sqlite3.Connection, g: sqlite3.Row, start: date) -> list[dict]:
    """Each part's week: {id, name, app, kind, key, times, done}."""
    done = dict(c.execute("SELECT COALESCE(part_id, 0), SUM(amount) FROM entries WHERE goal_id = ? AND date BETWEEN ? AND ? GROUP BY 1",
                          (g["id"], start.isoformat(), (start + timedelta(days=6)).isoformat())).fetchall())
    return [{"id": p["id"], "name": p["name"], "app": bool(p["app"]), "kind": kind(p), "key": key(p),
             "times": times(c, g, p, start), "done": done.get(0 if p["app"] else p["id"], 0)} for p in of(c, g["id"])]


def met(c: sqlite3.Connection, g: sqlite3.Row, start: date) -> bool:
    w = week(c, g, start)
    return any(p["times"] for p in w) and all(p["done"] >= p["times"] for p in w)


def _most_a_day(g: sqlite3.Row, p: dict) -> int:
    """What a day has of it at most, however much was missed."""
    return max(1, math.ceil(p["times"] / (len(D.parse_days(g["default_days"])) or 7)))


def days_for(g: sqlite3.Row, rest: list[dict]) -> int:
    """How many days what's left (`left` of each) needs."""
    return max((math.ceil(p["left"] / _most_a_day(g, p)) for p in rest), default=0)


def share_out(g: sqlite3.Row, rest: list[dict], days: int) -> list[dict[str, int]]:
    """What's left over so many days: {key: n} for each. The most frequent first; the others where there's least, and apart."""
    out, load = [{} for _ in range(days)], [0] * days
    for p in sorted(rest, key=lambda p: (-p["left"], -p["minutes"])):
        each, extra = divmod(min(p["left"], _most_a_day(g, p) * days), days)

        def cost(on: tuple[int, ...]) -> tuple:
            return (sum((n + (each + (i in on)) * p["minutes"]) ** 2 for i, n in enumerate(load)),
                    -min((b - a for a, b in zip(on, on[1:])), default=0), on)

        on = min(combinations(range(days), extra), key=cost)
        for i in range(days):
            if n := each + (i in on):
                out[i][p["key"]] = n
                load[i] += n * p["minutes"]
    return out


def _nothing_to_settle(c: sqlite3.Connection, goal_id: int) -> bool:
    """The project waits for a build, or is finished."""
    from . import project
    waits = project.unfinished(c, goal_id)
    return not project.drafts(c, goal_id) and (
        bool(project.milestones(c, goal_id)) and not project.current(c, goal_id) or bool(waits) and not any(d["ticket_state"] == "waiting" for d in waits))


def settle(c: sqlite3.Connection, g: sqlite3.Row, d: date, later: list[str]) -> None:
    """What today has, once, when it begins. `later`: the other days the goal is still on this week."""
    if c.execute("SELECT 1 FROM day_tasks WHERE date = ? AND goal_id = ?", (d.isoformat(), g["id"])).fetchone():
        return
    for k, n in expected(c, g, d, [x for x in later if x > d.isoformat()]).items():
        if k != "project" or not _nothing_to_settle(c, g["id"]):
            pace.settle(c, d, g["id"], k, n)


def expected(c: sqlite3.Connection, g: sqlite3.Row, d: date, others: list[str], settled: dict[str, int] | None = None) -> dict[str, int]:
    """What a day has, if the goal is also on `others`. `settled`: what today still has, which isn't theirs."""
    days = sorted({d.isoformat(), *others})
    rest = [p | {"left": max(0, p["times"] - p["done"] - (settled or {}).get(p["key"], 0)), "minutes": pace.minutes(c, g["id"], p["key"])}
            for p in week(c, g, D.week_start(d))]
    return share_out(g, rest, len(days))[days.index(d.isoformat())]


def day(c: sqlite3.Connection, g: sqlite3.Row, d: date, test: int = 0) -> dict:
    """Today's: `tasks` in order, {key, kind, id, name, n, minutes, done}, and how far it is. `test`: the minutes of a test, which
    takes a lesson's place."""
    logged = dict(c.execute("SELECT COALESCE(part_id, 0), SUM(amount) FROM entries WHERE goal_id = ? AND date = ? GROUP BY 1",
                            (g["id"], d.isoformat())).fetchall())
    ticked = c.execute("SELECT 1 FROM entries WHERE goal_id = ? AND date = ? AND source = ?", (g["id"], d.isoformat(), TICK)).fetchone()
    has = {r["task"]: r for r in c.execute("SELECT * FROM day_tasks WHERE date = ? AND goal_id = ?", (d.isoformat(), g["id"]))}
    tasks = []
    for p in of(c, g["id"]):
        k, r = key(p), has.get(key(p))
        test_now = test if p["app"] else 0
        if r or test_now:
            n, done = r["n"] if r else 1, logged.get(0 if p["app"] else p["id"], 0)
            tasks.append({"key": k, "kind": kind(p), "id": p["id"], "name": p["name"], "n": n, "done": done >= n,
                          "minutes": test_now or r["minutes"] * n, "left": max(0, n - done)})
    return {"tasks": tasks, "minutes": sum(t["minutes"] for t in tasks), "left": sum(t["minutes"] for t in tasks if not t["done"]),
            "logged": sum(logged.values()), "done": bool(tasks) and all(t["done"] for t in tasks), "ticked": bool(ticked)}


def finished(c: sqlite3.Connection, goal_id: int, k: str, d: date, minutes: int | None = None, note: str = "") -> None:
    """One of them is done, in the app. It takes the place of one ticked by hand that day."""
    if not (p := find(c, goal_id, k)):
        return
    if e := said(c, p["id"], d):
        c.execute("DELETE FROM entries WHERE id = ?", (e["id"],))
    core.log_extra(c, goal_id, 1, d, note, part_id=p["id"], source="session", task=k, minutes=minutes)


def log(c: sqlite3.Connection, part: sqlite3.Row, d: date, on: bool) -> None:
    """Done, by hand, or not after all."""
    with c:
        c.execute("BEGIN IMMEDIATE")   # so a second tap doesn't log it twice
        e = said(c, part["id"], d)
        if on and not e:
            core.log_extra(c, part["goal_id"], 1, d, part_id=part["id"], task=key(part))
        elif e and not on:
            core.delete_entry(c, e["id"], d)


def said(c: sqlite3.Connection, part_id: int, d: date) -> sqlite3.Row | None:
    """What Done logged for a part that day."""
    return c.execute("SELECT * FROM entries WHERE part_id = ? AND date = ? AND source = 'manual'", (part_id, d.isoformat())).fetchone()


def tick(c: sqlite3.Connection, g: sqlite3.Row, tasks: list[dict], d: date) -> None:
    """The day is done: whatever it still had."""
    for t in tasks:
        if t["left"]:
            core.log_extra(c, g["id"], t["left"], d, part_id=None if t["kind"] == "lesson" else t["id"], source=TICK, task=t["key"])


def untick(c: sqlite3.Connection, g: sqlite3.Row, d: date) -> None:
    """Only what ticking logged goes."""
    for e in c.execute("SELECT id FROM entries WHERE goal_id = ? AND date = ? AND source = ?", (g["id"], d.isoformat(), TICK)).fetchall():
        core.delete_entry(c, e["id"], d)
