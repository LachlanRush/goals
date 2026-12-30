import json
import re
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from goals import claude, coach, core, dayplan, db, jobs, ladder, llm, python, tutor
from goals import days as D
from goals.web import create_app

MON = date(2026, 12, 14)
ALL = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


@pytest.fixture
def now(monkeypatch):
    """The app's today, movable."""
    box = {"d": MON}
    monkeypatch.setattr(D, "today", lambda now=None: box["d"])
    return box


def slot(client, day, goal, do="place", task="", start=600):
    return client.post("/slots", data={"day": day.isoformat(), "goal_id": goal, "task": task, "do": do, "start": start})


@pytest.fixture
def client(tmp_path, monkeypatch, now):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    monkeypatch.setattr(jobs, "SYNC", True)
    monkeypatch.setattr(llm, "prefill", lambda messages: None)

    def out(*a, **k):
        raise claude.Failed("No Claude in this test")
    monkeypatch.setattr(claude, "run", out)
    return TestClient(create_app())


def q(skill, n=1):
    return {"prompt": f"Translate *{skill}*", "answer": "ok", "rubric": "1 if right", "points": n, "skill": skill}


PLAN = {"reply": "Here's the plan.", "aim": "B1 German", "deadline": "2027-12-01", "proof": "Goethe B1 exam",
        "start_level": "A2-ish", "method": "- **Grammar**: retrieval\n- Reading outside the app",
        "weekly_minutes": 300, "lessons": 5, "parts": [], "days": ["mon", "tue", "wed", "thu", "fri"],
        "skills": [{"name": "Cases", "gap": "dative", "confusable": "cases"},
                   {"name": "Word order", "gap": "", "confusable": None}],
        "stages": [{"title": "Solid A2", "covers": "cases, word order", "end_date": "2027-03-01",
                    "checkpoint": "A2 writing"},
                   {"title": "B1", "covers": "subjunctive", "end_date": "2027-12-01", "checkpoint": "mock B1"}],
        "first_block": {"focus": "Cases", "weeks": ["Dative after prepositions", "Accusative vs dative"],
                        "test": {"stage_test": False, "questions": [q("cases"), q("cases", 2)]}}}


def lessons(week, n=5):
    return [{"topic": f"Lesson {week}.{i}", "teach": f"TEACH {i}", "checks": [
        {"question": f"Question {week}.{i}.{q}?", "answer": "KEPT-BACK"} for q in (1, 2)]} for i in range(1, n + 1)]


def exercise(name, say=""):
    return {"prompt": f"Write `{name}(x)`, which gives back x.", "starter": f"def {name}(x):\n", "tests": [{"call": f"{name}(1)", "expected": "1"}] * 3,
            "hints": ["HINT-ONE", "HINT-TWO"], "answer": f"def {name}(x):\n    return x  # KEPT-BACK", "say": say}


PYTHON = {"topic": "Lists", "explain": "A **list**.", "example": "print([1])", "exercises": [exercise("one"), exercise("two"), exercise("three", "How fast is it?")]}


class FakeClaude:
    def __init__(self):
        self.calls, self.judged, self.python = [], {}, PYTHON   # what each answer is, by a word in it: 'wrong: why' or 'other'; else right

    def __call__(self, prompt, *, system, schema, tools="", resume=None, timeout=900, model=""):
        if schema is tutor.JUDGE:
            said = next((v for k, v in self.judged.items() if k in prompt.split("The learner said:")[1]), "right")
            return {"result": said.split(":")[0], "missing": said.partition(": ")[2]}, "sid-3"
        if schema is python.LESSON:
            self.lesson = prompt
            return json.loads(json.dumps(self.python)), "sid-4"
        if schema is coach.SPLIT:
            self.split = prompt
            return {"weeks": [{"week_start": w, "light": False, "lessons": lessons(n)} for n, w in
                              enumerate(re.findall(r'<week start="(.+?)">', prompt), 1)]}, "sid-5"
        if schema is python.COMMENT:
            return {"reply": "Once through, so **linear**."}, "sid-6"
        self.calls.append((prompt, schema, tools, resume))
        if schema is coach.CHAT:
            return {"reply": "What's your level?" if len(self.calls) == 1 else "Thanks.",
                    "ready": prompt.endswith("ready")}, "sid-1"
        if schema is coach.TEST:
            return {"minutes": 30, "questions": [q("cases"), q("word order")]}, "sid-1"
        if schema is coach.MARK:
            return {"marks": [{"score": 1, "feedback": "Right.", "weak_point": None},
                              {"score": 0, "feedback": "Verb second.", "weak_point": "verb second"}],
                    "summary": "Cases fine, word order not."}, "sid-1"
        if schema is coach.PLAN:
            return PLAN, "sid-1"
        if schema is coach.NEXT:
            return {"note": "Passed. On to word order.", "retake": False, "stage_dates": [],
                    "block": {"focus": "Word order", "weeks": ["Verb second", "Subclauses"],
                              "test": {"stage_test": True, "questions": [q("word order")]}}}, "sid-2"
        raise AssertionError(schema)


@pytest.fixture
def fake(monkeypatch):
    f = FakeClaude()
    monkeypatch.setattr(claude, "run", f)
    seen = {}

    def stream(messages, max_tokens=1200):
        seen["messages"] = messages
        yield "Hallo! "
        yield "Was ist **der Dativ**?"

    def json_answer(messages, schema, think=True, max_tokens=6000):
        if schema is tutor.REVIEW_SCHEMA:
            return {"summary": "Dative practice; good.", "missed": [1], "right": [1], "new": ["dative after mit"]}
        if schema is tutor.MARK_SCHEMA:
            return {"marks": [{"score": 1, "feedback": "Right.", "weak_point": None},
                              {"score": 2, "feedback": "Right.", "weak_point": None}], "summary": "All right."}
        raise AssertionError(schema)

    monkeypatch.setattr(llm, "stream", stream)
    monkeypatch.setattr(llm, "json_answer", json_answer)
    f.seen = seen
    return f


def test_targets_and_week(client):
    assert "No goals yet" in client.get("/").text
    r = client.post("/goals", data={"name": "Gym", "kind": "target", "unit": "times", "weekly_amount": "3",
                                    "days": ALL})
    assert r.status_code == 200 and "Gym" in r.text
    page = client.get("/").text
    assert "Gym" in page and "Tomorrow" not in page
    assert 'class="block"' in slot(client, MON, 1).text
    c = db.connect()
    item = c.execute("SELECT id FROM items WHERE goal_id = 1 AND date = ?", (MON.isoformat(),)).fetchone()[0]
    assert "block done" in client.post(f"/items/{item}/done", data={}).text
    assert "<h2>1 of 3</h2>" in client.get("/goals/1").text


def test_goal_page_shows_its_week(client):
    client.post("/goals", data={"name": "Gym", "kind": "target", "unit": "times", "weekly_amount": "3"})
    client.get("/")
    core.log_extra(db.connect(), 1, 2, MON, "Legs")
    page = client.get("/goals/1").text
    assert "<h2>2 of 3</h2>" in page and "Legs" in page
    page = client.post("/entries/1/delete", data={"to": "/goals/1"}).text
    assert "<h2>0 of 3</h2>" in page
    client.post("/goals/1", data={"name": "Gym", "kind": "target", "unit": "times", "weekly_amount": "3"})   # paused
    assert client.get("/goals/1").status_code == 200


def test_planning_something_else_today(client, now):
    client.post("/goals", data={"name": "Gym", "kind": "target", "unit": "times", "weekly_amount": "1"})
    c = db.connect()
    chips = lambda: re.findall(r'class="chip( done)?" data-goal="(\d+)"', client.get("/").text)
    tick = lambda gid, **on: client.post("/tick", data={"goal_id": gid} | on)
    page = client.post("/add", data={"name": " Fix the  bike ", "time": "1 hour 15 mins"}).text
    assert "Fix the bike" in page and "1h15" in page and 'href="/run/' not in page
    assert chips() == [("", "1"), ("", "2")] and not c.execute("SELECT 1 FROM entries").fetchall()   # still to do
    assert "Fix the bike" not in client.get("/goals").text                   # not tracked
    assert "Fix the bike" in client.get("/week").text
    assert client.post("/add", data={"name": "x", "time": "soon"}).status_code == 400
    assert client.post("/add", data={"name": " ", "time": "5"}).status_code == 400
    tick(2, on="1")
    assert chips() == [("", "1"), (" done", "2")] and core.progress(c, 2, MON) == 75
    tick(2)
    assert chips() == [("", "1"), ("", "2")]

    # a tracked goal's own name: that goal, even if it was meant for a later day
    client.post("/week", data={"goal_id": 1, "was": "", "to": str(MON + timedelta(days=2))})
    assert chips() == [("", "2")]
    client.post("/add", data={"name": "gym", "time": "45"})
    assert chips() == [("", "1"), ("", "2")] and len(core.goals(c, active_only=False)) == 1
    tick(1, on="1")
    assert core.progress(c, 1, MON) == 1


def test_one_off_logged_before_they_were_planned(client):
    c = db.connect()   # as Today's + left them at first: done, with no amount; unticked, it's still to do
    gid = core.add_goal(c, name="Bike", kind="once", unit="minutes", weekly_amount=0, session_minutes=20)
    c.execute("INSERT INTO items (date, goal_id, title) VALUES (?, ?, 'Bike')", (MON.isoformat(), gid))
    core.complete(c, 1, MON, 20)
    client.post("/tick", data={"goal_id": gid})
    t, = dayplan.view(c, MON, MON)["tray"]
    assert (t["title"], t["minutes"], t["done"]) == ("Bike", 20, False)


def test_learning_goal_from_setup_to_second_block(client, fake, now):
    # added: set up with Claude first, off the list until approved
    r = client.post("/goals", data={"name": "German", "kind": "learning"})
    settings = 'name="has_parts"'
    assert "Set it up with Claude" in r.text and settings not in r.text       # the plan would replace them
    c = db.connect()
    assert core.goal(c, 1)["active"] == 0

    r = client.post("/goals/1/chat", data={"text": "B1 by next December"})
    assert "What&#39;s your level?" in r.text and "Take the diagnostic" not in r.text
    r = client.post("/goals/1/chat", data={"text": "A2, 5 hours a week. ready"})
    assert "Take the diagnostic" in r.text and "2 questions" in r.text
    assert fake.calls[1][3] == "sid-1"                         # the same Claude session, resumed
    assert fake.calls[0][2] == "WebSearch,WebFetch"

    diag = ladder.tests(c, 1)[0]["id"]
    assert "Closed book" in client.get(f"/tests/{diag}").text
    page = client.post(f"/tests/{diag}/start").text
    assert 'name="a0"' in page and "Hand it in" in page
    assert re.findall(r'<div class="q" (hidden)?>', page) == ["", "hidden"] and "2 of 2" in page   # one at a time
    r = client.post(f"/tests/{diag}/submit", data={"a0": "dem Mann", "a1": "weil ich bin"})
    assert "50%" in r.text and "See your plan" in r.text and "Verb second." in r.text
    assert re.findall(r"Question \d|Your answer|Feedback|Correction", r.text.split("</main>")[0]) == [
        "Question 1", "Your answer", "Feedback", "Question 2", "Your answer", "Correction"]
    assert [w["text"] for w in core.weak_points(c, 1)] == ["verb second"]

    page = client.get("/goals/1").text
    assert "Approve the plan" in page and "Solid A2" in page and "Dative after prepositions" in page
    assert settings not in page
    assert ladder.learning(c, 1)["state"] == "review"
    assert settings in client.post("/goals/1/approve").text
    g = core.goal(c, 1)
    assert g["active"] == 1 and (g["unit"], g["weekly_amount"]) == ("times", 5) and g["default_days"] == "mon,tue,wed,thu,fri"

    # placed on the day: German, with this week's learning goal
    assert core.week_amount(c, 1, MON) == 5
    assert 'href="/run/1"' in slot(client, MON, 1).text

    # a session: the tutor starts, the learner answers, the reply streams back
    item = c.execute("SELECT id FROM items WHERE date = ?", (MON.isoformat(),)).fetchone()[0]
    page = client.get(f"/items/{item}").text
    assert 'data-start="1"' in page
    assert client.post(f"/items/{item}/say", data={"text": ""}).text == "Hallo! Was ist **der Dativ**?\x010/2"
    assert "This lesson: Lesson 1.1" in fake.seen["messages"][0]["content"] and "Question 1.1.1?" in fake.seen["messages"][-1]["content"]
    assert client.post(f"/items/{item}/say", data={"text": ""}).status_code == 400    # already started
    client.post(f"/items/{item}/say", data={"text": "dem Mann"})
    assert "That's right. Then the next question" in fake.seen["messages"][-1]["content"]
    assert [m["role"] for m in tutor.messages(c, item)] == ["assistant", "user", "assistant"]
    page = client.post(f"/items/{item}/done", data={"to": f"/items/{item}"}).text
    assert "Dative practice; good." in page                    # noted after the session
    assert {w["text"]: (w["hits"], w["streak"]) for w in core.weak_points(c, 1)} == {
        "verb second": (2, 0), "dative after mit": (1, 0)}   # missed again (and not also counted right), and new
    assert client.post(f"/items/{item}/say", data={"text": "x"}).status_code == 409

    # the block test: on Today on its day, in place of the session
    t = c.execute("SELECT * FROM tests WHERE kind = 'block'").fetchone()
    assert t["date"] == "2026-12-25"
    now["d"] = date(2026, 12, 25)
    today = client.get("/").text
    assert "German: block test" in today and str(client.get("/run/1").url).endswith(f"/tests/{t['id']}")
    client.post(f"/tests/{t['id']}/start")
    r = client.post(f"/tests/{t['id']}/submit", data={"a0": "x", "a1": "y"})
    assert "100%" in r.text and "Passed" in r.text and "On to word order." in r.text
    assert "checked disabled" in client.get("/").text        # the test counted as the day's session

    # the next block, planned by Claude and applied
    b = ladder.current_block(c, 1)
    assert b["focus"] == "Word order" and b["start_date"] == "2026-12-28"
    assert c.execute("SELECT kind FROM tests WHERE block_id = ?", (b["id"],)).fetchone()[0] == "stage"
    assert "Verb second" in client.get("/goals/1").text


def test_failed_job_shows_and_retries(client, fake, monkeypatch):
    client.post("/goals", data={"name": "German", "kind": "learning"})

    def down(*a, **k):
        raise claude.Failed("usage limit")

    monkeypatch.setattr(claude, "run", down)
    page = client.post("/goals/1/chat", data={"text": "hi"}).text
    assert "That didn't work: usage limit" in page and "Try again" in page
    assert "usage limit" in client.get("/goals/1").text       # not retried by itself
    monkeypatch.setattr(claude, "run", fake)
    page = client.post("/jobs/retry", data={"key": "goal:1", "to": "/goals/1"}).text
    assert "What&#39;s your level?" in page and "usage limit" not in page


def test_session_reply_failure(client, fake, monkeypatch):
    c = db.connect()
    gid = core.add_goal(c, name="German", kind="learning", unit="times", weekly_amount=5, default_days="mon")
    slot(client, MON, gid)
    item = c.execute("SELECT id FROM items").fetchone()[0]

    def down(messages, max_tokens=1200):
        raise llm.Unavailable("not answering")
        yield

    monkeypatch.setattr(llm, "stream", down)
    assert client.post(f"/items/{item}/say", data={"text": "hallo"}).text == "\x00not answering"
    assert 'data-start="1"' in client.get(f"/items/{item}").text   # answered again on reload


def lesson(client, first=5):
    """A learning goal in use, with its session on today: (connection, goal, item)."""
    c = db.connect()
    gid = core.add_goal(c, name="Cloud security", kind="learning", unit="times", weekly_amount=first, default_days="mon", session_minutes=30)
    slot(client, MON, gid)
    c.execute("INSERT OR REPLACE INTO learning (goal_id, state, approved_at) VALUES (?, 'active', datetime('now'))", (gid,))
    return c, gid, c.execute("SELECT id FROM items").fetchone()[0]


def test_a_reply_that_breaks_off_is_not_kept(client, fake, monkeypatch):
    c, _, item = lesson(client)

    def dies(messages, max_tokens=1200):
        yield "Let's start with"
        raise llm.Unavailable("The local model stopped partway")

    monkeypatch.setattr(llm, "stream", dies)
    assert client.post(f"/items/{item}/say", data={"text": ""}).text == "Let's start with\x00The local model stopped partway"
    assert not tutor.messages(c, item) and 'data-start="1"' in client.get(f"/items/{item}").text


@pytest.mark.parametrize("end, whole", [('data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n', True), ("", False)])
def test_stream_knows_a_whole_reply(monkeypatch, end, whole):
    import io
    monkeypatch.setattr(llm, "_post", lambda body, timeout: io.BytesIO(
        ('data: {"choices":[{"delta":{"content":"Good"},"finish_reason":null}]}\n\n' + end).encode()))
    got = []
    try:
        for p in llm.stream([]):
            got.append(p)
        assert whole
    except llm.Unavailable:
        assert not whole
    assert got == ["Good"]


def test_no_times_on_a_lesson(client, fake):
    c, gid, item = lesson(client)
    client.post(f"/items/{item}/say", data={"text": ""})
    page = client.get(f"/items/{item}").text
    assert " min" not in page and "Weak points" not in page and "Minutes" not in page
    client.post(f"/items/{item}/done")
    assert core.item(c, item)["state"] == "todo"             # nothing answered: nothing to finish
    client.post(f"/items/{item}/say", data={"text": "a"})
    client.post(f"/items/{item}/done")
    assert core.item(c, item)["state"] == "done" and core.progress(c, gid, MON) == 1


def test_the_tutor_teaches_before_it_asks(client, fake):
    c, gid, item = lesson(client)
    c.execute("INSERT INTO weak_points (goal_id, text, last_seen) VALUES (?, 'TCP and TLS', datetime('now', '-1 day'))", (gid,))   # the diagnostic's
    c.execute("INSERT INTO notes (goal_id, item_id, date, text) VALUES (?, ?, '2026-12-01', 'Hashing, taught.')", (gid, item))
    said = tutor.session_prompt(c, core.item(c, item), MON)[0]["content"]
    assert "TCP and TLS" not in said and "2026-12-01: Hashing, taught." in said
    c.execute("UPDATE weak_points SET last_seen = datetime('now', '+1 minute')")   # it has come up in a session since
    assert tutor.due_reviews(c, gid) == ["TCP and TLS"]
