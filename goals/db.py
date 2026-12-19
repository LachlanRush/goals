"""SQLite. One connection per request; the schema is created on first use."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

DATA_DIR = Path(os.environ.get("GOALS_DATA", "~/.local/share/goals")).expanduser()

SCHEMA = """
CREATE TABLE IF NOT EXISTS goals (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,                  -- target | learning
  unit TEXT NOT NULL,                  -- times | minutes
  weekly_amount INTEGER NOT NULL,      -- times, or minutes, per week
  default_days TEXT NOT NULL DEFAULT '',   -- 'mon,wed,fri': where planning puts it unless changed
  session_minutes INTEGER,             -- minutes goals: what one item is worth by default
  position REAL NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS plans (     -- a learning goal's plan; every version kept, the newest is current
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  text TEXT NOT NULL,
  updated_by TEXT NOT NULL,            -- me | claude
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS weak_points (
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  text TEXT NOT NULL,
  hits INTEGER NOT NULL DEFAULT 1,
  last_seen TEXT NOT NULL DEFAULT (datetime('now')),
  resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS weeks (
  week_start TEXT PRIMARY KEY,         -- the Monday
  review TEXT,                         -- the weekly review (Claude, later)
  approved_at TEXT                     -- set when the week's plan is approved; its items exist from then
);
CREATE TABLE IF NOT EXISTS week_goals (
  week_start TEXT NOT NULL,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  amount INTEGER NOT NULL,
  days TEXT NOT NULL,
  PRIMARY KEY (week_start, goal_id)
);
CREATE TABLE IF NOT EXISTS items (     -- a day's list
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  title TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'todo',  -- todo | done | moved | dropped
  moved_to INTEGER REFERENCES items(id),
  done_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS items_date ON items(date);
CREATE TABLE IF NOT EXISTS tasks (     -- what happened in a learning session (the local model, later)
  id INTEGER PRIMARY KEY,
  item_id INTEGER NOT NULL REFERENCES items(id),
  kind TEXT NOT NULL,
  prompt TEXT NOT NULL,
  answer TEXT,
  feedback TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS entries (   -- everything logged; all progress is counted from here
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  date TEXT NOT NULL,
  amount INTEGER NOT NULL,
  source TEXT NOT NULL DEFAULT 'manual',   -- manual | session | later: activitywatch
  item_id INTEGER REFERENCES items(id),
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS entries_goal_date ON entries(goal_id, date);
"""


def path() -> Path:
    return DATA_DIR / "goals.db"


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path(), isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.execute("PRAGMA journal_mode = WAL")
    c.executescript(SCHEMA)
    return c
