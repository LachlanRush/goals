"""The day plan: when today's and tomorrow's goals are meant to be done, as blocks from 08:00 to 20:00.

- Planned a day at a time, usually the night before or that morning. Only the week's amounts are set ahead (core.py).
- A block (`slots`) is only a plan. Progress comes from what's ticked off, whenever that was. One a day per goal; a
  sprint's tasks are one block. How long it is comes from the goal, not the plan.
- Blocks don't overlap: one put on another moves what's after it down. If that would pass 20:00, it isn't placed.
- Placing something today puts it on today's list. Something not done by the day's end can be placed again.
"""
from __future__ import annotations

import math
import sqlite3
from datetime import date, datetime, time, timedelta

from . import core, db, ladder, sprint
from . import days as D

OPEN, CLOSE = 8 * 60, 20 * 60   # minutes after midnight
STEP = 5                        # starts are on these
SHORTEST = 30                   # room a block takes at least, so a 10-minute one can still be read and tapped
NUDGE = 15                      # what Earlier and Later move it by
UNKNOWN = 60                    # a goal counted in times, until it says how long one takes


class NoRoom(Exception):
    """It wasn't placed; the message says why."""


def last_day(today: date) -> date:
    return today + timedelta(days=1)


def _due_test(c: sqlite3.Connection, goal_id: int, d: date, today: date) -> sqlite3.Row | None:
    """A checkpoint test for that day; today's include any still waiting from before."""
    return c.execute(f"SELECT * FROM tests WHERE goal_id = ? AND kind != 'diagnostic' AND state IN ('due', 'error') "
                     f"AND date {'<=' if d == today else '='} ? ORDER BY date LIMIT 1", (goal_id, d.isoformat())).fetchone()


def things(c: sqlite3.Connection, d: date, today: date) -> dict[tuple[int, str], dict]:
    """What could be done on a day, by (goal, task): a sprint's run, tests, and goals whose week isn't met."""
    start, left = D.week_start(d), 7 - d.weekday()
    items = {(i["goal_id"], i["task"] or ""): i for i in c.execute(
        "SELECT * FROM items WHERE date = ? AND state IN ('todo', 'done') ORDER BY id", (d.isoformat(),))} if d == today else {}
    out = {}

    def add(g, task, title, minutes, **more):
        it = items.get((g["id"], task))
        out[g["id"], task] = {
            "goal_id": g["id"], "task": task, "title": it["title"] if it else title, "minutes": minutes, "item": it["id"] if it else None,
            "room": min(CLOSE - OPEN, max(SHORTEST, math.ceil(minutes / STEP) * STEP)),
            "done": bool(it and it["state"] == "done"), "kind": g["kind"], "week": "", "begun": False, "tight": False,
            "order": (1, 0)} | more

    for g in core.goals(c):
        test = _due_test(c, g["id"], d, today)
        if g["kind"] == "sprint":
            S = sprint.get(c, g["id"])
            if d == today:
                steps = sprint.run(c, g["id"], d)
            else:
                steps = [{"name": sprint.STEPS[t], "minutes": sprint.MINUTES[t], "done": False}
                         for t in (sprint.tasks_on(c, S, d) if S else [])]
            if steps:
                rest = [s for s in steps if not s["done"]]
                add(g, sprint.RUN, g["name"], sum(s["minutes"] for s in rest or steps), done=not rest,
                    item=(rest or steps)[0].get("id"), begun=len(rest) < len(steps))
        if test:
            add(g, "", f"{g['name']}: {ladder.KINDS[test['kind']].lower()}", test["minutes"], order=(0, 0), kind="test")
        elif g["kind"] != "sprint" or (g["id"], "") in items:
            amount = core.amount_for(c, g, start)
            done = core.progress(c, g["id"], start)
            if (g["id"], "") not in items and (not amount or done >= amount):
                continue
            each = core.per_item(g, amount)
            to_go = math.ceil((amount - done) / each)
            add(g, "", g["name"], g["session_minutes"] or (each if g["unit"] == "minutes" else UNKNOWN),
                week=f"{done} of {amount}" if g["unit"] == "times" and amount and amount > 1 else "",
                tight=to_go >= left and to_go > 0,
                order=(2 if D.day_key(d) in D.parse_days(g["default_days"]) else 3, left - to_go))
    return out


def _slide(blocks: list[dict]) -> list[dict]:
    """In order, each starting no earlier than the one before it ends."""
    t = OPEN
    for b in blocks:
        b["start"] = max(b["start"], t)
        b["end"] = t = b["start"] + b["room"]
    return blocks


def _save(c: sqlite3.Connection, d: date, blocks: list[dict]) -> None:
    c.executemany("INSERT INTO slots (date, goal_id, task, start_min) VALUES (?, ?, ?, ?) "
                  "ON CONFLICT(date, goal_id, task) DO UPDATE SET start_min = excluded.start_min",
                  [(d.isoformat(), b["goal_id"], b["task"], b["start"]) for b in blocks])


def _remove(c: sqlite3.Connection, d: date, b: dict) -> None:
    c.execute("DELETE FROM slots WHERE date = ? AND goal_id = ? AND task = ?", (d.isoformat(), b["goal_id"], b["task"]))


def blocks(c: sqlite3.Connection, d: date, today: date, all_: dict | None = None) -> list[dict]:
    """The day's blocks in order. Kept in step with the goals: if one takes longer now, what's after it moves down, and
    what no longer fits is unplaced. Done ones give way to those still to do."""
    all_ = things(c, d, today) if all_ is None else all_
    placed = [all_[k] | {"start": s["start_min"], "was": s["start_min"]}
              for s in c.execute("SELECT * FROM slots WHERE date = ? ORDER BY start_min, rowid", (d.isoformat(),)).fetchall()
              if (k := (s["goal_id"], s["task"])) in all_]
    todo = _slide([b for b in placed if not b["done"]])
    fit = [b for b in todo if b["end"] <= CLOSE]
    done = [b | {"end": b["start"] + b["room"]} for b in placed if b["done"]]
    clear = [b for b in done if not any(b["start"] < t["end"] and t["start"] < b["end"] for t in fit)]
    for b in todo + done:
        if b not in fit and b not in clear:
            _remove(c, d, b)
    _save(c, d, [b for b in fit if b["start"] != b["was"]])
    return sorted(fit + clear, key=lambda b: b["start"])


def tray(all_: dict, placed: list[dict]) -> list[dict]:
    """What isn't placed yet: tests, a sprint's run, then goals on their usual day, those with least time left first.
    Then what's done without having had a time."""
    have = {(b["goal_id"], b["task"]) for b in placed}
    return sorted((t for k, t in all_.items() if k not in have), key=lambda t: (t["done"], t["order"]))


def opens(blocks: list[dict], now: int) -> int:
    """The hour today's plan starts at: this one, or an earlier one with something still to do. What's past isn't shown."""
    still = [b["start"] for b in blocks if not b["done"]]
    return max(OPEN, min([now, CLOSE - 60, *still]) // 60 * 60)


def view(c: sqlite3.Connection, d: date, today: date) -> dict:
    all_ = things(c, d, today)
    placed = blocks(c, d, today, all_)
    todo = tray(all_, placed)
    for t in placed + todo:
        ids = [s["id"] for s in sprint.run(c, t["goal_id"], d)] if t["task"] else [t["item"]]
        t["fixed"] = d != today or t["kind"] == "test" or (t["done"] and not any(by_hand(c, i) for i in ids))
    return {"date": d, "blocks": placed, "tray": todo}


def _others(c, d, today, goal_id, task) -> tuple[dict, list[dict]]:
    all_ = things(c, d, today)
    me = all_.get((goal_id, task))
    if not me or me["done"]:
        raise NoRoom("That's done, or not on that day any more.")
    return me, [b for b in blocks(c, d, today, all_) if not b["done"] and (b["goal_id"], b["task"]) != (goal_id, task)]


def place(c: sqlite3.Connection, d: date, goal_id: int, task: str, start: int, today: date) -> None:
    """Put it at a time (or move it there). Dropped on another block, it goes before or after it, whichever is nearer."""
    me, others = _others(c, d, today, goal_id, task)
    start = min(max(OPEN, round(start / STEP) * STEP), CLOSE - me["room"])
    for b in others:
        if b["start"] < start < b["end"]:
            start = b["start"] if start < (b["start"] + b["end"]) / 2 else b["end"]
            break
    moved = _slide([b for b in others if b["start"] < start] + [me | {"start": start}] +
                   [b for b in others if b["start"] >= start])
    if moved[-1]["end"] > CLOSE:
        raise NoRoom("No room for it there before 8 pm.")
    _save(c, d, moved)
    if d == today:
        make_items(c, today)


def place_next(c: sqlite3.Connection, d: date, goal_id: int, task: str, today: date, now: int) -> str | None:
    """Put it in the day's next free gap. With none left today it goes on the list without a time, and says so."""
    me, others = _others(c, d, today, goal_id, task)
    t = max(OPEN, math.ceil(now / STEP) * STEP) if d == today else OPEN
    for b in others:
        if b["start"] - t >= me["room"]:
            break
        t = max(t, b["end"])
    if t + me["room"] <= CLOSE:
        place(c, d, goal_id, task, t, today)
        return None
    if d != today:
        raise NoRoom("That day is full.")
    if not me["item"]:
        _open_item(c, today, me)
    return "No room left before 8 pm. It's on today's list without a time."


def nudge(c: sqlite3.Connection, d: date, goal_id: int, task: str, step: int, today: date) -> None:
    """A quarter of an hour earlier (step -1) or later (+1), up to the block next to it; then the two swap."""
    me, others = _others(c, d, today, goal_id, task)
    at = c.execute("SELECT start_min FROM slots WHERE date = ? AND goal_id = ? AND task = ?",
                   (d.isoformat(), goal_id, task)).fetchone()
    if not at:
        raise NoRoom("It isn't on the plan any more.")
    start, end = at[0], at[0] + me["room"]
    if step < 0:
        prev = max((b for b in others if b["start"] < start), key=lambda b: b["start"], default=None)
        to = start - NUDGE
        if prev and to < prev["end"]:
            to = prev["end"] if start > prev["end"] else prev["start"]
    else:
        nxt = min((b for b in others if b["start"] > start), key=lambda b: b["start"], default=None)
        to = start + NUDGE
        if nxt and to + me["room"] > nxt["start"]:
            if end == nxt["start"]:
                return place(c, d, nxt["goal_id"], nxt["task"], start, today)
            to = nxt["start"] - me["room"]
    place(c, d, goal_id, task, to, today)


def unplace(c: sqlite3.Connection, d: date, goal_id: int, task: str, today: date) -> None:
    """Off the plan. It leaves today's list too, unless it's a test, a sprint's, done, or a session that's been started."""
    _remove(c, d, {"goal_id": goal_id, "task": task})
    if d == today and not task:
        c.execute("DELETE FROM items WHERE date = ? AND goal_id = ? AND task IS NULL AND test_id IS NULL AND state = 'todo' "
                  "AND id NOT IN (SELECT item_id FROM session_messages) "
                  "AND id NOT IN (SELECT moved_to FROM items WHERE moved_to IS NOT NULL)", (d.isoformat(), goal_id))


def item_for(c: sqlite3.Connection, today: date, goal_id: int) -> int | None:
    """The goal's item today, put on the list if it isn't there yet. None if there's nothing to do for it."""
    t = things(c, today, today).get((goal_id, ""))
    if t and not t["item"]:
        _open_item(c, today, t)
        t = things(c, today, today)[goal_id, ""]
    return t["item"] if t else None


def tick(c: sqlite3.Connection, today: date, goal_id: int, on: bool) -> None:
    """Done, or not after all, from the box on it. For a sprint, that's what's left of its run. Work done in the app stays
    done: only what was ticked by hand can be unticked."""
    steps = sprint.run(c, goal_id, today)
    one = None if steps else item_for(c, today, goal_id)
    for i, minutes in [(s["id"], s["minutes"]) for s in steps] or ([(one, None)] if one else []):
        if on and not core.item(c, i)["test_id"]:
            core.complete(c, i, today, minutes)
        elif not on and by_hand(c, i):
            core.undo(c, i, today)


def by_hand(c: sqlite3.Connection, item_id: int) -> bool:
    return bool(c.execute("SELECT 1 FROM entries WHERE item_id = ? AND source = 'manual' AND NOT EXISTS "
                          "(SELECT 1 FROM session_messages WHERE item_id = entries.item_id)", (item_id,)).fetchone())


def _open_item(c: sqlite3.Connection, today: date, b: dict) -> None:
    """On today's list: the item it had earlier today if it was taken off, so a session begun isn't lost."""
    old = c.execute("SELECT id FROM items WHERE date = ? AND goal_id = ? AND task IS NULL AND test_id IS NULL AND "
                    "state IN ('moved', 'dropped') ORDER BY id DESC LIMIT 1", (today.isoformat(), b["goal_id"])).fetchone()
    if old:
        c.execute("UPDATE items SET state = 'todo' WHERE id = ?", (old["id"],))
    else:
        c.execute("INSERT INTO items (date, goal_id, title) VALUES (?, ?, ?)", (today.isoformat(), b["goal_id"], b["title"]))


def make_items(c: sqlite3.Connection, today: date) -> None:
    """Goals placed today are on today's list. A sprint's tasks and the tests get there by themselves."""
    for b in blocks(c, today, today):
        if not b["item"] and not b["task"] and b["kind"] != "test":
            _open_item(c, today, b)


# --- reminders (the phone app fetches these and sets its own alarms) ---------------------------------------------------


def reminders(c: sqlite3.Connection, today: date) -> list[dict]:
    """What's to come today and tomorrow: each block still to do."""
    out = []

    def add(d: date, minute: int, id_: str, title: str, text: str, path: str = "/") -> None:
        at = datetime.combine(d, time()) + timedelta(minutes=minute)
        if at > datetime.now():
            out.append({"id": f"{d.isoformat()}:{id_}", "at": int(at.timestamp() * 1000), "title": title, "text": text,
                        "path": path})

    for v in [view(c, today + timedelta(days=i), today) for i in range(2)]:
        for b in v["blocks"]:
            if not b["done"]:
                path = "/" if b["kind"] == "target" else f"/run/{b['goal_id']}"
                add(v["date"], b["start"], f"{b['goal_id']}:{b['task']}", b["title"],
                    f"{core.amount_text('minutes', b['minutes'])}, planned for now", path)
    return sorted(out, key=lambda r: r["at"])
