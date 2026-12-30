"""How long things take (DESIGN.md "Time is a prediction"): what the tokens say, never what decides that something is done.

- What a task takes is the median of the last ones done in the app, by the time spent at the screen (active.js: a gap of more
  than five minutes counts as away). Until there are three, the starting guess fills in.
- A day's predictions are settled when it begins (`day_tasks`), so nothing jumps about as things get done, and /plan.json holds."""
from __future__ import annotations

import sqlite3
from datetime import date
from statistics import median

GUESS = {"lesson": 45, "python": 20, "project": 50, "cards": 10, "page": 15, "write": 35, "news": 15}
OTHER = 30        # a part done elsewhere
AWAY = ("cards", "page")   # done in Anki and on paper: the screen can't tell how long
LAST, ENOUGH = 8, 3


def typical(times: list[int], guess: int) -> int:
    """The median, without the odd ones out once there are enough to know them by, in 5s."""
    times = times + [guess] * (ENOUGH - len(times))
    mid = median(times)
    if len(times) >= 5:
        mid = median(t for t in times if mid / 3 <= t <= mid * 3)
    return max(5, round(mid / 5) * 5)


def minutes(c: sqlite3.Connection, goal_id: int, task: str) -> int:
    """For one of them, from what's been done so far."""
    guess = GUESS.get(task, OTHER)
    if task in AWAY or task not in GUESS:
        return guess
    return typical([r[0] for r in c.execute("SELECT minutes FROM entries WHERE goal_id = ? AND task = ? AND minutes IS NOT NULL "
                                            "ORDER BY id DESC LIMIT ?", (goal_id, task, LAST))], guess)


def on(c: sqlite3.Connection, d: date, goal_id: int, task: str) -> int:
    """As it was expected when the day began, or now if the day has none yet."""
    r = c.execute("SELECT minutes FROM day_tasks WHERE date = ? AND goal_id = ? AND task = ?", (d.isoformat(), goal_id, task)).fetchone()
    return r[0] if r else minutes(c, goal_id, task)


def settle(c: sqlite3.Connection, d: date, goal_id: int, task: str, n: int = 1) -> None:
    c.execute("INSERT OR IGNORE INTO day_tasks (date, goal_id, task, n, minutes) VALUES (?, ?, ?, ?, ?)",
              (d.isoformat(), goal_id, task, n, minutes(c, goal_id, task)))


# --- the time at the screen ------------------------------------------------------------------------------------------


def add(c: sqlite3.Connection, key: str, seconds: int) -> None:
    c.execute("INSERT INTO active (key, seconds) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET seconds = seconds + excluded.seconds",
              (key, seconds))


def take(c: sqlite3.Connection, key: str) -> int | None:
    """What it took, now that it's done: whole minutes, None if there's nothing to go by."""
    r = c.execute("SELECT seconds FROM active WHERE key = ?", (key,)).fetchone()
    c.execute("DELETE FROM active WHERE key = ?", (key,))
    return max(1, round(r[0] / 60)) if r and r[0] >= 30 else None
