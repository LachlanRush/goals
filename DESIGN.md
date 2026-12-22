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
- **Few things.** At most about 5 items a day and a handful of goals a week.
- **Progress shows.** Ticking an item logs it, and each item shows the week's count ("Gym 1 of 3").
- **Missing a day doesn't pile up.** A missed item moves to the next sensible day and isn't doubled up. The week's
  total is what counts, and there are no streaks that reset to zero.
- **Targets that keep being missed get eased.** A goal under 75% of its target in each of the last two weeks gets
  a suggestion on the Week tab: the amount actually being done. You accept it or keep the old one.
- **A new week carries over.** An unplanned week starts as a copy of last week's; changing it is on the Week tab.

## Goals

Three kinds:

- **Target**: a count or minutes per week, ticked or entered from the list. Gym ×3, Run ×2, Music 2 hrs.
- **Learning goal**: set up with Claude by [LEARNING.md](LEARNING.md), then run day to day by the local model.
- **Sprint**: a few weeks of set daily tasks up to a final test, like revising before a course starts.

### Learning goals

Setting one up (on the goal's page):

1. **Questions.** A chat with Claude: the aim and deadline, how it's proven, how it's learnt now, time per week.
2. **Diagnostic test.** Claude writes it; it's taken in the app, closed-book; Claude marks it. That's the starting
   point.
3. **Plan.** Claude writes the rest of the ladder: the skill map, the method, 3-6 stages with checkpoint tests and
   dates, and the first block (2-4 weeks, one learning goal a week, ending in a test it writes with model answers
   and a marking guide). The plan sets the goal's weekly minutes and days.
4. **Approve.** Read it on the page; ask for changes in the same chat, or approve it. The goal goes on the list.

Then, with no more setup:

- **Today** shows the week's learning goal on the goal's item. Its **session** is a chat with the local model,
  run by the session rules in `tutor.py` (from LEARNING.md): review first, attempt before explanation, one
  question at a time, hint then answer, mix confusables, a recap at the end. Finishing logs the minutes; the
  local model then notes what the session covered and updates the weak points.
- **Weak points** come from sessions and tests. Each closes after it's right in 3 separate sessions in a row; a
  miss starts it over. Sessions open with the ones least recently got right.
- **Tests** are on known dates (the goal's last day in the block's final week) and replace that day's session.
  Closed-book, typed, cumulative, feedback straight after, 80% to pass. Block tests are marked by the local model
  against Claude's marking guide; the diagnostic and stage tests by Claude. A test stays on Today until taken.
- **The next block** is planned by Claude as soon as a block's test is marked, and applied: passed, the next
  block (its test is the stage test when it ends the stage); missed, a 1-2 week block re-teaching what was missed,
  then a retest. Claude may move stage dates. Its note shows on the test's result and the goal page.

There is no weekly review by Claude: the blocks and tests do that job.

### Sprints

For going back over known material by a fixed date. No setup chat, no blocks, no weekly amount: the plan is a list of
groups of related material, weakest first, each with its number of days, typed on the goal page. `sprint.py` works
out each day from it and what's been done:

- A missed day isn't carried over; the days left are planned again. If they run out, groups get fewer days and
  the last ones drop off. Spare days before the test mix all the groups. Light days have only the short daily tasks.
- **Tables**: write a grammar table on paper from memory, check it against the page's picture, tick what was wrong.
- **Paragraph** (languages): English lines one at a time, made to need the day's grammar. A mistake gets a hint, a
  second one the answer with a one-line reason. Then the whole text again from memory. About once a week an old corrected text comes back instead.
- **News** (weekdays): the newest Tagesschau in Einfacher Sprache not done yet (it comes out in the evening, so
  usually the day before's), ready with its questions when the day starts at 04:00 (`jobs.run_daily`). The video
  and the questions, in the stories' order, are on one page: a choice, a short answer, and two
  sentences on what happened, in their own words, all in simple German. The transcript shows only afterwards.
- **Flashcards**: a tick-off; the cards live in Anki.
- **Final test**: Claude writes it two days ahead from the groups and the weak points, and marks it. Then the sprint
  can carry on as a learning goal, which starts with the weak points and the result.

Finished texts and news answers are marked by Claude (Sonnet 5.6, about 5-10 seconds; the local model if it can't), read whole
with their story or intended meaning (`check.together`). Whether the answer is right and whether the German is are shown
apart.

For the paragraph's lines the local model checks sentences with `notes/<language>.md` in the data folder in its prompt: the mistakes it makes in
that language, found by testing it. It only returns the corrected sentence; the code compares. Pictures of book pages
are in `pages/` there. Neither is in this repo.

## Data (SQLite)

All in `db.py`, with what each column is for. Progress comes from `entries` only (automatic tracking later just
adds rows with another `source`). Goals, weeks (`weeks`, `week_goals`) and the day's list (`items`) are the
checklist; `learning`, `skills`, `stages`, `blocks`, `block_weeks` and `tests` are a learning goal's ladder;
`sprints` and `sprint_texts` are a sprint's plan and texts, and an item's `task` and `work` its daily task;
`chats` is the setup with Claude, `session_messages` and `notes` the sessions, `weak_points` what keeps going
wrong.

Work that takes a while (Claude, marking, noting a session) runs in a background thread, worked out from the data
(`jobs.py`), so a restart or a failure loses nothing; a failure shows on the page with "Try again".

## Models

- **Local model (daily and live)**: Qwen4-35B-A3B in llama.cpp's `llama-server` on the PC, kept loaded. It runs the
  learning sessions live, notes what each covered, and marks block tests. The OpenAI-compatible API is on localhost.
  Set up 2026-12-19: UD-Q4_K_XL, served by the user service `llama-server.service` on `127.0.0.1:8080`, which has
  the settings and the reasons for them. About 50 tokens/s out, about 1500 tokens/s of prompt in, and under a second to
  the first word. Later turns of a session reuse the cached prompt. It uses ~11 GB of VRAM, leaving room for
  music-hunter's analysis (~3.5 GB). Thinking is off unless a request asks for it
  (`chat_template_kwargs: {"enable_thinking": true}`).
  After a while unused, its weights have to come back from disk (a minute or two for the first reply), so opening
  Today with a session on it reads that session's opening in ahead of time.
- **Claude (setup and planning)**: Claude Code (`claude -p`) on your own subscription, not the API, so there is no
  per-call bill. It sets up learning goals (with web search), marks the diagnostic and stage tests, and plans each
  next block. It runs with no tools besides web search, no MCP servers and no settings.

## Running it

- On the PC (the model needs the GPU), as a user service, at `goals.lachlanrush.com` behind the sign-in gate.
  Mainly used from the phone's browser.
- Python (FastAPI), SQLite, plain server-rendered pages with a little JavaScript. The same stack as idle-code, so
  idle-code can build on it.

## Build order

1. ~~Model setup: llama.cpp updated, quant chosen, settings tuned, `llama-server` as a service.~~ Done.
2. ~~Goals, weeks, items, entries; the Today page; adding goals; ticking and logging.~~ Done.
3. ~~Learning goals: setup with Claude, the plan, sessions, tests, next blocks; easing targets; weeks carrying
   over.~~ Done.

## Later

- Automatic time tracking: ActivityWatch on the phone and PC, its hours turned into `entries` for matching goals.
  Run it on its own for a few weeks first, to see the real numbers before deciding on any enforcement.
