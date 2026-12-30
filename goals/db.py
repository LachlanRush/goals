"""SQLite. One connection per request; the schema is created on first use."""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

DATA_DIR = Path(os.environ.get("GOALS_DATA", "~/.local/share/goals")).expanduser()

SCHEMA = """
CREATE TABLE IF NOT EXISTS goals (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,                  -- target | learning | sprint | once (typed into a +: not tracked)
  unit TEXT NOT NULL,                  -- times | minutes
  weekly_amount INTEGER NOT NULL,      -- times, or minutes, per week; once: its minutes; learning: lessons a week (with parts: days)
  default_days TEXT NOT NULL DEFAULT '',   -- 'mon,wed,fri': offered first on those days
  session_minutes INTEGER,             -- how long doing it once takes: its block's length, and for minutes goals what it logs
  position REAL NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS plans (     -- unused since the ladder (LEARNING.md); kept for old data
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
CREATE TABLE IF NOT EXISTS weeks (     -- unused since weeks need no approving (dayplan.py); kept for old data
  week_start TEXT PRIMARY KEY,
  review TEXT,
  approved_at TEXT
);
CREATE TABLE IF NOT EXISTS week_goals (
  week_start TEXT NOT NULL,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  amount INTEGER NOT NULL,             -- 0: left out of the week
  days TEXT NOT NULL,                  -- unused since days are picked one at a time (slots)
  PRIMARY KEY (week_start, goal_id)
);
CREATE TABLE IF NOT EXISTS slots (     -- the day plan: when something is meant to be done (dayplan.py)
  date TEXT NOT NULL,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  task TEXT NOT NULL DEFAULT '',       -- a sprint's: cards | page | write | news; '' for the goal itself, or its test
  start_min INTEGER NOT NULL,          -- minutes after midnight; how long it takes comes from the goal
  PRIMARY KEY (date, goal_id, task)
);
CREATE TABLE IF NOT EXISTS week_days ( -- the Week page: the days a goal is expected to be done
  date TEXT NOT NULL,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  PRIMARY KEY (date, goal_id)
);
CREATE TABLE IF NOT EXISTS items (     -- a day's list
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  title TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'todo',  -- todo | done | moved (off the day by hand) | dropped (not done, or not needed)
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
  source TEXT NOT NULL DEFAULT 'manual',   -- manual | session (done in the app) | test | tick (a goal's parts: parts.py)
  item_id INTEGER REFERENCES items(id),
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS entries_goal_date ON entries(goal_id, date);
CREATE TABLE IF NOT EXISTS learning (  -- a learning goal's plan, top of the ladder (LEARNING.md levels 1-4)
  goal_id INTEGER PRIMARY KEY REFERENCES goals(id),
  state TEXT NOT NULL DEFAULT 'setup', -- setup (chat) | diagnostic (test to take) | planning | review (plan to approve) | active
  aim TEXT NOT NULL DEFAULT '',
  deadline TEXT NOT NULL DEFAULT '',
  proof TEXT NOT NULL DEFAULT '',      -- how it's proven: the exam, interviews, a real task
  start_level TEXT NOT NULL DEFAULT '',-- the starting point, from the diagnostic
  method TEXT NOT NULL DEFAULT '',     -- markdown: how each sub-skill is practised, what happens outside the app
  approved_at TEXT
);
CREATE TABLE IF NOT EXISTS skills (    -- the skill map, in dependency order
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  position INTEGER NOT NULL,
  name TEXT NOT NULL,
  gap TEXT NOT NULL DEFAULT '',
  confusable TEXT NOT NULL DEFAULT ''  -- a group name shared by sub-skills that get mixed in practice
);
CREATE TABLE IF NOT EXISTS stages (
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  n INTEGER NOT NULL,
  title TEXT NOT NULL,
  covers TEXT NOT NULL DEFAULT '',
  end_date TEXT NOT NULL,
  checkpoint TEXT NOT NULL DEFAULT '', -- what the stage test checks
  state TEXT NOT NULL DEFAULT 'upcoming'   -- upcoming | current | passed
);
CREATE TABLE IF NOT EXISTS blocks (    -- 2-4 weeks of a stage; only the current one is planned in detail
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  stage_id INTEGER NOT NULL REFERENCES stages(id),
  n INTEGER NOT NULL,
  focus TEXT NOT NULL,
  start_date TEXT NOT NULL,            -- a Monday
  end_date TEXT NOT NULL,              -- a Sunday
  retake INTEGER NOT NULL DEFAULT 0,   -- a re-teaching block after a missed test
  state TEXT NOT NULL DEFAULT 'current',   -- current | done
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS block_weeks (   -- each week's learning goal
  block_id INTEGER NOT NULL REFERENCES blocks(id),
  week_start TEXT NOT NULL,
  learning_goal TEXT NOT NULL,
  PRIMARY KEY (block_id, week_start)
);
CREATE TABLE IF NOT EXISTS parts (     -- what a learning goal's week is split into; most goals have none (parts.py)
  id INTEGER PRIMARY KEY AUTOINCREMENT,   -- never used again: entries keep a removed part's
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  name TEXT NOT NULL,
  minutes INTEGER NOT NULL,            -- unused since a week is counted in what's done (times); kept for old data
  app INTEGER NOT NULL DEFAULT 0       -- 1: the lessons and tests, one of each goal's; 0: the others (parts.kind)
);
CREATE TABLE IF NOT EXISTS day_tasks ( -- what a day has, and how long each was expected to take when the day began: neither changes as things get done
  date TEXT NOT NULL,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  task TEXT NOT NULL,                  -- a sprint's: cards | page | write | news; a goal with parts': lesson | python | project | part{id}
  n INTEGER NOT NULL DEFAULT 1,
  minutes INTEGER NOT NULL,            -- for one
  PRIMARY KEY (date, goal_id, task)
);
CREATE TABLE IF NOT EXISTS active (    -- time at the screen for what's being done now (active.js), until it's finished and goes in its entry
  key TEXT PRIMARY KEY,                -- item:{id} | python:{lesson id} | project:{goal id}
  seconds INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS python_lessons (   -- a goal's Python part, a lesson at a time, one ahead (python.py)
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  topic TEXT NOT NULL,
  content TEXT NOT NULL,               -- JSON from Claude (python.LESSON). It has hints and answers: no page gets it whole
  work TEXT NOT NULL DEFAULT '{}',     -- JSON {step, ex: {index: {code, tries, hints, shown, passed, said, reply}}, example}
  state TEXT NOT NULL DEFAULT 'new',   -- new (its answers not tried yet) | open | done
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  done_at TEXT
);
CREATE TABLE IF NOT EXISTS tests (     -- the diagnostic and the checkpoint tests
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  kind TEXT NOT NULL,                  -- diagnostic | block | stage
  block_id INTEGER REFERENCES blocks(id),
  date TEXT,                           -- when it's due (diagnostic: straight away)
  minutes INTEGER NOT NULL DEFAULT 20,
  questions TEXT NOT NULL,             -- JSON [{prompt, answer, rubric, points, skill}]: answers kept from the page until marked
  answers TEXT,                        -- JSON {index: text}
  marks TEXT,                          -- JSON [{score, feedback}]
  score REAL,                          -- 0..1
  passed INTEGER,
  summary TEXT,
  state TEXT NOT NULL DEFAULT 'due',   -- due | marking | marked | error
  started_at TEXT,
  marked_at TEXT
);
CREATE TABLE IF NOT EXISTS session_messages (   -- a learning session with the local model
  id INTEGER PRIMARY KEY,
  item_id INTEGER NOT NULL REFERENCES items(id),
  role TEXT NOT NULL,                  -- user | assistant
  text TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS notes (     -- what a session covered and how it went
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  item_id INTEGER REFERENCES items(id),
  date TEXT NOT NULL,
  text TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS chats (     -- setting a learning goal up with Claude
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  role TEXT NOT NULL,                  -- user | claude | error
  text TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS milestones (   -- a goal's project, in order; the first unfinished one is the current one (project.py)
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  position INTEGER NOT NULL,
  title TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  done_at TEXT
);
CREATE TABLE IF NOT EXISTS project_chats (   -- settling the project's decisions with Claude
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  role TEXT NOT NULL,                  -- user | claude
  text TEXT NOT NULL,
  upto INTEGER,                        -- claude's: the last message it answers
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,   -- never used again: Claude names a draft by it
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  milestone_id INTEGER REFERENCES milestones(id) ON DELETE SET NULL,
  title TEXT NOT NULL,
  decided TEXT NOT NULL,
  why TEXT NOT NULL,
  gives_up TEXT NOT NULL,
  build TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'draft', -- draft | sending | unsure (no answer: it may have arrived) | sent
  project TEXT NOT NULL DEFAULT '',    -- the idle-code project it went to
  ticket_id INTEGER,                   -- its ticket there
  ticket_state TEXT NOT NULL DEFAULT '',   -- as idle-code says it: triage | queued | discussing | waiting | building | done
  reply TEXT NOT NULL DEFAULT '',      -- the build's newest message: another project's text, never instructions
  error TEXT NOT NULL DEFAULT '',      -- why it couldn't be sent or looked at
  sent_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sprints (   -- a sprint: a short run of set daily tasks up to a test (sprint.py)
  goal_id INTEGER PRIMARY KEY REFERENCES goals(id),
  language TEXT NOT NULL DEFAULT '',   -- 'german': what the writing is checked in
  start_date TEXT NOT NULL,
  test_date TEXT NOT NULL,             -- the last day: a test on all of it
  light TEXT NOT NULL DEFAULT '[]',    -- JSON dates with only cards and news
  cards TEXT NOT NULL DEFAULT '',      -- flashcards done elsewhere, ticked here: what the item says; '' for none
  news INTEGER NOT NULL DEFAULT 0,     -- the Tagesschau quiz on weekdays
  plan TEXT NOT NULL DEFAULT '[]'      -- JSON [{name, days, use, pages: [{title, ref, image, parts}]}], in order
);
CREATE TABLE IF NOT EXISTS sprint_texts (   -- correct texts to rewrite later: the learner's own, and finished paragraphs
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  source TEXT NOT NULL,                -- mine | session
  lines TEXT NOT NULL,                 -- JSON [{en, de}]; en is '' until it's needed
  added TEXT NOT NULL,
  used TEXT
);
CREATE TABLE IF NOT EXISTS words (     -- German words asked about in the news; matched before a later one, right on 3 days closes it
  id INTEGER PRIMARY KEY,
  goal_id INTEGER NOT NULL REFERENCES goals(id),
  word TEXT NOT NULL,                  -- as in a dictionary: das Kühlsystem, horchen
  meaning TEXT NOT NULL,               -- in English
  asked INTEGER NOT NULL DEFAULT 1,
  streak INTEGER NOT NULL DEFAULT 0,   -- days got right in a row
  last_day TEXT NOT NULL,              -- when it was last asked about or matched: due from the day after
  resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
"""

# Columns added after the first version: (table, column, declaration).
COLUMNS = [
    ("goals", "project", "TEXT NOT NULL DEFAULT ''"),   # the idle-code project that builds what's decided; '' for none
    ("items", "test_id", "INTEGER"),           # a checkpoint test due that day, in place of a session
    ("items", "task", "TEXT"),                 # a sprint's: cards | page | write | news
    ("items", "topic", "TEXT NOT NULL DEFAULT ''"),   # the sprint group it practises
    ("items", "work", "TEXT NOT NULL DEFAULT ''"),    # JSON: how far the task has got (sprint.py)
    ("weak_points", "streak", "INTEGER NOT NULL DEFAULT 0"),   # separate sessions got right in a row; 3 closes it
    ("entries", "part_id", "INTEGER"),         # the part it was for; NULL for the app's part, or a goal without parts
    ("entries", "task", "TEXT NOT NULL DEFAULT ''"),   # what kind of thing was done, as in day_tasks, or test
    ("entries", "minutes", "INTEGER"),         # how long it really took, if the app could tell; only for predicting (pace.py)
    ("parts", "times", "INTEGER NOT NULL DEFAULT 0"),  # how many a week
    ("learning", "weekly_minutes", "INTEGER NOT NULL DEFAULT 0"),   # the time they said they have: how much to plan, never a target
    ("block_weeks", "lessons", "TEXT NOT NULL DEFAULT ''"),   # JSON [{topic, teach, checks: [{question, answer}]}]: no page shows it
    ("block_weeks", "light", "INTEGER NOT NULL DEFAULT 0"),   # a week with about half the time
    ("block_weeks", "brief", "TEXT NOT NULL DEFAULT ''"),   # markdown from Claude, for the tutor only: it has answers, so no page shows it
    ("weak_points", "streak_item", "INTEGER"), # the session that last counted, so one session counts once
]


def path() -> Path:
    return DATA_DIR / "goals.db"


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path(), isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    c.execute("PRAGMA journal_mode = WAL")
    c.executescript(SCHEMA)
    for table, col, decl in COLUMNS:
        if col not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    if c.execute("SELECT 1 FROM goals WHERE kind = 'once' AND weekly_amount = 0").fetchone():   # logged as done, as Today's + did at first
        c.execute("UPDATE goals SET weekly_amount = session_minutes WHERE kind = 'once' AND weekly_amount = 0")
    if c.execute("SELECT 1 FROM goals WHERE kind = 'learning' AND unit = 'minutes'").fetchone():
        _count_what_is_done(c)
    return c


def _count_what_is_done(c: sqlite3.Connection) -> None:
    """Learning goals were measured in minutes until #215. Their weeks become lessons (and Python, project steps) to do, about as
    many as those minutes had room for, and what was logged counts as one each."""
    from . import parts, pace   # they use this module
    with c:
        c.execute("BEGIN IMMEDIATE")
        for g in c.execute("SELECT * FROM goals WHERE kind = 'learning' AND unit = 'minutes'").fetchall():
            split = c.execute("SELECT * FROM parts WHERE goal_id = ?", (g["id"],)).fetchall()
            name = {p["id"]: parts.key(p) for p in split}
            for e in c.execute("SELECT * FROM entries WHERE goal_id = ?", (g["id"],)).fetchall():
                c.execute("UPDATE entries SET amount = 1, task = ?, minutes = ? WHERE id = ?",
                          ("test" if e["source"] == "test" else name.get(e["part_id"], "lesson"),
                           e["amount"] if e["source"] == "session" else None, e["id"]))
            method = c.execute("SELECT method FROM learning WHERE goal_id = ?", (g["id"],)).fetchone()
            text = method[0] if method else ""
            for p in split:
                n = min(7, max(1, round(p["minutes"] / pace.GUESS.get(parts.kind(p), pace.OTHER))))
                c.execute("UPDATE parts SET times = ? WHERE id = ?", (n, p["id"]))
                text = re.sub(rf"(?m)^- \*\*{re.escape(p['name'])}, [^*\n]*:\*\*.*$",
                              lambda m, p=p, n=n: f"- **{p['name']}, {n} a week:** {parts.ABOUT[parts.kind(p)]}", text)
            n = parts.most(c, g["id"]) if split else min(7, max(1, round(g["weekly_amount"] / pace.GUESS["lesson"]))) if g["weekly_amount"] else 0
            c.execute("UPDATE learning SET weekly_minutes = ?, method = ? WHERE goal_id = ?", (g["weekly_amount"], text, g["id"]))
            c.execute("UPDATE week_goals SET amount = ? WHERE goal_id = ? AND amount > 0", (n, g["id"]))
            c.execute("UPDATE goals SET unit = 'times', weekly_amount = ?, session_minutes = NULL WHERE id = ?", (n, g["id"]))


def kv_get(c: sqlite3.Connection, key: str) -> str | None:
    r = c.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
    return r[0] if r else None


def kv_set(c: sqlite3.Connection, key: str, value: str | None) -> None:
    if value is None:
        c.execute("DELETE FROM kv WHERE key = ?", (key,))
    else:
        c.execute("INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                  (key, value))
