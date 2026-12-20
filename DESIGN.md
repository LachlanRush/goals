# goals: design

A daily checklist that turns weekly goals into what to do today, with a learning area for the goals that need
teaching (German, career prep). Designed 2026-12-19. How a learning goal is set up, and the research behind it: [LEARNING.md](LEARNING.md).

## What it is

- **One page a day.** The next item is shown big, the rest of today is a short list under it, done items fold away.
  A strip of seven dots shows the week. No other dashboards in the first version.
- **Goals are set weekly, done daily.** Each week has a handful of countable goals ("Gym ×3", "German 5 hrs",
  "2 writing pieces"), each placed on days. Each day's list comes from that.
- **Goals are things you add in the app, not things built into it.** German, career, gym and music are data.
  Tracking time automatically (phone and PC) is a later addition (see "Later").

## Goal-setting rules the app follows

- **Countable goals.** Every weekly goal is a count or minutes: "3 gym sessions", not "get fit".
- **Goals get days.** Planning the week puts each goal on days ("Gym: Mon, Wed, Fri"). Planning *when* makes
  follow-through far more likely than a bare weekly count.
- **Few things.** At most about 5 items a day and a handful of goals a week. The weekly review suggests dropping
  goals before adding them.
- **Progress shows.** Ticking an item logs it, and each item shows the week's count ("Gym 1 of 3").
- **Missing a day doesn't pile up.** A missed item moves to the next sensible day and isn't doubled up. The week's
  total is what counts, and there are no streaks that reset to zero.
- **A weekly review keeps it honest** (see "Weekly").

## Goals

Two kinds:

- **Target**: a count or minutes per week, ticked or entered from the list. Gym ×3, Run ×2, Music 2 hrs.
- **Learning goal**: also has a weekly target (e.g. 5 hrs), plus:
  - **Plan**: where it's headed, the stages, and what's next. Written by Claude, in Markdown.
  - **Weak points**: mistakes and gaps that keep coming up, each with how often it has come up and when it was
    last seen ("dative articles after prepositions").
  - **Progress notes**: short notes on what has been covered and how it went.

Tapping a learning goal's item opens its **learning area**: a session with the local model, which gives today's task,
marks your answers, explains, and updates the weak points. Ending the session ticks the item and logs the minutes.

## Data (SQLite)

- `goals`: id, name, kind (target | learning), unit (times | minutes), weekly_amount, active, created_at
- `plans`: goal_id, text, updated_at, updated_by (claude | me). Old versions are kept.
- `weak_points`: id, goal_id, text, hits, last_seen, resolved_at
- `weeks`: week_start, review (Claude's text), approved_at
- `week_goals`: week_start, goal_id, amount, days (e.g. "mon,wed,fri"). The goals of the week.
- `items`: id, date, goal_id, title, detail, order, state (todo | done | moved | dropped), moved_to. The day's list.
- `tasks`: id, item_id, kind, prompt, answer, feedback, created_at. What happened in a learning session.
- `entries`: id, goal_id, date, amount, source (manual | session | later: activitywatch), note. Everything logged.

`entries` is where all progress comes from. Automatic tracking later only adds rows with a different `source`.

## Models

- **Local model (daily and live)**: Qwen4-35B-A3B in llama.cpp's `llama-server` on the PC, kept loaded. It writes
  each day's learning tasks and runs the learning sessions live. The OpenAI-compatible API is on localhost.
  Set up 2026-12-19: UD-Q4_K_XL, served by the user service `llama-server.service` on `127.0.0.1:8080`, which has
  the settings and the reasons for them. About 50 tokens/s out, about 1500 tokens/s of prompt in, and under a second to
  the first word. Later turns of a session reuse the cached prompt. It uses ~11 GB of VRAM, leaving room for
  music-hunter's analysis (~3.5 GB). Thinking is off unless a request asks for it
  (`chat_template_kwargs: {"enable_thinking": true}`).
- **Claude (weekly and setup)**: Claude Code (`claude -p`) on Lachlan's own subscription, not the API, so there is
  no per-call bill. Used for the weekly review and for setting up a new learning goal.

## Daily (local model, early morning)

For each of today's learning items: read the goal's plan, open weak points and the last few sessions, and write
the day's task (one item, roughly 15–45 min). Targets need no model, because their items come straight from the week's
plan. Items not done yesterday are moved on by the "never pile up" rule.

## Weekly (Claude, Sunday)

Reads the week: entries vs the week's goals, sessions, weak points, progress notes. Writes:
- a short review (on track or not, what went well, what slipped and why it might have),
- each learning goal's updated plan and cleaned-up weak points,
- next week's goals and their days.

Lachlan changes or approves next week on the page. Approving it creates the week's items.

## Adding a learning goal

Describe it. Claude asks a few questions (current level, aim, deadline, time per week), researches where needed
(e.g. what security architect interviews expect), and drafts the starting plan. It's approved on the page.

## Running it

- On the PC (the model needs the GPU), as a user service, at `goals.lachlanrush.com` behind the sign-in gate.
  Mainly used from the phone's browser.
- Python (FastAPI), SQLite, plain server-rendered pages with a little JavaScript. The same stack as idle-code, so
  idle-code can build on it.

## Build order

1. ~~Model setup: llama.cpp updated, quant chosen, settings tuned, `llama-server` as a service.~~ Done.
2. ~~Goals, weeks, items, entries; the Today page; adding goals; ticking and logging.~~ Done.
3. Learning area with the local model; weak points.
4. Daily task generation.
5. Weekly review with Claude; setting up a learning goal with Claude.

## Later

- Automatic time tracking: ActivityWatch on the phone and PC, its hours turned into `entries` for matching goals.
  Run it on its own for a few weeks first, to see the real numbers before deciding on any enforcement.
