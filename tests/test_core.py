from datetime import date, datetime, timedelta

import pytest

from goals import core, dayplan, db, sprint
from goals import days as D

MON = date(2026, 12, 14)   # a Monday


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    return db.connect()


def gym(c, days="mon,wed,fri", n=3):
    return core.add_goal(c, name="Gym", kind="target", unit="times", weekly_amount=n, default_days=days)


def german(c, days="mon,tue,wed,thu,fri", minutes=300):
    return core.add_goal(c, name="German", kind="learning", unit="minutes", weekly_amount=minutes, default_days=days)


def place(c, gid, d=MON, start=600, today=None, task=""):
    dayplan.place(c, d, gid, task, start, today or d)


def items_on(c, d, state="todo"):
    return [r["title"] for r in c.execute("SELECT title FROM items WHERE date = ? AND state = ? ORDER BY id",
                                          (d.isoformat(), state))]


def test_minute_runs_past_midnight():
    assert D.minute(datetime(2026, 12, 15, 9, 30)) == 570
    assert D.minute(datetime(2026, 12, 15, 1, 0)) == 1500


def test_day_starts_at_four():
    assert D.today(datetime(2026, 12, 15, 3, 59)) == date(2026, 12, 14)
    assert D.today(datetime(2026, 12, 15, 4, 0)) == date(2026, 12, 15)


def test_minutes_split_over_usual_days(c):
    gid = german(c)
    assert core.day(c, MON)["weekly"][gid]["per_item"] == 60
    assert core.per_item(core.goal(c, core.add_goal(c, name="Music", kind="target", unit="minutes", weekly_amount=120)), 120) == 30


def test_a_week_needs_no_approving(c):
    gid = gym(c)
    core.day(c, MON)
    assert core.week_amount(c, gid, MON) == 3
    assert items_on(c, MON) == []                    # picked a day at a time
    place(c, gid)
    assert items_on(c, MON) == ["Gym"]


def test_missed_item_can_be_placed_again(c):
    gid = gym(c)
    place(c, gid)
    tue = MON + timedelta(days=1)
    core.day(c, tue)
    assert items_on(c, MON, "dropped") == ["Gym"] and items_on(c, tue) == []
    assert [t["title"] for t in dayplan.view(c, tue, tue)["tray"]] == ["Gym"]


def test_meeting_the_week_drops_the_rest_and_undo_brings_it_back(c):
    gid = gym(c, n=1)
    tue = MON + timedelta(days=1)
    core.day(c, MON)
    place(c, gid)
    place(c, gid, tue, today=MON)
    first = c.execute("SELECT id FROM items").fetchone()[0]
    core.complete(c, first, MON)
    assert core.progress(c, gid, MON) == 1
    assert dayplan.view(c, tue, MON) == {"date": tue, "blocks": [], "tray": []}
    core.undo(c, first, MON)
    assert core.progress(c, gid, MON) == 0
    assert [b["title"] for b in dayplan.view(c, tue, MON)["blocks"]] == ["Gym"]


def test_logging_what_meets_the_week_takes_it_off_today_until_undone(c):
    gid = gym(c, n=1)
    core.day(c, MON)
    place(c, gid)
    core.log_extra(c, gid, 1, MON)
    assert core.day(c, MON)["todo"] == []
    core.delete_entry(c, c.execute("SELECT id FROM entries").fetchone()[0], MON)
    assert [i["title"] for i in core.day(c, MON)["todo"]] == ["Gym"]


def test_not_today(c):
    gid = gym(c)
    place(c, gid)
    core.not_today(c, c.execute("SELECT id FROM items").fetchone()[0])
    assert core.day(c, MON)["todo"] == []
    v = dayplan.view(c, MON, MON)
    assert v["blocks"] == [] and len(v["tray"]) == 1
    place(c, gid)                                    # changed my mind: the same item, open again
    assert items_on(c, MON) == ["Gym"] and c.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 1


def test_amounts_carry_on_and_left_out_goals_stay_out(c):
    g, m = gym(c), german(c)
    core.save_week(c, MON, {g: 2})
    nxt = MON + timedelta(days=7)
    late = core.add_goal(c, name="Music", kind="target", unit="minutes", weekly_amount=120)
    core.day(c, MON)
    assert core.week_amount(c, late, MON) == 120     # added midweek: in straight away
    assert {p["goal"]["id"]: (p["include"], p["amount"]) for p in core.proposed_week(c, nxt)} == {
        g: (True, 2), m: (False, 300), late: (True, 120)}
    core.day(c, nxt)
    assert [core.week_amount(c, x, nxt) for x in (g, m, late)] == [2, None, 120]
    assert m not in {t["goal_id"] for t in dayplan.view(c, nxt, nxt)["tray"]}


def test_weak_points_count_repeats(c):
    gid = german(c)
    core.add_weak_point(c, gid, "Dative after prepositions")
    core.add_weak_point(c, gid, "dative after prepositions")
    [w] = core.weak_points(c, gid)
    assert w["hits"] == 2


def test_minutes_parsing():
    from goals.web import minutes
    assert minutes("45") == 45
    assert minutes("1:30") == 90
    assert minutes("1h30") == 90
    assert minutes("1.5h") == 90
    assert minutes("5h") == 300
    assert core.mins_input(90) == "1h30" and core.mins_input(300) == "5h" and core.mins_input(45) == "45"


def test_ease_suggested_after_two_weeks_well_short(c):
    g = gym(c, days="mon,wed,fri", n=4)
    for wk in (0, 7, 14):
        core.day(c, MON + timedelta(days=wk))
    core.log_extra(c, g, 2, MON)
    core.log_extra(c, g, 1, MON + timedelta(days=7))
    today = MON + timedelta(days=14)
    (e,) = core.ease_suggestions(c, today)
    assert (e["amount"], e["done"], e["suggest"]) == (4, [1, 2], 2)
    core.set_amount(c, g, 2, today)
    assert core.week_amount(c, g, today) == 2 and core.goal(c, g)["weekly_amount"] == 2
    assert core.ease_suggestions(c, today) == []


def test_ease_not_suggested_when_one_week_was_fine(c):
    g = gym(c, n=4)
    for wk in (0, 7, 14):
        core.day(c, MON + timedelta(days=wk))
    core.log_extra(c, g, 3, MON)
    core.log_extra(c, g, 1, MON + timedelta(days=7))
    assert core.ease_suggestions(c, MON + timedelta(days=14)) == []


def test_weak_point_closes_after_three_separate_sessions(c):
    g = german(c)
    core.add_weak_point(c, g, "dative")
    (w,) = core.weak_points(c, g)
    core.weak_point_right(c, w["id"], 1)
    core.weak_point_right(c, w["id"], 1)        # the same session counts once
    core.weak_point_right(c, w["id"], 2)
    core.add_weak_point(c, g, "Dative")         # wrong again: starts over
    assert core.weak_points(c, g)[0]["streak"] == 0
    for item in (3, 4, 5):
        core.weak_point_right(c, w["id"], item)
    assert core.weak_points(c, g) == [] and core.weak_points(c, g, resolved=True)[0]["hits"] == 2
