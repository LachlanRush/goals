# goals: design

A daily checklist that turns weekly goals into what to do today, with a learning area for the goals that need
teaching (German, career prep). Designed 2026-12-19. How a learning goal is set up, and the research behind it: [LEARNING.md](LEARNING.md).

## What it is

- **One page a day, about today.** A token for each thing to do, with how long it takes and a box to tick, above the hours.
  Only today: the Week page has the other days. Nothing on it that wasn't asked for: no hints, no extra settings.
- **Amounts are weekly, days are planned one at a time.** Each week has a handful of countable goals ("Gym ×3", "German
  5 hrs", "2 writing pieces"). The day plan, the night before or that morning, says which of them today has, and when.
- **Goals are things you add in the app, not things built into it.** German, career, gym and music are data.
  Tracking time automatically is the focus project's (see "Later").

## Goal-setting rules the app follows

- **Countable goals.** Every weekly goal is a count or minutes: "3 gym sessions", not "get fit".
- **Goals get a time, a day ahead.** Planning *when* makes follow-through far more likely than a bare weekly count
  (implementation intentions, LEARNING.md). It's done for one day at a time because what a day allows is only known the
  night before. In an online work experiment daily goals got more done than one weekly goal, as people set higher ones,
  but a forced daily minimum made people quit ([Koch & Nafziger](https://cepr.org/publications/DP13806)), so nothing has
  to be placed. The other way: students with monthly plans kept studying better than those with detailed daily ones
  (Kirschenbaum 1981, read only in summaries), so the plan is rough and quick to change, and the amounts stay weekly.
- **Few things.** At most about 5 items a day and a handful of goals a week.
- **Progress shows.** Ticking an item logs it, the Week page shows the days done, and a goal its count ("1 of 3").
- **Missing a day doesn't pile up.** What wasn't done is unplaced again, to be put on another day or not. The week's
  total is what counts, and there are no streaks that reset to zero.
- **A new week carries over.** It has last week's amounts, with nothing to approve; they're changed on the goal.

## The day plan

The Today page (`dayplan.py`, `static/dayplan.js`):

- **Tokens**: goals whose week isn't met, a sprint's run and tests. Each has a name, how long it takes and a tick box;
  what's done in the app also has Start.
  The + plans something else for today, as the Week page's + does for a day (below): it's there to tick off, never ticked
  already. Ticking is all that's needed; a time is optional.
- **The hours**, 8 am to 10 pm. Drag a token to a time (hold first, by touch), or back off. A click on one with Start opens it. They fill
  what's left of the screen.
- A block is as long as the goal says one takes ("How long one takes"; an hour until it's set). It can be moved or taken
  off, not resized. One put on another moves what's after it down; if that would pass 10 pm, it isn't placed.
- It's only a plan: progress is what's ticked off, whenever that was, and a time gone by is no fault.
- **Reminders** are the phone app's own alarms (`android/…/Reminders.kt`), so nothing goes through a push service: one
  when each block starts. The app fetches `/reminders.json` when Today opens or the plan changes, and about every 15
  minutes for plans made on the PC.
- **`/plan.json?date=YYYY-MM-DD`** is what today or tomorrow is meant to have, for the focus app: each goal's name and its minutes for
  the whole day (`dayplan.planned`). It has only what's on that day: put there, given a time, a sprint's run, a test. **Getting things done
  never changes it**, or it would look like the plan was cut; moving, removing or resizing something does. A goal whose week was met before the
  day began isn't on it, as on the Week page. Asking about tomorrow writes nothing; on a Sunday that's next week, from the usual days.

## The week

The Week page is this week, Monday to Sunday: no other weeks, amounts or statistics. A goal is one token, with how many
times are left beside it (×3); each drag puts one on a day (`week_days`) or back. A goal's usual days are filled in once a
week, spread out if there are more of them than times. A sprint's days and tests are where their plan has them.

- Today then shows a goal on the days it has, and any with a time left that has no day, so the page can be ignored.
- The + adds something to do once: a name, how long it takes, and a day from today to Sunday. It's a token on that day, and on
  Today then, and isn't tracked. Not done, it has no day again and stays, into the next week too, until it's done or removed:
  dragged off its day, it has a ×. Tapped on either page, done or not, it opens the +'s form again to change or delete it. The
  time is in minutes or hours, whichever is picked beside it. A tracked goal's own name puts that goal on the day instead, if it has a time left
  without one; today can also have one from a later day.
- Days gone by show what was done. A token dragged there is logged as done that day, for what was forgotten; dragged off,
  the log goes. What was planned there and not done has no day again.

## Phone and desktop

The same pages, laid out differently on purpose (the two blocks at the end of `static/style.css`, split at 900px):

- **A phone** has one column and shows one thing at a time. Tabs are at the bottom. What's only sometimes needed (plan
  something else, add a task or a goal, finish a session) is a sheet from the bottom:
  `.sheet`, a native popover. Sessions, tasks and tests (`focus` on the body) hide the tabs and keep the way back at the top.
- **A desktop** uses the width: two columns, tabs at the top. A sheet that's also `.side` is simply the second column there.
- `.phone` and `.desk` mark what only one of them shows.
- **Enter** in a text box sends on a desktop, as the form's button does, and Shift+Enter is a new line. On a phone it's a new line, and the button
  sends. `static/enter.js` does it for every page, so a new box needs nothing. In a test it goes to the next question, and on the last asks
  whether to hand it in. Only a sprint's plan keeps Enter for new lines, because each line of it is an entry (`data-enter="line"`); Ctrl+Enter saves it.

**Feedback** is a folded line at the end of every page (`base.html`, `static/feedback.js`), for what's working and what isn't. Sent, it's a
ticket in idle-code's `goals` project, whatever project the goal on the page has, with the page's path and title as its `context`.

- goals' own server sends it (`POST /feedback`, `idle.send`). If idle-code isn't answering or refuses, nothing arrived, and it says so. If no
  answer came back it may have arrived: it says that, with a link to look, and never sends it again by itself.
- The text stays until it has arrived, kept in the browser for that page as it's typed.
- A page that waits for a job loads itself again (`reload_in` in `_macros.html`, not a `<meta http-equiv="refresh">`), but not while a note is being typed or sent.
- It comes after `main`, so it's in no other form. In a chat on a phone the composer keeps the bottom of the screen, and the line is below it, at
  the end of the scroll. Nothing in a chat takes the focus or the scroll from a note.

Code, wherever a model or the learner writes it (`static/md.js`), gets a dark block of its own, coloured by highlight.js (vendored: 11.11.1's
common build with PowerShell, Dockerfile and HTTP). The models are told to fence it (`tutor.CODE`); when nothing in a text is fenced, lines
that are plainly code are found and drawn the same. `tests/test_md.py` has what counts and what doesn't.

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
   dates, and the first block (2-4 weeks, one learning goal and a brief a week, ending in a test it writes with model answers
   and a marking guide). The plan sets the goal's weekly minutes and days, and its parts if you asked for them.
4. **Approve.** Read it on the page; ask for changes in the same chat, or approve it. The goal goes on the list, and
   its settings show from then on: before, the plan would replace what's typed there.

Then, with no more setup:

- **Today**, once it's placed there, shows the week's learning goal on the goal's item. Its **session** is a chat with the local model,
  run by the session rules in `tutor.py` (from LEARNING.md): review first, then teach an idea before asking about it, one
  question at a time, hint then answer, mix confusables, a recap at the end. It's told what the last sessions covered, and goes on
  from there. Finish logs the time the messages took, long breaks cut short; the
  local model then notes what the session covered and updates the weak points. The page is only the chat: no
  times, no weak points. Finish is beside Send, so it's in view however long the chat is (on the phone, at the top of the screen).
- **Only whole replies are kept.** One that breaks off (the model stopped) says so, with "Try again".
- **The week's brief** is what the local model works from, as it would guess at details like policy rules or a regulation:
  the key facts, checked by web search, a worked example, and 3-5 exercises with answers. Claude writes it with the block
  (`coach.WEEK`, kept in `block_weeks`). `tutor.session_prompt` gives the model this week's, to trust over its own memory, and
  never to show an exercise's answer before it's been tried. **It's never shown on a page**: it has the answers. A week
  without one runs from its learning goal alone.
- **Weak points** come from sessions and tests. Each closes after it's right in 3 separate sessions in a row; a
  miss starts it over. Sessions open with the ones least recently got right, but not with the diagnostic's until they've come up
  since: those are for the plan to teach. A learning goal's aren't shown on its pages: the app keeps them.
- **Tests** are on known dates (the goal's last day in the block's final week) and replace that day's session.
  Closed-book, typed, cumulative, feedback straight after, 80% to pass. Block tests are marked by the local model
  against Claude's marking guide; the diagnostic and stage tests by Claude. A test stays on Today until taken.
  It shows one question at a time, with a way back, and any can be left blank; the answers and the place are kept in the browser.
- **The next block** is planned by Claude as soon as a block's test is marked, and applied: passed, the next
  block (its test is the stage test when it ends the stage); missed, a 1-2 week block re-teaching what was missed,
  then a retest. Claude may move stage dates. Its note shows on the test's result and the goal page.

There is no weekly review by Claude: the blocks and tests do that job.

### Parts

A learning goal's week can be split into parts (`parts.py`), each with a name and weekly minutes: "Learn 3 h 45, Python 1 h,
Project 1 h 45". One is the app's own sessions and tests, the others are done elsewhere. Claude's plan sets them when asked
to, and they're edited in the goal's settings. A goal without parts works as if there were no such thing.

- It's one token on Today and Week, as long as a day's share of the week, or what's left of it. Opening it (`/run/{goal}`) shows the parts, to
  do in any order, with a bar for each one's own week so far, and no times (2026-12-29, your words: "I dont want to see the time"). The one with the smallest share of its time done comes first.
- The app's part opens the session, or the test when one's due, and has Done once something's been answered, the same as the lesson's Finish.
  The others have Done, which can be undone that day, and no
  time to enter (2026-12-29, your words: "now we cant enter time"): it counts as what's left of the day's share, or of the part's week if that's less.
- The parts are cards. Bare tiles with only a name were tried on 2026-12-29 and taken back the same day: no way to complete a part from them.
- Its day is done when a day's share is logged, whichever parts it went to. Ticking it logs what's left of the share to the part
  furthest behind, and unticking takes only that back. Dragging it to a day gone by does the same for that day.
- On a test's day the token has the test's name until it's done. A test that's not taken is there again the next day.
- The parts are scaled to the goal's week: lower that for a light week and put it back, and they're as they were. Changing a
  part's minutes changes the week to what they add up to.
- The part with "project" in its name opens the goal's project (below), if it has one.
- They aren't items: `items.task` means a sprint's task all through the code. What's logged says its part (`entries.part_id`; none
  is the app's), and what a tick logged has the source `tick`.

### Project

A learning goal can have a project of your own that it's practice for: Cloud security's is `bank-security`, in idle-code
(`project.py`, `idle.py`). The tutor's sessions teach; here you decide, and idle-code builds it. Set the idle-code project in the
goal's settings. A goal with neither that nor milestones works as if there were no such thing.

- **Milestones**, in order; the first unfinished one is the current one. Claude's plan has them when you gave it some, and they're
  edited, reordered and marked finished on the project's page.
- **The chat** (`/goals/{id}/project`) is with Claude, one resumed session a goal, in the background (`jobs.py`, `project:{id}`).
  Claude sets out the options, asks what you'd choose and why, challenges it, and only then says what it would do. It's told where
  things stand at the start, and again only when that has changed. A session Claude Code has cleared out (a month unused)
  starts again from the end of the chat.
- **A decision** is Claude's write-up once you agree: what, why (your reasons), what it gives up, what to build. It's a draft you can
  edit, saved as you type. A rewrite by Claude never replaces what you've changed meanwhile: it's a second draft then.
- **Only you send it**, with its Send button or Enter in one of its boxes. Claude has web search and nothing else, and no code but that form's sends one
  (`idle.send`; the only other caller is the feedback box, above, which is yours too). It goes to
  the project set on the goal, as a build that waits its turn.
- **One ticket each.** The draft is claimed in the database before it goes out. If idle-code isn't answering, nothing arrived: it's a draft
  again and says so. If the connection broke after it went out, or the app stopped, it may have arrived: the page says so and asks
  you to look, and then takes the ticket's number or sends it again. It's never sent again by itself.
- **How it's going** (Queued, Building, Done, or the build's question, and its reply) is looked up when the page opens, every minute
  while it's open, and with every `jobs.tick` until it's done. With idle-code off, it's as last seen. Questions are answered
  on idle-code, by the link.
- **The builds' replies are another project's text**: escaped on the page, and in prompts inside `<report>` tags, as information and never
  instructions.
- **The tutor and the next block's planning** are told the milestones, the last five decisions and their results
  (`project.summary`, in `ladder.summary`), each cut short, so topics come before the milestone that needs them. A session keeps what
  it was told when it began, so its prompt stays cached.
- `GOALS_IDLE_URL` is where goals reaches idle-code (`http://127.0.0.1:8780`), `GOALS_IDLE_LINK` where your browser does
  (`https://idle.lachlanrush.com`).

### Sprints

For going back over known material by a fixed date. No setup chat, no blocks, no weekly amount: the plan is a list of
groups of related material, weakest first, each with its number of days, typed on the goal page. `sprint.py` works
out each day from it and what's been done:

- A day is one run: Today has it once, and its tasks follow each other (`/run/{goal}` opens the next). Any step opens from the bar at the top.
- A missed day isn't carried over; the days left are planned again. If they run out, groups get fewer days and
  the last ones drop off. Spare days before the test mix all the groups. Light days have only the short daily tasks.
- **Tables**: copy a grammar table from the page's picture, close it, write it again from memory, tick the mistakes. Then straight on to the next step.
  When the day's group has none left to write, the next one comes from another group. Only once the whole plan's are done does one repeat, the one with the most mistakes last time, and it says so.
- **Paragraph** (languages): English lines one at a time, on a topic the app picks, made to need the day's grammar and ready when the day starts. That grammar
  is what's hard in a sentence, not the past: never more than one past verb in one, and until the plan gets to the past, at most two sentences of a text in it (`sprint._hard`).
  A past form a correction gives is the Perfekt, except war, hatte and modals; a correct Präteritum of theirs is right. A mistake gets a hint (the words they need, and the rule to use), as
  many times as it takes. A form no rule gives (a plural, an irregular verb) is written out straight away, and so is any word still wrong after one
  hint (`check._write_out`), but never the whole sentence, unless they ask for the answer, which comes with a one-line reason. It never moves on by itself: the correct sentence stays, to
  ask about, until Next. Then the whole text again from memory, checked once. A word only slightly off there is shown with the right form and its sentence still counts as right
  (`check.ease`): a misspelling, an ending or verb form one letter out, and until the plan gets to the past, any wrong past form of the right verb. One small
  word for another (dem/den, ein/einen) is never slight: that's the grammar. Each sentence that was wrong or left out then comes back on its own, to fix the same way
  (the whole text is never written again): first only where it's wrong and the kind of mistake (wrong article, wrong word), or the hint the same mistake got before, then the hints above.
  What was slightly off in it doesn't have to be fixed. Corrections keep to the
  wording worked out line by line, and what one was corrected to is right when it's written (`check.line`). At the end is the whole text, what they wrote against what's
  correct. About once a week an old corrected text comes back instead.
- **News** (every day; an earlier one when there's no new one, as at weekends): the newest Tagesschau in Einfacher Sprache not done yet (it comes out in the evening, so
  usually the day before's), ready with its questions when the day starts at 04:00 (`jobs.run_daily`). The video
  is at the top, as big as leaves room for one question, and scrolls with the rest as one page. The questions, one a story and in their order, are under it: choices, a short answer, and for
  the last story two sentences on what happened, in their own words, all in simple German. Ticking a question, or Enter in its box on a desktop, folds it up and puts it under the open ones, so the next one comes up in its place. Claude (Sonnet) separates the transcript into its articles
  and names each (`news.separate`), held to the ones the presenter clearly announces; if it can't, those announcements alone separate them. Each question
  says which article it's on (Nachricht 2 von 4). The transcript shows only afterwards, article by article. Under each result is a box to ask about it.
  - **Help with it** (`sprint.prepare_help`, right after the quiz, which works without it): the episode's own German subtitles, on unless they're turned off
    (remembered in the browser), and up to 5 words an article to know first, by Claude and held to the transcript. Those come before the
    video, and stay beside it (on a phone behind Words). Beside the video is also a box to ask what a word means, while the
    video plays on. It gets what was said just before they began to type, and doesn't answer the quiz.
  - **Words asked about** there or under a result are kept (`words`). From the day after, up to 5 come before the video, to match with their English, among two
    meanings that aren't theirs. Right the first time on 3 days in a row closes a word; wrong or asked again starts it over; skipped, it stays due.
    They're on the sprint's page, with how many news questions were right each day, and Claude gets both for the final test.
- What's typed or picked in the quiz and the paragraph is saved in the app as it's given (`sprint.save_draft`), not only in the browser, until
  it has been checked. **No change to a task may discard it**: a quiz with something answered is never made again.
- **Flashcards**: a tick-off; the cards live in Anki.
- **Final test**: Claude writes it two days ahead from the groups and the weak points, and marks it. Then the sprint
  can carry on as a learning goal, which starts with the weak points and the result.

The local model creates (the news questions, the paragraph's English lines) and Claude Sonnet 5.6 checks and answers questions (`check.py`): each
paragraph line in 2-3 seconds, finished texts and news answers in 5-10, read whole with their story or intended meaning.
Whether an answer is right and whether its German is are shown apart.

If Claude can't, the local model checks instead, with `notes/<language>.md` in the data folder in its prompt: the mistakes
it makes in that language, found by testing it. Pictures of book pages are in `pages/` there. Neither is in this repo.

## Data (SQLite)

All in `db.py`, with what each column is for. Progress comes from `entries` only. Goals, each week's amounts (`week_goals`), the days they're on (`week_days`), the day plan (`slots`) and the day's list
(`items`) are the checklist; `learning`, `skills`, `stages`, `blocks`, `block_weeks` and `tests` are a learning goal's ladder, and `parts` what its week is split into;
`milestones`, `project_chats` and `decisions` are its project;
`sprints` and `sprint_texts` are a sprint's plan and texts, `words` what they had to ask about in its news, and an item's `task` and `work` its daily task;
`chats` is the setup with Claude, `session_messages` and `notes` the sessions, `weak_points` what keeps going
wrong.

Work that takes a while (Claude, marking, noting a session) runs in a background thread, worked out from the data
(`jobs.py`), so a restart or a failure loses nothing; a failure shows on the page with "Try again".

## Models

- **Local model (daily and live)**: Qwen4-35B-A3B in llama.cpp's `llama-server` on the PC, kept loaded. It runs the
  learning sessions live, notes what each covered, and marks block tests. The OpenAI-compatible API is on localhost.
  Set up 2026-12-19: UD-Q4_K_XL, served by the user service `llama-server.service` on `127.0.0.1:8080`, which has
  the settings and the reasons for them. About 50 tokens/s out, about 1500 tokens/s of prompt in, and under a second to
  the first word. Later turns of a session reuse the cached prompt. It has nearly all the VRAM; music-hunter's
  analysis keeps its models in RAM and borrows ~0.7 GB for a second a track. Thinking is off unless a request asks for it
  (`chat_template_kwargs: {"enable_thinking": true}`).
  After a while unused, its weights have to come back from disk (a minute or two for the first reply), so opening
  Today with a session on it reads that session's opening in ahead of time.
- **Claude (setup, planning and a project's decisions)**: Claude Code (`claude -p`) on your own subscription, not the API, so there is no
  per-call bill. It sets up learning goals, marks the diagnostic and stage tests, and plans each next block, with web
  search for setting up, planning and deciding. It runs with no tools besides web search, no MCP servers and no settings.
  In its container it uses idle-code's login, and the chats it resumes are in the data folder (`claude-home`).

## Running it

- On the PC (the model needs the GPU), as a user service, at `goals.lachlanrush.com` behind the sign-in gate. It runs in a
  container that idle-code sets up: from this PC it has its data folder, the model and a way to send tickets, nothing else.
  Mainly used from the phone's browser.
- Python (FastAPI), SQLite, plain server-rendered pages with a little JavaScript. The same stack as idle-code, so
  idle-code can build on it.

## Build order

1. ~~Model setup: llama.cpp updated, quant chosen, settings tuned, `llama-server` as a service.~~ Done.
2. ~~Goals, weeks, items, entries; the Today page; adding goals; ticking and logging.~~ Done.
3. ~~Learning goals: setup with Claude, the plan, sessions, tests, next blocks; weeks carrying
   over.~~ Done.

## Later

- Automatic tracking and enforcement now live in the focus project, which reads what's planned from `/plan.json` (see "The day
  plan").
