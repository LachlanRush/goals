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

- **Countable goals.** Every weekly goal is a count or minutes: "3 gym sessions", not "get fit". What's learnt in the app is counted in
  what's completed, never in time ("Time is a prediction", below).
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
  what's done in the app opens with a click anywhere on it. It has a button only while there's something to do: Start, or
  Carry on. None once it's done, and none on a goal with parts: "clicking the thing open it anways" (2026-12-29).
  The + plans something else for today, as the Week page's + does for a day (below): it's there to tick off, never ticked
  already. Ticking is all that's needed; a time is optional.
- **The hours**, 8 am to 10 pm. Drag a token to a time (hold first, by touch), or back off. They fill
  what's left of the screen.
- A block is as long as the goal says one takes ("How long one takes"; an hour until it's set), or as what's done in the app usually
  takes ("Time is a prediction"). It can be moved or taken off, not resized. One put on another moves what's after it down; if that would pass 10 pm, it isn't placed.
- It's only a plan: progress is what's ticked off, whenever that was, and a time gone by is no fault.
- **Reminders** are the phone app's own alarms (`android/…/Reminders.kt`), so nothing goes through a push service: one
  when each block starts. The app fetches `/reminders.json` when Today opens or the plan changes, and about every 15
  minutes for plans made on the PC.
- **`/plan.json?date=YYYY-MM-DD`** is what today or tomorrow is meant to have, for the focus app: each goal's name, its minutes for
  the whole day, and whether it's done (`dayplan.planned`). `done` is what Today shows: a sprint once its whole run is, a goal with
  parts once its day is. The focus app goes by that, not by the minutes. It has only what's on that day: put there, given a time, a sprint's run, a test. **Getting things done
  never changes the goals or minutes**, or it would look like the plan was cut; moving, removing or resizing something does. A goal whose week was met before the
  day began isn't on it, as on the Week page. Asking about tomorrow writes nothing; on a Sunday that's next week, from the usual days.

### Time is a prediction

Work in the app is finished when it's complete, not when a time is up (2026-12-29, your words: "it should be based on whats complete, like how
german is done"). How long it takes is only predicted (`pace.py`), for the tokens and `/plan.json`. No page of a lesson or a goal's parts has a time on it.

- It's the median of the last 8 done, for each kind of task: lesson, Python, project step, paragraph, news. Until there are 3, the starting
  guess fills in. With 5 or more, one over three times the median, or under a third of it, is left out.
- What's measured is time at the screen (`static/active.js`, `POST /active`): from one touch, key, scroll or moment of video to the next. A gap over
  5 minutes, or the page out of view, is time away. Something finished early or ticked by hand says nothing about the time.
- Flashcards and tables stay at 10 and 15 minutes: they're done in Anki and on paper, where the screen can't tell.
- A day's predictions, and which tasks it has, are settled when it begins (`day_tasks`), so blocks don't jump and `/plan.json` holds.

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

## The look

idle-code's, in the dark, with its own values (#219): the variables at the top of `static/style.css` have its names. Neutral greys with no blue, Inter for
the app, Source Serif 4 for titles and for what a tutor or Claude says.

- **Green (#46c98b) is the only accent**, where idle-code has blue: the button to press, ticks, progress, what's right. Orange is for what to fix. What's
  selected (a tab, a choice, a day) is a lighter grey, not green.
- **Ordinary buttons have only an outline.** Buttons that belong together are in one row, as tall as each other.
- **Always dark**, on both sizes.

### Chats

The lesson, a goal's project and setting up with Claude are one design (`.talk` in the CSS; `chat_bar`, `composer` and `message` in `_macros.html`; `static/chat.js`):

- The tutor's and Claude's words are plain serif text on the page, the width of the column. Only yours have a bubble. The answers to small questions are
  the same serif text. While a reply is on its way there's one line beside a small green dot.
- The message box is one box: the text on top, growing as it fills, and under it Finish (in a lesson, on a desktop) and the button that sends.
- The page scrolls, and the box stays at the bottom of the window, on both sizes. The feedback line is below it, at the end of the scroll.
- On a phone the top is a bar with the way back, the name on one line, and Finish or the project's Milestones. The title is only on a desktop.
- While a learning goal is being set up, the chat is its page. With a plan to approve, it's beside the plan on a desktop and after it on a phone. After that it folds away.

## Phone and desktop

The same pages, laid out differently on purpose (the two blocks at the end of `static/style.css`, split at 900px):

- **A phone** has one column and shows one thing at a time. Tabs are at the bottom. What's only sometimes needed (plan
  something else, add a task or a goal, a project's milestones) is a sheet from the bottom:
  `.sheet`, a native popover. Sessions, tasks, tests and setting up a goal (`focus` on the body) hide the tabs and keep the way back at the top.
- **A desktop** has the tabs at the top, and two columns where there's enough for both. A page with one column has it in the middle, at a width to read, with
  its title and the feedback line (`narrow` or `mid` on the body): the Goals list, a lesson, a test, a paragraph. The hours and the days fill the window's
  height. A sheet that's also `.side` is simply there, beside the rest or under it.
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
- It comes after `main`, so it's in no other form. In a chat the message box keeps the bottom of the window, and the line is below it, at
  the end of the scroll. Nothing in a chat takes the focus or the scroll from a note.

Code, wherever a model or the learner writes it (`static/md.js`), gets a block of its own, coloured by highlight.js (vendored: 11.11.1's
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
   and a marking guide). The plan sets how many lessons a week, from the time you said you have, the days, and its parts if you asked for them.
4. **Approve.** Read it on the page; ask for changes in the same chat, or approve it. The goal goes on the list, and
   its settings show from then on: before, the plan would replace what's typed there.

Then, with no more setup:

- **A lesson** is a chat with the local model on one topic, with a set list of questions: 3-5 of its own, after one or two from earlier. It's
  finished when they're all covered. Claude writes each week's lessons with the block (`coach.LESSON`, in `block_weeks.lessons`): the topic, what
  to teach, and each question with what a right answer says. The tutor teaches an idea before asking about it (`tutor.RULES`).
- **It's there on arrival** (2026-12-29, your words: "this should have been already loaded when i landed"). The tutor's first message is written in the
  background, one lesson ahead (`tutor.write_opening`), as German's paragraph and news are. It's kept with exactly what the lesson covers, so if that changes
  before it's opened (new lessons, something else to bring back), it's written again. It isn't written while the last lesson is still being noted. If there's
  none when a lesson is opened (the model was down), it's written there and then.
- **Each answer is checked** (`tutor.judge`), by Claude Sonnet, or by the local model if Claude can't. Right: the next question. Wrong: a hint and another
  try; wrong twice, it's explained, counts as covered and opens a later lesson. A question back, or "I don't know", isn't a try. The app keeps the
  place and tells the tutor what's next; the model never decides that a lesson is over. The line over the message box is how much is covered.
- **Leaving halfway keeps the place**: the next lesson opened is that one. Finish, in the message box (on a phone, at the top), ends it early: what's left comes back later.
  Afterwards the local model notes what it covered and updates the weak points.
- **A missed lesson** isn't lost or doubled up: lessons are done in their order, whichever week they were for. If more are left than fit before the
  block's test, the goal's page says how many, and Claude gets them when it plans the next block. Once all are done, it's review until the test.
- If a week has no lessons yet (Claude couldn't write them), the tutor picks the questions from the week's goal, and Finish ends it.
- **Only whole replies are kept.** One that breaks off (the model stopped) says so, with "Try again".
- **The week's brief** is what the local model works from, as it would guess at details like policy rules or a regulation:
  the key facts, checked by web search, a worked example, and 3-5 exercises with answers. Claude writes it with the block
  (`coach.WEEK`, kept in `block_weeks`). `tutor.session_prompt` gives the model this week's, to trust over its own memory, and
  never to show an exercise's answer before it's been tried. **It's never shown on a page**: it has the answers. A week
  without one runs from its learning goal alone.
- **Weak points** come from sessions and tests. Each closes after it's right in 3 separate sessions in a row; a
  miss starts it over. Lessons open with what was missed in earlier ones, then with the ones least recently got right, but not with the diagnostic's
  until they've come up since: those are for the plan to teach. A learning goal's aren't shown on its pages: the app keeps them.
- **Tests** are on known dates (the goal's last day in the block's final week) and replace that day's session.
  Closed-book, typed, cumulative, feedback straight after, 80% to pass. Block tests are marked by the local model
  against Claude's marking guide; the diagnostic and stage tests by Claude. A test stays on Today until taken.
  It shows one question at a time, with a way back, and any can be left blank; the answers and the place are kept in the browser.
- **The next block** is planned by Claude as soon as a block's test is marked, and applied: passed, the next
  block (its test is the stage test when it ends the stage); missed, a 1-2 week block re-teaching what was missed,
  then a retest. Claude may move stage dates. Its note shows on the test's result and the goal page.

There is no weekly review by Claude: the blocks and tests do that job.

### Parts

A learning goal's week can be split into parts (`parts.py`), each so many times a week: "Learn 5, Python 3, Project 2". The first is the lessons
and tests. Claude's plan sets them when asked to, and they're edited in the goal's settings. A goal without parts has only lessons.

- **What one is**, by the part's name: a lesson; **Python**, a lesson of its own (below); **Project**, a decision sent or a milestone finished (below).
  Any other part is done outside the app and ticked off.
- **A day has some of them** (`parts.share_out`): what the week still has, spread over the days it's on, so that days are about as long as each other.
  With 5, 3 and 2 over five days that's a lesson a day, and Python and the project on alternate days. The project isn't on a day when there's
  nothing to settle: it's being built, or finished.
- **The day is done when they are.** A day that's missed moves on to the next, but no day gets more than its usual ones.
- It's one token on Today and Week. Opening it (`/run/{goal}`) shows a card for each part, today's first, with how many are done this week and no times
  (2026-12-29, your words: "I dont want to see the time"). At the end of each is a button to the next. The others can be opened on any day too.
- The project has Done, for a step that ended without a decision, and it can be undone that day. A lesson has it once something's been answered. Python needs
  none: it can always be finished.
- The cards stayed: bare tiles with only a name were tried on 2026-12-29 and taken back the same day, as there was no way to complete a part from them.
- On a test's day the token has the test's name until it's done, and the test takes a lesson's place.
- Ticking the token logs whatever the day still had, and unticking takes only that back. Dragging it to a day gone by does the same for that day.
- A week the plan calls light (`block_weeks.light`) has half as many of each.
- They aren't items: `items.task` means a sprint's task all through the code. What's logged says its part (`entries.part_id`; none is the
  lessons') and kind (`entries.task`), and what a tick logged has the source `tick`.
- Before #215 all this was in minutes. `db._count_what_is_done` turned those into counts, once.

### Python

A part called Python is taught in the app (`python.py`, `/python/{lesson}`): nothing is learnt outside it but Anki's cards (2026-12-29).

- **A lesson**, about 20 minutes, one thing on the screen at a time: an idea in plain words with an example to run and change, then 3-4 exercises, each with
  less given. Claude writes it, one ahead, from the skill map's Python in order and how the last ones went: an answer needed means another
  lesson on the same topic.
- **An exercise** is a function to write. Check runs its tests and shows what each should give and gave. Hints come one at a time; the answer only
  after a try, and then the exercise opens the next lesson. The last one may ask how it works and how its time grows, which Claude (Sonnet) comments on.
  The lesson is finished when each is solved or its answer was shown.
- **The code runs only in your browser** (`static/python-worker.js`): Pyodide 314.0.8 (CPython 3.14, MPL 2.0), vendored in `static/pyodide/` and loaded only on
  this page. The worker can't reach the network, and is stopped after 5 seconds. Never run it, or Claude's, on the server.
- **The idea shows straight away.** Python loads while it's being read, and only the exercises wait for it.
- **Claude's own answers are tried first**, in the browser, before the exercises begin; an exercise whose answer fails is left out, and a lesson with fewer than two left is
  written again. If Python can't load, Claude checks by reading.
- Hints and answers leave the server only when they're due (`python.shown`). What's typed is saved as it's typed, so it carries on on another device.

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
- With a Project part, sending a decision or finishing a milestone is one of its steps (`project.step`).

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
    (remembered in the browser), moved to when things are said (tagesschau's are off by seconds, differently each day: `news.late` compares them with
    the video's sound), and up to 5 words an article to know first, by Claude and held to the transcript. Those come before the
    video, and stay beside it (on a phone behind Words). Beside the video is also a box to ask what a word means, while the
    video plays on. It gets what was said just before they began to type, and doesn't answer the quiz.
  - **Words asked about** there or under a result are kept (`words`). From the day after, up to 5 come before the video, to match with their English, as many
    of one as of the other. When fewer than 3 are due, others asked about before make it 3; those don't count. Right
    the first time on 3 days in a row closes a word; wrong or asked again starts it over; skipped, it stays due.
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
(`items`, and `day_tasks` with what each was expected to take) are the checklist; `active` is the time at the screen for what isn't finished yet; `learning`, `skills`, `stages`, `blocks`, `block_weeks` and `tests` are a learning goal's ladder, `parts` what its week is split into, and `python_lessons` its Python;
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
  Today with a lesson on it, the goal or the lesson itself reads the lesson so far in ahead of the next answer (`jobs.warm`).
- **Claude (setup, planning and a project's decisions)**: Claude Code (`claude -p`) on your own subscription, not the API, so there is no
  per-call bill. It sets up learning goals, marks the diagnostic and stage tests, and plans each next block with its lessons, with web
  search for setting up, planning and deciding. It writes the Python lessons, and Sonnet checks each answer in a lesson. It runs with no tools besides web search, no MCP servers and no settings.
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
