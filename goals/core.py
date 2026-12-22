"""What the app does, apart from showing it: goals, planning a week, a day's items, logging, moving missed items on.

Rules (DESIGN.md, "Goal-setting rules"):
- A week's goals each get an amount and days. Approving the week creates an item on each of those days.
- Progress is the sum of a goal's entries in the week.
- A missed item moves to the next day of the same week that doesn't have that goal yet, and only while the goal still
  needs it. Nothing doubles up and nothing crosses into the next week.
- Once a goal's week is met, its other open items for the rest of the week are dropped.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta

from . import days as D

# --- goals -------------------------------------------------------------------------------------------------------


def goals(c: sqlite3.Connection, active_only: bool = True) -> list[sqlite3.Row]:
    q = "SELECT * FROM goals" + (" WHERE active = 1" if active_only else "") + " ORDER BY active DESC, position"
    return c.execute(q).fetchall()


def goal(c: sqlite3.Connection, goal_id: int) -> sqlite3.Row | None:
    return c.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()


def add_goal(c: sqlite3.Connection, *, name: str, kind: str, unit: str, weekly_amount: int, default_days: str = "",
             session_minutes: int | None = None) -> int:
    pos = c.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM goals").fetchone()[0]
    cur = c.execute("INSERT INTO goals (name, kind, unit, weekly_amount, default_days, session_minutes, position) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (name.strip(), kind, unit, weekly_amount, D.join_days(default_days.split(",")),
                     session_minutes if unit == "minutes" else None, pos))
    return cur.lastrowid


def update_goal(c: sqlite3.Connection, goal_id: int, *, name: str, kind: str, unit: str, weekly_amount: int,
                default_days: str, session_minutes: int | None, active: bool) -> None:
    c.execute("UPDATE goals SET name = ?, kind = ?, unit = ?, weekly_amount = ?, default_days = ?, "
              "session_minutes = ?, active = ? WHERE id = ?",
              (name.strip(), kind, unit, weekly_amount, D.join_days(default_days.split(",")),
               session_minutes if unit == "minutes" else None, int(active), goal_id))


def move_goal(c: sqlite3.Connection, goal_id: int, step: int) -> None:
    """Swap with the goal above (step -1) or below (+1). Today's list follows this order."""
    ids = [g["id"] for g in goals(c, active_only=False)]
    i = ids.index(goal_id)
    j = i + step
    if 0 <= j < len(ids):
        ids[i], ids[j] = ids[j], ids[i]
        for pos, gid in enumerate(ids, 1):
            c.execute("UPDATE goals SET position = ? WHERE id = ?", (pos, gid))


def per_item(g: sqlite3.Row, amount: int, n_days: int) -> int:
    """What one item is worth: 1 time, or a session's minutes (the goal's own, else the week's split over its days,
    rounded to 5)."""
    if g["unit"] == "times":
        return 1
    if g["session_minutes"]:
        return g["session_minutes"]
    return max(5, round(amount / max(n_days, 1) / 5) * 5)


def amount_text(unit: str, n: int) -> str:
    if unit == "times":
        return f"{n}×"
    h, m = divmod(n, 60)
    return f"{h} h {m} min" if h and m else f"{h} h" if h else f"{m} min"


def mins_input(n: int) -> str:
    """Minutes as typed in a form: 300 -> '5h', 90 -> '1h30', 45 -> '45'."""
    h, m = divmod(n, 60)
    return f"{h}h{m:02d}" if h and m else f"{h}h" if h else str(m)


# --- weeks -------------------------------------------------------------------------------------------------------


def week(c: sqlite3.Connection, start: date) -> sqlite3.Row | None:
    return c.execute("SELECT * FROM weeks WHERE week_start = ?", (start.isoformat(),)).fetchone()


def week_goals(c: sqlite3.Connection, start: date) -> list[sqlite3.Row]:
    return c.execute("SELECT wg.*, g.name, g.kind, g.unit, g.session_minutes FROM week_goals wg "
                     "JOIN goals g ON g.id = wg.goal_id WHERE wg.week_start = ? ORDER BY g.position",
                     (start.isoformat(),)).fetchall()


def proposed_week(c: sqlite3.Connection, start: date) -> list[dict]:
    """The planning form: this week's goals if it was planned (or the weekly review proposed them), else last week's,
    else each goal's defaults."""
    src_start = start if week_goals(c, start) else start - timedelta(days=7)
    src = {r["goal_id"]: r for r in week_goals(c, src_start)}
    out = []
    for g in goals(c):
        if g["kind"] == "sprint":   # has its own days
            continue
        r = src.get(g["id"])
        new = src_start != start and g["created_at"][:10] >= src_start.isoformat()   # added since last week: in
        out.append({"goal": g, "include": bool(r) or not src or new,
                    "amount": r["amount"] if r else g["weekly_amount"],
                    "days": D.parse_days(r["days"] if r else g["default_days"])})
    return out


def approve_week(c: sqlite3.Connection, start: date, rows: list[dict], today: date) -> None:
    """rows: {goal_id, amount, days: [...]}, the goals in the week. Creates the items from today on."""
    s = start.isoformat()
    c.execute("BEGIN")
    try:
        c.execute("DELETE FROM week_goals WHERE week_start = ?", (s,))
        for r in rows:
            c.execute("INSERT INTO week_goals (week_start, goal_id, amount, days) VALUES (?, ?, ?, ?)",
                      (s, r["goal_id"], r["amount"], D.join_days(r["days"])))
        c.execute("INSERT INTO weeks (week_start, approved_at) VALUES (?, datetime('now')) "
                  "ON CONFLICT(week_start) DO UPDATE SET approved_at = excluded.approved_at", (s,))
        sync_items(c, start, today)
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise


def sync_items(c: sqlite3.Connection, start: date, today: date) -> None:
    """Make today's and later days' items match the week's plan. Past days and anything done are left alone."""
    first = max(start, today)
    dates = [d for d in D.week_dates(start) if d >= first]
    if not dates:
        return
    wanted = {}   # (date, goal_id) -> title
    for wg in week_goals(c, start):
        for d in dates:
            if D.day_key(d) in D.parse_days(wg["days"]):
                wanted[(d.isoformat(), wg["goal_id"])] = wg["name"]
    have = c.execute("SELECT * FROM items WHERE date >= ? AND date <= ? AND task IS NULL",
                     (first.isoformat(), dates[-1].isoformat())).fetchall()
    have_keys = set()
    for it in have:
        k = (it["date"], it["goal_id"])
        have_keys.add(k)
        if it["state"] == "todo" and k not in wanted:
            c.execute("DELETE FROM items WHERE id = ?", (it["id"],))
        elif it["state"] == "dropped" and k in wanted:
            c.execute("UPDATE items SET state = 'todo' WHERE id = ?", (it["id"],))
    for (d, gid), title in wanted.items():
        if (d, gid) not in have_keys:
            c.execute("INSERT INTO items (date, goal_id, title) VALUES (?, ?, ?)", (d, gid, title))


# --- progress ----------------------------------------------------------------------------------------------------


def progress(c: sqlite3.Connection, goal_id: int, start: date) -> int:
    end = start + timedelta(days=6)
    return c.execute("SELECT COALESCE(SUM(amount), 0) FROM entries WHERE goal_id = ? AND date BETWEEN ? AND ?",
                     (goal_id, start.isoformat(), end.isoformat())).fetchone()[0]


def week_amount(c: sqlite3.Connection, goal_id: int, start: date) -> tuple[int, int] | None:
    """(amount, number of days) the goal has this week, or None if it isn't in the week."""
    r = c.execute("SELECT amount, days FROM week_goals WHERE week_start = ? AND goal_id = ?",
                  (start.isoformat(), goal_id)).fetchone()
    return (r["amount"], len(D.parse_days(r["days"]))) if r else None


def met(c: sqlite3.Connection, goal_id: int, start: date) -> bool:
    wa = week_amount(c, goal_id, start)
    return bool(wa) and progress(c, goal_id, start) >= wa[0]


def _drop_rest_if_met(c: sqlite3.Connection, goal_id: int, d: date) -> None:
    start = D.week_start(d)
    if met(c, goal_id, start):
        c.execute("UPDATE items SET state = 'dropped' WHERE goal_id = ? AND state = 'todo' AND date >= ? AND date <= ? "
                  "AND test_id IS NULL", (goal_id, d.isoformat(), (start + timedelta(days=6)).isoformat()))


# --- items -------------------------------------------------------------------------------------------------------


def item(c: sqlite3.Connection, item_id: int) -> sqlite3.Row | None:
    return c.execute("SELECT i.*, g.name, g.kind, g.unit, g.session_minutes FROM items i "
                     "JOIN goals g ON g.id = i.goal_id WHERE i.id = ?", (item_id,)).fetchone()


def _next_free_day(c: sqlite3.Connection, goal_id: int, after: date, include: bool) -> date | None:
    """The first day from `after` (or the day after it) to the end of its week with no item for this goal."""
    end = D.week_start(after) + timedelta(days=6)
    d = after if include else after + timedelta(days=1)
    while d <= end:
        if not c.execute("SELECT 1 FROM items WHERE goal_id = ? AND date = ?", (goal_id, d.isoformat())).fetchone():
            return d
        d += timedelta(days=1)
    return None


def _move(c: sqlite3.Connection, it: sqlite3.Row, to: date | None) -> None:
    if to is None:
        c.execute("UPDATE items SET state = 'dropped' WHERE id = ?", (it["id"],))
        return
    cur = c.execute("INSERT INTO items (date, goal_id, title, detail) VALUES (?, ?, ?, ?)",
                    (to.isoformat(), it["goal_id"], it["title"], it["detail"]))
    c.execute("UPDATE items SET state = 'moved', moved_to = ? WHERE id = ?", (cur.lastrowid, it["id"]))


def _still_needed(c: sqlite3.Connection, goal_id: int, today: date, besides: int) -> bool:
    """Does the goal need more than its open items from today on (not counting item `besides`) will give it?"""
    start = D.week_start(today)
    wa = week_amount(c, goal_id, start)
    if not wa:
        return False
    g = goal(c, goal_id)
    open_items = c.execute("SELECT COUNT(*) FROM items WHERE goal_id = ? AND state = 'todo' AND date >= ? AND date <= ? "
                           "AND id != ?", (goal_id, today.isoformat(), (start + timedelta(days=6)).isoformat(),
                                           besides)).fetchone()[0]
    return progress(c, goal_id, start) + open_items * per_item(g, wa[0], wa[1]) < wa[0]


def roll_over(c: sqlite3.Connection, today: date) -> None:
    """Items left open on earlier days: on to the next free day this week while the goal still needs them, else
    dropped. Safe to run on every page load."""
    start = D.week_start(today)
    for it in c.execute("SELECT * FROM items WHERE state = 'todo' AND date < ? AND test_id IS NULL ORDER BY date",
                        (today.isoformat(),)).fetchall():   # tests stay due until taken (ladder.ensure_tests)
        if date.fromisoformat(it["date"]) < start or not _still_needed(c, it["goal_id"], today, it["id"]):
            _move(c, it, None)
        else:
            _move(c, it, _next_free_day(c, it["goal_id"], today, include=True))


def not_today(c: sqlite3.Connection, item_id: int, today: date) -> None:
    it = item(c, item_id)
    if it and it["state"] == "todo" and it["task"]:   # the sprint plans the days left again (sprint.schedule)
        _move(c, it, None)
    elif it and it["state"] == "todo":
        _move(c, it, _next_free_day(c, it["goal_id"], today, include=False))


def complete(c: sqlite3.Connection, item_id: int, today: date, amount: int | None = None, source: str = "manual",
             note: str = "") -> None:
    it = item(c, item_id)
    if not it or it["state"] != "todo":
        return
    if amount is None:
        start = D.week_start(today)
        wa = week_amount(c, it["goal_id"], start) or (goal(c, it["goal_id"])["weekly_amount"], 1)
        amount = per_item(goal(c, it["goal_id"]), *wa)
    c.execute("INSERT INTO entries (goal_id, date, amount, source, item_id, note) VALUES (?, ?, ?, ?, ?, ?)",
              (it["goal_id"], today.isoformat(), amount, source, item_id, note))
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


def _undrop(c: sqlite3.Connection, goal_id: int, today: date) -> None:
    """The goal's week isn't met any more: bring back the open items that meeting it dropped."""
    start = D.week_start(today)
    if not met(c, goal_id, start):
        wg = week_amount(c, goal_id, start)
        days = D.parse_days(c.execute("SELECT days FROM week_goals WHERE week_start = ? AND goal_id = ?",
                                      (start.isoformat(), goal_id)).fetchone()["days"]) if wg else []
        for it in c.execute("SELECT * FROM items WHERE goal_id = ? AND state = 'dropped' AND date >= ? AND date <= ?",
                            (goal_id, today.isoformat(), (start + timedelta(days=6)).isoformat())).fetchall():
            if D.day_key(date.fromisoformat(it["date"])) in days or it["date"] == today.isoformat():
                c.execute("UPDATE items SET state = 'todo' WHERE id = ?", (it["id"],))


def log_extra(c: sqlite3.Connection, goal_id: int, amount: int, today: date, note: str = "") -> None:
    """Logged without an item (an extra gym session, an evening of German nobody planned)."""
    c.execute("INSERT INTO entries (goal_id, date, amount, note) VALUES (?, ?, ?, ?)",
              (goal_id, today.isoformat(), amount, note))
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


def carry_week(c: sqlite3.Connection, today: date) -> None:
    """A new week that hasn't been planned takes last week's plan as it was. Changing it is on the Week tab."""
    start = D.week_start(today)
    w, last = week(c, start), week(c, start - timedelta(days=7))
    if (w and w["approved_at"]) or not (last and last["approved_at"]):
        return
    ids = {g["id"] for g in goals(c)}
    rows = [{"goal_id": r["goal_id"], "amount": r["amount"], "days": D.parse_days(r["days"])}
            for r in week_goals(c, start - timedelta(days=7)) if r["goal_id"] in ids]
    approve_week(c, start, rows, today)


def ease_suggestions(c: sqlite3.Connection, today: date) -> list[dict]:
    """Goals under 75% of their target in each of the last two full weeks: suggest the target they're actually
    meeting (LEARNING.md "Re-planning": a goal that keeps being missed loses commitment)."""
    start = D.week_start(today)
    out = []
    for g in goals(c):
        cur = week_amount(c, g["id"], start)
        if not cur:
            continue
        done = []
        for back in (7, 14):
            s = start - timedelta(days=back)
            wa = week_amount(c, g["id"], s)
            if not wa or progress(c, g["id"], s) >= 0.75 * wa[0]:
                break
            done.append(progress(c, g["id"], s))
        else:
            avg = sum(done) / 2
            new = max(1, round(avg)) if g["unit"] == "times" else max(15, round(avg / 15) * 15)
            if new < cur[0]:
                out.append({"goal": g, "amount": cur[0], "done": done, "suggest": new})
    return out


def set_amount(c: sqlite3.Connection, goal_id: int, amount: int, today: date) -> None:
    """A new weekly target from this week on (this week's plan and the goal's default)."""
    c.execute("UPDATE week_goals SET amount = ? WHERE goal_id = ? AND week_start >= ?",
              (amount, goal_id, D.week_start(today).isoformat()))
    c.execute("UPDATE goals SET weekly_amount = ? WHERE id = ?", (amount, goal_id))


def day(c: sqlite3.Connection, today: date) -> dict:
    """Today's page: open items in goal order (the first is "next"), what's done, and each goal's week so far."""
    from . import ladder, sprint   # these build on this module
    carry_week(c, today)
    roll_over(c, today)
    sprint.ensure_items(c, today)
    ladder.ensure_tests(c, today)
    start = D.week_start(today)
    rows = c.execute("SELECT i.*, g.name, g.kind, g.unit, g.session_minutes, g.position FROM items i "
                     "JOIN goals g ON g.id = i.goal_id WHERE i.date = ? AND i.state IN ('todo', 'done') "
                     "ORDER BY g.position, i.id", (today.isoformat(),)).fetchall()
    weekly = {}
    for wg in week_goals(c, start):
        weekly[wg["goal_id"]] = {"amount": wg["amount"], "done": progress(c, wg["goal_id"], start),
                                 "per_item": per_item(wg, wg["amount"], len(D.parse_days(wg["days"])))}
    items = [dict(r) | {"week": weekly.get(r["goal_id"]),
                        "focus": ladder.week_focus(c, r["goal_id"], today) if r["kind"] == "learning" else ""}
             for r in rows]
    return {
        "todo": [i for i in items if i["state"] == "todo"],
        "done": [i for i in items if i["state"] == "done"],
        "weekly": weekly,
        # nothing to plan with only sprints, which have their own days
        "planned": bool((w := week(c, start)) and w["approved_at"]) or
                   (bool(gs := goals(c)) and all(g["kind"] == "sprint" for g in gs)),
    }


def week_strip(c: sqlite3.Connection, today: date) -> list[dict]:
    """Seven dots: how each day of this week went (all done, some, none, nothing planned, still to come)."""
    out = []
    for d in D.week_dates(D.week_start(today)):
        counts = dict(c.execute("SELECT state, COUNT(*) FROM items WHERE date = ? GROUP BY state",
                                (d.isoformat(),)).fetchall())
        done, total = counts.get("done", 0), sum(counts.values())
        if d > today:
            state = "future"
        elif total == 0:
            state = "empty"
        elif d == today:
            state = "today"
        elif done == total:
            state = "all"
        elif done:
            state = "some"
        else:
            state = "none"
        out.append({"date": d, "key": D.day_key(d), "state": state, "done": done, "total": total})
    return out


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


def resolve_weak_point(c: sqlite3.Connection, wp_id: int) -> None:
    c.execute("UPDATE weak_points SET resolved_at = datetime('now') WHERE id = ?", (wp_id,))
