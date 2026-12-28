"""/plan.json: what a day was planned to have, whatever has been done of it since."""
from datetime import date, datetime, timedelta, timezone

import pytest

from goals import core, dayplan, db, ladder, sprint
from goals import days as D
from test_parts import CLOUD
from test_sprint import PLAN, german, model  # noqa: F401
from test_web import MON, client, now, slot  # noqa: F401

TUE, WED, SAT, SUN = (MON + timedelta(days=i) for i in (1, 2, 5, 6))


@pytest.fixture
def c(client):   # noqa: F811
    return db.connect()


@pytest.fixture
def plan(client):   # noqa: F811
    def get(d=None):
        r = client.get("/plan.json", params={"date": str(d)} if d else {}).json()
        assert set(r) == {"date", "goals"} and all(set(g) == {"name", "minutes"} for g in r["goals"])
        assert not d or r["date"] == str(d)
        return [(g["name"], g["minutes"]) for g in r["goals"]]
    return get


def goal(c, name="Gym", mins=60, unit="times", n=3, days=""):
    return core.add_goal(c, name=name, kind="target", unit=unit, weekly_amount=n, default_days=days, session_minutes=mins)


def tick(client, gid, on=True):   # noqa: F811
    client.post("/tick", data={"goal_id": gid} | ({"on": "1"} if on else {}))


def move(client, gid, was="", to=""):   # noqa: F811
    assert client.post("/week", data={"goal_id": gid, "was": str(was), "to": str(to)}).status_code == 200


def logged_then(c):
    """The tests' today is made up: everything logged so far was logged on the day it's for."""
    c.execute("UPDATE entries SET created_at = date || ' 12:00:00'")


def test_which_days(client, c, now):   # noqa: F811
    assert client.get("/plan.json").json() == {"date": str(MON), "goals": []}
    code = lambda d: client.get(f"/plan.json?date={d}").status_code
    assert [code(MON + timedelta(days=i)) for i in (-1, 0, 1, 2)] == [404, 200, 200, 404] and code("soon") == 400
    now["d"] = SUN
    assert code(SUN + timedelta(days=1)) == 200 and code(SUN + timedelta(days=2)) == 404


def test_a_plain_goal(client, c, plan):   # noqa: F811
    gym, run, music = goal(c, n=1), goal(c, "Run", 30), goal(c, "Music", None, "minutes", 120, "mon,tue")
    assert plan() == [("Music", 60)]                                   # the others have time left, but no day
    slot(client, MON, gym), move(client, run, to=MON)
    want = [("Gym", 60), ("Run", 30), ("Music", 60)]
    assert plan() == want and plan(TUE) == [("Music", 60)]
    for gid in (gym, run, music):
        tick(client, gid)
        assert plan() == want
    slot(client, MON, goal(c, "New"))                                  # a done one's time goes to it
    assert not c.execute("SELECT 1 FROM slots WHERE goal_id = ?", (gym,)).fetchone()
    assert plan() == [*want, ("New", 60)]
    tick(client, gym, False)
    assert plan() == [*want, ("New", 60)]
    c.execute("UPDATE goals SET session_minutes = 45 WHERE id = ?", (gym,))
    move(client, run, to=WED), tick(client, run, False), move(client, run, was=MON)
    slot(client, MON, 4, "remove")
    assert plan() == [("Gym", 45), ("Music", 60)]
    c.execute("UPDATE goals SET active = 0 WHERE id = ?", (music,))
    assert plan() == [("Gym", 45)]


def test_done_without_being_planned(client, c, plan):   # noqa: F811
    gym = goal(c)
    tick(client, gym)
    assert plan() == []
    tick(client, gym, False)                                           # an open item, and still no day
    assert plan() == []


def test_new_usual_days_keep_what_was_done_today(client, c, plan):   # noqa: F811
    form = {"name": "Gym", "kind": "target", "unit": "times", "weekly_amount": "2", "session_minutes": "60", "active": "1"}
    client.post("/goals", data=form | {"days": ["mon", "wed"]})
    assert plan() == [("Gym", 60)]
    tick(client, 1)
    client.post("/goals/1", data=form | {"days": ["mon", "tue"]})
    assert plan() == plan(TUE) == [("Gym", 60)]


def test_no_longer_fitting_is_still_that_day(client, c, plan):   # noqa: F811
    a, b = goal(c, "A", 30), goal(c, "B")
    slot(client, MON, a, start=1200), slot(client, MON, b, start=1230)
    c.execute("UPDATE goals SET session_minutes = 90 WHERE id = ?", (a,))
    assert plan() == [("A", 90), ("B", 60)]
    tick(client, b)
    assert plan() == [("A", 90), ("B", 60)]


def test_a_week_met_before(client, c, plan, now):   # noqa: F811
    gym = goal(c, n=2)
    move(client, gym, to=TUE), move(client, gym, to=WED)
    core.log_extra(c, gym, 1, MON), logged_then(c)                     # an extra one on Monday: Tuesday's is the last
    now["d"] = TUE
    assert plan() == [("Gym", 60)]
    tick(client, gym)
    assert plan() == [("Gym", 60)] and plan(WED) == []
    logged_then(c)
    now["d"] = WED
    assert plan() == []


def test_forgotten_and_logged_today(client, c, plan, now):   # noqa: F811
    gym = goal(c, n=1)
    now["d"] = TUE
    move(client, gym, to=TUE)
    move(client, gym, to=MON)                                          # that meets the week, today
    assert core.met(c, gym, MON) and plan() == [("Gym", 60)]


def test_a_one_off(client, c, plan, now):   # noqa: F811
    client.post("/add", data={"name": "Post the parcel", "time": "20", "day": str(TUE)})
    assert plan() == [] and plan(TUE) == [("Post the parcel", 20)]
    now["d"] = TUE
    assert plan() == [("Post the parcel", 20)]
    tick(client, 1)
    assert plan() == [("Post the parcel", 20)]
    tick(client, 1, False)
    client.post("/once/1", data={"name": "Post it", "time": "25"})
    assert plan() == [("Post it", 25)]
    move(client, 1, was=TUE)                                           # no day: only waiting
    assert plan() == []
    move(client, 1, to=TUE)
    client.post("/once/1/delete")
    assert plan() == []


def test_a_goal_with_parts(client, c, plan, now):   # noqa: F811
    gid = core.add_goal(c, name="Cloud security", kind="learning", unit="minutes", weekly_amount=0)
    ladder.ensure(c, gid)
    ladder.save_plan(c, gid, CLOUD, MON)                               # 6 h 30 over five days: 80 a day, and 70 on the last
    ladder.approve(c, gid, MON)
    want = [("Cloud security", 80)]
    assert plan() == plan(TUE) == want
    client.post("/parts/3", data={"amount": "20"})
    assert plan() == want
    client.get("/run/1/session")
    it = c.execute("SELECT id FROM items").fetchone()[0]
    client.post(f"/items/{it}/done", data={"amount": "200"})           # more than the day's share, too
    assert plan() == want
    client.post("/parts/3", data={"amount": "100"})                    # 300 in all
    logged_then(c)
    now["d"] = TUE
    assert plan() == want
    client.post("/tick", data={"goal_id": gid, "on": "1"})
    logged_then(c)
    now["d"] = WED
    client.get("/")
    move(client, gid, was=dayplan.week(c, WED)["days"][2]["date"])
    assert plan() == []                                                # what's left has no day
    move(client, gid, to=WED)
    assert plan() == [("Cloud security", 10)]
    tick(client, gid)
    assert core.met(c, gid, MON) and plan() == [("Cloud security", 10)]
    now["d"] = date.fromisoformat(c.execute("SELECT date FROM tests").fetchone()[0]) - timedelta(days=1)
    client.get("/")
    move(client, gid, was=now["d"] + timedelta(days=1))
    assert plan(now["d"] + timedelta(days=1)) == want                  # its test: by the goal's name, still the share
    now["d"] += timedelta(days=1)
    assert plan() == want
    tick(client, gid)
    assert plan() == want


def test_a_test(client, c, plan, now):   # noqa: F811
    gid = core.add_goal(c, name="German", kind="learning", unit="minutes", weekly_amount=60, default_days="mon")
    c.execute("INSERT INTO tests (goal_id, kind, date, minutes, questions) VALUES (?, 'block', ?, 20, '[]')", (gid, str(TUE)))
    assert plan() == [("German", 60)] and plan(TUE) == [("German", 20)]
    for day in (TUE, WED):                                             # not taken on Tuesday: due on Wednesday
        now["d"] = day
        assert plan() == [("German", 20)]
    c.execute("UPDATE tests SET state = 'marking'")
    assert plan() == [("German", 20)]
    ladder.save_marks(c, 1, [], "", WED)
    assert plan() == [("German", 20)]


def test_a_sprint(client, german, plan, now):   # noqa: F811
    c, gid = german
    today, last = now["d"], date(2026, 12, 28)
    assert plan() == [("German", 75)] and plan(today + timedelta(days=1)) == [("German", 75)]
    now["d"] = date(2026, 12, 23)
    assert plan(date(2026, 12, 24)) == [("German", 25)]                # a light day
    now["d"] = today
    for s in sprint.run(c, gid, today):
        core.complete(c, s["id"], today, s["minutes"])
        assert plan() == [("German", 75)]
    tick(client, gid, False)
    assert plan() == [("German", 75)]

    now["d"] = last - timedelta(days=1)
    client.get("/")                                                    # its test gets written
    assert plan(last) == [("German", 40)]
    now["d"] = last
    assert plan() == [("German", 40)]
    ladder.save_marks(c, 1, [], "", last)
    client.post(f"/goals/{gid}/carry-on", data={"name": "German B1"})
    assert plan() == [("German", 40)]


def test_tomorrow_changes_nothing(client, c, plan, now):   # noqa: F811
    goal(c, n=2, days="mon,tue,wed,thu"), goal(c, "Run", 30, days="tue,sat"), goal(c, "Read", 20)
    sprint.add(c, "Sprint", MON, WED, "", "Anki", False, [], sprint.parse_plan(PLAN))
    c.execute("INSERT INTO goals (name, kind, unit, weekly_amount, session_minutes, position, active) VALUES ('Old', 'once', 'minutes', 5, 5, 9, 0)")
    dump = lambda: list(c.iterdump())
    before = dump()
    early = plan(TUE)                                                  # before a page has filled the week in
    assert early == [("Run", 30), ("Sprint", 25)] and dump() == before
    client.get("/")
    before = dump()
    assert plan(TUE) == early and dump() == before

    now["d"] = SUN                                                     # next week: the usual days
    before = dump()
    nxt = plan(SUN + timedelta(days=1))
    assert nxt == [("Gym", 60)] and dump() == before
    now["d"] = SUN + timedelta(days=1)
    assert plan() == nxt


def test_a_day_begins_at_four():
    assert D.begins(MON) == datetime(2026, 12, 14, 4).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
