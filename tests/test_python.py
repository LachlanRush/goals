"""Python lessons: written one ahead, done in the browser (its runner is tried here on its own), kept here."""
import re
from pathlib import Path

import pytest

from goals import claude, pace, python, web
from test_parts import card, c, has, split  # noqa: F401
from test_web import client, fake, now  # noqa: F401


@pytest.fixture
def begun(client, c):   # noqa: F811
    client.get("/")
    client.get("/run/1/python")
    return do(client, "tried", bad="")


def do(client, action, lesson=1, **data):   # noqa: F811
    r = client.post(f"/python/{lesson}/{action}", data=data)
    return r.json() if r.status_code == 200 else r.status_code


def solve(client, lesson, shown=()):   # noqa: F811
    for i in range(len(do(client, "save", lesson, step=1)["exercises"])):
        do(client, "checked", lesson, i=i, code="x", **({} if i in shown else {"passed": "1"}))
        if i in shown:
            do(client, "answer", lesson, i=i)
    return do(client, "finish", lesson)


def test_one_is_ready_and_opens(client, c, fake):   # noqa: F811
    client.get("/")
    assert "this is the first" in fake.lesson and "Lists" in card(client, "Python")
    r = client.get("/run/1/python")
    assert r.url.path == "/python/1" and "KEPT-BACK" not in r.text and "HINT-ONE" not in r.text
    assert "KEPT-BACK" in client.get("/python/1/answers").text         # for the browser to try, only before it begins
    do(client, "tried", bad="")
    assert client.get("/python/1/answers").status_code == 409


def test_answers_that_dont_work(client, c, fake):   # noqa: F811
    client.get("/")
    assert len(do(client, "tried", bad="1")["exercises"]) == 2
    c.execute("UPDATE python_lessons SET state = 'new'")
    assert do(client, "tried", bad="0") == {"again": "/run/1/python"}   # too little left: another one
    assert client.get("/run/1/python").url.path == "/python/1" and len(python.ready(c, 1)["content"]["exercises"]) == 3


def test_hints_answers_and_carrying_on(client, c, begun):   # noqa: F811
    assert begun["exercises"][0]["hints"] == [] and begun["exercises"][0]["answer"] is None
    assert do(client, "hint", i=0)["exercises"][0]["hints"] == ["HINT-ONE"]
    assert do(client, "answer", i=0) == 409                            # not before trying
    do(client, "save", i=0, code="def one(x):\n    pass"), do(client, "save", step=1)
    x = do(client, "checked", i=0, code="def one(x): return 2")["exercises"][0]
    assert (x["tries"], x["passed"], x["answer"]) == (1, False, None)
    assert do(client, "finish") == 409
    L = python.shown(python.lesson(c, 1))
    assert (L["step"], L["exercises"][0]["code"]) == (1, "def one(x): return 2") and "Carry on" in card(client, "Python")
    assert "KEPT-BACK" in do(client, "answer", i=0)["exercises"][0]["answer"]
    assert not do(client, "checked", i=0, code="copied", passed="1")["exercises"][0]["passed"]   # it still comes back
    assert do(client, "hint", i=9) == 404 and do(client, "hint") == 409


def test_done_counts_and_the_next_builds_on_it(client, c, fake, begun, now):   # noqa: F811
    pace.add(c, "python:1", 14 * 60)
    assert solve(client, 1, shown=[1])["state"] == "done"
    assert split(c)["Python"] == (1, 3) and has(c)["python"] and c.execute("SELECT minutes FROM entries").fetchone()[0] == 14
    assert do(client, "finish") == 409 and split(c)["Python"] == (1, 3)
    assert "Look back" in card(client, "Python") and "Next: Learn" in client.get("/python/1").text
    assert "stay on its topic" in fake.lesson and "needed the answer" in fake.lesson
    again = python.ready(c, 1)["content"]["exercises"]
    assert len(again) == 4 and again[0]["again"] and "`two(x)`" in again[0]["prompt"]   # what needed the answer comes first
    do(client, "tried", 2, bad="")
    solve(client, 2)
    assert "Go on to the next idea" in fake.lesson and len(python.ready(c, 1)["content"]["exercises"]) == 3


def test_in_their_own_words(client, c, fake, begun, monkeypatch):   # noqa: F811
    assert "linear" in do(client, "say", i=2, text="once each")["exercises"][2]["reply"]
    assert "linear" in do(client, "ask", text="why?", code="x")["reply"]

    def down(*a, **k):
        raise claude.Failed("usage limit")
    monkeypatch.setattr(claude, "run", down)
    r = client.post("/python/1/say", data={"i": 2, "text": "twice"})
    assert r.status_code == 503 and "usage limit" in r.json()["detail"]
    assert python.shown(python.lesson(c, 1))["exercises"][2]["said"] == "twice"   # kept all the same


def test_while_its_written_and_when_that_fails(client, c, monkeypatch, fake):   # noqa: F811
    def down(*a, **k):
        raise claude.Failed("usage limit")
    monkeypatch.setattr(claude, "run", down)
    page = client.get("/run/1/python").text
    assert "usage limit" in page and "Try again" in page
    monkeypatch.setattr(claude, "run", fake)
    assert client.post("/jobs/retry", data={"key": "python:1", "to": "/run/1/python"}).url.path == "/python/1"


def test_only_a_goal_with_the_part(client, c):   # noqa: F811
    c.execute("DELETE FROM parts WHERE name = 'Python'")
    client.get("/")
    assert not python.missing(c, 1) and python.ready(c, 1) is None and client.get("/run/1/python").url.path == "/run/1"


def test_what_the_browser_runs():
    """The Python inside python-worker.js, on code of this test's own."""
    space = {}
    exec(re.search(r"const RUNNER = `(.*?)`;", (Path(web.HERE) / "static/python-worker.js").read_text(), re.S)[1], space)
    run = space["run"]
    out, error, results = run("def f(x):\n    print('hi')\n    return x", [("f([1])", "[1]"), ("f(1)", "True"), ("f(0.5)", "0.5"), ("f((1,))", "[1]"), ("g(1)", "1")])
    assert out == "hi\n" * 4 and error == "" and [r[3] for r in results] == [True, False, True, False, False]
    assert results[4][2] == "NameError: name 'g' is not defined"
    assert run("x = 1\ny = x +", [])[1].startswith("Line 2: SyntaxError") and run("x = 1\nx[0]", [("x", "1")])[1:] == ("Line 2: TypeError: 'int' object is not subscriptable", [])
    assert "never stopped" in run("def f(n): return f(n)", [("f(1)", "1")])[2][0][2]
    assert len(run("print('x' * 99999)", [])[0]) == 8000 and "isn't available" in run("input()", [])[1]
