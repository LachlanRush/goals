"""Claude's jobs (DESIGN.md "Models"): setting up a learning goal by LEARNING.md (questions, a diagnostic test, the
plan), marking the diagnostic and stage tests, and planning each next block once a block's test is marked."""
from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from . import claude, core, db, ladder, project, sprint, tutor
from . import days as D

GUIDE = (Path(__file__).parent.parent / "LEARNING.md").read_text()

ABOUT = ("You plan learning goals in a personal goals app. Follow this guide exactly; it's what the app is built on:"
         f"\n\n<guide>\n{GUIDE}\n</guide>\n\n"
         "How the app uses the plan: each week has a set number of lessons, and a lesson is finished when its questions are covered, "
         "not when a time is up. The learner's time a week is what you size that by, never a target they see. They place the lessons a day "
         "at a time; the plan's days are the usual ones, and the last of them has the tests. A lesson that's missed moves on to the next "
         "day. A local model teaches each lesson from what you write for it (its topic, what to teach, its questions), the week's brief and the weak "
         "points, by the guide's rules. It's a small model that gets details wrong from memory, so what it needs to know goes in the brief. "
         "Everything is learnt and practised in the app; only flashcards (Anki) are outside, unless the learner asks for more. "
         "Checkpoint tests are taken in the app: written answers, typed on a phone, closed-book. A local model marks "
         "block tests against your model answers and marking guides; you mark the diagnostic and stage tests. "
         "Only when the learner asks for it, a goal's week is split into parts, each so many times a week: one is the lessons and tests. One "
         "called Python has lessons and exercises of its own in the app, about 20 minutes each, written one at a time in the order "
         "of the skill map's Python, so the tutor's lessons and the briefs leave Python out; the tests don't. One called Project is a decision "
         "settled or a milestone finished. Any other is done outside the app and ticked off there. "
         "A goal can also have a project of the learner's own, built in milestones they give; its design is settled in another chat. "
         "Order the stages and weeks so that a topic is taught before the milestone that needs it. Write "
         f"to the learner directly (\"you\"), plainly and briefly. {tutor.CODE} That goes for test questions and model answers too.")

QUESTION = {"type": "object", "properties": {
    "prompt": {"type": "string", "description": "The question, as the learner sees it. Open answer, typed. A scenario, "
               "text or data it's about comes first, as its own paragraph, then a blank line, then what's asked. With several parts, "
               "each is on its own line, starting a), b). No question number or marks: the page shows them."},
    "answer": {"type": "string", "description": "A model answer"},
    "rubric": {"type": "string", "description": "How to mark it, including part marks"},
    "points": {"type": "integer", "minimum": 1, "maximum": 5},
    "skill": {"type": "string", "description": "The sub-skill it checks"}},
    "required": ["prompt", "answer", "rubric", "points", "skill"]}

TEST = {"type": "object", "properties": {
    "minutes": {"type": "integer", "description": "About how long it takes: ~20 for a block test, ~40 for a stage "
                                                  "test or the diagnostic"},
    "questions": {"type": "array", "items": QUESTION}},
    "required": ["minutes", "questions"]}

LESSON = {"type": "object", "properties": {
    "topic": {"type": "string", "description": "What it's about, 2-6 words. The learner sees it"},
    "teach": {"type": "string", "description": "For the tutor: the one or two ideas to teach, in the order the questions need them, in "
              "plain words, 2-6 sentences, each fact checked"},
    "checks": {"type": "array", "minItems": 3, "maxItems": 5, "description": "The questions the lesson is made of, easier to harder. When "
               "they're all answered, it's finished", "items": {"type": "object", "properties": {
        "question": {"type": "string", "description": "Open, answered in a sentence or a few, typed on a phone. It has everything needed to "
                     "answer it (the policy, the log extract, the situation), and uses only what's been taught by then"},
        "answer": {"type": "string", "description": "What a right answer has to say, short. For checking: the learner never sees it before trying"}},
        "required": ["question", "answer"]}}},
    "required": ["topic", "teach", "checks"]}
LESSONS = {"type": "array", "items": LESSON, "maxItems": 14, "description": "The week's lessons in order, as many as it has a week, each about "
           "45 minutes at most. The week with the test has one fewer: the test takes its place. A lesson builds on the ones before"}
LIGHT = {"type": "boolean", "description": "True for a week the learner has said they have about half the time for: then about half as many lessons"}

WEEK = {"type": "object", "properties": {
    "learning_goal": {"type": "string", "description": "Specific and about mastering something. The learner sees it"},
    "light": LIGHT,
    "lessons": LESSONS,
    "brief": {"type": "string", "description":
        "Markdown, for the tutor only: the learner never sees it, so don't mention or quote it to them. What a small model would "
        "otherwise guess at, compact, at most about 1000 words. Search the web and check every fact against its official source "
        "(the vendor's documentation, the standard or regulation itself), with version or date where it matters. Three "
        "sections: ## Key facts, the week's rules, terms, limits and usual misunderstandings; ## Worked example, one, step "
        "by step; ## Exercises, 3-5 from easier to harder, each with what the learner is given in full (a policy, a log extract, "
        "short code, a sentence), the question, and after it 'Answer:' with why. Check that each answer is right. Nothing "
        "from the test"}},
    "required": ["learning_goal", "light", "lessons", "brief"]}

BLOCK = {"type": "object", "properties": {
    "focus": {"type": "string", "description": "What the block covers, a few words"},
    "weeks": {"type": "array", "items": WEEK, "minItems": 1, "maxItems": 4,
              "description": "Each week's learning goal and brief (2-4 weeks; 1-2 for a re-teaching block)"},
    "test": {"type": "object", "properties": {
        "stage_test": {"type": "boolean", "description": "True when this block ends its stage: the test is then the "
                                                         "stage's checkpoint (longer, cumulative over the stage and "
                                                         "earlier ones)"},
        "questions": {"type": "array", "items": QUESTION}},
        "required": ["stage_test", "questions"]}},
    "required": ["focus", "weeks", "test"]}

PLAN = {"type": "object", "properties": {
    "reply": {"type": "string", "description": "A short note to the learner about the plan"},
    "aim": {"type": "string"},
    "deadline": {"type": "string", "description": "YYYY-MM-DD"},
    "proof": {"type": "string", "description": "How it's proven"},
    "start_level": {"type": "string", "description": "The starting point, from the diagnostic"},
    "method": {"type": "string", "description": "Markdown: how each sub-skill is practised in the app, the language and level for "
                                                "explanations"},
    "weekly_minutes": {"type": "integer", "description": "The time they have a week, to size the plan by"},
    "lessons": {"type": "integer", "minimum": 1, "maximum": 7, "description": "How many lessons a week, tests included: a lesson takes about 45 minutes"},
    "parts": {"type": "array", "description": "Empty, unless the learner asked for the goal to have parts. Then all of them, "
                                              "together taking about weekly_minutes: a lesson 45 minutes, Python 20, a project step 50",
              "items": {"type": "object", "properties": {
                  "name": {"type": "string", "description": "A word or two: Learn, Python"},
                  "times": {"type": "integer", "minimum": 1, "maximum": 14, "description": "How many a week"},
                  "lessons": {"type": "boolean", "description": "True for exactly one: the tutor's lessons and the tests"}},
                  "required": ["name", "times", "lessons"]}},
    "milestones": {"type": "array", "description": "The milestones of the learner's own project, in order. Empty, unless they gave "
                                                   "some: then exactly those, never ones you made up",
                   "items": {"type": "object", "properties": {
                       "title": {"type": "string", "description": "A few words, no number"},
                       "detail": {"type": "string", "description": "What it takes to be finished, as they put it"}},
                       "required": ["title", "detail"]}},
    "days": {"type": "array", "items": {"type": "string", "enum": list(D.DAYS)}},
    "skills": {"type": "array", "items": {"type": "object", "properties": {
        "name": {"type": "string"}, "gap": {"type": "string"},
        "confusable": {"type": ["string", "null"], "description": "A group name shared by sub-skills to mix in "
                                                                  "practice, else null"}},
        "required": ["name", "gap", "confusable"]}},
    "stages": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "object", "properties": {
        "title": {"type": "string", "description": "A few words, no number"}, "covers": {"type": "string"},
        "end_date": {"type": "string", "description": "YYYY-MM-DD"},
        "checkpoint": {"type": "string", "description": "What the stage test checks, in the target format"}},
        "required": ["title", "covers", "end_date", "checkpoint"]}},
    "first_block": BLOCK},
    "required": ["reply", "aim", "deadline", "proof", "start_level", "method", "weekly_minutes", "lessons", "parts", "milestones", "days",
                 "skills", "stages", "first_block"]}

WEB = "WebSearch,WebFetch"
BRIEFS = 30 * 60   # seconds Claude has when there are briefs to look up and write


CHAT = {"type": "object", "properties": {
    "reply": {"type": "string", "description": "What the learner sees: your questions (at most three at a time), "
                                               "markdown"},
    "ready": {"type": "boolean", "description": "True once you know enough (levels 1, 4 and the time per week; "
                                                "level 2 comes from the diagnostic) to write the diagnostic test"}},
    "required": ["reply", "ready"]}


def chat(c: sqlite3.Connection, goal_id: int) -> list[sqlite3.Row]:
    return c.execute("SELECT * FROM chats WHERE goal_id = ? ORDER BY id", (goal_id,)).fetchall()


def say(c: sqlite3.Connection, goal_id: int, role: str, text: str) -> None:
    c.execute("INSERT INTO chats (goal_id, role, text) VALUES (?, ?, ?)", (goal_id, role, text))


def _run(c: sqlite3.Connection, goal_id: int, prompt: str, schema: dict, tools: str = "", **more) -> dict:
    """A turn in the goal's setup conversation with Claude (one session per goal, resumed)."""
    key = f"setup_session:{goal_id}"
    ans, sid = claude.run(prompt, system=ABOUT, schema=schema, tools=tools, resume=db.kv_get(c, key), **more)
    db.kv_set(c, key, sid or db.kv_get(c, key))
    return ans


def setup_turn(c: sqlite3.Connection, goal_id: int, today: date) -> None:
    """The learner said something in the setup chat: Claude replies, and once it knows enough it writes the
    diagnostic test (or, with a plan up for review, rewrites the plan as asked)."""
    said = chat(c, goal_id)
    if not said or said[-1]["role"] != "user":
        return
    L = ladder.ensure(c, goal_id)
    g = core.goal(c, goal_id)
    if L["state"] == "review":
        plan = _run(c, goal_id, f"The learner wants changes to the plan:\n{said[-1]['text']}\n\n{project.for_plan(c, goal_id)}"
                                f"Write the whole plan again with them. Today is {today.isoformat()}.", PLAN, WEB, timeout=BRIEFS)
        ladder.save_plan(c, goal_id, plan, today)
        say(c, goal_id, "claude", plan["reply"])
        return
    first = len([m for m in said if m["role"] == "user"]) == 1
    before = db.kv_get(c, f"after_sprint:{goal_id}")
    prompt = (f"A new learning goal: \"{g['name']}\". Today is {today.isoformat()}. Set it up by the guide: ask about "
              f"levels 1 (goal), 4 (method: what they already use, practice outside the app) and their time per week. "
              + (f"They've just finished a sprint; start from it and don't ask what it already says:\n{before}\n\n"
                 if before else "") +
              f"The learner says:\n\n{said[-1]['text']}") if first else said[-1]["text"]
    ans = _run(c, goal_id, prompt, CHAT, WEB)
    say(c, goal_id, "claude", ans["reply"])
    if ans["ready"]:
        ladder.set_state(c, goal_id, "diagnostic")
        write_diagnostic(c, goal_id, today)


def write_diagnostic(c: sqlite3.Connection, goal_id: int, today: date) -> None:
    diag = _run(c, goal_id, "Now write the diagnostic test (level 2): in the target format, covering the skill map "
                            "from basic to the aim, so it shows where the learner really is. Open answers, typed. "
                            "About 8-15 questions.", TEST, WEB)
    ladder.add_diagnostic(c, goal_id, diag["questions"], diag.get("minutes") or 30)
    say(c, goal_id, "claude", "Your diagnostic test is ready. Take it without preparing or looking anything up: it's "
                              "to find where you are, not to pass. Leave blank what you don't know.")


MARK = tutor.MARK_SCHEMA


def after_diagnostic(c: sqlite3.Connection, test_id: int, today: date) -> None:
    """Claude marks the diagnostic and writes the plan; it waits on the goal's page for approval."""
    t = ladder.test(c, test_id)
    goal_id = t["goal_id"]
    if t["state"] != "marked":
        m = _run(c, goal_id, "The learner has taken the diagnostic. Mark it.\n\n" + tutor.mark_prompt(c, t, today),
                 MARK)
        ladder.save_marks(c, test_id, m["marks"], m["summary"], today)
        ladder.set_state(c, goal_id, "planning")
    plan = _run(c, goal_id, f"Now write the plan by the guide (levels 1-6): the starting point from the diagnostic "
                            f"results above, the skill map, the method, 3-6 stages to the deadline with checkpoints, "
                            f"and the first block with each week's learning goal and brief and its test. Look up what goes in the "
                            f"briefs. Today is {today.isoformat()}.", PLAN, WEB, timeout=BRIEFS)
    ladder.save_plan(c, goal_id, plan, today)
    say(c, goal_id, "claude", plan["reply"])


def mark_stage(c: sqlite3.Connection, test_id: int, today: date) -> None:
    t = ladder.test(c, test_id)
    ans, _ = claude.run(tutor.mark_prompt(c, t, today), system=ABOUT, schema=MARK)
    ladder.save_marks(c, test_id, ans["marks"], ans["summary"], today)


NEXT = {"type": "object", "properties": {
    "note": {"type": "string", "description": "2-3 sentences to the learner: how the test went and what's next"},
    "retake": {"type": "boolean", "description": "True when the test was missed: this block re-teaches the missed "
                                                 "areas (1-2 weeks) and ends with a retest"},
    "block": BLOCK,
    "stage_dates": {"type": "array", "description": "Stages whose end date should move (by number); else empty",
                    "items": {"type": "object", "properties": {"n": {"type": "integer"},
                                                               "end_date": {"type": "string"}},
                              "required": ["n", "end_date"]}}},
    "required": ["note", "retake", "block", "stage_dates"]}


SPLIT = {"type": "object", "properties": {"weeks": {"type": "array", "items": {"type": "object", "properties": {
    "week_start": {"type": "string", "description": "YYYY-MM-DD, as given"}, "light": LIGHT, "lessons": LESSONS},
    "required": ["week_start", "light", "lessons"]}}}, "required": ["weeks"]}


def write_lessons(c: sqlite3.Connection, goal_id: int, today: date) -> None:
    """For a block planned before weeks had their lessons (#215): its weeks from now on, split into them. All else in it stays."""
    weeks, b = ladder.without_lessons(c, goal_id, today), ladder.current_block(c, goal_id)
    if not weeks:
        return
    notes = c.execute("SELECT date, text FROM notes WHERE goal_id = ? ORDER BY id", (goal_id,)).fetchall()
    ans, _ = claude.run(
        f"{ladder.summary(c, goal_id, today)}\n\nThe current block's weeks have a learning goal and a brief each, but no lessons yet. Split each of these "
        "into its lessons, from its goal and brief. The block, its goals, briefs and test stay as they are.\n\n" +
        "\n\n".join(f"<week start=\"{w['week_start']}\">\n{w['learning_goal']}\n\n{w['brief']}\n</week>" for w in weeks) +
        "\n\nSessions so far, whose ground needn't be taught again:\n" + ("\n".join(f"- {n['date']}: {n['text']}" for n in notes) or "(none)") +
        f"\n\nThe block's test is in the week of {D.week_start(date.fromisoformat(b['end_date'])).isoformat()}. Today is {today.isoformat()}, so this week has "
        "only the days left in it.", system=ABOUT, schema=SPLIT, tools=WEB, timeout=BRIEFS)
    got = {w["week_start"]: w for w in ans["weeks"]}
    if not all(got.get(w["week_start"], {}).get("lessons") for w in weeks):
        raise claude.Failed("Claude left a week without lessons")
    with c:
        c.execute("BEGIN IMMEDIATE")
        for w in weeks:
            x = got[w["week_start"]]
            ladder.set_lessons(c, b["id"], date.fromisoformat(w["week_start"]), x["lessons"], x["light"])


def next_block(c: sqlite3.Connection, goal_id: int, today: date) -> None:
    """A block's test is marked: plan the next block (or a re-teaching block and retest), and apply it."""
    t = ladder.needs_next_block(c, goal_id)
    if not t:
        return
    t = ladder.test(c, t["id"])
    weak = core.weak_points(c, goal_id)
    notes = c.execute("SELECT date, text FROM notes WHERE goal_id = ? ORDER BY id DESC LIMIT 15", (goal_id,)).fetchall()
    results = "\n".join(f"- Q{i + 1} ({q.get('skill', '')}): {m.get('score')}/{q.get('points', 1)}: "
                        f"{m.get('feedback', '')}" for i, (q, m) in enumerate(zip(t["questions"], t["marks"])))
    start = ladder.next_block_start(c, goal_id, today)
    prompt = (f"{ladder.summary(c, goal_id, today)}\n\nThe {t['kind']} test at the end of the current block was marked: "
              f"{round((t['score'] or 0) * 100)}% ({'passed' if t['passed'] else 'missed'}; the pass mark is 80%).\n"
              f"{results}\nSummary: {t['summary']}\n\nOpen weak points:\n" +
              ("\n".join(f"- {w['text']} ({w['hits']}×, right in {w['streak']} of 3)" for w in weak) or "(none)") +
              "\n\nRecent sessions:\n" + ("\n".join(f"- {n['date']}: {n['text']}" for n in notes) or "(none)") +
              "\n\nLessons of this block that weren't done, to carry on with or leave out: " + ("; ".join(x["topic"] for x in tutor.left(c, goal_id)) or "none") +
              f"\n\nPlan the next block by the guide (levels 5-7, Checkpoint tests, Re-planning), and look up what goes in its "
              f"weeks' briefs. It starts on {start.isoformat()}. Today is {today.isoformat()}.")
    ans, _ = claude.run(prompt, system=ABOUT, schema=NEXT, tools=WEB, timeout=BRIEFS)
    c.execute("BEGIN")
    try:
        for s in ans["stage_dates"]:
            c.execute("UPDATE stages SET end_date = ? WHERE goal_id = ? AND n = ?", (s["end_date"], goal_id, s["n"]))
        ladder.add_block(c, goal_id, ans["block"], start, retake=ans["retake"])
        db.kv_set(c, f"block_note:{goal_id}", ans["note"])
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise


def after_test(c: sqlite3.Connection, test_id: int, today: date) -> None:
    """A submitted test: marked by the right model, then whatever follows from it."""
    t = ladder.test(c, test_id)
    if t["kind"] == "diagnostic":
        after_diagnostic(c, test_id, today)
        return
    if t["kind"] == "sprint":
        mark_stage(c, test_id, today)
        return
    if t["kind"] == "stage":
        mark_stage(c, test_id, today)
    else:
        tutor.mark_test(c, test_id, today)
    next_block(c, t["goal_id"], today)


# --- sprints ---------------------------------------------------------------------------------------------------------

WRITER = ("You help with a language or skill revision sprint in a personal goals app. Write to the learner directly "
          "(\"you\"), plainly and briefly, in English.")


def write_sprint_test(c: sqlite3.Connection, goal_id: int, today: date) -> None:
    """The sprint's final test: new questions on all of it, more on what still goes wrong."""
    S = sprint.get(c, goal_id)
    t, _ = claude.run(
        f"{sprint.summary(c, goal_id)}\n\nWrite the final test of this sprint: 20-25 short questions covering every group, "
        f"with more on the mistakes still coming up, and a few on the words they had to ask about, if there are any. Like a textbook's end-of-lesson test: fill a gap, put words in order, "
        f"rewrite a sentence, translate a sentence from English, and one short text at the end. Typed answers on a phone, "
        f"no multiple choice. Mix the groups. Use new sentences, all at the learner's level.",
        system=WRITER, schema=TEST)
    c.execute("INSERT INTO tests (goal_id, kind, date, minutes, questions) VALUES (?, 'sprint', ?, ?, ?)",
              (goal_id, S["test_date"], t.get("minutes") or 40, json.dumps(t["questions"], ensure_ascii=False)))
