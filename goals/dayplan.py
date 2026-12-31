"""The day plan: when today's goals are meant to be done, as blocks from 08:00 to 22:00.

- Planned a day at a time, usually the night before or that morning. Only the week's amounts are set ahead (core.py).
- A block (`slots`) is only a plan. Progress comes from what's done, whenever that was. One a day per goal; a
  sprint's tasks are one block, and so are a goal's parts (parts.py). How long it is comes from the goal, or from how long its
  tasks usually take (pace.py), not the plan.
- Blocks don't overlap: one put on another moves what's after it down. If that would pass 22:00, it isn't placed.
- Placing something today puts it on today's list. Something not done by the day's end can be placed again.
"""
from __future__ import annotations

import math
import sqlite3
from datetime import date, datetime, time, timedelta

from . import core, db, ladder, pace, parts, sprint
from . import days as D

OPEN, CLOSE = 8 * 60, 22 * 60   # minutes after midnight
STEP = 5                        # starts are on these
SHORTEST = 40                   # room a block takes at least, so a 10-minute one can still be read and tapped
UNKNOWN = 60                    # a goal counted in times, until it says how long one takes


class NoRoom(Exception):
    """It wasn't placed; the message says why."""


def _due_test(c: sqlite3.Connection, goal_id: int, d: date, today: date) -> sqlite3.Row | None:
    """A checkpoint test for that day; today's include any still waiting from before."""
    return c.execute(f"SELECT * FROM tests WHERE goal_id = ? AND kind != 'diagnostic' AND state IN ('due', 'error') "
                     f"AND date {'<=' if d == today else '='} ? ORDER BY date LIMIT 1", (goal_id, d.isoformat())).fetchone()


def spread(c: sqlite3.Connection, g: sqlite3.Row, start: date, today: date) -> tuple[int, list[str]]:
    """How many times a goal is still to be done that week (with parts, on how many days), and the days it's expected on: put
    there on the Week page, or given a time. Days gone by don't count, so what was missed has no day again."""
    amount = core.amount_for(c, g, start)
    if not amount:
        return 0, []
    span = (g["id"], max(start, today).isoformat(), (start + timedelta(days=6)).isoformat())
    if parts.of(c, g["id"]):
        return _spread_parts(c, g, start, today, span)
    to_go = max(0, math.ceil((amount - core.progress(c, g["id"], start)) / core.per_item(g, amount)))
    when = c.execute("SELECT date FROM week_days WHERE goal_id = ?1 AND date BETWEEN ?2 AND ?3 "
                     "UNION SELECT date FROM slots WHERE goal_id = ?1 AND task = '' AND date BETWEEN ?2 AND ?3 "
                     "UNION SELECT date FROM items WHERE goal_id = ?1 AND task IS NULL AND state = 'todo' AND date BETWEEN ?2 AND ?3 "
                     "EXCEPT SELECT date FROM items WHERE goal_id = ?1 AND task IS NULL AND state = 'done' ORDER BY date", span)
    return to_go, [r[0] for r in when][:to_go]


def _spread_parts(c, g, start: date, today: date, span: tuple) -> tuple[int, list[str]]:
    """The same for a goal with parts: today is over once its tasks are done, not when the lesson is, and once something's been
    done today, the rest of them are meant for today too."""
    on = {r[0] for r in c.execute("SELECT date FROM week_days WHERE goal_id = ? AND date BETWEEN ? AND ? "
                                  "UNION SELECT date FROM slots WHERE goal_id = ? AND task = '' AND date BETWEEN ? AND ? "
                                  "UNION SELECT date FROM items WHERE goal_id = ? AND task IS NULL AND state = 'todo' AND date BETWEEN ? AND ?",
                                  span * 3)}
    now, still = today.isoformat(), {}
    if D.week_start(today) == start and c.execute("SELECT 1 FROM day_tasks WHERE date = ? AND goal_id = ?", (now, g["id"])).fetchone():
        p = parts.day(c, g, today, _planned_test(c, g["id"], today, today))
        if p["done"] or not p["tasks"]:
            on.discard(now)
        elif p["logged"]:
            on.add(now)
        still = {t["key"]: t["left"] for t in p["tasks"]} if now in on else {}
    rest = [p | {"left": max(0, p["times"] - p["done"] - still.get(p["key"], 0))} for p in parts.week(c, g, start)]
    to_go = bool(still) + parts.days_for(g, rest)
    return to_go, sorted(on)[:to_go]


def _day_of_parts(c: sqlite3.Connection, g: sqlite3.Row, d: date, today: date, on: list[str]) -> tuple[list[dict], int]:
    """What a day has of a goal with parts, and its minutes: today's are settled; another's are what they'd be by now."""
    test = _planned_test(c, g["id"], d, today)
    if d == today:
        p = parts.day(c, g, d, test)
        return p["tasks"], p["minutes"]
    still = {}
    if today.isoformat() in on and D.week_start(d) == D.week_start(today):
        still = {t["key"]: t["left"] for t in parts.day(c, g, today, _planned_test(c, g["id"], today, today))["tasks"]}
    has = parts.expected(c, g, d, [x for x in on if x > today.isoformat()], still)
    if test:
        has["lesson"] = 1
    tasks = [{"key": k, "kind": parts.kind(p), "id": p["id"], "left": has[k],
              "minutes": test if test and k == "lesson" else has[k] * pace.minutes(c, g["id"], k)}
             for p in parts.of(c, g["id"]) if (k := parts.key(p)) in has]
    return tasks, sum(t["minutes"] for t in tasks)


def settle(c: sqlite3.Connection, today: date) -> None:
    """What today has, and how long each is expected to take, once, when it begins."""
    for it in c.execute("SELECT goal_id, task FROM items WHERE date = ? AND task IS NOT NULL", (today.isoformat(),)).fetchall():
        pace.settle(c, today, it["goal_id"], it["task"])
    for g in core.goals(c):
        if parts.of(c, g["id"]) and core.amount_for(c, g, D.week_start(today)):
            parts.settle(c, g, today, spread(c, g, D.week_start(today), today)[1])


def resettle(c: sqlite3.Connection, goal_id: int, today: date) -> None:
    """Its parts were changed: today is worked out again. What's done of it stays done."""
    c.execute("DELETE FROM day_tasks WHERE goal_id = ? AND date = ?", (goal_id, today.isoformat()))


def _length(c: sqlite3.Connection, g: sqlite3.Row, start: date) -> int:
    """How many minutes doing a goal once takes; with parts, a usual day of it. Not for a sprint."""
    if split := parts.of(c, g["id"]):
        week = sum(p["times"] * pace.minutes(c, g["id"], parts.key(p)) for p in split)
        return max(5, round(week / max(1, parts.most(c, g["id"])) / 5) * 5)
    if g["kind"] == "learning":
        return pace.minutes(c, g["id"], "lesson")
    return g["session_minutes"] or (core.per_item(g, core.amount_for(c, g, start)) if g["unit"] == "minutes" else UNKNOWN)


def _open_once(c: sqlite3.Connection) -> list[sqlite3.Row]:
    """One-offs not done yet, however long ago they were added."""
    return c.execute("SELECT * FROM goals WHERE kind = 'once' AND id NOT IN (SELECT goal_id FROM entries) ORDER BY position").fetchall()


def _test_title(g: sqlite3.Row, test: sqlite3.Row) -> str:
    return f"{g['name']}: {ladder.KINDS[test['kind']].lower()}"


def _begun(c: sqlite3.Connection, item_id: int) -> bool:
    return bool(c.execute("SELECT 1 FROM session_messages WHERE item_id = ?", (item_id,)).fetchone())


def _halfway(c: sqlite3.Connection, goal_id: int, today: date) -> sqlite3.Row | None:
    """The lesson last begun on an earlier day and not finished, unless one has been done since."""
    r = c.execute("SELECT i.* FROM items i JOIN goals g ON g.id = i.goal_id WHERE i.goal_id = ? AND g.kind = 'learning' AND i.task IS NULL "
                  "AND i.test_id IS NULL AND i.state IN ('done', 'dropped') AND i.date BETWEEN ? AND ? AND i.id IN "
                  "(SELECT item_id FROM session_messages WHERE role = 'user') ORDER BY i.date DESC, i.id DESC LIMIT 1",
                  (goal_id, (today - timedelta(days=21)).isoformat(), (today - timedelta(days=1)).isoformat())).fetchone()
    return r if r and r["state"] == "dropped" else None


def _answered(c: sqlite3.Connection, item_id: int) -> bool:
    return bool(c.execute("SELECT 1 FROM session_messages WHERE item_id = ? AND role = 'user'", (item_id,)).fetchone())


def things(c: sqlite3.Connection, d: date, today: date) -> dict[tuple[int, str], dict]:
    """What could be done on a day, by (goal, task): a sprint's run, tests, a goal's parts together, and goals with some left to do that
    week, unless all of it is on other days."""
    start, left = D.week_start(d), 7 - d.weekday()
    items = {(i["goal_id"], i["task"] or ""): i for i in c.execute(
        "SELECT * FROM items WHERE date = ? AND state IN ('todo', 'done') ORDER BY id", (d.isoformat(),))} if d == today else {}
    out = {}

    def add(g, task, title, minutes, **more):
        it = items.get((g["id"], task))
        out[g["id"], task] = {
            "goal_id": g["id"], "task": task, "title": it["title"] if it else title, "minutes": minutes, "item": it["id"] if it else None,
            "room": min(CLOSE - OPEN, max(SHORTEST, math.ceil(minutes / STEP) * STEP)),
            "done": bool(it and it["state"] == "done"), "kind": g["kind"], "begun": False, "parts": False, "order": (1, 0)} | more

    def add_parts(g, test):
        """One thing, on a test's day too: the test takes a lesson's place."""
        it = items.get((g["id"], ""))
        to_go, when = spread(c, g, start, today)
        p = parts.day(c, g, d, _planned_test(c, g["id"], d, today)) if d == today else {"logged": 0, "done": False, "ticked": False}
        if not (test or it or p["logged"] or d.isoformat() in when or to_go > len(when)):
            return
        tasks, minutes = _day_of_parts(c, g, d, today, when)
        waits = test and not p["done"]
        usual = D.day_key(d) in D.parse_days(g["default_days"])
        add(g, "", g["name"], p.get("left") or minutes or _length(c, g, start), parts=True, done=p["done"] or not tasks and bool(p["logged"]),
            ticked=p["ticked"], test=bool(test), begun=bool(p["logged"] or it and _begun(c, it["id"])),
            order=(0, 0) if waits else (2 if usual else 3, left - to_go))
        out[g["id"], ""]["title"] = _test_title(g, test) if waits else g["name"]

    once = _open_once(c)
    have = {g["id"] for g in once}
    once += [g for i in items.values() if (g := core.goal(c, i["goal_id"]))["kind"] == "once" and g["id"] not in have]
    for g in core.goals(c) + sorted(once, key=lambda g: g["position"]):
        test = _due_test(c, g["id"], d, today)
        if parts.of(c, g["id"]):
            add_parts(g, test)
            continue
        if g["kind"] == "sprint":
            S = sprint.get(c, g["id"])
            if d == today:
                steps = sprint.run(c, g["id"], d)
            else:
                steps = [{"name": sprint.STEPS[t], "minutes": pace.minutes(c, g["id"], t), "done": False}
                         for t in (sprint.tasks_on(c, S, d) if S else [])]
            if steps:
                rest = [s for s in steps if not s["done"]]
                add(g, sprint.RUN, g["name"], sum(s["minutes"] for s in rest or steps), done=not rest,
                    item=(rest or steps)[0].get("id"), begun=len(rest) < len(steps))
        if test:
            add(g, "", _test_title(g, test), test["minutes"], order=(0, 0), kind="test")
        elif g["kind"] != "sprint" or (g["id"], "") in items:
            to_go, when = spread(c, g, start, today)
            if (g["id"], "") not in items and d.isoformat() not in when and to_go <= len(when):
                continue   # done for the week, or the rest is on other days
            add(g, "", g["name"], _length(c, g, start),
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


def _put_on(c: sqlite3.Connection, goal_id: int, d: date) -> None:
    c.execute("INSERT OR IGNORE INTO week_days (date, goal_id) VALUES (?, ?)", (d.isoformat(), goal_id))


def _remove(c: sqlite3.Connection, d: date, b: dict) -> None:
    c.execute("DELETE FROM slots WHERE date = ? AND goal_id = ? AND task = ?", (d.isoformat(), b["goal_id"], b["task"]))


def blocks(c: sqlite3.Connection, d: date, today: date, all_: dict | None = None) -> list[dict]:
    """The day's blocks in order. Kept in step with the goals: if one takes longer now, what's after it moves down, and
    what no longer fits is unplaced. Done ones give way to those still to do. Either way it's still on that day."""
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
            if not b["task"] and b["kind"] not in ("test", "sprint"):
                _put_on(c, b["goal_id"], d)
            _remove(c, d, b)
    _save(c, d, [b for b in fit if b["start"] != b["was"]])
    return sorted(fit + clear, key=lambda b: b["start"])


def tray(all_: dict, placed: list[dict]) -> list[dict]:
    """What isn't placed yet: tests, a sprint's run, then goals on their usual day, those with least time left first.
    Then what's done without having had a time."""
    have = {(b["goal_id"], b["task"]) for b in placed}
    return sorted((t for k, t in all_.items() if k not in have), key=lambda t: (t["done"], t["order"]))


def view(c: sqlite3.Connection, d: date, today: date) -> dict:
    all_ = things(c, d, today)
    placed = blocks(c, d, today, all_)
    todo = tray(all_, placed)
    for t in placed + todo:
        if t["parts"]:
            t["fixed"] = d != today or (t["done"] and not t["ticked"])
            continue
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
        raise NoRoom("No room for it there before 10 pm.")
    _save(c, d, moved)
    if d == today:
        make_items(c, today)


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


def session_item(c: sqlite3.Connection, today: date, goal_id: int) -> sqlite3.Row | None:
    """What the app's part of a goal with parts is up to today: a session or a test, still to do before one done."""
    return c.execute("SELECT * FROM items WHERE goal_id = ? AND date = ? AND task IS NULL AND state IN ('todo', 'done') "
                     "ORDER BY test_id IS NOT NULL AND state = 'todo' DESC, state = 'todo' DESC, id DESC LIMIT 1", (goal_id, today.isoformat())).fetchone()


def open_session(c: sqlite3.Connection, today: date, goal_id: int) -> int:
    """The item for it, put on the list if there's none: a part can be done whatever the others are up to."""
    if not session_item(c, today, goal_id):
        _open_item(c, today, {"goal_id": goal_id, "title": core.goal(c, goal_id)["name"]})
    return session_item(c, today, goal_id)["id"]


def parts_today(c: sqlite3.Connection, today: date, goal_id: int) -> dict:
    """What opening a goal with parts shows: its day (parts.day), and each part's week, with whether `today` has it and it's
    `done`. The lessons' has what to call the button, and the item to `finish` once something in it has been answered."""
    g = core.goal(c, goal_id)
    day, out = parts.day(c, g, today, _planned_test(c, goal_id, today, today)), parts.week(c, g, D.week_start(today))
    here = {t["id"]: t for t in day["tasks"]}
    for p in out:
        t = here.get(p["id"])
        p["today"], p["done_today"] = bool(t), bool(t and t["done"])
        p["by_hand"] = bool(parts.said(c, p["id"], today)) if not p["app"] else False
        if p["app"]:
            it = session_item(c, today, goal_id)
            half = it if it and it["state"] == "todo" and _begun(c, it["id"]) else None if it else _halfway(c, goal_id, today)
            p["button"] = ("Open the test" if it and it["test_id"] and it["state"] == "todo" else "Carry on" if half else
                           "Look back" if it and it["state"] == "done" else "Start")
            p["finish"] = it["id"] if it and it["state"] == "todo" and not it["test_id"] and _answered(c, it["id"]) else 0
            p["title"] = it["title"].removeprefix(f"{g['name']}: ").capitalize() if it and it["test_id"] else ""
    return {"day": day, "parts": sorted(out, key=lambda p: not p["today"])}


def next_part(c: sqlite3.Connection, today: date, goal_id: int) -> dict | None:
    """What today still has of a goal with parts, once one is done: {name, url}."""
    if not parts.of(c, goal_id):
        return None
    for t in parts.day(c, core.goal(c, goal_id), today, _planned_test(c, goal_id, today, today))["tasks"]:
        if not t["done"] and t["kind"] != "other":
            return {"name": t["name"], "url": part_url(goal_id, t["kind"])}
    return None


def part_url(goal_id: int, kind: str) -> str:
    return {"lesson": f"/run/{goal_id}/session", "python": f"/run/{goal_id}/python", "project": f"/goals/{goal_id}/project"}[kind]


def tick(c: sqlite3.Connection, today: date, goal_id: int, on: bool) -> None:
    """Done, or not after all, from the box on it. For a sprint, that's what's left of its run. Work done in the app stays
    done: only what was ticked by hand can be unticked. With parts, a tick logs what the day still had."""
    if parts.of(c, goal_id):
        g = core.goal(c, goal_id)
        if on and (goal_id, "") in things(c, today, today):
            parts.tick(c, g, _day_of_parts(c, g, today, today, [])[0], today)
        elif not on:
            parts.untick(c, g, today)
        return
    steps = sprint.run(c, goal_id, today)
    one = None if steps else item_for(c, today, goal_id)
    for i, minutes in [(s["id"], s["minutes"]) for s in steps] or ([(one, None)] if one else []):
        if on and not core.item(c, i)["test_id"]:
            core.complete(c, i, today, minutes)
        elif not on and by_hand(c, i):
            core.undo(c, i, today)


def _tracked(c: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    """The goal that a name typed into a + is the name of."""
    name = " ".join(name.split()).casefold()
    return next((g for g in core.goals(c) if g["kind"] != "sprint" and g["name"].casefold() == name), None)


def _add_once(c: sqlite3.Connection, name: str, minutes: int) -> int:
    gid = core.add_goal(c, name=" ".join(name.split()), kind="once", unit="minutes", weekly_amount=minutes, session_minutes=minutes)
    c.execute("UPDATE goals SET active = 0 WHERE id = ?", (gid,))
    return gid


def by_hand(c: sqlite3.Connection, item_id: int) -> bool:
    return bool(c.execute("SELECT 1 FROM entries WHERE item_id = ? AND source = 'manual' AND NOT EXISTS "
                          "(SELECT 1 FROM session_messages WHERE item_id = entries.item_id)", (item_id,)).fetchone())


def _open_item(c: sqlite3.Connection, today: date, b: dict) -> None:
    """On today's list: the item it had earlier today if it was taken off, or the lesson that was begun and not finished, so
    neither is lost."""
    old = c.execute("SELECT id FROM items WHERE date = ? AND goal_id = ? AND task IS NULL AND test_id IS NULL AND "
                    "state IN ('moved', 'dropped') ORDER BY id DESC LIMIT 1", (today.isoformat(), b["goal_id"])).fetchone() or _halfway(c, b["goal_id"], today)
    if old:
        c.execute("UPDATE items SET state = 'todo', date = ? WHERE id = ?", (today.isoformat(), old["id"]))
    else:
        c.execute("INSERT INTO items (date, goal_id, title) VALUES (?, ?, ?)", (today.isoformat(), b["goal_id"], b["title"]))


def make_items(c: sqlite3.Connection, today: date) -> None:
    """Goals placed today are on today's list. A sprint's tasks and the tests get there by themselves."""
    for b in blocks(c, today, today):
        if not b["item"] and not b["task"] and not b["done"] and b["kind"] != "test" and not b.get("test"):
            _open_item(c, today, b)


# --- the week --------------------------------------------------------------------------------------------------------


def _by_hand_on(c: sqlite3.Connection, goal_id: int, d: date) -> sqlite3.Row | None:
    """The last thing logged by hand for a goal on a day. With parts, only what a tick (or dragging it there) logged."""
    source = parts.TICK if parts.of(c, goal_id) else "manual"
    return c.execute("SELECT id FROM entries WHERE goal_id = ? AND date = ? AND source = ? ORDER BY id DESC LIMIT 1",
                     (goal_id, d.isoformat(), source)).fetchone()


def _logged(c: sqlite3.Connection, d: date) -> list[dict]:
    """What was done on a day gone by, once for each goal."""
    out = []
    took = {}   # a learning goal's: as long as each kind usually takes
    for e in c.execute("SELECT goal_id, amount, task FROM entries WHERE date = ? AND goal_id IN (SELECT id FROM goals WHERE kind = 'learning')",
                       (d.isoformat(),)).fetchall():
        took[e["goal_id"]] = took.get(e["goal_id"], 0) + e["amount"] * pace.minutes(c, e["goal_id"], e["task"] if e["task"] not in ("", "test") else "lesson")
    for r in c.execute("SELECT g.*, SUM(e.amount) AS done FROM entries e JOIN goals g ON g.id = e.goal_id WHERE e.date = ? "
                       "GROUP BY g.id ORDER BY g.position", (d.isoformat(),)).fetchall():
        minutes = (took[r["id"]] if r["kind"] == "learning" else (r["session_minutes"] or UNKNOWN) * r["done"] if r["unit"] == "times" else
                   r["done"])
        out.append({"goal_id": r["id"], "title": r["name"], "minutes": minutes, "done": True, "kind": r["kind"],
                    "fixed": r["kind"] == "sprint" or not _by_hand_on(c, r["id"], d)})
    return out


def week(c: sqlite3.Connection, today: date) -> dict:
    """This week: what was done on the days gone by, each other day's things, and goals that have no day yet, with how many
    `times`. A sprint's days and tests are where their plan has them."""
    start = D.week_start(today)
    goals = core.goals(c) + _open_once(c)
    when = {g["id"]: spread(c, g, start, today) for g in goals if g["kind"] != "sprint"}
    days, loose = [], []
    for d in D.week_dates(start):
        if d < today:
            days.append({"date": d, "things": _logged(c, d)})
            continue
        here = [t | {"fixed": bool(t["task"]) or t["kind"] in ("test", "sprint") or t["done"] or
                     t["parts"] and (t["begun"] or t["test"])} for t in things(c, d, today).values()]
        days.append({"date": d, "things": [t for t in here if t["fixed"] or d.isoformat() in when[t["goal_id"]][1]]})
    for g in goals:
        to_go, on = when.get(g["id"], (0, []))
        if to_go > len(on):
            loose.append({"goal_id": g["id"], "title": g["name"], "minutes": _length(c, g, start), "times": to_go - len(on), "kind": g["kind"]})
    return {"days": days, "loose": loose}


def _check_day(d: date, today: date) -> None:
    if d < today or D.week_start(d) != D.week_start(today):
        raise NoRoom("Pick a day from today to Sunday.")


def add(c: sqlite3.Connection, name: str, minutes: int, d: date, today: date) -> None:
    """To do once, on a day from today to the end of the week. It stays until it's done or removed. A tracked goal's own name
    puts that goal on the day, if it isn't there and has a time left without one. Today can also have one from a later day."""
    _check_day(d, today)
    if g := _tracked(c, name):
        to_go, on = spread(c, g, D.week_start(today), today)
        if d.isoformat() not in on and to_go > (0 if d == today else len(on)):
            move(c, g["id"], None, d, today)
            on = spread(c, g, D.week_start(today), today)[1]
        if d.isoformat() in on:
            return
    move(c, _add_once(c, name, minutes), None, d, today)


def edit(c: sqlite3.Connection, goal_id: int, name: str, minutes: int, d: date | None, today: date) -> None:
    """A one-off's name and length, and the day it's on if one is given and it isn't done yet."""
    if d:
        _check_day(d, today)
    core.update_once(c, goal_id, name, minutes)
    if d and not c.execute("SELECT 1 FROM entries WHERE goal_id = ?", (goal_id,)).fetchone():
        on = spread(c, core.goal(c, goal_id), D.week_start(today), today)[1]
        move(c, goal_id, date.fromisoformat(on[0]) if on else None, d, today)


def _fill_key(g: sqlite3.Row, start: date) -> str:
    return f"filled:{g['id']}:{start.isoformat()}"


def _to_fill(c: sqlite3.Connection, g: sqlite3.Row, start: date, today: date) -> list[date]:
    """The usual days a goal is still to be put on that week: none once `fill` has done it. With more usual days than times,
    they're spread out."""
    usual = D.parse_days(g["default_days"])
    if g["kind"] == "sprint" or not usual or db.kv_get(c, _fill_key(g, start)):
        return []
    to_go, on = spread(c, g, start, today)
    done = c.execute("SELECT 1 FROM entries WHERE goal_id = ? AND date = ?", (g["id"], today.isoformat())).fetchone()
    free = [d for d in D.week_dates(start) if D.day_key(d) in usual and d >= today
            and d.isoformat() not in on and not (done and d == today)]
    n = min(to_go - len(on), len(free))
    return [free[round(i * (len(free) - 1) / (n - 1)) if n > 1 else 0] for i in range(n)]


def fill(c: sqlite3.Connection, today: date) -> None:
    """Goals with usual days are put on them, once for each week; what's moved after that stays moved."""
    start = D.week_start(today)
    for g in core.goals(c):
        if g["kind"] == "sprint" or not D.parse_days(g["default_days"]) or db.kv_get(c, _fill_key(g, start)):
            continue
        for d in _to_fill(c, g, start, today):
            _put_on(c, g["id"], d)
        db.kv_set(c, _fill_key(g, start), "1")


def refill(c: sqlite3.Connection, goal_id: int, today: date) -> None:
    """Its usual days were changed: from today on, they're filled in again. Today stays if something of it is done."""
    begun = c.execute("SELECT 1 FROM entries WHERE goal_id = ? AND date = ?", (goal_id, today.isoformat())).fetchone()
    c.execute(f"DELETE FROM week_days WHERE goal_id = ? AND date {'>' if begun else '>='} ?", (goal_id, today.isoformat()))
    c.execute("DELETE FROM kv WHERE key LIKE ?", (f"filled:{goal_id}:%",))


def move(c: sqlite3.Connection, goal_id: int, was: date | None, to: date | None, today: date) -> None:
    """On the Week page, to another day this week or to none. On a day gone by, that logs it as done then, and taking it off
    removes that. From today on it's a plan; a time it had on the old day goes."""
    g, start = core.goal(c, goal_id), D.week_start(today)
    if not g or g["kind"] == "sprint" or any(d and D.week_start(d) != start for d in (was, to)):
        raise NoRoom("That can't be moved there.")
    if was == to or (to and (_by_hand_on(c, goal_id, to) if to < today else to.isoformat() in spread(c, g, start, today)[1])):
        return   # there already
    if was and was < today:
        if not (e := _by_hand_on(c, goal_id, was)):
            raise NoRoom("That can't be moved there.")
        if parts.of(c, goal_id):
            parts.untick(c, g, was)
        else:
            core.delete_entry(c, e["id"], today)
    elif was:
        c.execute("DELETE FROM week_days WHERE date = ? AND goal_id = ?", (was.isoformat(), goal_id))
        unplace(c, was, goal_id, "", today)
    if to and to < today and parts.of(c, goal_id):
        has = parts.expected(c, g, to, spread(c, g, start, today)[1])
        parts.tick(c, g, [{"key": parts.key(p), "kind": parts.kind(p), "id": p["id"], "left": has[parts.key(p)]}
                          for p in parts.of(c, goal_id) if parts.key(p) in has], to)
    elif to and to < today:
        core.log_extra(c, goal_id, core.per_item(g, core.amount_for(c, g, start)), to)
    elif to:
        _put_on(c, goal_id, to)


# --- what was planned (/plan.json, for the focus app) -------------------------------------------------------------------


def planned(c: sqlite3.Connection, d: date, today: date) -> list[dict]:
    """What today or tomorrow is meant to have, {name, minutes, done} for each goal on it. Unlike `things`, the goals and
    minutes don't change as things get done: only when something is moved, removed or made another length. `done` is what Today
    shows: nothing of it left there, however long it took. Reads only: for today, after core.day."""
    goals = c.execute("SELECT * FROM goals WHERE active = 1 OR kind = 'once' OR id IN "   # a sprint carried on after its test
                      "(SELECT goal_id FROM items WHERE date = ? AND test_id IS NOT NULL AND state = 'done') ORDER BY position",
                      (d.isoformat(),)).fetchall()
    left = {gid for (gid, _), t in things(c, d, today).items() if not t["done"]}
    return [{"name": g["name"], "minutes": n, "done": d == today and g["id"] not in left}
            for g in goals if (n := _planned_minutes(c, g, d, today))]


def _planned_minutes(c: sqlite3.Connection, g: sqlite3.Row, d: date, today: date) -> int:
    """A goal's whole day, done or not. 0: it isn't on that day."""
    test, start = _planned_test(c, g["id"], d, today), D.week_start(d)
    if g["kind"] == "sprint":
        S = sprint.get(c, g["id"])
        steps = ([s["minutes"] for s in sprint.run(c, g["id"], d)] if d == today else
                 [pace.minutes(c, g["id"], t) for t in sprint.tasks_on(c, S, d)] if S else [])
        return sum(steps) + test
    amount, split = core.amount_for(c, g, start), parts.of(c, g["id"])
    when = [] if d == today else sorted({*spread(c, g, start, today)[1], *(x.isoformat() for x in _to_fill(c, g, start, today))})
    if d == today:
        # not its items: one is also made by starting or ticking something that had no day
        some = _day_of_parts(c, g, d, today, [])[0] if split else amount > _before(c, g["id"], d)
        on = amount and some and c.execute(
            "SELECT 1 FROM week_days WHERE goal_id = ? AND date = ? UNION ALL "
            "SELECT 1 FROM slots WHERE goal_id = ? AND date = ? AND task = ''", (g["id"], d.isoformat()) * 2).fetchone()
    else:
        on = d.isoformat() in when
    if not (on or test):
        return 0
    if split:   # the test takes a lesson's place
        return _day_of_parts(c, g, d, today, when)[1]
    return test or _length(c, g, start)


def _planned_test(c: sqlite3.Connection, goal_id: int, d: date, today: date) -> int:
    """The minutes of the tests on that day; today's are the ones on its list, also once they're taken."""
    if d == today:
        q = ("SELECT SUM(t.minutes) FROM items i JOIN tests t ON t.id = i.test_id WHERE i.goal_id = ? AND i.date = ? "
             "AND (i.state = 'done' OR i.state = 'todo' AND t.date <= i.date)")
    else:
        q = "SELECT SUM(minutes) FROM tests WHERE goal_id = ? AND date = ? AND kind != 'diagnostic' AND state IN ('due', 'error')"
    return c.execute(q, (goal_id, d.isoformat())).fetchone()[0] or 0


def _before(c: sqlite3.Connection, goal_id: int, d: date) -> int:
    """What the goal's week had when the day began. Something forgotten on an earlier day, logged since, isn't in it."""
    return c.execute("SELECT COALESCE(SUM(amount), 0) FROM entries WHERE goal_id = ? AND date >= ? AND date < ? AND created_at < ?",
                     (goal_id, D.week_start(d).isoformat(), d.isoformat(), D.begins(d))).fetchone()[0]


# --- reminders (the phone app fetches these and sets its own alarms) ---------------------------------------------------


def reminders(c: sqlite3.Connection, today: date) -> list[dict]:
    """Each of today's blocks still to come."""
    out = []
    for b in view(c, today, today)["blocks"]:
        at = datetime.combine(today, time()) + timedelta(minutes=b["start"])
        if not b["done"] and at > datetime.now():
            out.append({"id": f"{today.isoformat()}:{b['goal_id']}:{b['task']}", "at": int(at.timestamp() * 1000),
                        "title": b["title"], "text": f"{core.amount_text('minutes', b['minutes'])}, planned for now",
                        "path": "/" if b["kind"] in ("target", "once") else f"/run/{b['goal_id']}"})
    return sorted(out, key=lambda r: r["at"])
