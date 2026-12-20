from datetime import date, datetime, timedelta

import pytest

from goals import core, db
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


def plan(c, today=MON, start=MON):
    rows = [{"goal_id": p["goal"]["id"], "amount": p["amount"], "days": p["days"]}
            for p in core.proposed_week(c, start) if p["include"]]
    core.approve_week(c, start, rows, today)


def items_on(c, d, state="todo"):
    return [r["title"] for r in c.execute("SELECT title FROM items WHERE date = ? AND state = ? ORDER BY id",
                                          (d.isoformat(), state))]


def test_day_starts_at_four():
    assert D.today(datetime(2026, 12, 15, 3, 59)) == date(2026, 12, 14)
    assert D.today(datetime(2026, 12, 15, 4, 0)) == date(2026, 12, 15)


def test_approving_creates_items_from_today(c):
    gym(c)
    plan(c, today=MON + timedelta(days=2))          # planned on Wednesday: Monday's item isn't made
    assert items_on(c, MON) == []
    assert items_on(c, MON + timedelta(days=2)) == ["Gym"]
    assert items_on(c, MON + timedelta(days=4)) == ["Gym"]


def test_minutes_split_over_days(c):
    gid = german(c)
    plan(c)
    d = core.day(c, MON)
    assert d["weekly"][gid]["per_item"] == 60


def test_missed_item_moves_to_next_free_day(c):
    gym(c)
    plan(c)
    tue = MON + timedelta(days=1)
    core.day(c, tue)                                 # Monday's gym wasn't done
    assert items_on(c, MON, "moved") == ["Gym"]
    assert items_on(c, tue) == ["Gym"]


def test_moved_item_skips_days_that_have_it(c):
    gym(c)
    plan(c)
    wed = MON + timedelta(days=2)
    core.day(c, wed)                                 # Monday missed; Wednesday already has gym
    assert items_on(c, wed) == ["Gym"]
    assert items_on(c, MON + timedelta(days=3)) == ["Gym"]   # Thursday


def test_missed_item_dropped_when_not_needed(c):
    gid = gym(c, n=2)                                # 2 a week but on 3 days
    plan(c)
    core.log_extra(c, gid, 1, MON)                   # one done without its item
    core.day(c, MON + timedelta(days=1))             # Monday's item left open: Wed + Fri still cover the 1 left
    assert items_on(c, MON, "dropped") == ["Gym"]


def test_nothing_crosses_into_next_week(c):
    gym(c, days="sun")
    plan(c)
    nxt = MON + timedelta(days=7)
    core.day(c, nxt)
    assert items_on(c, MON + timedelta(days=6), "dropped") == ["Gym"]
    assert items_on(c, nxt) == []


def test_meeting_the_week_drops_the_rest_and_undo_brings_it_back(c):
    gid = gym(c, n=1, days="mon,wed")
    plan(c)
    first = c.execute("SELECT id FROM items WHERE date = ?", (MON.isoformat(),)).fetchone()[0]
    core.complete(c, first, MON)
    assert core.progress(c, gid, MON) == 1
    assert items_on(c, MON + timedelta(days=2), "dropped") == ["Gym"]
    core.undo(c, first, MON)
    assert core.progress(c, gid, MON) == 0
    assert items_on(c, MON + timedelta(days=2)) == ["Gym"]


def test_not_today(c):
    gym(c)
    plan(c)
    it = c.execute("SELECT id FROM items WHERE date = ?", (MON.isoformat(),)).fetchone()[0]
    core.not_today(c, it, MON)
    assert items_on(c, MON) == []
    assert items_on(c, MON + timedelta(days=1)) == ["Gym"]


def test_replanning_keeps_done_and_moves_open(c):
    gid = gym(c)
    plan(c)
    first = c.execute("SELECT id FROM items WHERE date = ?", (MON.isoformat(),)).fetchone()[0]
    core.complete(c, first, MON)
    core.approve_week(c, MON, [{"goal_id": gid, "amount": 3, "days": ["mon", "tue", "thu"]}], MON)
    assert items_on(c, MON, "done") == ["Gym"]
    assert items_on(c, MON + timedelta(days=1)) == ["Gym"]
    assert items_on(c, MON + timedelta(days=2)) == []        # Wednesday taken off
    assert items_on(c, MON + timedelta(days=3)) == ["Gym"]


def test_next_week_proposal_copies_last_week_and_adds_new_goals(c):
    gid = gym(c)
    german(c)
    core.approve_week(c, MON, [{"goal_id": gid, "amount": 2, "days": ["tue", "sat"]}], MON)
    later = core.add_goal(c, name="Music", kind="target", unit="minutes", weekly_amount=120)
    p = {r["goal"]["id"]: r for r in core.proposed_week(c, MON + timedelta(days=7))}
    assert p[gid]["include"] and p[gid]["amount"] == 2 and p[gid]["days"] == ["tue", "sat"]
    assert p[later]["include"]                           # added after last week was planned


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


def test_new_week_carries_last_weeks_plan(c):
    gym(c)
    plan(c)
    nxt = MON + timedelta(days=7)
    core.day(c, nxt)
    assert core.week(c, nxt)["approved_at"]
    assert items_on(c, nxt) == ["Gym"]


def test_ease_suggested_after_two_weeks_well_short(c):
    g = gym(c, days="mon,wed,fri", n=4)
    for wk in (0, 7, 14):
        plan(c, MON + timedelta(days=wk), MON + timedelta(days=wk))
    core.log_extra(c, g, 2, MON)
    core.log_extra(c, g, 1, MON + timedelta(days=7))
    today = MON + timedelta(days=14)
    (e,) = core.ease_suggestions(c, today)
    assert (e["amount"], e["done"], e["suggest"]) == (4, [1, 2], 2)
    core.set_amount(c, g, 2, today)
    assert core.week_amount(c, g, today)[0] == 2 and core.goal(c, g)["weekly_amount"] == 2
    assert core.ease_suggestions(c, today) == []


def test_ease_not_suggested_when_one_week_was_fine(c):
    g = gym(c, n=4)
    for wk in (0, 7, 14):
        plan(c, MON + timedelta(days=wk), MON + timedelta(days=wk))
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
