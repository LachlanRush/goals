"""A learning goal's parts: one thing on Today, done in any order. And each week's brief, for the tutor only."""
import re
import sqlite3
from datetime import timedelta

import pytest

from goals import coach, core, dayplan, db, ladder, parts, tutor
from goals import days as D
from test_web import MON, PLAN, client, fake, now, q, slot  # noqa: F401

TUE, FRI = MON + timedelta(days=1), MON + timedelta(days=4)
SPLIT = [{"name": "Learn", "minutes": 225, "in_app": True}, {"name": "Python", "minutes": 60, "in_app": False},
         {"name": "Project", "minutes": 105, "in_app": False}]
BRIEF = "## Key facts\nAn explicit deny wins.\n\n## Exercises\n1. Who can read it? Answer: SECRET-ANSWER"
CLOUD = PLAN | {"weekly_minutes": 390, "parts": SPLIT, "first_block": PLAN["first_block"] | {
    "weeks": [{"learning_goal": "IAM policy evaluation", "brief": BRIEF}, {"learning_goal": "CPS 234", "brief": ""}]}}


@pytest.fixture
def c(client):   # noqa: F811
    """Cloud security: 6 h 30 a week over five days, in three parts."""
    c = db.connect()
    gid = core.add_goal(c, name="Cloud security", kind="learning", unit="minutes", weekly_amount=0)
    ladder.ensure(c, gid)
    ladder.save_plan(c, gid, CLOUD, MON)
    ladder.approve(c, gid, MON)
    return c


def split(c, d=MON):
    return {p["name"]: (p["done"], p["minutes"]) for p in parts.week(c, core.goal(c, 1), D.week_start(d))}


def order(client):   # noqa: F811
    return re.findall(r"<h2>(\w+)</h2>", client.get("/run/1").text)


def token(c, d=MON):
    (t,) = [t for t in dayplan.view(c, d, d)["tray"] + dayplan.view(c, d, d)["blocks"] if t["goal_id"] == 1]
    return t


def week_on(c, today):
    w = dayplan.week(c, today)
    return [d["date"].day for d in w["days"] if d["things"]], sum(t["times"] for t in w["loose"])


def item(c, d=MON):
    return c.execute("SELECT * FROM items WHERE date = ? AND state IN ('todo', 'done') ORDER BY id DESC", (d.isoformat(),)).fetchone()


def sent(page, part):
    """What a part's one button sends, and what it's called."""
    form = page.split(f'action="/parts/{part}"')[1].split("</form>")[0]
    return re.search(r'name="amount" value="(\d+)"', form)[1], re.search(r"<button[^>]*>([^<]+)<", form)[1]


def test_done_without_a_time(client, c, fake):   # noqa: F811
    page = client.get("/run/1").text
    assert sent(page, 2) == ("60", "Done") and 'type="hidden" name="amount"' in page and "Minutes" not in page
    page = client.post("/parts/2", data={"amount": "60"}).text         # its week is less than the day's share
    assert "✓ Done today" in page and sent(page, 2) == ("0", "Undo") and sent(page, 3) == ("20", "Done")
    page = client.post("/parts/2", data={"amount": "0"}).text
    assert sent(page, 2) == ("60", "Done") and split(c)["Python"] == (0, 60)


def test_finishing_the_lesson_from_its_card(client, c, fake):   # noqa: F811
    client.get("/run/1/session")
    it = item(c)["id"]
    done = f'action="/items/{it}/done"'
    assert done not in client.get("/run/1").text                       # nothing answered yet
    client.post(f"/items/{it}/say", data={"text": "My gym"})
    assert done in client.get("/run/1").text
    lesson = client.get(f"/items/{it}").text
    assert lesson.index('id="say"') < lesson.index('form="finish"')    # beside Send, always in view
    page = client.post(f"/items/{it}/done", data={"to": "/run/1"}).text
    assert "✓ Done today" in page and "Look back" in page and done not in page and item(c)["state"] == "done"


def test_any_order_each_to_its_own_part(client, c, fake):   # noqa: F811
    page = client.get("/").text
    assert page.count('data-goal="1"') == 1 and "Python" not in page and 'href="/run/1">Open<' in page
    assert token(c)["minutes"] == 80 and week_on(c, MON) == ([14, 15, 16, 17, 18], 0)
    assert order(client) == ["Learn", "Python", "Project"]

    page = client.post("/parts/3", data={"amount": "20"}).text         # the last one first
    assert " min of " not in page and " h of " not in page               # no times on it (what's logged: below)
    client.post("/parts/2", data={"amount": "15"})
    assert split(c) == {"Learn": (0, 225), "Python": (15, 60), "Project": (20, 105)}
    assert order(client) == ["Learn", "Project", "Python"]             # furthest behind first
    assert (token(c)["done"], token(c)["begun"], token(c)["minutes"]) == (False, True, 45)

    # the app's own: a session, as long as its part of the day, that counts for it
    r = client.get("/run/1/session")
    assert r.url.path == f"/items/{item(c)['id']}" and "about 45 min" not in r.text
    assert "← Cloud security" in r.text
    client.post(f"/items/{item(c)['id']}/done", data={"amount": "45"})
    assert split(c) == {"Learn": (45, 225), "Python": (15, 60), "Project": (20, 105)} and core.progress(c, 1, MON) == 80
    assert token(c)["done"] and token(c)["fixed"] and "Look back" in client.get("/run/1").text   # nothing of it only ticked
    assert week_on(c, MON) == ([14, 15, 16, 17, 18], 0)

    client.post("/parts/2", data={"amount": "35"})                     # changed, not added; and still open once the day is done
    client.post("/parts/2", data={"amount": "35"})
    assert split(c)["Python"] == (35, 60)
    client.post("/parts/2", data={"amount": "0"})
    assert split(c)["Python"] == (0, 60) and not token(c)["done"]
    assert client.post("/parts/1", data={"amount": "5"}).status_code == client.post("/parts/9", data={"amount": "5"}).status_code == 404
    assert client.post("/parts/2", data={"amount": "-5"}).status_code == client.post("/parts/2", data={"amount": "x"}).status_code == 400


def test_ticking_and_unticking(client, c, now):   # noqa: F811
    tick = lambda **on: client.post("/tick", data={"goal_id": 1} | on)
    client.get("/")
    client.post("/parts/3", data={"amount": "30"})
    tick(on="1"), tick(on="1")
    assert split(c) == {"Learn": (50, 225), "Python": (0, 60), "Project": (30, 105)}
    assert token(c)["done"] and not token(c)["fixed"]
    tick()
    assert split(c) == {"Learn": (0, 225), "Python": (0, 60), "Project": (30, 105)} and not token(c)["done"]
    tick(on="1")
    now["d"] = TUE
    client.get("/")
    assert not token(c, TUE)["done"]
    tick(on="1")                                                       # Python has had nothing yet
    assert split(c)["Python"] == (80, 60)
    client.post("/parts/3", data={"amount": "90"})
    tick()
    assert split(c)["Python"] == (0, 60) and token(c, TUE)["done"] and token(c, TUE)["fixed"]   # what was really done stays


def test_a_day_on_the_week_page(client, c, now):   # noqa: F811
    move = lambda was="", to="": client.post("/week", data={"goal_id": 1, "was": str(was), "to": str(to)}).status_code
    client.get("/")
    client.post("/parts/2", data={"amount": "75"})                     # 5 min short: today still has it, and so do the others
    assert week_on(c, MON) == ([14, 15, 16, 17, 18], 0)
    now["d"] = TUE + timedelta(days=1)
    client.get("/")
    move(to=TUE)                                                       # forgotten: the day's share, to what's furthest behind
    assert split(c) == {"Learn": (80, 225), "Python": (75, 60), "Project": (0, 105)}
    move(to=MON)                                                       # what was missing
    assert split(c)["Project"] == (5, 105)
    assert move(was=MON) == 200 and split(c) == {"Learn": (80, 225), "Python": (75, 60), "Project": (0, 105)}
    assert move(was=MON) == 400                                        # that was done, not only dragged there


def test_the_last_day_is_what_the_week_has_left(client, c, now):   # noqa: F811
    for i in range(4):
        now["d"] = MON + timedelta(days=i)
        client.post("/tick", data={"goal_id": 1, "on": "1"})
    now["d"] = FRI
    client.get("/")
    assert core.progress(c, 1, MON) == 320 and token(c, FRI)["minutes"] == 70
    slot(client, FRI, 1)
    client.get("/run/1/session")
    it = item(c, FRI)["id"]
    c.execute("INSERT INTO session_messages (item_id, role, text) VALUES (?, 'user', 'x')", (it,))
    client.post("/parts/2", data={"amount": "70"})                     # the week is met with a session going on
    assert core.met(c, 1, MON) and token(c, FRI)["done"]
    client.post(f"/items/{it}/done", data={"amount": "30"})
    assert core.progress(c, 1, MON) == 420


def test_a_test_day(client, c, fake, now):   # noqa: F811
    t = c.execute("SELECT * FROM tests").fetchone()
    now["d"] = day = D.today().fromisoformat(t["date"])
    slot(client, day, 1)
    page = client.get("/").text
    assert page.count('data-goal="1"') == 1 and "Cloud security: block test" in page and 'action="/tick"' in page
    assert token(c, day)["minutes"] == 80 and 'data-goal="1"' in client.get("/week").text
    client.post("/parts/2", data={"amount": "20"})                     # the others aren't locked by it
    page = client.get("/run/1").text
    assert "Block test" in page and "Open the test" in page
    assert client.get("/run/1/session").url.path == f"/tests/{t['id']}"
    client.post("/tick", data={"goal_id": 1, "on": "1"})
    assert token(c, day)["done"] and client.get("/run/1/session").url.path == f"/tests/{t['id']}"   # ticked, but not taken
    client.post("/tick", data={"goal_id": 1})
    client.post(f"/tests/{t['id']}/submit", data={"a0": "x", "a1": "y"})
    assert split(c, day) == {"Learn": (20, 225), "Python": (20, 60), "Project": (0, 105)}
    assert token(c, day)["title"] == "Cloud security" and not token(c, day)["done"] and "Look back" in client.get("/run/1").text


def test_a_lighter_week_and_back(client, c, now):   # noqa: F811
    form = {"name": "Cloud security", "kind": "learning", "unit": "minutes", "days": ["mon", "tue", "wed", "thu", "fri"], "active": "1",
            "has_parts": "1", "part_id": ["1", "2", "3"], "part_name": ["Learn", "Python", "Project"]}
    save = lambda amount, *mins, **more: client.post("/goals/1", data=form | {"weekly_amount": amount, "part_minutes": list(mins)} | more)
    mins = lambda: [n for _, n in split(c, now["d"]).values()]
    assert 'value="3h45"' in client.get("/goals/1").text
    save("3h10", "3h45", "1h", "1h45")
    assert mins() == [110, 30, 50] and token(c)["minutes"] == 40       # 190
    save("3h10", "1h50", "30", "50", part_name=["Learn", "Problems", "Project"])   # only a name
    now["d"] = MON + timedelta(days=14)
    client.get("/")
    save("6h30", "1h50", "30", "50")
    assert mins() == [225, 60, 105] and core.week_amount(c, 1, now["d"]) == 390
    assert [n for _, n in split(c, MON).values()] == [110, 30, 50]     # the light week stays as it was
    save("6h30", "4h", "1h", "1h45")                                   # a part changed: the week follows
    assert mins() == [240, 60, 105] and core.goal(c, 1)["weekly_amount"] == 405
    assert save("6h45", "4h", "", "1h45").status_code == save("6h45", "4h", "0", "1h45").status_code == 400

    client.post("/parts/2", data={"amount": "25"})
    save("6h45", "4h", "1h45", part_id=["1", "3"], part_name=["Learn", "Project"])   # one removed: what was logged still counts
    assert split(c, now["d"]) == {"Learn": (0, 240), "Project": (0, 105)} and core.progress(c, 1, now["d"]) == 25
    save("5h", part_id=[], part_name=[])
    assert parts.of(c, 1) == [] and tutor.minutes_for(c, {"goal_id": 1}, now["d"]) == 60
    save("5h", "4h", "1h", part_id=["", ""], part_name=["Learn", "Lab"])
    assert split(c, now["d"]) == {"Learn": (0, 240), "Lab": (0, 60)}   # not the removed one's minutes


@pytest.mark.parametrize("amount", [390, 195, 190, 200, 7, 0, 1000])
def test_scaling_adds_up(c, amount):
    assert sum(parts.scaled(parts.of(c, 1), amount)) == amount


def test_the_brief_reaches_the_tutor_and_no_page(client, c, fake, now):   # noqa: F811
    client.get("/run/1/session")
    it = item(c)["id"]
    client.post(f"/items/{it}/say", data={"text": ""})
    system = fake.seen["messages"][0]["content"]
    assert "An explicit deny wins." in system and "SECRET-ANSWER" in system and tutor.BRIEF in system
    for url in ("/", "/week", "/goals", "/goals/1", "/run/1", f"/items/{it}", "/tests/1", "/reminders.json"):
        page = client.get(url).text
        assert "SECRET-ANSWER" not in page and "explicit deny" not in page, url
    assert "IAM policy evaluation" in client.get("/goals/1").text
    now["d"] = MON + timedelta(days=7)                                 # a week without one
    client.get("/run/1/session")
    system = tutor.session_prompt(c, item(c, now["d"]), now["d"])[0]["content"]
    assert "CPS 234" in system and "<brief>" not in system and "SECRET-ANSWER" not in system


def test_claude_looks_things_up_for_the_next_block(client, c, fake):   # noqa: F811
    c.execute("UPDATE tests SET state = 'marked', marks = '[]', score = 1, passed = 1, summary = 'ok'")
    coach.next_block(c, 1, MON)
    prompt, schema, tools, _ = fake.calls[-1]
    assert schema is coach.NEXT and tools == "WebSearch,WebFetch" and "Python: 1 h, outside the app" in prompt
    assert ladder.current_block(c, 1)["focus"] == "Word order" and ladder.week_brief(c, 1, MON + timedelta(days=14)) == ""


def test_data_from_before_still_opens(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    old = sqlite3.connect(tmp_path / "goals.db")
    old.executescript("""CREATE TABLE entries (id INTEGER PRIMARY KEY, goal_id INTEGER, date TEXT, amount INTEGER, source TEXT DEFAULT 'manual', item_id INTEGER, note TEXT DEFAULT '', created_at TEXT);
        CREATE TABLE block_weeks (block_id INTEGER, week_start TEXT, learning_goal TEXT, PRIMARY KEY (block_id, week_start));
        INSERT INTO entries (goal_id, date, amount) VALUES (1, '2026-12-14', 30); INSERT INTO block_weeks VALUES (1, '2026-12-14', 'Cases');""")
    old.close()
    c = db.connect()
    assert c.execute("SELECT part_id FROM entries").fetchone()[0] is None and ladder.block_weeks(c, 1)[0]["brief"] == ""
