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
    assert lengths == {"Gym": (75, 75), "Run": (60, 60), "Music": (60, 60), "Cards": (10, 30)}
    put(c, a, 600)
    core.day(c, MON)
    core.complete(c, c.execute("SELECT id FROM items").fetchone()[0], MON)
    assert core.progress(c, a, MON) == 1                          # 75 minutes long, still counted once


def test_blocks_slide_down_and_drop_before_or_after(c):
    a, b, x = goal(c, "A"), goal(c, "B"), goal(c, "X", 30)
    put(c, a, 600)
    put(c, b, 660)
    put(c, x, 615)                                                # on A's first half: before it
    assert at(c) == [("X", 600, 630), ("A", 630, 690), ("B", 690, 750)]
    put(c, x, 675)                                                # on A's second half: after it
    assert at(c) == [("A", 630, 690), ("X", 690, 720), ("B", 720, 780)]


def test_ends_at_eight(c):
    a, b = goal(c, "A"), goal(c, "B")
    put(c, a, 23 * 60)
    assert at(c) == [("A", 1140, 1200)]
    with pytest.raises(dayplan.NoRoom):
        put(c, b, 1175)
    assert at(c) == [("A", 1140, 1200)]
    put(c, b, 0)
    assert at(c)[0] == ("B", 480, 540)


def test_next_gap_and_a_full_day(c):
    a, b, x = goal(c, "A"), goal(c, "B", 660), goal(c, "X")
    assert dayplan.place_next(c, MON, a, "", MON, 9 * 60 + 2) is None
    assert at(c) == [("A", 545, 605)]
    assert "without a time" in dayplan.place_next(c, MON, b, "", MON, 9 * 60)
    assert [i["title"] for i in core.day(c, MON)["todo"]] == ["A", "B"]   # on the list all the same
    put(c, a, 480, TUE)
    put(c, b, 540, TUE)
    with pytest.raises(dayplan.NoRoom):
        dayplan.place_next(c, TUE, x, "", MON, 0)


def test_earlier_and_later_step_then_swap(c):
    a, b = goal(c, "A"), goal(c, "B", 30)
    put(c, a, 600)
    put(c, b, 670)
    nudge = lambda gid, step: dayplan.nudge(c, MON, gid, "", step, MON)
    nudge(b, -1)
    assert at(c) == [("A", 600, 660), ("B", 660, 690)]            # up against it
    nudge(b, -1)
    assert at(c) == [("B", 600, 630), ("A", 630, 690)]
    nudge(b, 1)
    assert at(c) == [("A", 600, 660), ("B", 660, 690)]
    nudge(b, 1)
    assert at(c)[1] == ("B", 675, 705)


def test_a_longer_goal_moves_the_rest_or_unplaces_it(c):
    a, b = goal(c, "A", 30), goal(c, "B", 60)
    put(c, a, 1080)
    put(c, b, 1110)
    c.execute("UPDATE goals SET session_minutes = 60 WHERE id = ?", (a,))
    assert at(c) == [("A", 1080, 1140), ("B", 1140, 1200)]
    c.execute("UPDATE goals SET session_minutes = 90 WHERE id = ?", (a,))
    assert at(c) == [("A", 1080, 1170)]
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


def test_tray_order_and_running_out_of_days(c):
    goal(c, "Plenty", n=1), goal(c, "Short", n=3), goal(c, "Usual", n=1, days="sat")
    sat = MON + timedelta(days=5)
    assert [t["title"] for t in dayplan.view(c, sat, sat)["tray"]] == ["Usual", "Short", "Plenty"]
    tight = lambda d: [s["name"] for s in dayplan.stats(c, d) if s["tight"]]
    assert tight(MON) == [] and tight(sat) == ["Short"]
    core.log_extra(c, 2, 1, sat)
    assert tight(sat) == ["Short"] and dayplan.stats(c, sat)[1]["text"] == "1 of 3"


def test_week(client, c, now):   # noqa: F811
    gid = goal(c)
    on = lambda: [d["date"].day for d in dayplan.week(c, now["d"])["days"] if d["things"] and d["date"] >= now["d"]]
    loose = lambda: sum(t["times"] for t in dayplan.week(c, now["d"])["loose"])
    move = lambda was="", to="": client.post("/week", data={"goal_id": gid, "was": str(was), "to": str(to)}).status_code
    seen = lambda d: bool(dayplan.view(c, d, now["d"])["tray"] + dayplan.view(c, d, now["d"])["blocks"])
    wed, thu, sun = (MON + timedelta(days=i) for i in (2, 3, 6))
    assert (on(), loose()) == ([], 3) and "3×" in client.get("/week").text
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
    assert page.count('class="day-col"') == 4 and page.count('class="day-col past"') == 3 and "Monday" in page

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
    now["d"] = MON + timedelta(days=6)                                 # Sunday: tomorrow is in a new week
    client.get("/")
    assert dayplan.view(c, now["d"] + timedelta(days=1), now["d"])["tray"][0]["title"] == "Gym"
    now["d"] += timedelta(days=1)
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
    assert 'data-start="1050"' in page and "0 of 3" in page and "days left" not in page
    page = slot(client, MON, 1, "place", start=600).text
    assert page.index('data-start="600"') < page.index('data-start="1050"')
    assert 'data-start="1050"' not in slot(client, MON, 2, "remove").text
    slot(client, MON, 2, "place", start=1170)
    assert "No room for it there before 8 pm." in slot(client, MON, 1, "place", start=1185).text
    assert client.post("/slots", data={"day": "2026-12-13", "goal_id": 1, "do": "next"}).status_code == 400
    assert client.get("/?plan=nonsense").status_code == 400
    assert f'data-day="{MON}"' in client.get("/").text
    assert f'data-day="{TUE}"' in client.get("/?plan=2027-01-01").text   # no further than tomorrow


def test_ticking(client, c, now):   # noqa: F811
    gid = goal(c)
    page = client.post("/tick", data={"goal_id": gid, "on": "1"}).text   # without a time, or an item yet
    assert "checked" in page and "1 of 3" in page and core.progress(c, gid, MON) == 1
    client.post("/tick", data={"goal_id": gid, "on": "1"})
    assert core.progress(c, gid, MON) == 1
    assert "checked" not in client.post("/tick", data={"goal_id": gid}).text and core.progress(c, gid, MON) == 0
    assert 'action="/tick"' not in client.get(f"/?plan={TUE}").text      # tomorrow's can't be done yet
    assert client.post("/slots", data={"day": f"{TUE + timedelta(days=1)}", "goal_id": gid, "do": "next"}).status_code == 400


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
    dayplan.place(c, day + timedelta(days=1), gid, "", 540, day)
    core.complete(c, c.execute("SELECT id FROM items").fetchone()[0], day)
    assert [x["title"] for x in client.get("/reminders.json").json()] == ["Gym"]   # tomorrow's; the done one is gone
