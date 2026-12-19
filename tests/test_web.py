import pytest
from fastapi.testclient import TestClient

from goals import db
from goals.web import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    return TestClient(create_app())


def test_pages_render_and_flow(client):
    assert "No goals yet" in client.get("/").text
    r = client.post("/goals", data={"name": "Gym", "kind": "target", "unit": "times", "weekly_amount": "3",
                                    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]})
    assert r.status_code == 200
    r = client.post("/goals", data={"name": "German", "kind": "learning", "unit": "minutes",
                                    "weekly_amount": "5h", "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]})
    assert "Weak points" in r.text                  # a learning goal opens on its page
    assert "Plan this week" in client.get("/").text

    week = client.get("/week").text
    assert "Approve the week" in week and 'value="5h"' in week
    from goals import core, days as D
    start = D.week_start(D.today()).isoformat()
    r = client.post("/week", data={"start": start, "in_1": "1", "amount_1": "3",
                                   "days_1": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                                   "in_2": "1", "amount_2": "5h",
                                   "days_2": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]})
    page = r.text
    assert "Next" in page and "Gym" in page and "0 of 3 this week" in page

    c = db.connect()
    gym_item = c.execute("SELECT id FROM items WHERE goal_id = 1 AND date = ?", (D.today().isoformat(),)).fetchone()[0]
    de_item = c.execute("SELECT id FROM items WHERE goal_id = 2 AND date = ?", (D.today().isoformat(),)).fetchone()[0]
    assert "1 done today" in client.post(f"/items/{gym_item}/done", data={}).text
    assert "1 of 3" in client.get("/week").text
    learn = client.get(f"/items/{de_item}").text
    assert "Today's session" in learn and "Finish" in learn
    client.post("/goals/2/weak", data={"text": "word order in subclauses", "to": f"/items/{de_item}"})
    page = client.post(f"/items/{de_item}/done", data={"amount": "40", "note": "ok"}).text
    assert "All done for today" in page
    assert "40 min of 5 h this week" in client.get(f"/items/{de_item}").text
    assert "word order in subclauses" in client.get("/goals/2").text
    assert "Logged this week (2)" in client.get("/week").text
