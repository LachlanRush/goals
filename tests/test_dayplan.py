"""The day plan: placing goals from 8 to 8, and the reminders made from it."""
from datetime import datetime, timedelta

import pytest

from goals import core, dayplan, db
from goals import days as D
from test_web import MON, client, now, slot  # noqa: F401

TUE = MON + timedelta(days=1)


@pytest.fixture
def c(client):   # noqa: F811
    return db.connect()


def goal(c, name="Gym", mins=60, unit="times", n=3, days=""):
    return core.add_goal(c, name=name, kind="target", unit=unit, weekly_amount=n, default_days=days, session_minutes=mins)


def at(c, d=MON, today=MON):
    return [(b["title"], b["start"], b["end"]) for b in dayplan.blocks(c, d, today)]


def put(c, gid, start, d=MON):
    dayplan.place(c, d, gid, "", start, MON)


def test_length_comes_from_the_goal(c):
    a, b, m = goal(c, "Gym", 75), goal(c, "Run", None), goal(c, "Music", None, "minutes", 120, "mon,tue")
    short = goal(c, "Cards", 10)
    lengths = {t["title"]: (t["minutes"], t["room"]) for t in dayplan.view(c, MON, MON)["tray"]}
    assert lengths == {"Gym": (75, 75), "Run": (60, 60), "Music": (60, 60), "Cards": (10, 40)}
    put(c, a, 600)
    core.day(c, MON)
    core.complete(c, c.execute("SELECT id FROM items").fetchone()[0], MON)
    assert core.progress(c, a, MON) == 1                          # 75 minutes long, still counted once


def test_blocks_slide_down_and_drop_before_or_after(c):
    a, b, x = goal(c, "A"), goal(c, "B"), goal(c, "X", 30)
    put(c, a, 600)
    put(c, b, 660)
    put(c, x, 615)                                                # on A's first half: before it
    assert at(c) == [("X", 600, 640), ("A", 640, 700), ("B", 700, 760)]
    put(c, x, 675)                                                # on A's second half: after it
    assert at(c) == [("A", 640, 700), ("X", 700, 740), ("B", 740, 800)]


def test_ends_at_ten(c):
    a, b = goal(c, "A"), goal(c, "B")
    put(c, a, 23 * 60)
    assert at(c) == [("A", 1260, 1320)]
    with pytest.raises(dayplan.NoRoom):
        put(c, b, 1295)
    assert at(c) == [("A", 1260, 1320)]
    put(c, b, 0)
    assert at(c)[0] == ("B", 480, 540)


def test_a_longer_goal_moves_the_rest_or_unplaces_it(c):
    a, b = goal(c, "A", 30), goal(c, "B", 60)
    put(c, a, 1200)
    put(c, b, 1230)
    c.execute("UPDATE goals SET session_minutes = 60 WHERE id = ?", (a,))
    assert at(c) == [("A", 1200, 1260), ("B", 1260, 1320)]
    c.execute("UPDATE goals SET session_minutes = 90 WHERE id = ?", (a,))
    assert at(c) == [("A", 1200, 1290)]
    assert [t["title"] for t in dayplan.view(c, MON, MON)["tray"]] == ["B"]


def test_done_blocks_give_way(c):
    a, b = goal(c, "A"), goal(c, "B")
    put(c, a, 600)
    core.day(c, MON)
    core.complete(c, c.execute("SELECT id FROM items").fetchone()[0], MON)
    assert dayplan.blocks(c, MON, MON)[0]["done"]
    put(c, b, 620)
    assert at(c) == [("B", 620, 680)]
    with pytest.raises(dayplan.NoRoom):
        put(c, a, 700)


def test_taking_it_off(c):
    a = goal(c, "A")
    put(c, a, 600)
    core.day(c, MON)
    dayplan.unplace(c, MON, a, "", MON)
    assert c.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0
    put(c, a, 600)
    c.execute("INSERT INTO session_messages (item_id, role, text) SELECT id, 'user', 'x' FROM items")
    dayplan.unplace(c, MON, a, "", MON)
    assert at(c) == [] and [i["title"] for i in core.day(c, MON)["todo"]] == ["A"]   # begun: kept


def test_sunday_plans_next_week(c):
    gid, sun = goal(c, n=1), MON + timedelta(days=6)
    core.log_extra(c, gid, 1, sun)
    assert dayplan.view(c, sun, sun)["tray"] == []
    nxt = sun + timedelta(days=1)
    assert dayplan.view(c, nxt, sun)["tray"][0]["title"] == "Gym"
    dayplan.place(c, nxt, gid, "", 600, sun)
    assert [i["title"] for i in core.day(c, nxt)["todo"]] == ["Gym"]


def test_tray_order(c):
    goal(c, "Plenty", n=1), goal(c, "Short", n=3), goal(c, "Usual", n=1, days="sat")
    sat = MON + timedelta(days=5)
    assert [t["title"] for t in dayplan.view(c, sat, sat)["tray"]] == ["Usual", "Short", "Plenty"]


def test_week(client, c, now):   # noqa: F811
    gid = goal(c)
    on = lambda: [d["date"].day for d in dayplan.week(c, now["d"])["days"] if d["things"] and d["date"] >= now["d"]]
    loose = lambda: sum(t["times"] for t in dayplan.week(c, now["d"])["loose"])
    move = lambda was="", to="": client.post("/week", data={"goal_id": gid, "was": str(was), "to": str(to)}).status_code
    seen = lambda d: bool(dayplan.view(c, d, now["d"])["tray"] + dayplan.view(c, d, now["d"])["blocks"])
    wed, thu, sun = (MON + timedelta(days=i) for i in (2, 3, 6))
    assert (on(), loose()) == ([], 3) and "×3" in client.get("/week").text
    move(to=TUE), move(to=TUE), move(to=thu)
    assert (on(), loose()) == ([15, 17], 1) and seen(MON)              # one has no day: still offered every day
    move(to=wed)
    assert (on(), loose()) == ([15, 16, 17], 0) and not seen(MON) and seen(TUE)
    put(c, gid, 600, TUE)
    move(TUE, sun)
    assert on() == [16, 17, 20] and not seen(TUE)                      # its time went with it
    move(thu)
    assert (on(), loose()) == ([16, 20], 1)
    assert move(to=sun + timedelta(days=1)) == 400 and move(to=MON - timedelta(days=1)) == 400
    now["d"] = thu                                                     # Wednesday was missed: no day again
    assert (on(), loose()) == ([20], 2)
    client.post("/tick", data={"goal_id": gid, "on": "1"})
    assert (on(), loose()) == ([17, 20], 1)
    page = client.get("/week").text
    assert page.count('class="day-col"') == 4 and page.count('class="day-col past"') == 3 and "Mon<" in page

    # forgotten on Tuesday: dragged there, it was done then
    past = lambda: [(d["date"].day, t["title"]) for d in dayplan.week(c, thu)["days"] if d["date"] < thu for t in d["things"]]
    move(to=TUE), move(to=TUE)
    assert past() == [(15, "Gym")] and core.progress(c, gid, MON) == 2 and (on(), loose()) == ([17, 20], 0)
    move(TUE, wed)
    assert past() == [(16, "Gym")] and core.progress(c, gid, MON) == 2
    move(wed)
    assert past() == [] and core.progress(c, gid, MON) == 1 and loose() == 1


def test_usual_days_fill_the_week(client, c, now):   # noqa: F811
    form = {"name": "Gym", "kind": "target", "unit": "times", "weekly_amount": "3", "active": "1"}
    client.post("/goals", data=form | {"days": ["mon", "tue", "wed", "thu", "fri"]})
    on = lambda: [d["date"].day for d in dayplan.week(c, now["d"])["days"] if d["things"]]
    client.get("/week")
    assert on() == [14, 16, 18]                                        # five days, three times: spread out
    client.post("/week", data={"goal_id": 1, "was": "2026-12-16", "to": ""})
    client.get("/week")
    assert on() == [14, 18]                                            # taken off: not filled in again
    client.post("/goals/1", data=form | {"days": ["tue", "sat"]})
    client.get("/")
    assert on() == [15, 19] and dayplan.week(c, MON)["loose"][0]["times"] == 1
    now["d"] = MON + timedelta(days=7)                                 # a new week
    client.get("/")
    assert on() == [22, 26]


def test_a_test_for_a_later_day_can_be_placed(c):
    gid = core.add_goal(c, name="German", kind="learning", unit="minutes", weekly_amount=60, default_days="tue")
    c.execute("INSERT INTO tests (goal_id, kind, date, minutes, questions) VALUES (?, 'block', ?, 20, '[]')", (gid, TUE.isoformat()))
    assert [t["title"] for t in dayplan.view(c, MON, MON)["tray"]] == ["German"]
    (t,) = dayplan.view(c, TUE, MON)["tray"]
    assert (t["title"], t["minutes"]) == ("German: block test", 20)
    dayplan.place(c, TUE, gid, "", 600, MON)
    (i,) = core.day(c, TUE)["todo"]
    assert i["test_id"] and i["start"] == 600
    assert [b["title"] for b in dayplan.blocks(c, TUE, TUE)] == ["German: block test"]


def test_page(client, c, now):   # noqa: F811
    goal(c), goal(c, "Run", 30)
    page = slot(client, MON, 2, "place", start=17 * 60 + 30).text
    assert 'data-start="1050"' in page
    page = slot(client, MON, 1, "place", start=600).text
    assert page.index('data-start="600"') < page.index('data-start="1050"')
    assert 'data-start="1050"' not in slot(client, MON, 2, "remove").text
    slot(client, MON, 2, "place", start=1290)
    assert "No room for it there before 10 pm." in slot(client, MON, 1, "place", start=1305).text
    assert client.post("/slots", data={"day": "2026-12-13", "goal_id": 1, "do": "place"}).status_code == 400
    assert f'data-day="{MON}"' in client.get("/").text
    assert client.post("/slots", data={"day": f"{TUE}", "goal_id": 1, "do": "place"}).status_code == 400


def test_ticking(client, c, now):   # noqa: F811
    gid = goal(c)
    page = client.post("/tick", data={"goal_id": gid, "on": "1"}).text   # without a time, or an item yet
    assert "chip done" in page and core.progress(c, gid, MON) == 1
    client.post("/tick", data={"goal_id": gid, "on": "1"})
    assert core.progress(c, gid, MON) == 1
    assert "chip done" not in client.post("/tick", data={"goal_id": gid}).text and core.progress(c, gid, MON) == 0
    assert client.post("/slots", data={"day": f"{TUE + timedelta(days=1)}", "goal_id": gid, "do": "place"}).status_code == 400


def test_goal_settings(client, c):   # noqa: F811
    client.post("/goals", data={"name": "Gym", "unit": "times", "weekly_amount": "3", "session_minutes": "75"})
    client.get("/")
    assert core.goal(c, 1)["session_minutes"] == 75
    client.post("/goals/1", data={"name": "Gym", "kind": "target", "unit": "times", "weekly_amount": "4", "active": "1"})
    assert core.week_amount(c, 1, MON) == 4 and core.goal(c, 1)["session_minutes"] is None


def test_reminders(client, c, monkeypatch):   # noqa: F811
    day = datetime.now().date() + timedelta(days=1)               # reminders are only for times still to come
    monkeypatch.setattr(D, "today", lambda now=None: day)
    gid = goal(c, n=3)
    dayplan.place(c, day, gid, "", 600, day)
    r = client.get("/reminders.json").json()
    assert [(x["title"], x["path"]) for x in r] == [("Gym", "/")]
    assert datetime.fromtimestamp(r[0]["at"] / 1000) == datetime(day.year, day.month, day.day, 10)
    core.complete(c, c.execute("SELECT id FROM items").fetchone()[0], day)
    assert [x["title"] for x in client.get("/reminders.json").json()] == []


def test_one_off_on_a_later_day(client, c, now):   # noqa: F811
    add = lambda name, d, time="30": client.post("/add", data={"name": name, "time": time, "day": str(d)})
    move = lambda was="", to="": client.post("/week", data={"goal_id": 1, "was": str(was), "to": str(to)}).status_code
    week = lambda: ([(d["date"].day, t["title"], t["done"]) for d in dayplan.week(c, now["d"])["days"] for t in d["things"]],
                    [t["title"] for t in dayplan.week(c, now["d"])["loose"]])
    today = lambda: [(t["title"], t["done"]) for t in dayplan.view(c, now["d"], now["d"])["tray"]]
    wed, thu = MON + timedelta(days=2), MON + timedelta(days=3)
    assert "Post  the" not in add(" Post  the parcel ", wed).text
    assert week() == ([(16, "Post the parcel", False)], []) and today() == []
    assert "Post the parcel" not in client.get("/goals").text and "Remove" not in client.get("/week").text
    assert [add("x", d).status_code for d in (MON - timedelta(days=1), MON + timedelta(days=7))] == [400, 400]
    assert add(" ", wed).status_code == 400 and add("x", wed, "soon").status_code == 400
    assert move(wed, thu) == 200 and week() == ([(17, "Post the parcel", False)], [])

    now["d"] = thu                                                     # its day: ticked, and unticked it's still to do
    page = client.get("/").text
    assert "Post the parcel" in page and 'href="/run/' not in page and "30m" in page
    client.post("/tick", data={"goal_id": 1, "on": "1"})
    assert today() == [("Post the parcel", True)] and week() == ([(17, "Post the parcel", True)], [])
    client.post("/tick", data={"goal_id": 1})
    assert today() == [("Post the parcel", False)] and week() == ([(17, "Post the parcel", False)], [])
    slot(client, thu, 1, "place", start=600)
    assert at(c, thu, thu) == [("Post the parcel", 600, 640)]

    now["d"] = MON + timedelta(days=8)                                 # missed: no day, even the week after, and still there
    client.get("/")
    assert week() == ([], ["Post the parcel"]) and today() == [("Post the parcel", False)]
    assert move(to=MON + timedelta(days=7)) == 200                     # it was done yesterday
    assert week() == ([(21, "Post the parcel", True)], []) and today() == []
    assert move(MON + timedelta(days=7)) == 200 and week() == ([], ["Post the parcel"])
    client.post("/tick", data={"goal_id": 1, "on": "1"})
    now["d"] += timedelta(days=7)
    assert week() == ([], []) and today() == []                        # done: gone the week after

    add("Bank", now["d"])
    gid = c.execute("SELECT id FROM goals WHERE name = 'Bank'").fetchone()[0]
    slot(client, now["d"], gid)
    client.post("/week", data={"goal_id": gid, "was": str(now["d"]), "to": ""})
    assert "Remove Bank" in client.get("/week").text
    client.post(f"/once/{gid}/delete")
    assert week() == ([], []) and not core.goal(c, gid)


def test_one_off_with_a_goals_name(client, c):   # noqa: F811
    gid = goal(c, n=1)
    days = lambda: [(d["date"].day, t["goal_id"]) for d in dayplan.week(c, MON)["days"] for t in d["things"]]
    add = lambda d: client.post("/add", data={"name": "gym", "time": "30", "day": str(d)})
    add(TUE), add(TUE)
    assert days() == [(15, gid)]
    add(TUE + timedelta(days=1))                                       # it has no time left: one more, by itself
    assert days() == [(15, gid), (16, gid + 1)]
    add(MON)                                                           # but today it's done sooner instead
    assert days() == [(14, gid), (16, gid + 1)]
    assert client.post(f"/once/{gid}/delete").status_code == client.post(f"/once/{gid}", data={"name": "x", "time": "5"}).status_code == 404
    assert core.goal(c, gid)                                           # only one-offs


def test_changing_a_one_off(client, c, now):   # noqa: F811
    wed = MON + timedelta(days=2)
    edit = lambda name="Bike", time="45", **more: client.post("/once/1", data={"name": name, "time": time} | more)
    days = lambda: [(d["date"], t["title"], t["minutes"]) for d in dayplan.week(c, now["d"])["days"] for t in d["things"]]
    client.post("/add", data={"name": "Bike", "time": "1,5", "unit": "hours"})
    assert days() == [(MON, "Bike", 90)]
    slot(client, MON, 1, "place", start=600)
    page = edit(" Fix  bike ", "2", unit="hours")                      # from Today: it keeps its day and time
    assert 'data-once="120"' in page.text and page.url.path == "/"
    assert at(c) == [("Fix bike", 600, 720)] and days() == [(MON, "Fix bike", 120)]
    assert edit(day=str(wed), to="/week").url.path == "/week"
    assert days() == [(wed, "Bike", 45)] and at(c) == []
    assert edit(day=str(MON - timedelta(days=1)), name="No").status_code == edit(time="25", unit="hours").status_code == 400
    assert edit(time="1h30", unit="hours").status_code == 200 and days() == [(wed, "Bike", 90)]
    client.post("/week", data={"goal_id": 1, "was": str(wed), "to": ""})
    edit(day=str(MON))                                                 # it had no day
    assert days() == [(MON, "Bike", 45)]

    client.post("/tick", data={"goal_id": 1, "on": "1"})               # done: it stays so, and where it was
    edit("Bikes", "20", day=str(wed))
    assert days() == [(MON, "Bikes", 20)] and core.progress(c, 1, MON) == 20
    now["d"] = wed
    edit("Bike", "30")
    assert days() == [(MON, "Bike", 30)] and 'data-once="30"' in client.get("/week").text
    assert client.post("/once/1/delete", data={"to": "/week"}).url.path == "/week"
    assert days() == [] and not core.goal(c, 1) and edit().status_code == 404
