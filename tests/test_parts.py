"""A learning goal's parts: one thing on Today, made of lessons, Python and project steps, and done when they are. And each week's brief
and lessons, for the tutor only."""
import json
import re
import sqlite3
from datetime import date, timedelta

import pytest

from goals import coach, core, dayplan, db, jobs, ladder, pace, parts, tutor
from goals import days as D
from test_web import MON, PLAN, client, fake, lessons, now, q, slot  # noqa: F401

TUE, WED, FRI = MON + timedelta(days=1), MON + timedelta(days=2), MON + timedelta(days=4)
SPLIT = [{"name": "Learn", "times": 5, "lessons": True}, {"name": "Python", "times": 3, "lessons": False},
         {"name": "Project", "times": 2, "lessons": False}]
BRIEF = "## Key facts\nAn explicit deny wins.\n\n## Exercises\n1. Who can read it? Answer: SECRET-ANSWER"
CLOUD = PLAN | {"weekly_minutes": 390, "parts": SPLIT, "first_block": PLAN["first_block"] | {
    "weeks": [{"learning_goal": "IAM policy evaluation", "brief": BRIEF, "light": False, "lessons": lessons(1)},
              {"learning_goal": "CPS 234", "brief": "", "light": False, "lessons": lessons(2, 4)}]}}


@pytest.fixture
def c(client, fake):   # noqa: F811
    """Cloud security: 5 lessons, 3 Python and 2 project steps a week, over five days."""
    c = db.connect()
    gid = core.add_goal(c, name="Cloud security", kind="learning", unit="times", weekly_amount=0)
    ladder.ensure(c, gid)
    ladder.save_plan(c, gid, CLOUD, MON)
    ladder.approve(c, gid, MON)
    return c


def split(c, d=MON):
    return {p["name"]: (p["done"], p["times"]) for p in parts.week(c, core.goal(c, 1), D.week_start(d))}


def has(c, d=MON):
    """What a day has, and whether each is done."""
    return {t["key"]: t["done"] for t in parts.day(c, core.goal(c, 1), d)["tasks"]}


def token(c, d=MON):
    (t,) = [t for t in dayplan.view(c, d, d)["tray"] + dayplan.view(c, d, d)["blocks"] if t["goal_id"] == 1]
    return t


def week_on(c, today):
    w = dayplan.week(c, today)
    return [d["date"].day for d in w["days"] if d["things"]], sum(t["times"] for t in w["loose"])


def item(c, d=MON):
    return c.execute("SELECT * FROM items WHERE date = ? AND state IN ('todo', 'done') ORDER BY id DESC", (d.isoformat(),)).fetchone()


def card(client, name):   # noqa: F811
    return client.get("/run/1").text.split(f"<h2>{name}</h2>")[1].split("</section>")[0]


def teach(client, c, d=MON, stop=99):   # noqa: F811
    """Do a day's lesson, up to so many answers."""
    client.get("/run/1/session")
    it = item(c, d)["id"]
    if not tutor.messages(c, it):
        client.post(f"/items/{it}/say", data={"text": ""})
    while stop and core.item(c, it)["state"] == "todo":
        client.post(f"/items/{it}/say", data={"text": "fine"})
        stop -= 1
    return it


# --- a day -----------------------------------------------------------------------------------------------------------


def test_a_day_is_done_when_what_it_has_is(client, c):   # noqa: F811
    page = client.get("/").text
    assert page.count('data-goal="1"') == 1 and "Python" not in page and '<a class="name" href="/run/1"' in page and 'class="do begin"' not in page
    assert has(c) == {"lesson": False, "python": False} and token(c)["minutes"] == 65 and week_on(c, MON) == ([14, 15, 16, 17, 18], 0)
    page = client.get("/run/1").text
    assert re.findall(r"<h2>(\w+)</h2>", page) == ["Learn", "Python", "Project"] and "0 of 5 this week" in page
    assert "Not today" in card(client, "Project") and " min" not in page and "Minutes" not in page
    assert "Lesson 1.1" in card(client, "Learn") and "Lists" in card(client, "Python")

    teach(client, c)
    assert has(c) == {"lesson": True, "python": False} and split(c)["Learn"] == (1, 5)
    assert (token(c)["done"], token(c)["begun"], token(c)["minutes"]) == (False, True, 20)
    parts.finished(c, 1, "python", MON, 12)
    assert token(c)["done"] and token(c)["fixed"] and week_on(c, MON) == ([14, 15, 16, 17, 18], 0)
    assert "Done today" in card(client, "Learn") and "Look back" in card(client, "Learn")


def test_done_by_hand(client, c):   # noqa: F811
    client.get("/")
    client.post("/parts/3", data={"on": "1"})
    client.post("/parts/3", data={"on": "1"})                          # a double tap
    assert split(c)["Project"] == (1, 2) and "Undo" in card(client, "Project")
    client.post("/parts/3", data={})
    assert split(c)["Project"] == (0, 2) and "Undo" not in card(client, "Project")
    client.post("/parts/3", data={"on": "1"})
    parts.finished(c, 1, "project", MON)                               # then it's really done: once, not twice
    assert split(c)["Project"] == (1, 2)
    assert client.post("/parts/1", data={"on": "1"}).status_code == client.post("/parts/9", data={"on": "1"}).status_code == 404


def test_the_week_is_spread_out(c):
    client_days = [parts.share_out(core.goal(c, 1), [{"key": k, "left": n, "times": n, "minutes": m} for k, n, m in
                                                     (("lesson", 5, 45), ("python", 3, 20), ("project", 2, 50))], 5)]
    assert [sorted(d) for d in client_days[0]] == [["lesson", "python"], ["lesson", "project"]] * 2 + [["lesson", "python"]]


def test_a_missed_day_moves_on_and_never_piles_up(client, c, now):   # noqa: F811
    client.get("/")
    now["d"] = FRI                                                     # nothing done all week
    client.get("/")
    assert has(c, FRI) == {"lesson": False, "python": False, "project": False} and len(has(c, FRI)) == 3   # one of each, not five
    assert week_on(c, FRI)[1] == 4                                     # the rest has no day
    now["d"] = MON + timedelta(days=7)
    client.get("/")
    assert split(c, now["d"]) == {"Learn": (0, 5), "Python": (0, 3), "Project": (0, 2)}
    assert "Lesson 1.1" in card(client, "Learn")                       # but its lessons are still to do, in order
    assert ladder.too_many(c, 1, now["d"]) == 5 and "5 lessons more than fit before the test" in client.get("/goals/1").text


def test_nothing_to_settle(client, c, now):   # noqa: F811
    c.execute("INSERT INTO milestones (goal_id, position, title) VALUES (1, 1, 'Threat model')")
    c.execute("INSERT INTO decisions (goal_id, title, decided, why, gives_up, build, state, ticket_state) VALUES (1, 't', 'd', 'w', 'g', 'b', 'sent', 'building')")
    now["d"] = TUE
    client.get("/")
    assert "project" not in has(c, TUE)                                # it's being built
    c.execute("DELETE FROM day_tasks")
    c.execute("UPDATE decisions SET ticket_state = 'done'")
    client.get("/")
    assert "project" in has(c, TUE)


def test_ticking_and_unticking(client, c, now):   # noqa: F811
    tick = lambda **on: client.post("/tick", data={"goal_id": 1} | on)
    client.get("/")
    teach(client, c)
    tick(on="1"), tick(on="1")
    assert split(c) == {"Learn": (1, 5), "Python": (1, 3), "Project": (0, 2)} and token(c)["done"] and not token(c)["fixed"]
    tick()
    assert split(c)["Python"] == (0, 3) and split(c)["Learn"] == (1, 5) and not token(c)["done"]   # what was really done stays


def test_a_day_on_the_week_page(client, c, now):   # noqa: F811
    move = lambda was="", to="": client.post("/week", data={"goal_id": 1, "was": str(was), "to": str(to)}).status_code
    now["d"] = WED
    client.get("/")
    assert move(to=TUE) == 200 and split(c)["Learn"] == (1, 5)         # forgotten: what a day has
    assert [t["title"] for t in dayplan.week(c, WED)["days"][1]["things"]] == ["Cloud security"]
    assert move(was=TUE) == 200 and split(c)["Learn"] == (0, 5)


def test_a_test_day(client, c, now):   # noqa: F811
    t = c.execute("SELECT * FROM tests").fetchone()
    now["d"] = day = date.fromisoformat(t["date"])
    slot(client, day, 1)
    page = client.get("/").text
    assert page.count('data-goal="1"') == 1 and "Cloud security: block test" in page and 'action="/tick"' in page
    client.post("/parts/2", data={"on": "1"})                          # the others aren't locked by it
    page = client.get("/run/1").text
    assert "Block test" in page and "Open the test" in page
    assert client.get("/run/1/session").url.path == f"/tests/{t['id']}"
    client.post(f"/tests/{t['id']}/submit", data={"a0": "x", "a1": "y"})
    assert split(c, day)["Learn"] == (1, 5) and "Look back" in card(client, "Learn")   # in a lesson's place


def test_changing_how_many(client, c):   # noqa: F811
    form = {"name": "Cloud security", "kind": "learning", "unit": "times", "days": ["mon", "tue", "wed", "thu", "fri"], "active": "1", "has_parts": "1",
            "part_id": ["1", "2", "3"], "part_name": ["Learn", "Python", "Project"]}
    save = lambda *times, **more: client.post("/goals/1", data=form | {"part_times": list(times)} | more)
    client.get("/")
    save("3", "5", "1")
    assert split(c) == {"Learn": (0, 3), "Python": (0, 5), "Project": (0, 1)} and core.week_amount(c, 1, MON) == 5
    client.get("/")
    assert "python" in has(c)
    assert save("3", "", "1").status_code == save("3", "0", "1").status_code == save("3", "1h", "1").status_code == 400
    save(part_id=[], part_name=[], weekly_amount="4")
    assert parts.of(c, 1) == [] and core.week_amount(c, 1, MON) == 4 and token(c)["minutes"] == 45


def test_a_light_week(client, c, now):   # noqa: F811
    c.execute("UPDATE block_weeks SET light = 1 WHERE week_start = ?", (MON.isoformat(),))
    assert split(c) == {"Learn": (0, 3), "Python": (0, 2), "Project": (0, 1)} and split(c, MON + timedelta(days=7))["Learn"] == (0, 5)


# --- a lesson --------------------------------------------------------------------------------------------------------


def test_a_lesson_ends_when_its_questions_are_covered(client, c, fake):   # noqa: F811
    fake.judged = {"huh": "wrong: No method.", "why": "other"}
    it = teach(client, c, stop=0)
    say = lambda t: client.post(f"/items/{it}/say", data={"text": t}).text.split("\x01")[1]
    told = lambda: fake.seen["messages"][-1]["content"]
    assert "Question 1.1.1?" in told()
    c.execute("UPDATE session_messages SET created_at = datetime('now', '-5 hours')")   # however long it takes
    assert say("why?") == "0/2" and "wasn't an answer" in told()
    assert say("huh") == "0/2" and "No method." in told() and "KEPT-BACK" not in str(fake.seen["messages"])
    assert "Carry on" in card(client, "Learn")
    assert say("huh") == "1/2" and "KEPT-BACK" in told() and "Question 1.1.2?" in told()   # missed twice: explained, and it goes on
    assert core.item(c, it)["state"] == "todo"
    assert say("the method") == "2/2" and "recap" in told()
    assert core.item(c, it)["state"] == "done" and split(c)["Learn"] == (1, 5)
    page = client.get(f"/items/{it}").text
    assert "Lesson done" in page and "Next: Python" in page and "KEPT-BACK" not in page
    assert client.post(f"/items/{it}/say", data={"text": "x"}).status_code == 409


def test_what_was_missed_opens_a_later_lesson(client, c, fake, now):   # noqa: F811
    fake.judged = {"huh": "wrong: no"}
    it = teach(client, c, stop=0)
    for t in ("huh", "huh", "ok"):
        client.post(f"/items/{it}/say", data={"text": t})
    fake.judged = {}
    c.execute("DELETE FROM weak_points")
    now["d"] = TUE
    it = teach(client, c, TUE, stop=0)
    w = tutor.work(core.item(c, it))
    assert w["topic"] == "Lesson 1.2" and [x["question"] for x in w["checks"]] == ["Question 1.1.1?", "Question 1.2.1?", "Question 1.2.2?"]
    teach(client, c, TUE)
    c.execute("DELETE FROM weak_points")
    now["d"] = WED
    assert [x["question"] for x in tutor.work(core.item(c, teach(client, c, WED, stop=0)))["checks"]] == ["Question 1.3.1?", "Question 1.3.2?"]   # right since


def test_leaving_halfway(client, c, now):   # noqa: F811
    it = teach(client, c, stop=1)
    now["d"] = TUE
    client.get("/")
    assert split(c)["Learn"] == (0, 5) and "Carry on" in card(client, "Learn")   # not counted for the time it took
    client.get("/run/1/session")
    assert item(c, TUE)["id"] == it and tutor.covered_so_far(tutor.work(item(c, TUE))) == (1, 2)
    teach(client, c, TUE)
    now["d"] = WED
    client.get("/run/1/session")
    assert item(c, WED)["id"] != it


def test_finishing_early(client, c):   # noqa: F811
    client.get("/run/1/session")
    it = item(c)["id"]
    done = f'action="/items/{it}/done"'
    assert done not in client.get("/run/1").text                       # nothing answered yet
    teach(client, c, stop=1)
    assert done in client.get("/run/1").text
    lesson = client.get(f"/items/{it}").text
    assert lesson.index('id="say"') < lesson.index('form="finish"')    # beside Send, always in view
    pace.add(c, f"item:{it}", 600)
    client.post(f"/items/{it}/done", data={"to": "/run/1"})
    assert item(c)["state"] == "done" and [x["question"] for x in tutor._missed(tutor._finished(c, 1))] == ["Question 1.1.2?"]
    assert c.execute("SELECT minutes FROM entries").fetchone()[0] is None   # says nothing of how long a whole one takes


def test_a_reply_that_breaks_off_checks_the_answer_once(client, c, fake, monkeypatch):   # noqa: F811
    from goals import llm
    fake.judged = {"huh": "wrong: no"}
    it, good = teach(client, c, stop=0), llm.stream

    def down(messages, max_tokens=1200):
        raise llm.Unavailable("gone")
        yield
    monkeypatch.setattr(llm, "stream", down)
    assert "gone" in client.post(f"/items/{it}/say", data={"text": "huh"}).text
    monkeypatch.setattr(llm, "stream", good)
    assert client.post(f"/items/{it}/say", data={"text": ""}).text.endswith("0/2")
    assert tutor.work(core.item(c, it))["checks"][0]["tries"] == 1


def test_a_lesson_is_there_on_arrival(client, c, fake, now, monkeypatch):   # noqa: F811
    warmed = []
    from goals import llm
    kept = lambda: json.loads(db.kv_get(c, "opening:1"))
    jobs.tick(c)                                                       # nobody has opened the app
    assert kept()["lesson"]["topic"] == "Lesson 1.1" and "Question 1.1.1?" in fake.seen["messages"][-1]["content"]
    assert "Start" in card(client, "Learn") and not c.execute("SELECT 1 FROM session_messages").fetchone()   # which doesn't begin it
    monkeypatch.setattr(llm, "prefill", warmed.append)
    c.execute("DELETE FROM kv WHERE key LIKE 'warm:%'")
    page = client.get("/run/1/session").text
    client.get("/run/1/session")
    assert "Was ist **der Dativ**?" in page and 'data-start="0"' in page and len(tutor.messages(c, item(c)["id"])) == 1
    assert [m["role"] for m in warmed[-1]] == ["system", "assistant", "user"] and len(warmed) == 1   # the first answer needn't wait either
    fake.seen.clear()
    jobs.tick(c)
    assert not fake.seen                                               # one's under way: no other yet
    now["d"] = TUE                                                     # opened, never answered: the same one, still there
    client.get("/")
    assert "Was ist" in client.get("/run/1/session").text and tutor.work(item(c, TUE))["topic"] == "Lesson 1.1" and not fake.seen
    teach(client, c, TUE)
    jobs.tick(c)
    assert kept()["lesson"]["topic"] == "Lesson 1.2" and f"{TUE}: " in fake.seen["messages"][0]["content"]   # written after its note
    c.execute("INSERT INTO weak_points (goal_id, text, last_seen) VALUES (1, 'trust policies', '2099-01-01')")   # what it would open with has changed
    fake.seen.clear()
    jobs.tick(c)
    assert "trust policies" in fake.seen["messages"][-1]["content"] and len(kept()["lesson"]["checks"]) == 3


def test_opened_before_its_first_message_is_written(client, c, monkeypatch):   # noqa: F811
    from goals import llm
    good = llm.stream

    def down(messages, max_tokens=1200):
        yield "Good — we'll"
        raise llm.Unavailable("stopped partway")
    monkeypatch.setattr(llm, "stream", down)
    page = client.get("/run/1/session").text
    it = item(c)["id"]
    assert 'data-start="1"' in page and jobs.error(c, "opening:1") and not db.kv_get(c, "opening:1")   # half a one isn't kept
    monkeypatch.setattr(llm, "stream", good)
    assert client.post(f"/items/{it}/say", data={"text": ""}).text.endswith("\x010/2")                 # written there and then
    c.execute("DELETE FROM session_messages")
    jobs.tick(c, retry=True)
    busy = iter([True, True])                                          # being written as they land: it's waited for, not written twice
    monkeypatch.setattr(jobs, "busy", lambda key: key == "opening:1" and next(busy, False))
    monkeypatch.setattr(llm, "stream", down)
    assert "Was ist" in client.post(f"/items/{it}/say", data={"text": ""}).text and len(tutor.messages(c, it)) == 1


def test_after_the_last_lesson_comes_review(client, c, now):   # noqa: F811
    for i in range(9):
        now["d"] = MON + timedelta(days=i)
        teach(client, c, now["d"])
    assert tutor.left(c, 1) == []
    now["d"] += timedelta(days=1)
    w = tutor.work(core.item(c, teach(client, c, now["d"], stop=0)))
    assert w["topic"] == "Review" and len(w["checks"]) == 5


def test_a_block_from_before_gets_its_lessons(client, c, fake):   # noqa: F811
    c.execute("UPDATE block_weeks SET lessons = ''")
    c.execute("INSERT INTO notes (goal_id, date, text) VALUES (1, '2026-12-10', 'Threats, taught.')")
    assert tutor.begin(c, dict(core.item(c, item(c)["id"])) if item(c) else {"work": "", "id": 0, "goal_id": 1}) == {}
    client.get("/")
    assert "An explicit deny wins." in fake.split and "Threats, taught." in fake.split
    assert [len(json.loads(w["lessons"])) for w in ladder.block_weeks(c, 1)] == [5, 5] and ladder.week_brief(c, 1, MON) == BRIEF
    assert "Lesson 1.1" in card(client, "Learn")


def test_without_lessons_there_is_still_a_tutor(client, c, fake, monkeypatch):   # noqa: F811
    from goals import claude

    def down(*a, **k):
        raise claude.Failed("usage limit")
    monkeypatch.setattr(claude, "run", down)
    c.execute("UPDATE block_weeks SET lessons = ''")
    it = teach(client, c, stop=1)
    assert "no list of questions" in fake.seen["messages"][0]["content"] and core.item(c, it)["state"] == "todo"
    client.post(f"/items/{it}/done")
    assert split(c)["Learn"] == (1, 5)


def test_the_brief_and_answers_reach_the_tutor_and_no_page(client, c, fake, now):   # noqa: F811
    client.get("/run/1/session")
    it = item(c)["id"]
    client.post(f"/items/{it}/say", data={"text": ""})
    system = fake.seen["messages"][0]["content"]
    assert "An explicit deny wins." in system and "SECRET-ANSWER" in system and tutor.BRIEF in system and "TEACH 1" in system
    for url in ("/", "/week", "/goals", "/goals/1", "/run/1", f"/items/{it}", "/tests/1", "/reminders.json", "/python/1"):
        page = client.get(url).text
        assert not any(x in page for x in ("SECRET-ANSWER", "explicit deny", "KEPT-BACK", "TEACH", "Question 1.")), url
    assert "IAM policy evaluation" in client.get("/goals/1").text


def test_claude_looks_things_up_for_the_next_block(client, c, fake):   # noqa: F811
    c.execute("UPDATE tests SET state = 'marked', marks = '[]', score = 1, passed = 1, summary = 'ok'")
    coach.next_block(c, 1, MON)
    prompt, schema, tools, _ = fake.calls[-1]
    assert schema is coach.NEXT and tools == "WebSearch,WebFetch" and "Python, 3 times: lessons and exercises in the app. Each about 20 min" in prompt
    assert "6 h 30 min a week" in prompt and "Lesson 1.1; Lesson 1.2" in prompt
    assert ladder.current_block(c, 1)["focus"] == "Word order" and ladder.week_brief(c, 1, MON + timedelta(days=14)) == ""


# --- how long things take --------------------------------------------------------------------------------------------


def test_the_time_is_only_predicted():
    assert pace.typical([], 45) == 45 and pace.typical([30], 45) == 45 and pace.typical([30, 25], 45) == 30
    assert pace.typical([20, 25, 30, 240, 26], 45) == 25 and pace.typical([1, 1, 30, 32, 31, 29], 45) == 30   # the odd ones left out


def test_it_learns_from_the_screen(client, c, now):   # noqa: F811
    client.get("/")
    active = lambda key, s: client.post("/active", data={"key": key, "seconds": s}).status_code
    for i in range(3):
        now["d"] = MON + timedelta(days=i)
        before = pace.on(c, now["d"], 1, "lesson")
        it = teach(client, c, now["d"], stop=1)
        assert active(f"item:{it}", 900) == active(f"item:{it}", 600) == 204
        teach(client, c, now["d"])
        active(f"item:{it}", 900)                                      # looking back isn't doing it
        assert pace.on(c, now["d"], 1, "lesson") == before             # the day keeps what it began with
    assert [r[0] for r in c.execute("SELECT minutes FROM entries")] == [25] * 3 and pace.minutes(c, 1, "lesson") == 25
    assert not c.execute("SELECT 1 FROM active").fetchone()
    active("item:999", 60), active("x", 60), active("item:1; DROP", 60)
    assert not c.execute("SELECT 1 FROM active").fetchone()


def test_minutes_become_what_was_done(tmp_path, monkeypatch):
    """A goal from before #215, measured in minutes."""
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    c = db.connect()
    c.executescript("""INSERT INTO goals (id, name, kind, unit, weekly_amount, default_days, position) VALUES (1, 'Cloud', 'learning', 'minutes', 390, 'mon,tue,wed,thu,fri', 1),
          (2, 'Music', 'target', 'minutes', 120, '', 2), (3, 'Later', 'learning', 'minutes', 0, '', 3);
        INSERT INTO parts (id, goal_id, name, minutes, app) VALUES (1, 1, 'Learn', 225, 1), (2, 1, 'Python', 60, 0), (3, 1, 'Project', 105, 0);
        INSERT INTO learning (goal_id, method) VALUES (1, 'Rules.
- **Python, 1 h:** elsewhere. Logged as minutes.
- **Python:** from memory.');
        INSERT INTO week_goals VALUES ('2026-12-14', 1, 390, ''), ('2026-12-14', 2, 120, '');
        INSERT INTO entries (goal_id, date, amount, source, part_id) VALUES (1, '2026-12-14', 38, 'session', NULL), (1, '2026-12-14', 20, 'manual', 2), (2, '2026-12-14', 60, 'manual', NULL);""")
    c.close()
    c = db.connect()
    assert split(c) == {"Learn": (1, 5), "Python": (1, 3), "Project": (0, 2)}
    assert [tuple(r) for r in c.execute("SELECT amount, task, minutes FROM entries")] == [(1, "lesson", 38), (1, "python", None), (60, "", None)]
    assert [tuple(r) for r in c.execute("SELECT unit, weekly_amount FROM goals")] == [("times", 5), ("minutes", 120), ("times", 0)]
    assert [r[0] for r in c.execute("SELECT amount FROM week_goals")] == [5, 120]
    L = ladder.learning(c, 1)
    assert L["weekly_minutes"] == 390 and "- **Python, 3 a week:** lessons and exercises in the app." in L["method"] and "- **Python:** from memory." in L["method"]


def test_data_from_before_still_opens(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    old = sqlite3.connect(tmp_path / "goals.db")
    old.executescript("""CREATE TABLE entries (id INTEGER PRIMARY KEY, goal_id INTEGER, date TEXT, amount INTEGER, source TEXT DEFAULT 'manual', item_id INTEGER, note TEXT DEFAULT '', created_at TEXT);
        CREATE TABLE block_weeks (block_id INTEGER, week_start TEXT, learning_goal TEXT, PRIMARY KEY (block_id, week_start));
        INSERT INTO entries (goal_id, date, amount) VALUES (1, '2026-12-14', 30); INSERT INTO block_weeks VALUES (1, '2026-12-14', 'Cases');""")
    old.close()
    c = db.connect()
    assert c.execute("SELECT part_id FROM entries").fetchone()[0] is None and ladder.block_weeks(c, 1)[0]["brief"] == ""
