"""Work that takes longer than a page load (Claude, and the local model's marking and notes) runs in a background
thread. What should be running is worked out from the data (`pending`), so a restart or a failure loses nothing:
the next page load starts it again. A failure is kept, shown on the page with a "Try again", and not retried until
then."""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
import traceback
from collections.abc import Callable
from datetime import date, timedelta

from . import db
from . import days as D

log = logging.getLogger("goals.jobs")
_lock = threading.Lock()
_running: set[str] = set()
SYNC = False   # tests: run jobs in the request, one after another


def busy(key: str) -> bool:
    with _lock:
        return key in _running


def error(c: sqlite3.Connection, key: str) -> str | None:
    return db.kv_get(c, f"error:{key}")


def clear(c: sqlite3.Connection, key: str) -> None:
    db.kv_set(c, f"error:{key}", None)


def start(key: str, fn: Callable, *args) -> bool:
    """Run fn(c, *args, today) in the background unless `key` is already running."""
    with _lock:
        if key in _running:
            return False
        _running.add(key)

    def run():
        c = db.connect()
        try:
            fn(c, *args, D.today())
            clear(c, key)
        except Exception as e:   # kept for the page; the traceback goes to the journal
            log.error("job %s failed:\n%s", key, traceback.format_exc())
            db.kv_set(c, f"error:{key}", str(e) or type(e).__name__)
        finally:
            c.close()
            with _lock:
                _running.discard(key)

    if SYNC:
        run()
    else:
        threading.Thread(target=run, name=f"job {key}", daemon=True).start()
    return True


def pending(c: sqlite3.Connection) -> list[tuple[str, Callable, tuple]]:
    """What should be running, from the data. One key per goal, so a goal's steps happen one at a time."""
    from . import coach, ladder, project, python, sprint, tutor
    out = []
    today = D.today()
    for t in c.execute("SELECT id, goal_id FROM tests WHERE state = 'marking'"):
        out.append((f"goal:{t['goal_id']}", coach.after_test, (t["id"],)))
    for L in c.execute("SELECT l.goal_id, l.state, (SELECT role FROM chats WHERE goal_id = l.goal_id ORDER BY id DESC "
                       "LIMIT 1) AS last, (SELECT MAX(id) FROM tests WHERE goal_id = l.goal_id AND kind = 'diagnostic') "
                       "AS diag, (SELECT state FROM tests WHERE goal_id = l.goal_id AND kind = 'diagnostic' ORDER BY id DESC "
                       "LIMIT 1) AS diag_state FROM learning l").fetchall():
        key = f"goal:{L['goal_id']}"
        if L["state"] == "diagnostic" and (not L["diag"] or L["diag_state"] == "marked"):
            out.append((key, coach.write_diagnostic, (L["goal_id"],)))
        elif L["state"] == "planning" and L["diag"]:
            out.append((key, coach.after_diagnostic, (L["diag"],)))
        elif L["state"] in ("setup", "review") and L["last"] == "user":
            out.append((key, coach.setup_turn, (L["goal_id"],)))
        elif L["state"] == "active" and ladder.needs_next_block(c, L["goal_id"]):
            out.append((key, coach.next_block, (L["goal_id"],)))
        elif L["state"] == "active" and ladder.without_lessons(c, L["goal_id"], today):
            out.append((key, coach.write_lessons, (L["goal_id"],)))
        if L["state"] == "active" and python.missing(c, L["goal_id"]):
            out.append((f"python:{L['goal_id']}", python.write, (L["goal_id"],)))
    for goal_id in project.waiting(c):
        out.append((f"project:{goal_id}", project.turn, (goal_id,)))
    week_ago, noting = (today - timedelta(days=7)).isoformat(), {}
    for it in c.execute("SELECT i.id, i.goal_id FROM items i WHERE i.state = 'done' AND i.date >= ? "
                        "AND EXISTS (SELECT 1 FROM session_messages m WHERE m.item_id = i.id AND m.role = 'user') "
                        "AND NOT EXISTS (SELECT 1 FROM notes n WHERE n.item_id = i.id)", (week_ago,)).fetchall():
        out.append((f"item:{it['id']}", tutor.review_session, (it["id"],)))
        noting[it["goal_id"]] = f"item:{it['id']}"
    for L in c.execute("SELECT goal_id FROM learning l JOIN goals g ON g.id = goal_id WHERE l.state = 'active' AND g.active = 1").fetchall():
        # not while what it opens with may still change: its lessons, or what was missed in the last one
        first = [k for k in {f"goal:{L['goal_id']}", noting.get(L["goal_id"])} if k in {o[0] for o in out} and not error(c, k)]
        if not first and tutor.needs_opening(c, L["goal_id"], today):
            out.append((f"opening:{L['goal_id']}", tutor.write_opening, (L["goal_id"],)))
    for g in c.execute("SELECT goal_id FROM sprints JOIN goals g ON g.id = goal_id WHERE g.active = 1").fetchall():
        if sprint.needs_test(c, sprint.get(c, g["goal_id"]), today):
            out.append((f"goal:{g['goal_id']}", coach.write_sprint_test, (g["goal_id"],)))
    for it in c.execute("SELECT * FROM items WHERE task = 'news' AND state = 'todo' AND date = ?",
                        (today.isoformat(),)).fetchall():
        if sprint.needs_news(c, it) and not sprint.work(it).get("none"):
            out.append((f"item:{it['id']}", sprint.prepare_news, (it["id"],)))
        elif sprint.needs_help(it):
            out.append((f"help:{it['id']}", sprint.prepare_help, (it["id"],)))
    for it in c.execute("SELECT * FROM items WHERE task = 'write' AND state = 'todo' AND date = ?",
                        (today.isoformat(),)).fetchall():
        if not sprint.work(it).get("step"):
            out.append((f"item:{it['id']}", sprint.prepare_writing, (it["id"],)))
    return out


def warm(c: sqlite3.Connection, today: date, goal_id: int | None = None) -> None:
    """A lesson may be about to start or go on: have the model read it in now (tutor.warm). `goal_id`: that goal's, whose page is
    open; else those today has."""
    from . import dayplan, ladder, tutor
    has = {} if goal_id else dayplan.things(c, today, today)
    for g in [goal_id] if goal_id else [i for (i, task), t in has.items() if not task and t["kind"] == "learning" and not t["done"]]:
        L, key = ladder.learning(c, g), f"warm:goal:{g}"
        if not L or L["state"] != "active" or busy(f"opening:{g}"):   # writing that wakes the model up too
            continue
        if time.time() - float(db.kv_get(c, key) or 0) > 20 * 60:   # the page cache keeps it a while
            db.kv_set(c, key, str(time.time()))
            clear(c, key)
            start(key, tutor.warm, g)


def kick(c: sqlite3.Connection) -> None:
    """Start whatever should be running and isn't (and hasn't failed). Called on page loads."""
    seen = set()
    for key, fn, args in pending(c):
        if key not in seen and not busy(key) and not error(c, key):
            start(key, fn, *args)
        seen.add(key)


def look(c: sqlite3.Connection) -> None:
    """See how the builds of what a goal's project decided are going, if there are any."""
    from . import project
    if project.unfinished(c):
        start(project.CHECK, project.check)


def _end_news(c: sqlite3.Connection) -> None:
    """Once, for #161: the Tagesschau of 27 December 2026 is done, without its answers. Can go once it has run."""
    from . import core, sprint
    d, flag = date(2026, 12, 27), "ended:news-2026-12-27"
    rows = c.execute("SELECT * FROM items WHERE task = 'news' AND date = ?", (d.isoformat(),)).fetchall()
    if not rows or db.kv_get(c, flag):
        return
    for it in rows:
        if it["state"] in ("todo", "dropped"):   # dropped: it's already the next day
            sprint.put(c, it["id"], sprint.work(it) | {"step": "done"})
            c.execute("UPDATE items SET state = 'todo' WHERE id = ?", (it["id"],))
            core.complete(c, it["id"], d, 15, source="session", note=sprint.NAMES["news"])
    db.kv_set(c, flag, "1")


def _clear_paragraph(c: sqlite3.Connection, today: date) -> None:
    """Once, for #178: the paragraph of 28 December 2026 starts again, the same sentences, if it's still that day. What it
    had is kept under the flag. Can go once it has run."""
    from . import core, sprint
    flag = "cleared:write-2026-12-28"
    if today != date(2026, 12, 28) or db.kv_get(c, flag):
        return
    with c:
        c.execute("BEGIN IMMEDIATE")
        for r in c.execute("SELECT id FROM items WHERE task = 'write' AND date = ?", (today.isoformat(),)).fetchall():
            it = core.item(c, r["id"])
            if sprint.work(it).get("lines"):
                db.kv_set(c, flag, it["work"])
                sprint.clear_writing(c, it)
                clear(c, f"item:{it['id']}")


def _seed_times(c: sqlite3.Connection) -> None:
    """Once, for #215: how long the paragraphs so far took, from when each sentence was answered, so their time is predicted from the
    start. Can go once it has run."""
    if db.kv_get(c, "seeded:minutes"):
        return
    c.execute("UPDATE entries SET task = (SELECT COALESCE(task, '') FROM items WHERE id = item_id) WHERE task = '' AND item_id IS NOT NULL")
    for e in c.execute("SELECT id, item_id FROM entries WHERE task = 'write' AND source = 'session' AND minutes IS NULL").fetchall():
        n = c.execute("SELECT SUM(MIN(gap, 5)) FROM (SELECT (julianday(created_at) - julianday(LAG(created_at) OVER (ORDER BY id))) * 1440 AS gap "
                      "FROM session_messages WHERE item_id = ?) WHERE gap > 0", (e["item_id"],)).fetchone()[0]
        if n and n >= 5:
            c.execute("UPDATE entries SET minutes = ? WHERE id = ?", (round(n), e["id"]))
    db.kv_set(c, "seeded:minutes", "1")


def tick(c: sqlite3.Connection, retry: bool = False) -> None:
    """Make today's list and start its work without anyone opening the app, so the day's news quiz and
    paragraph, and the next lessons, are ready. `retry`: try again what failed (the network, the model), and news that had no new episode."""
    from . import core, sprint
    today = D.today()
    _end_news(c)
    _clear_paragraph(c, today)
    _seed_times(c)
    look(c)
    core.day(c, today)
    if retry:
        for key, fn, _ in pending(c):   # lessons to have ready
            if key.startswith(("python:", "opening:")) or fn.__name__ == "write_lessons":
                clear(c, key)
        for it in c.execute("SELECT * FROM items WHERE task IN ('news', 'write') AND state = 'todo' AND date = ?",
                            (today.isoformat(),)).fetchall():
            clear(c, f"help:{it['id']}")   # and what goes with the news: kick starts it
            key = f"item:{it['id']}"
            if not busy(key) and (error(c, key) or sprint.work(it).get("none")):
                clear(c, key)
                start(key, sprint.prepare_news if it["task"] == "news" else sprint.prepare_writing, it["id"])
    kick(c)


def run_daily() -> None:
    """While the app is served: a tick every two minutes, so a day is ready just after it starts (04:00), or once the PC
    is back on."""
    def loop():
        retried = time.time()
        while True:
            try:
                c = db.connect()
                try:
                    retry = time.time() - retried > 30 * 60
                    tick(c, retry)
                    retried = time.time() if retry else retried
                finally:
                    c.close()
            except Exception:
                log.error("tick failed:\n%s", traceback.format_exc())
            time.sleep(120)

    threading.Thread(target=loop, name="daily", daemon=True).start()


def state(c: sqlite3.Connection, key: str) -> dict:
    """For a page: is it working on this, and did it fail."""
    return {"key": key, "busy": busy(key), "error": error(c, key)}
