import html
import io
import json
import random
import wave
from array import array
from datetime import date, timedelta

import pytest
from test_web import client, now, slot   # noqa: F401  (fixtures)

from goals import check, claude, coach, core, dayplan, db, jobs, ladder, llm, news, sprint, tutor
from goals.web import runs

TUE = date(2026, 12, 22)
PLAN = """## Adjective endings (2 days)
use: adjective endings
- After ein | KB 114 | kb114.jpg | Nominativ; Dativ
- After der | KB 126
- No article | KB 150

## Word order (1 day)
- trotzdem | KB 102 | | Verb second"""
RIGHT = {"trotzdem ich gehe": "Trotzdem gehe ich", "ich habe ein hund": "Ich habe einen Hund"}


def marks(prompt):
    fixed = lambda x: RIGHT.get(check.norm(x).lower(), x)
    return {"answers": [{"understood": "passiert" not in a.get("question", ""), "note": "Das ist nicht passiert.", "sentences": [
        {"mine": x, "clean": fixed(x), "why": "Dative.", "mistakes": [{"words": ["ein"], "kind": "ending"}]} for x in check.sentences(a["learner"])]} for a in json.loads(prompt)]}


@pytest.fixture
def model(monkeypatch):
    """The local model: knows two mistakes, and says everything else is right."""
    calls = {"down": False, "prompts": []}

    def answer(messages, max_tokens=400, **k):
        if calls["down"]:
            raise llm.Unavailable("not answering")
        system, user = messages[0]["content"], messages[1]["content"]
        calls["prompts"].append(system)
        if system.startswith("You check one"):
            mine = user.split("Learner: ")[1]
            return RIGHT.get(check.norm(mine).lower(), mine)
        if "short hint" in system:
            return "What comes after trotzdem?"
        return "The verb comes second."

    def json_answer(messages, schema, think=True, max_tokens=6000, **k):
        if calls["down"]:
            raise llm.Unavailable("not answering")
        calls["prompts"].append(messages[0]["content"])
        if schema is sprint.LINES:
            return {"title": "A walk", "lines": ["It's raining.", "I'm going anyway.", "I have a dog."]}
        if schema is sprint.ENGLISH:
            return {"lines": ["EN " + s for s in json.loads(messages[1]["content"])]}
        if schema is sprint.QUIZ["choice"]:
            return {"question": "Why?", "right": "Old pipes", "wrong": ["Snow", "Strike"], "line": "In Sofia ist es kalt."}
        if schema is sprint.QUIZ["short"]:
            return {"question": "Was ist alt?", "answer": "Die Leitungen.", "line": "Die Leitungen sind alt."}
        if schema is sprint.QUIZ["write"]:
            return {"about": "The pipes", "answer": "Die Leitung ist kaputt."}
        if schema in (check.TOGETHER, check.RECALLED):
            return marks(messages[1]["content"])
        if schema is tutor.REVIEW_SCHEMA:
            return {"summary": "Word order.", "missed": [], "right": [], "new": ["verb second after trotzdem"]}
        raise AssertionError(schema)

    def one(prompt):
        if calls["down"]:
            raise claude.Failed("no usage left")
        mine = prompt.split("Learner: ")[1]
        return {"clean": RIGHT.get(check.norm(mine).lower(), mine), "spelling": [], "hint": [{"words": ["ich"], "text": "What comes after trotzdem?"}], "why": "Verb second."}

    def whole(prompt):
        if calls["down"]:
            raise claude.Failed("no usage left")
        return marks(prompt)

    def noted(prompt, system):
        calls["prompts"].append(system)
        return {"answer": "Although, or anyway.", "words": [{"word": "kaputt", "meaning": "broken"}] if "kaputt" in prompt else []}

    def listed():
        if calls["down"]:
            raise claude.Failed("no usage left")
        return {"articles": [{"words": []}, {"words": [{"seen": "Leitungen", "word": "die Leitung", "meaning": "pipe"},
                                                       {"seen": "Dach", "word": "das Dach", "meaning": "roof"}]}, {"words": []}]}

    monkeypatch.setattr(news, "subtitles", lambda day: [{"start": 1.0, "end": 2.5, "text": "In Sofia\nist es <kalt>."},
                                                        {"start": 90.0, "end": 93.0, "text": "Alles ist kaputt."}])
    monkeypatch.setattr(news, "late", lambda video, cues: 0.0)
    monkeypatch.setattr(llm, "answer", answer)
    monkeypatch.setattr(llm, "json_answer", json_answer)
    monkeypatch.setattr(claude, "run", lambda prompt, *, system, schema, **k: (
        whole(prompt) if schema in (check.TOGETHER, check.RECALLED) else {"answer": "Although, or anyway."} if schema is check.ASKED else
        noted(prompt, system) if schema is check.NOTED else listed() if schema is sprint.KEY_WORDS else one(prompt) if schema is check.LINE else
        {"minutes": 40, "questions": [{"prompt": "Fill in", "answer": "x", "rubric": "x", "points": 1, "skill": "s"}]}
        if schema is coach.TEST else
        {"marks": [{"score": 1, "feedback": "Right.", "weak_point": None}], "summary": "Ready for B1."}, "sid"))
    monkeypatch.setattr(news, "latest", lambda seen: None if "2026-12-22" in seen else {
        "date": "2026-12-22", "minutes": 8, "about": "", "subtitles": "x", "video": "https://v/x.mp4",
        "stories": ["In Sofia ist es kalt.", "Die Leitungen sind alt.", "Alles ist kaputt."], "titles": ["Das Wetter in Sofia", "Alte Häuser", ""]})
    return calls


@pytest.fixture
def german(client, now, model):   # noqa: F811
    now["d"] = TUE
    c = db.connect()
    gid = sprint.add(c, "German", TUE, date(2026, 12, 28), "German", "Anki, due cards", True, ["2026-12-24"],
                     sprint.parse_plan(PLAN))
    return c, gid


def item(c, task, d=TUE):
    return c.execute("SELECT * FROM items WHERE task = ? AND date = ?", (task, d.isoformat())).fetchone()


def test_plan_text_round_trip():
    plan = sprint.parse_plan(PLAN)
    assert [(g["name"], g["days"], len(g["pages"])) for g in plan] == [("Adjective endings", 2, 3), ("Word order", 1, 1)]
    assert plan[0]["pages"][0]["parts"] == ["Nominativ", "Dativ"] and plan[1]["pages"][0]["parts"] == ["Verb second"]
    assert sprint.parse_plan(sprint.format_plan(plan)) == plan
    with pytest.raises(ValueError):
        sprint.parse_plan("- a table before any group")


def test_schedule_replans_what_is_missed(german, now):   # noqa: F811
    c, gid = german
    S = sprint.get(c, gid)
    topics = lambda d: [x["topic"] or ("test" if x["test"] else "light") for x in sprint.schedule(c, S, d)]
    A, W, M = "Adjective endings", "Word order", sprint.MIXED
    assert topics(TUE) == [A, A, "light", W, M, M, "test"]
    # nothing done until the 27th: one study day left, so scope is cut, not piled up
    assert topics(date(2026, 12, 27)) in ([A, "test"], [W, "test"])
    c.execute("INSERT INTO items (date, goal_id, title, task, topic, state) VALUES ('2026-12-22', ?, 'x', 'page', ?, 'done')",
              (gid, A))
    assert topics(TUE + timedelta(days=1)) == [A, "light", W, M, M, "test"]
    assert topics(date(2026, 12, 28)) == ["test"]


def test_today_and_page(client, german, now):   # noqa: F811
    c, gid = german
    page = client.get("/").text
    assert "Plan the week" not in page
    assert page.count('class="chip"') == 1 and "1h15" in page     # the day's tasks are one thing to do
    page = client.get(f"/run/{gid}").text
    assert page.index("Flashcards") < page.index("Tables") < page.index("Paragraph") < page.index("Tagesschau")
    client.get("/")
    assert c.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 4
    it = item(c, "page")
    pages = sprint.work(it)["pages"]
    assert [p["title"] for p in pages] == ["After ein", "After der"]   # three tables over two days
    page = client.get(f"/items/{it['id']}").text
    assert "/book/kb114.jpg" in page and "Nominativ" in page
    client.post(f"/items/{it['id']}/task/done", data={"missed": ["0:1"]})
    assert {w["text"] for w in core.weak_points(c, gid)} == {"Dativ, After ein"}
    assert core.progress(c, gid, TUE - timedelta(days=1)) == 15
    now["d"] = TUE + timedelta(days=1)
    client.get("/")
    assert [p["title"] for p in sprint.work(item(c, "page", now["d"]))["pages"]] == ["No article"]
    assert item(c, "write")["state"] == "dropped"                     # missed: not carried over, planned again
    now["d"] = date(2026, 12, 24)
    client.get("/")
    assert {r["task"] for r in c.execute("SELECT task FROM items WHERE date = '2026-12-24'")} == {"cards", "news"}
    now["d"] = date(2026, 12, 26)                                      # Saturday: news then too
    client.get("/")
    assert {r["task"] for r in c.execute("SELECT task FROM items WHERE date = '2026-12-26'")} == {"cards", "page", "write", "news"}


def test_no_table_repeats_until_all_are_done(client, now, model):   # noqa: F811
    now["d"] = TUE
    c = db.connect()
    plan = sprint.parse_plan("## A (4 days)\n- a1 | | | x; y\n- a2 | | | x\n\n## B (5 days)\n- b1\n- b2\n- b3")
    gid = sprint.add(c, "German", TUE, TUE + timedelta(days=9), plan=plan)
    got, pages = [], []
    for i in range(9):
        now["d"] = TUE + timedelta(days=i)
        client.get("/")
        it = item(c, "page", now["d"])
        got.append([p["title"] for p in sprint.work(it)["pages"]])
        pages.append(client.get(f"/items/{it['id']}").text)
        assert ("Repeat: " in pages[-1]) == (i > 4)
        client.post(f"/items/{it['id']}/task/done", data={"missed": ["0:0", "0:1"] if i == 2 else []})
    assert got[:5] == [["a1"], ["a2"], ["b1"], ["b2"], ["b3"]]   # A's spare days take B's
    assert got[5:] == [["b1"], ["b2"], ["b3"], ["b1"]]           # never the last day's again
    assert "Repeat: last done Thu 24 Dec" in pages[5]
    assert sprint.get(c, gid)["plan"] == plan


def test_a_repeat_says_what_was_wrong(client, now, model):   # noqa: F811
    now["d"] = TUE
    c = db.connect()
    sprint.add(c, "German", TUE, TUE + timedelta(days=4), plan=sprint.parse_plan("## A (4 days)\n- a1 | | | x; y\n- a2"))
    for i, (title, line) in enumerate([("a1", ""), ("a2", ""), ("a1", "Repeat: 2 wrong on Tue 22 Dec"), ("a2", "Repeat: last done")]):
        now["d"] = TUE + timedelta(days=i)
        client.get("/")
        it = item(c, "page", now["d"])
        page = client.get(f"/items/{it['id']}").text
        assert [p["title"] for p in sprint.work(it)["pages"]] == [title] and (line in page if line else "Repeat" not in page)
        client.post(f"/items/{it['id']}/task/done", data={"missed": ["0:0", "0:1"] if title == "a1" else []})


def test_a_plan_with_one_table_repeats_it(client, now, model):   # noqa: F811
    c = db.connect()
    sprint.add(c, "German", TUE, TUE + timedelta(days=3), plan=sprint.parse_plan("## A (2 days)\n- a1"))
    for i in range(3):   # the third is a mixed day
        now["d"] = TUE + timedelta(days=i)
        client.get("/")
        it = item(c, "page", now["d"])
        assert [p["title"] for p in sprint.work(it)["pages"]] == ["a1"]
        client.post(f"/items/{it['id']}/task/done")


def test_goals_beside_a_sprint(client, german):   # noqa: F811
    c, gid = german
    client.post("/goals", data={"name": "Gym", "kind": "target", "unit": "times", "weekly_amount": "3"})
    page = client.get("/").text
    assert "German" in page and "Gym" in page and "Plan the week" not in page
    w = dayplan.week(c, TUE)
    assert [(d["date"].day, [(t["title"], t["minutes"]) for t in d["things"]]) for d in w["days"]] == [
        (21, []), (22, [("German", 75)]), (23, [("German", 75)]), (24, [("German", 25)]), (25, [("German", 75)]),
        (26, [("German", 75)]), (27, [("German", 75)])]                 # where its plan has it; nothing past Sunday
    assert client.post("/week", data={"goal_id": gid, "to": "2026-12-23"}).status_code == 400


def test_run(client, german, now):   # noqa: F811
    c, gid = german
    page = slot(client, TUE, gid, "place", "run", 10 * 60).text
    assert page.count('class="block"') == 1 and "10 am · 1h15" in page and 'class="chip' not in page
    first = item(c, "cards")["id"]
    assert str(client.get(f"/run/{gid}").url).endswith(f"/items/{first}")
    r = client.post(f"/items/{first}/done", data={"amount": "10", "to": f"/run/{gid}"})
    assert str(r.url).endswith(f"/items/{item(c, 'page')['id']}")      # on to the next one
    page = client.get("/").text
    assert "1h05" in page and f'<a class="name" href="/run/{gid}"' in page and "Carry on" not in page and ">Start<" not in page
    steps = sprint.run(c, gid, TUE)
    assert sprint.after(steps, item(c, "write")["id"])["task"] == "news"   # only onwards, never back to one passed over
    assert sprint.after(steps, item(c, "news")["id"]) is None
    sprint._finish(c, item(c, "news"), TUE)
    client.post("/tick", data={"goal_id": gid, "on": "1"})
    assert all(s["done"] for s in sprint.run(c, gid, TUE))
    page = client.get("/").text
    assert 'class="block done"' in page and f'<a class="name" href="/run/{gid}"' in page
    client.post("/tick", data={"goal_id": gid})
    assert [s["task"] for s in sprint.run(c, gid, TUE) if s["done"]] == ["news"]   # work done in the app stays done
    wed, light = TUE + timedelta(days=1), date(2026, 12, 24)
    (t,) = dayplan.view(c, wed, TUE)["tray"]
    assert (t["task"], t["minutes"]) == ("run", 75)
    assert dayplan.view(c, light, TUE)["tray"][0]["minutes"] == 25     # a light day: cards and news
    assert item(c, "write", wed) is None                              # only made on its day
    now["d"] = wed
    client.get("/")
    assert dayplan.view(c, wed, wed)["tray"][0]["minutes"] == 60       # no new episode, so no news


def test_paragraph(client, german, model):   # noqa: F811
    c, gid = german
    client.get("/")
    i = item(c, "write")["id"]
    say = lambda action, **data: html.unescape(client.post(f"/items/{i}/task/{action}", data=data).text)
    page = html.unescape(client.get(f"/items/{i}").text)                                       # ready, nothing to choose
    assert "1 of 3" in page and "It's raining." in page and "I'm going anyway." not in page   # one at a time
    assert any("adjective endings" in p for p in model["prompts"])
    assert "Show the answer" not in page                                                       # not before a try
    say("show", i="0"), say("next", i="0")
    page = say("answer", i="0", text="es regnet")
    assert "1 of 3" in page and '"ok">es regnet' in page and "Next →" in page and "<textarea" not in page.split("</main>")[0]   # it stays until Next
    assert sprint.keep(item(c, "write")) == ""
    assert client.post(f"/items/{i}/ask", data={"text": "Why regnet?"}).status_code == 200
    page = say("next", i="0")
    assert "2 of 3" in page and "es regnet" not in page and "2 of 3" in say("next", i="0")     # pressed twice: once
    page = say("answer", i="1", text="Trotzdem ich gehe.")
    assert "What comes after trotzdem?" in page and "Trotzdem gehe ich" not in page           # a hint, not the answer
    assert "Trotzdem <mark>ich<sup>1</sup></mark> gehe." in page                               # numbered like the hint's points
    say("answer", i="0", text="an old form sent again")
    assert client.post(f"/items/{i}/ask", data={"text": "What does trotzdem mean?"}).text == "Although, or anyway."
    page = client.get(f"/items/{i}").text
    assert "2 of 3" in page and "Although, or anyway." not in page                             # not kept
    for _ in range(3):                                                                         # as many as it takes
        page = say("answer", i="1", text="Trotzdem ich gehe.")
        assert "2 of 3" in page and "Trotzdem gehe ich" not in page and "Next →" not in page
    page = say("show", i="1")
    assert "2 of 3" in page and "Trotzdem ich gehe." in page and "<mark>gehe</mark>" in page and "Verb second." in page
    assert "3 of 3" in say("next", i="1")
    model["down"] = True
    page = say("answer", i="2", text="Ich habe ein Hund")
    assert "That didn't work" in page and "Ich habe ein Hund" in page
    model["down"] = False
    page = say("answer", i="2", text="Ich habe einen Hund.")
    assert "3 of 3" in page and "Ich habe einen Hund." in page and "didn't work" not in page
    page = say("next", i="2")
    assert "from memory" in page and "Ich habe einen Hund." not in page
    model["down"] = True
    page = say("finish", text="Es regnet. Ich habe ein Hund.")
    assert "That didn't work" in page and "Es regnet. Ich habe ein Hund.</textarea>" in page
    model["down"] = False
    page = say("finish", text="Es regnet. Ich habe ein Hund.")                                  # then only what needs it, one at a time
    assert "1 of 2 to fix · Left out" in page and "I'm going anyway." in page and "</textarea>" in page and "Es regnet" not in page
    say("finish", text="Es regnet."), say("answer", i="0", text="Es regnet.")                  # old forms sent again
    assert not sprint.work(item(c, "write"))["fixes"][0]["tries"]
    page = say("answer", i="fix0", text="Trotzdem ich gehe.")
    assert "What comes after trotzdem?" in page and "1 of 2 to fix" in page
    assert client.post(f"/items/{i}/ask", data={"text": "Why?"}).status_code == 200
    page = say("answer", i="fix0", text="Trotzdem gehe ich.")
    assert '"ok">Trotzdem gehe ich' in page and "Next →" in page
    page = say("next", i="fix0")
    assert "2 of 2 to fix" in page and "Left out" not in page and "I have a dog." in page
    assert "<mark>ein<sup>1</sup></mark>" in page and "1. Wrong ending" in page and "Ich habe ein Hund.</textarea>" in page   # where and what kind
    assert "einen" not in page and "Dative." not in page and "Show the answer" in page          # not the answer
    page = say("answer", i="fix1", text="Ich habe ein Hund.")
    assert "**einen**" in page and item(c, "write")["state"] == "todo"                          # still wrong: written out
    model["down"] = True                                                                        # what it was corrected to is right, without asking
    assert '"ok">Ich habe einen Hund' in say("answer", i="fix1", text="Ich habe einen Hund.")
    model["down"] = False
    page = say("next", i="fix1")
    assert "1 of 2 right the first time" in page and "<mark>einen</mark>" in page and item(c, "write")["state"] == "done"
    assert "Left out" in page and "Trotzdem gehe ich" in page
    client.get(f"/items/{i}")
    assert {w["text"] for w in core.weak_points(c, gid)} == {"verb second after trotzdem"}
    assert c.execute("SELECT source FROM sprint_texts").fetchone()[0] == "session"


def test_how_hard_the_past_makes_a_line():
    for x in ["I drove home through the village along the river.", "I spent a wonderful day and I want to go again.", "I was tired.",
              "The bread is made in a village.", "I need a hundred red roses.", "Turn left at the church.", "When I arrive, I call you.",
              "The shop was closed yesterday.", "It was interesting."]:
        assert not sprint._too_hard(x), x
    for x in ["We swam and read books until the sun went down.", "I walked through the forest and arrived at the water.",
              "My friend was already swimming there.", "Read a book until he arrived.", "I could have gone.", "I like the Straße."]:
        assert sprint._too_hard(x), x
    story = {"lines": ["I drove home.", "I ate an apple.", "I slept well.", "I am happy."]}
    assert sprint._hard(story) == 0 and sprint._hard(story, past_later=True) == 1


def test_the_past_waits_for_its_days(german, model, monkeypatch):   # noqa: F811
    c, gid = german
    plan = sprint.parse_plan("## Places (1 day)\nuse: an, auf, in\n- a\n\n## Verbs (1 day)\nuse: the past with Perfekt\n- b\n\n## Order (1 day)\n- c")
    sprint.save(c, gid, TUE, plan=plan)
    S = sprint.get(c, gid)
    assert [sprint._past_later(S, t) for t in ("Places", "Verbs", "Order", sprint.MIXED)] == [True, False, False, False]
    assert not sprint._past_later(S | {"plan": plan[:1]}, "Places")        # a plan without it says nothing about it
    story = ["I drove home.", "I ate an apple.", "I slept well.", "I am happy.", "It's late."]
    now = ["I live near a lake.", "I go there today.", "I drove there on Monday.", "It is quiet."]
    asked, texts = [], []
    monkeypatch.setattr(llm, "json_answer", lambda messages, schema, **k: (
        asked.append(messages[0]["content"]), {"title": "x", "lines": texts[len(asked) - 1]})[1])

    def written(topic):
        i = c.execute("INSERT INTO items (date, goal_id, title, task, topic) VALUES ('2026-12-23', ?, 'x', 'write', ?)", (gid, topic)).lastrowid
        sprint.prepare_writing(c, i, TUE)
        return [x["en"] for x in sprint.work(core.item(c, i))["lines"]]

    texts[:] = [story, now]
    assert written("Places") == now and len(asked) == 2                    # a story is asked for again
    assert "at most 2 sentences may be in the past" in asked[0] and "a story" not in asked[0]
    asked.clear()
    texts[:] = [story]
    assert written("Verbs") == story and "may be in the past" not in asked[0] and "Never more than one verb in the past" in asked[0]


def test_whole_text_right_the_first_time(client, german):   # noqa: F811
    c, gid = german
    client.get("/")
    i = item(c, "write")["id"]
    text = ["Es regnet.", "Trotzdem gehe ich.", "Ich habe einen Hund."]
    for n, x in enumerate(text):
        client.post(f"/items/{i}/task/answer", data={"i": str(n), "text": x})
        client.post(f"/items/{i}/task/next", data={"i": str(n)})
    assert "3 of 3 right" in client.post(f"/items/{i}/task/finish", data={"text": " ".join(text)}).text
    assert item(c, "write")["state"] == "done"                          # nothing to fix


@pytest.mark.parametrize("how", ["done", "ticked", "begun"])
def test_the_paragraph_cleared_for_178(client, german, now, how):   # noqa: F811
    c, gid = german
    c.execute("UPDATE sprints SET test_date = '2027-01-10'")
    d = now["d"] = date(2026, 12, 28)
    client.get("/")
    i = item(c, "write", d)["id"]
    post = lambda action, **data: client.post(f"/items/{i}/task/{action}", data=data)
    english = [x["en"] for x in sprint.work(item(c, "write", d))["lines"]]
    old = sprint.keep(item(c, "write", d))
    text = ["Es regnet.", "Trotzdem gehe ich.", "Ich habe einen Hund."]
    for n, x in enumerate(text if how == "done" else text[:1]):
        post("answer", i=str(n), text=x), post("next", i=str(n))
    if how == "done":
        post("finish", text=" ".join(text))
        assert c.execute("SELECT COUNT(*) FROM notes WHERE item_id = ?", (i,)).fetchone()[0]
    elif how == "ticked":
        client.post("/tick", data={"goal_id": gid, "on": "1"})
    assert item(c, "write", d)["state"] == ("todo" if how == "begun" else "done")
    jobs.tick(c)
    it = item(c, "write", d)
    w = sprint.work(it)
    assert it["state"] == "todo" and w["i"] == 0 and w["lines"] == [{"en": x, "tries": []} for x in english]
    assert sprint.keep(it) != old                                        # what the browser kept isn't put back in the box
    for table in ("entries", "session_messages", "notes"):
        assert not c.execute(f"SELECT 1 FROM {table} WHERE item_id = ?", (i,)).fetchone()
    assert not c.execute("SELECT 1 FROM sprint_texts").fetchone()
    assert "1 of 3" in client.get(f"/items/{i}").text
    post("answer", i="0", text="Es regnet.")
    jobs.tick(c)
    assert "de" in sprint.work(item(c, "write", d))["lines"][0]          # once


def eased(mine, clean, *mistakes, spelling=(), past=True, **more):
    s = {"mine": mine, "clean": clean, "why": "x", "mistakes": [{"words": w.split(), "kind": k} for w, k in mistakes]}
    return check.ease("german", s | check._judge(mine, clean, list(spelling)), past, **more)


def test_clues_never_give_the_answer():
    def clue(*a, **k):
        got = check.clues(eased(*a, **k))
        return got and ([(x["text"], x["n"]) for x in got["marked"] if x["n"]], got["clues"])
    mine, clean = "Wir könnten die Elektronikgeschäft einmal weider gehen.", "Wir könnten einmal wieder ins Elektronikgeschäft gehen."
    assert clue(mine, clean, ("weider", "spelling"), ("die", "word")) == ([("die", "1")], ["Wrong word"])   # only what's wrong
    assert clue("Ich gehe weider.", "Ich gehe wieder.", spelling=["wieder"]) is None
    assert clue("ich gehe nach hause", "Ich gehe nach Hause.") is None                          # capitals only
    assert clue("Die Frau sieht die Mann.", "Die Frau sieht den Mann.", ("die", "article")) == ([("die", "1")], ["Wrong article"])   # the wrong one of the two
    assert clue("Ich habe ein Hund.", "Ich habe einen Hund.") == ([("ein", "1")], ["Not right yet"])   # no kind given
    assert clue("Ich freue auf morgen.", "Ich freue mich auf morgen.") == ([], ["A word is missing"])


def test_only_slightly_off_is_right():
    def off(*a, **k):
        s = eased(*a, **k)
        return s["right"], [f"{x['mine']} {x['right']}" for x in s["slight"]]
    assert off("Jeden Tag kauft sie rote Rose.", "Jeden Tag kauft sie rote Rosen.", ("Rose.", "ending")) == (True, ["Rose Rosen"])
    assert off("Er hilft der Kind.", "Er hilft den Kindern.", ("der", "article"), ("Kind", "ending")) == (False, [])
    for kind in ("article", "case", "ending", "spelling"):                                      # one letter, but it's the grammar
        assert off("Ich helfe den Mann.", "Ich helfe dem Mann.", ("den", kind)) == (False, [])
    sang = "Sie hat laut gesingt.", "Sie hat laut gesungen.", ("gesingt.", "past")
    assert off(*sang) == (True, ["gesingt gesungen"]) and off(*sang, past=False) == (False, [])   # until the plan gets to the past
    assert off("Sie tanztet laut.", "Sie tanzte laut.", ("tanztet", "past"), past=False) == (True, ["tanztet tanzte"])
    assert off("Ich hatte gern Tee.", "Ich hätte gern Tee.", ("hatte", "verb")) == (False, [])
    assert off("Ich habe gegangen.", "Ich bin gegangen.", ("habe", "past")) == (False, [])      # another verb
    assert off("Du singe laut.", "Du singst laut.", ("singe", "verb")) == (False, [])           # not the past, and two letters
    assert off("Sie hat gesingt laut.", "Sie hat laut gesungen.", ("gesingt", "past")) == (False, ["gesingt gesungen"])   # nor said to be moved
    assert off("Trotzdem sie gesingt hat.", "Trotzdem hat sie gesungen.", ("gesingt", "past"), ("sie", "order")) == (False, ["gesingt gesungen"])
    assert off("Sie hat lautt gesingt.", "Sie hat laut gesungen.", ("gesingt", "verb"), ("lautt", "spelling"), old=True) == (
        True, ["gesingt gesungen", "lautt laut"])                                                # checked before past was a kind
    s = eased(*sang)
    assert check.ease("german", s, False) is s                                                  # marked once
    assert [w for w, new in check.changed("Den Kind hat gesingt.", "Das Kind hat gesungen.", [{"mine": "gesingt", "right": "gesungen"}]) if new] == ["Das"]


def test_a_mistake_made_before_has_its_hint_again():
    tries = [{"mine": "Ich gehe durch der Park nach Haus.", "clean": "Ich gehe durch den Park nach Hause.", "hint": "1. After *durch* comes the Akkusativ.\n2. Write **Hause**.",
              "marked": [{"text": "Ich gehe durch", "n": ""}, {"text": "der", "n": "1"}, {"text": "Park nach", "n": ""}, {"text": "Haus.", "n": "2"}]}]
    s = eased("Ich gehe durch der Park.", "Ich gehe durch den Park.", ("der", "article"))
    assert check.clues(s, tries)["clues"] == ["After *durch* comes the Akkusativ."]
    s = eased("Ich gehe durch dem Park.", "Ich gehe durch den Park.", ("dem", "article"))
    assert check.clues(s, tries)["clues"] == ["Wrong article"]                                  # another mistake


def test_slightly_off_from_memory(client, german, model, monkeypatch):   # noqa: F811
    c, gid = german
    client.get("/")
    i = item(c, "write")["id"]
    say = lambda action, **data: html.unescape(client.post(f"/items/{i}/task/{action}", data=data).text)
    text = ["Es regnet.", "Trotzdem gehe ich.", "Ich habe einen Hund."]

    def memory(*sentences):
        sprint.clear_writing(c, item(c, "write"))
        for n, x in enumerate(text):
            say("answer", i=str(n), text=x), say("next", i=str(n))
        monkeypatch.setattr(check, "together", lambda *a: [{"sentences": [
            {"mine": m, "clean": k, "why": "Why.", "mistakes": [{"words": [w], "kind": kind} for w, kind in off]} | check._judge(m, k, [])
            for m, k, off in sentences]}])
        return say("finish", text="x")

    rain, go = ("Es regnett.", text[0], [("regnett", "verb")]), (text[1], text[1], [])
    page = memory(rain, go, ("Ich habe einen Hunde.", text[2], [("Hunde", "ending")]))           # nothing to fix: done, with what was off
    assert "3 of 3 right" in page and "regnett → <b>regnet</b>" in page and item(c, "write")["state"] == "done"
    assert "Right, only slightly off: Hunde should be Hund." in [r["text"] for r in c.execute("SELECT text FROM session_messages")]
    page = memory(rain, go, ("Ich habe ein Hunde.", text[2], [("ein", "article"), ("Hunde", "ending")]))
    assert "1 of 1 to fix" in page and "1. Wrong article" in page and "2." not in page.split('class="md"')[1].split("</div>")[0]
    assert "Hunde → <b>Hund</b>" in page and "Slightly off, still right" in page and "regnett → <b>regnet</b>" in page
    monkeypatch.setattr(claude, "run", lambda *a, **k: pytest.fail("asked"))
    assert '"ok">Ich habe einen Hund.' in say("answer", i="fix0", text="Ich habe einen Hunde.")  # they've been told: it needn't be right now either
    page = say("next", i="fix0")
    assert "2 of 3 right the first time" in page and "<mark>einen</mark>" in page and "<mark>Hund" not in page


def test_sentences_from_memory_find_their_lines():
    lines = ["Mein Freund war schon da und er wartete auf mich.", "Wir haben Bücher gelesen.", "Ich möchte noch einmal gehen."]
    said = lambda *xs: [{"mine": x, "clean": x, "why": "", "right": True, "slips": []} for x in xs]
    rows, left = sprint._matched(said("Mein Freund war schon da.", "Er wartete auf mich.", "Ich möchte noch einmal gehen."), lines)
    assert [(r["mine"], r["line"]) for r in rows] == [("Mein Freund war schon da. Er wartete auf mich.", 0), (lines[2], 2)] and left == [1]
    rows, left = sprint._matched(said("Das Wetter ist schön.", lines[1]), lines)
    assert [r["line"] for r in rows] == [None, 1] and left == [0, 2]


def test_old_text(client, german):   # noqa: F811
    c, gid = german
    client.post(f"/goals/{gid}/texts", data={"text": "Es regnet. Ich bleibe zu Hause."})
    assert "Es regnet." in client.get(f"/goals/{gid}").text
    client.get("/")
    i = item(c, "write")["id"]
    assert "EN Es regnet." in client.get(f"/items/{i}").text
    assert sprint._due_text(c, gid, TUE)                                # not used up until it's written
    client.post(f"/items/{i}/task/answer", data={"i": "0", "text": "Es regnet."})
    assert "2 of 2" in client.post(f"/items/{i}/task/next", data={"i": "0"}).text
    assert sprint._due_text(c, gid, TUE + timedelta(days=1)) is None    # once a week


def test_news(client, german, now, monkeypatch):   # noqa: F811
    c, gid = german
    jobs.tick(c)                                                        # ready before anyone opens the app
    i = item(c, "news")["id"]
    assert sprint.work(item(c, "news"))["quiz"]
    page = client.post(f"/items/{i}/task/start").text
    articles = ["Nachricht 1 von 3 · Das Wetter in Sofia<", "Nachricht 2 von 3 · Alte Häuser<", "Nachricht 3 von 3<"]
    assert [page.count(x) for x in articles] == [1, 2, 1]                # which article each question is on, and its words
    assert "<video" in page and "Was ist alt?" in page and "The pipes" in page and "Die Leitungen sind alt" not in page
    assert page.index("Why?") < page.index("Was ist alt?") < page.index("The pipes")   # one a story, in their order
    right = sprint.work(item(c, "news"))["quiz"][0]["right"]
    page = client.post(f"/items/{i}/task/answer", data={"keep": sprint.keep(item(c, "news")), "q0": str(right), "q1": "Die Leitungen.",
                                                        "q2": "Die Leitungen sind kaputt. Ich habe ein Hund."}).text
    assert page.count("✓ Richtig") == 2
    assert [page.count(x) for x in articles] == [2, 2, 2] and page.count("<article>") == 3   # and in the transcript
    assert page.count('class="side-question"') == 3                      # one to ask about each
    assert client.post(f"/items/{i}/ask", data={"text": "what is kaputt", "i": "2"}).text == "Although, or anyway."
    assert client.post(f"/items/{i}/ask", data={"text": "x", "i": "3"}).status_code == 409
    assert "<mark>einen</mark>" in page and "Das ist nicht passiert." in page and "Die Leitungen sind alt." in page
    now["d"] = TUE + timedelta(days=1)
    client.get("/")
    j = item(c, "news", now["d"])["id"]
    client.get(f"/items/{j}")
    assert "No new episode" in client.get(f"/items/{j}").text
    assert "Tagesschau" not in client.get(f"/items/{item(c, 'write', now['d'])['id']}").text   # nothing to do there: not a step
    monkeypatch.setattr(news, "latest", lambda seen: (_ for _ in ()).throw(news.Unavailable("offline")))
    jobs.tick(c, retry=True)
    assert jobs.error(c, f"item:{j}") == "offline"
    monkeypatch.setattr(news, "latest", lambda seen: {"date": "2026-12-23", "minutes": 8, "about": "", "subtitles": "x",
                                                      "video": "https://v/y.mp4", "stories": ["Die Leitungen sind alt."], "titles": [""]})
    jobs.tick(c)
    assert jobs.error(c, f"item:{j}")                                   # a failure is only tried again now and then
    jobs.tick(c, retry=True)
    assert "missed in earlier news" in client.get(f"/items/{j}").text   # the word asked about the day before
    assert "<video" in client.post(f"/items/{j}/task/start").text


def test_help_with_the_news(client, german, now, model):   # noqa: F811
    c, gid = german
    model["down"] = False
    jobs.tick(c)
    i = item(c, "news")["id"]
    key = sprint.keep(item(c, "news"))
    assert not {"captions", "words"} & sprint.work(item(c, "news")).keys()   # the quiz doesn't wait for them
    jobs.tick(c)
    assert sprint.keep(item(c, "news")) == key
    page = client.get(f"/items/{i}").text
    assert "die Leitung" in page and "roof" not in page                  # only words that are really in the story
    assert "<video" not in page and "missed in earlier" not in page      # the words first; none from before yet
    page = client.post(f"/items/{i}/task/start").text
    assert "<video" in page and f"/items/{i}/captions.vtt" in page and "die Leitung" in page
    r = client.get(f"/items/{i}/captions.vtt")
    assert r.headers["content-type"].startswith("text/vtt")
    assert "00:00:01.000 --> 00:00:02.500\nIn Sofia\nist es &lt;kalt&gt;.\n\n00:01:30.000 -->" in r.text

    ask = lambda text, **k: client.post(f"/items/{i}/ask", data={"text": text} | k)
    r = ask("what is kaputt", at="95")
    assert r.text == "Although, or anyway." and r.headers["x-kept"] == "1"
    said = model["prompts"][-1]
    assert "What was just said: Alles ist kaputt.\n" in said and "- Was ist alt?" in said and "Die Leitung ist kaputt." not in said
    assert "x-kept" not in ask("why is it ist").headers
    assert [(w["word"], w["asked"]) for w in core.words(c, gid)] == [("kaputt", 1)] and not core.due_words(c, gid, TUE)
    page = client.post(f"/items/{i}/task/answer", data={"keep": key, "q1": "Die Leitungen.", "subtitles": "1"}).text
    assert "Richtig" in page
    heard = sprint.understood(c, gid)[0]
    assert (heard["right"], heard["of"], heard["subtitles"]) == (1, 3, True)
    page = client.get(f"/goals/{gid}").text
    assert "1 of 3" in page and "with subtitles" in page and "broken" in page
    assert "kaputt: broken" in sprint.summary(c, gid) and "1 of 3" in sprint.summary(c, gid)


def test_subtitles_are_moved_to_the_sound(client, german, monkeypatch):   # noqa: F811
    c, _ = german
    monkeypatch.setattr(news, "late", lambda video, cues: (_ for _ in ()).throw(news.Unavailable("offline")))
    jobs.tick(c)
    jobs.tick(c)
    i = item(c, "news")["id"]
    client.post(f"/items/{i}/task/start")
    before = client.get(f"/items/{i}").text
    assert "00:00:01.000 --> 00:00:02.500" in client.get(f"/items/{i}/captions.vtt").text   # there already, as they came
    monkeypatch.setattr(news, "late", lambda video, cues: 1.26)
    jobs.tick(c, retry=True)
    assert "captions.vtt?late=1.26" in client.get(f"/items/{i}").text and "late=1.26" not in before   # not the browser's kept one
    said = client.get(f"/items/{i}/captions.vtt").text
    assert "00:00:00.000 --> 00:00:01.240" in said and "00:01:28.740 --> 00:01:31.740" in said


def test_how_late_subtitles_are(monkeypatch):
    r = random.Random(1)
    spoken, t = [], 3.0
    for _ in range(30):
        spoken.append((t, t + r.uniform(1.5, 4)))
        t = spoken[-1][1] + r.uniform(.3, 1.2)
    rate = 8000
    loud = array("h", (r.randint(-6000, 6000) if any(a <= n / rate < b for a, b in spoken) else r.randint(-60, 60) for n in range(int((t + 5) * rate))))
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate), w.writeframes(loud.tobytes())

    class Answer(io.BytesIO):
        headers = {"Content-Length": str(len(f.getvalue()))}
    video, sent = "https://tagesschau-progressive.ard-mcdn.de/x.mp4", {"it": f.getvalue()}
    monkeypatch.setattr(news.urllib.request, "urlopen", lambda *a, **k: Answer(sent["it"]))
    for by in (1.26, 0, -3.4):
        assert news.late(video, [{"start": a + by, "end": b + by, "text": "x"} for a, b in spoken]) == pytest.approx(by, abs=.05)
    assert news.late(video, [{"start": 0, "end": t, "text": "x"}]) == 0             # nothing to go by: left as they are
    sent["it"] = f.getvalue()[:5000]
    with pytest.raises(news.Unavailable):                                            # tried again later
        news.late(video, [])
    sent["it"] = b"x" * len(f.getvalue())
    assert news.late(video, []) == 0                                                 # no sound in it: no use trying again
    with pytest.raises(news.Unavailable):
        news.late("https://example.com/x.mp4", [])


def test_words_come_back_until_right_on_three_days(client, german, now, monkeypatch):   # noqa: F811
    c, gid = german
    core.add_word(c, gid, "die Behörde", "authority", TUE)
    core.add_word(c, gid, "Behörde", "public authority", TUE)            # the same one
    word, = core.words(c, gid)
    assert word["asked"] == 2 and word["meaning"] == "public authority"
    streaks, now["d"] = [], date(2026, 12, 29)
    sprint.save(c, gid, now["d"], test_date="2027-01-10")
    monkeypatch.setattr(news, "latest", lambda seen: {"date": f"x{len(seen)}", "minutes": 8, "about": "", "subtitles": "x", "video": "https://v/x.mp4",
                                                      "stories": ["In Sofia ist es kalt.", "Die Leitungen sind alt.", "Alles ist kaputt."], "titles": ["", "", ""]})
    for result in ("skip", "right", "missed", "right", "right", "right"):
        now["d"] += timedelta(days=1)
        d = now["d"]
        jobs.tick(c)
        jobs.tick(c)
        i = item(c, "news", d)["id"]
        page = client.get(f"/items/{i}").text
        assert "Words you missed in earlier news" in page and "public authority" in page
        client.post(f"/items/{i}/task/start", data={} if result == "skip" else {result: str(word["id"])})
        client.post(f"/items/{i}/task/start", data={"right": str(word["id"])})   # once
        streaks.append(c.execute("SELECT streak FROM words").fetchone()[0])
    assert streaks == [0, 1, 0, 1, 2, 3] and not core.words(c, gid)
    core.add_word(c, gid, "die Behörde", "authority", now["d"])
    assert core.words(c, gid)[0]["streak"] == 0                          # asked again: open again


def test_as_many_meanings_as_words_to_match(client, german, now):   # noqa: F811
    c, gid = german
    jobs.tick(c)
    jobs.tick(c)
    n = item(c, "news")
    before = lambda: sprint.before_news(c, n, TUE)
    assert before() == {"match": [], "meanings": []}                     # only the day's words
    for i in range(6):
        core.add_word(c, gid, f"wort{i}", f"word {i}", TUE - timedelta(days=1))
    assert len(before()["match"]) == 5
    c.execute("UPDATE words SET resolved_at = 'x' WHERE id > 1")
    got = before()                                                       # one due: two that are done join it
    assert got["match"][0]["word"] == "wort0" and len({x["word"] for x in got["match"]}) == 3 and got == before()
    assert sorted(got["meanings"]) == sorted(x["meaning"] for x in got["match"])
    page = client.get(f"/items/{n['id']}").text
    game = page[page.index('class="match"'):page.index("</section>", page.index('class="match"'))]
    assert game.count("data-means=") == 3 and game.count("<button") == 6
    client.post(f"/items/{n['id']}/task/start", data={"right": [str(x["id"]) for x in got["match"]]})
    assert [r[0] for r in c.execute("SELECT streak FROM words ORDER BY id")] == [1, 0, 0, 0, 0, 0]   # the others don't count


def test_help_comes_later_without_touching_what_is_typed(client, german, model, monkeypatch):   # noqa: F811
    c, gid = german
    jobs.tick(c)
    i = item(c, "news")["id"]
    client.post(f"/items/{i}/draft", data={"keep": sprint.keep(item(c, "news")), "at": "5", "q1": "Meine Antwort."})
    model["down"] = True
    jobs.tick(c)
    w = sprint.work(item(c, "news"))
    assert "captions" in w and "words" not in w and jobs.error(c, f"help:{i}")   # one without the other
    model["down"] = False
    jobs.tick(c)
    assert "words" not in sprint.work(item(c, "news"))                   # only tried again now and then
    jobs.tick(c, retry=True)
    page = client.get(f"/items/{i}").text
    assert "die Leitung" in page and "Meine Antwort." in page and "<video" in page   # begun: nothing comes before it
    assert sprint.work(item(c, "news"))["quiz"] == w["quiz"]


def test_a_quiz_short_a_question_is_made_again(client, german):   # noqa: F811
    c, gid = german
    jobs.tick(c)
    i = item(c, "news")["id"]
    w = sprint.work(item(c, "news"))
    del w["titles"]                                                      # from before the articles were separated by Claude
    sprint.put(c, i, w | {"quiz": w["quiz"][1:], "stories": w["stories"][1:]})
    old = sprint.keep(item(c, "news"))
    assert client.post(f"/items/{i}/draft", data={"keep": old, "at": "5", "q0": "Meine Antwort."}).status_code == 204
    jobs.kick(c)
    assert sprint.keep(item(c, "news")) == old and "Meine Antwort." in client.get(f"/items/{i}").text   # not once it's begun
    client.post(f"/items/{i}/draft", data={"keep": old, "at": "6", "q0": " "})
    jobs.kick(c)
    w = sprint.work(item(c, "news"))
    assert len(w["quiz"]) == 3 and len(w["stories"]) == 3
    page = client.post(f"/items/{i}/task/answer", data={"keep": old, "q0": "Die Leitungen.", "q1": "Alles."}).text   # a page still open with two
    assert item(c, "news")["state"] == "todo" and "Die Leitungen." in page and "Alles." in page   # what it had is shown
    assert client.post(f"/items/{i}/draft", data={"keep": old, "at": "7", "q1": "Noch etwas."}).status_code == 409
    client.post(f"/items/{i}/draft", data={"keep": sprint.keep(item(c, "news")), "at": "8", "q2": "Neu."})
    page = client.get(f"/items/{i}").text
    assert all(x in page for x in ("Alles.", "Noch etwas.", "Neu."))
    jobs.kick(c)
    assert sprint.work(item(c, "news")) == w                             # once


def test_answers_begun_while_a_quiz_is_made_again(client, german, monkeypatch):   # noqa: F811
    c, gid = german
    jobs.tick(c)
    i, make = item(c, "news")["id"], sprint.make_quiz
    w = sprint.work(item(c, "news"))
    del w["titles"]
    sprint.put(c, i, w)
    key = sprint.keep(item(c, "news"))

    def meanwhile(*a):
        assert sprint.save_draft(c, i, key, 5, {"q1": "Meine Antwort."})
        return make(*a)
    monkeypatch.setattr(sprint, "make_quiz", meanwhile)
    jobs.kick(c)
    assert sprint.work(item(c, "news"))["quiz"] == w["quiz"] and sprint.kept(c, item(c, "news"))["said"] == {"q1": "Meine Antwort."}


def test_what_is_typed_is_kept_until_checked(client, german, model):   # noqa: F811
    c, gid = german
    jobs.tick(c)
    i = item(c, "news")["id"]
    form = {"keep": sprint.keep(item(c, "news")), "q0": "1", "q1": "Die Leitungen.", "q2": "Sie sind <alt>."}
    assert client.post(f"/items/{i}/draft", data=form | {"at": "x"}).status_code == 400
    assert client.post(f"/items/{i}/draft", data=form | {"at": "5"}).status_code == 204
    page = client.get(f"/items/{i}").text
    assert "Sie sind &lt;alt&gt;." in page and 'value="1" required checked' in page and 'data-at="5"' in page
    assert "data-checked" not in page
    model["down"] = True
    page = client.post(f"/items/{i}/task/answer", data=form | {"q1": "Alte Leitungen."}).text
    assert "Alte Leitungen." in page and "That didn't work" in page and item(c, "news")["state"] == "todo"
    client.post("/tick", data={"goal_id": gid, "on": "1"})              # ticked by hand, not checked: still there if it's unticked
    assert "data-checked" not in client.get(f"/items/{i}").text
    assert client.post(f"/items/{i}/draft", data=form | {"at": "6"}).status_code == 409
    client.post("/tick", data={"goal_id": gid})
    assert "Alte Leitungen." in client.get(f"/items/{i}").text
    model["down"] = False
    assert "data-checked" in client.post(f"/items/{i}/task/answer", data=form).text
    assert db.kv_get(c, f"draft:{i}") is None

    j = item(c, "write")["id"]
    key = sprint.keep(item(c, "write"))
    client.post(f"/items/{j}/draft", data={"keep": key, "at": "5", "text": "Trotz"})
    assert ">Trotz</textarea>" in client.get(f"/items/{j}").text
    client.post(f"/items/{j}/task/answer", data={"i": "0", "text": "Es regnet."})
    page = client.post(f"/items/{j}/task/next", data={"i": "0"}).text
    assert "Trotz<" not in page and sprint.keep(item(c, "write")) != key   # the next sentence starts empty


@pytest.mark.parametrize("late", [False, True])
def test_the_one_ended_for_161(client, german, now, late):   # noqa: F811
    c, gid = german
    d = now["d"] = date(2026, 12, 27)
    client.get("/")
    i = item(c, "news", d)["id"]
    if late:
        now["d"] = d + timedelta(days=1)
        client.get("/")
        assert item(c, "news", d)["state"] == "dropped"
    jobs.tick(c)
    assert item(c, "news", d)["state"] == "done" and item(c, "write", d)["state"] == ("dropped" if late else "todo")
    assert [tuple(r) for r in c.execute("SELECT date, amount FROM entries WHERE item_id = ?", (i,))] == [("2026-12-27", 15)]
    page = client.get(f"/items/{i}").text
    assert "Nicht richtig" not in page and "Keine Antwort" not in page and "data-checked" in page
    core.undo(c, i, now["d"])
    jobs.tick(c)
    assert item(c, "news", d)["state"] != "done"                        # once


def test_news_every_day(client, german, monkeypatch):   # noqa: F811
    c, gid = german
    S = sprint.get(c, gid)
    assert all("news" in sprint.tasks_on(c, S, TUE + timedelta(days=n)) for n in range(6))     # the weekend too


def test_an_earlier_episode_when_there_is_no_new_one(monkeypatch):
    monkeypatch.setattr(news, "_get", lambda url: "")
    monkeypatch.setattr(news, "episodes", lambda page: [{"date": f"2026-12-{d}", "subtitles": ""} for d in (23, 22, 21, 18, 17)])
    monkeypatch.setattr(news, "sentences", lambda xml: ["x"])
    monkeypatch.setattr(news, "separate", lambda said: (["x"], [""]))
    assert news.latest({"2026-12-23", "2026-12-22", "2026-12-21", "2026-12-18"})["date"] == "2026-12-17"


def test_one_question_a_story():
    assert [sprint.kinds(n) for n in (1, 2, 3, 4)] == [["write"], ["short", "write"], ["choice", "short", "write"],
                                                       ["choice", "short", "choice", "write"]]


def test_final_test_and_carrying_on(client, german, now):   # noqa: F811
    c, gid = german
    core.add_weak_point(c, gid, "dative after mit")
    now["d"] = date(2026, 12, 26)
    client.get("/")
    t = ladder.tests(c, gid)[0]
    assert t["kind"] == "sprint" and t["date"] == "2026-12-28"
    now["d"] = date(2026, 12, 28)
    page = client.get("/").text
    assert "German: final test" in page and "1h15" not in page
    client.post(f"/tests/{t['id']}/start")
    page = client.post(f"/tests/{t['id']}/submit", data={"a0": "x"}).text
    assert "100%" in page and "Ready for B1." in page and "What's next" in html.unescape(page)
    assert "Carry on from here" in client.get(f"/goals/{gid}").text
    page = client.post(f"/goals/{gid}/carry-on", data={"name": "German B1"}).text
    assert "German B1" in page and "Set it up with Claude" in page
    new = c.execute("SELECT id FROM goals WHERE name = 'German B1'").fetchone()[0]
    assert [w["text"] for w in core.weak_points(c, new)] == ["dative after mit"]
    assert "Ready for B1." in db.kv_get(c, f"after_sprint:{new}") and core.goal(c, gid)["active"] == 0


def test_settings(client, german):   # noqa: F811
    c, gid = german
    client.get("/")
    swapped = "\n\n".join(reversed(PLAN.split("\n\n")))
    client.post(f"/goals/{gid}/sprint", data={"name": "German", "start_date": "2026-12-22", "test_date": "2026-12-28",
                                              "language": "German", "plan": swapped, "active": "1"})
    client.get("/")
    assert item(c, "page")["topic"] == "Word order"                     # today's unstarted tasks follow
    r = client.post(f"/goals/{gid}/sprint", data={"name": "Deutsch", "start_date": "2026-12-22", "test_date": "2027-01-10",
                                                  "light": "2026-12-22 2026-12-25", "language": "German", "plan": PLAN,
                                                  "active": "1"})
    assert r.status_code == 200 and "Deutsch" in r.text
    client.get("/")
    assert c.execute("SELECT COUNT(*) FROM items WHERE state = 'todo'").fetchone()[0] == 0   # light, no cards or news
    assert client.post(f"/goals/{gid}/sprint", data={"name": "x", "start_date": "soon", "test_date": "2027-01-10"}
                       ).status_code == 400
    r = client.post("/sprints", data={"name": "French", "test_date": "2027-02-01"})
    assert "Add what to revise" in r.text and "Sprint · to" in client.get("/goals").text


def test_book_pages_stay_in_their_folder(client, tmp_path):   # noqa: F811
    (tmp_path / "pages").mkdir()
    (tmp_path / "pages" / "kb114.jpg").write_bytes(b"x")
    (tmp_path / "goals.jpg").write_bytes(b"x")
    assert client.get("/book/kb114.jpg").status_code == 200
    for bad in ("..%2Fgoals.jpg", "goals.db", "kb999.jpg"):
        assert client.get(f"/book/{bad}").status_code == 404


def test_a_line_without_claude_is_checked_locally(model, monkeypatch):
    monkeypatch.setattr(claude, "run", lambda *a, **k: (_ for _ in ()).throw(claude.Failed("no usage left")))
    got = check.line("german", "I'm going anyway.", "Trotzdem ich gehe.")
    assert (got["clean"], got["right"], got["hint"]) == ("Trotzdem gehe ich", False, "What comes after trotzdem?")
    got = check.line("german", "", "Ich habe ein Hund", [{"mine": "Ich habe eine Hund", "clean": "Ich habe einen Hund", "hint": ""}])
    assert got["hint"].endswith(" Write **einen**.")
    monkeypatch.setattr(check, "hint", lambda *a, **k: "")
    assert check.line("german", "", "Ich habe ein Hund")["hint"] == "Something here isn't right yet."


def test_spelling_is_no_mistake(monkeypatch):
    said = {"clean": "Nächstes Jahr ziehe ich in die Stadt.", "spelling": [{"mine": "Statt", "right": "Stadt"}], "hint": [], "why": ""}
    monkeypatch.setattr(claude, "run", lambda *a, **k: (dict(said), "sid"))
    got = check.line("german", "", "nachstes jahr ziehe ich in die Statt")
    assert got["right"] and got["slips"] == ["Nächstes", "Jahr", "Stadt"]
    got = check.line("german", "", "nachstes Jahr ziehe ich in der Statt")
    assert not got["right"] and got["hint"] == "1. Write **die**, not *der*.\n2. Spelling: *Stadt*"   # changed without a hint: said anyway
    assert got["marked"] == [{"text": "nachstes Jahr ziehe ich in", "n": ""}, {"text": "der", "n": "1"}, {"text": "Statt", "n": "2"}]
    said |= {"clean": "Nächstes Jahr ziehe ich in die Stadt.", "spelling": [{"mine": "Statt", "right": "Stadt"}, {"mine": "Nachstes", "right": "Nächstes"}],
             "hint": [{"words": ["der"], "text": "Akkusativ."}]}
    got = check.line("german", "", "Nachstes Jahr ziehe ich in der Statt")
    assert got["hint"] == "1. Spelling: *Nächstes*, *Stadt*\n2. Akkusativ."                # in the sentence's order


def test_a_word_still_wrong_after_a_hint_is_written_out(monkeypatch):
    said, sent = {"spelling": [], "why": ""}, []
    monkeypatch.setattr(claude, "run", lambda prompt, **k: (sent.append(prompt), (dict(said), "sid"))[1])
    said |= {"clean": "Wir haben Bücher gelesen.", "hint": [{"words": ["Buchen"], "text": "The plural of *das Buch* takes another ending."}]}
    one = check.line("german", "We read books.", "Wir haben Buchen gelesen.")
    assert one["hint"] == "1. The plural of *das Buch* takes another ending." and "last try" not in sent[0]
    tries = [{"mine": "Wir haben Buchen gelesen."} | one]
    said["hint"][0]["words"] = ["Büche"]                                                    # wrong another way, but the same word
    two = check.line("german", "We read books.", "Wir haben Büche gelesen.", tries)
    assert two["hint"] == "1. The plural of *das Buch* takes another ending. Write **Bücher**."
    assert "Their last try: Wir haben Buchen gelesen." in sent[-1] and sent[-1].endswith("Learner: Wir haben Büche gelesen.")
    said["hint"][0]["text"] = "The plural is *die Bücher*."                                # said already
    assert check.line("german", "", "Wir haben Büche gelesen.", tries)["hint"] == "1. The plural is *die Bücher*."
    said |= {"clean": "Ich bin müde.", "hint": [{"words": ["war"], "text": "It's now, so use the present."}]}
    got = check.line("german", "", "Ich war müde.", [{"mine": "Ich habe müde.", "clean": "Ich bin müde.", "hint": ""}])
    assert got["hint"] == "1. It's now, so use the present. Write **bin**."                  # not alike, but in its place


def test_a_wrong_try_always_says_what_is_wrong(monkeypatch):
    said = {"clean": "Wir haben Bücher gelesen.", "spelling": [], "hint": [], "why": ""}
    monkeypatch.setattr(claude, "run", lambda *a, **k: (dict(said), "sid"))
    got = check.line("german", "", "Wir haben Bücher gelessen.")
    assert not got["right"] and got["hint"] == "1. Write **gelesen**, not *gelessen*."
    assert got["marked"][-1] == {"text": "gelessen.", "n": "1"}
    said["hint"] = [{"words": ["gelessen"], "text": " "}]                                   # a point that says nothing
    assert check.line("german", "", "Wir haben Bücher gelessen.")["hint"] == "1. Write **gelesen**, not *gelessen*."
    said["hint"] = []
    got = check.line("german", "", "Wir haben gelesen Bücher.")
    assert got["hint"].startswith("1. Something here is in the wrong place") and any(x["n"] for x in got["marked"])
    said |= {"clean": "Ich gehe zum Bahnhof.", "hint": [{"words": ["die"], "text": "It's *der Bahnhof*."}]}
    assert check.line("german", "", "Ich gehe zu die Bahnhof.")["hint"] == "1. It's *der Bahnhof*."   # zum isn't given away


def test_corrections_use_the_perfekt_in_german(monkeypatch):
    systems = []
    monkeypatch.setattr(claude, "run", lambda *a, system, **k: (systems.append(system), ({"clean": "x", "spelling": [], "hint": [], "why": ""}, "sid"))[1])
    check.line("german", "I drove.", "x"), check.line("spanish", "I drove.", "x")
    assert "Perfekt" in systems[0] and "Perfekt" not in systems[1]


def test_check_compares_words():
    assert check.same("Es regnet", "es regnet.") and not check.same("Ich habe ein Hund", "Ich habe einen Hund")
    assert check.same("eine grosse Party", "eine große Party") and not check.same("ich hatte", "ich hätte")
    assert check.reason("german", "Wir hatten gern Kuchen.", "Wir hätten gern Kuchen.") == "Umlaut: hätten"
    assert check.same("Nachstes Jahr ist er alter", "Nächstes Jahr ist er älter")                # an umlaut is only spelling
    assert check.sentences("Hallo Tom! Wie geht's?\nBis bald") == ["Hallo Tom!", "Wie geht's?", "Bis bald"]


def test_news_page_and_transcript(monkeypatch):
    player = {"mc": {"streams": [{"media": [{"url": "https://x/a.webs.h264.mp4"}, {"url": "https://x/a.webl.h264.mp4"}]}],
                     "subtitles": [{"sources": [{"url": "https://www.tagesschau.de/video/untertitel-1.xml"}]}],
                     "meta": {"durationSeconds": 480, "broadcastedOnDateTime": "2026-12-22T18:00:00+0000", "synopsis": "A"}}}
    e, = news.episodes(f'<div data-v="{html.escape(json.dumps(player))}"></div><div data-v="not json"></div>')
    assert (e["date"], e["minutes"], e["video"]) == ("2026-12-22", 8, "https://x/a.webl.h264.mp4")
    p = lambda s: f"<tt:p><tt:span>{s}</tt:span></tt:p>"
    long = "Das ist ein Satz mit vielen Wörtern. " * 5
    xml = ('<tt:tt xmlns:tt="http://www.w3.org/ns/ttml">' + p("* Gong * Willkommen. Und nun zur ersten Nachricht:") +
           p("Eins. " + long) + p("Und nun zur nächsten Nachricht: Zwei. " + long) + p("Jetzt kommt das Wetter. Sonne.") + "</tt:tt>")
    monkeypatch.setattr(claude, "run", lambda *a, **k: (_ for _ in ()).throw(claude.Failed("no usage left")))
    s, titles = news.separate(news.sentences(xml))                      # without Claude: by the announcements
    assert titles == ["", ""] and len(s) == 2 and s[0].startswith("Eins.") and s[1].startswith("Zwei.") and "Sonne" not in s[1]
    xml = ('<tt:tt xmlns:tt="http://www.w3.org/ns/ttml">' + p("Willkommen. Und nun zur ersten Nachricht. Eins. " + long) +
           p("Um den Bundesrat geht es auch in der nächsten Nachricht. Zwei. " + long) + p("Nun zur nächsten Nachricht. Drei. " + long) +
           p("Das waren unsere Nachrichten. Und jetzt kommt das Wetter. Sonne.") + "</tt:tt>")
    s, _ = news.separate(news.sentences(xml))                           # announced in other words
    assert [x.split()[0] for x in s] == ["Eins.", "Zwei.", "Drei."] and all(x.endswith("Wörtern.") for x in s)
    xml = ('<tt:tt xmlns:tt="http://www.w3.org/ns/ttml"><tt:p begin="00:00:03.000" end="00:00:04.360"><tt:span>* Gong *</tt:span></tt:p>'
           '<tt:p begin="00:00:05.000" end="00:00:06.000" /><tt:p begin="01:02:03.400" end="01:02:05.000">\n <tt:span>Willkommen  zur</tt:span>\n '
           '<tt:br />\n <tt:span>tagesschau.</tt:span></tt:p></tt:tt>')
    assert news.captions(xml) == [{"start": 3723.4, "end": 3725.0, "text": "Willkommen zur\ntagesschau."}]
    assert "01:02:03.400 --> 01:02:05.000" in news.vtt(news.captions(xml))
    with pytest.raises(news.Unavailable):
        news._get("https://example.com/x.xml")


def test_claude_separates_the_articles(monkeypatch):
    long = ["Das ist ein Satz mit vielen Wörtern und noch mehr Wörtern."] * 3
    said = ["Willkommen.", "Und nun zur ersten Nachricht.", "Eins.", *long, "Wir schauen jetzt nach Peru.", "Zwei.", *long,
            "Und nun zur nächsten Nachricht.", "Drei.", *long, "Und jetzt kommt das Wetter.", "Sonne."]
    a, b, d = (3, 6), (8, 11), (13, 16)
    prompts = []

    def split(*parts):
        def run(prompt, **k):
            prompts.append(prompt)
            return {"articles": [{"first": x, "last": y, "title": f"T{x}"} for x, y in parts]}, "sid"
        monkeypatch.setattr(claude, "run", run)
        s, titles = news.separate(said)
        return [x.split()[0] for x in s], titles
    assert split(a, b, d) == (["Eins.", "Zwei.", "Drei."], ["T3", "T8", "T13"])   # the one announced in new words too
    assert prompts[0].splitlines()[2] == "3. Eins."
    known = (["Eins.", "Drei."], ["", ""])
    assert split(a, b) == known                                         # one that was announced is missing
    assert split(a, (8, 16)) == known                                   # runs on into the next one
    assert split(a, b, (13, 18)) == known                               # the weather too
    assert split(a, (5, 11), d) == known and split(a, b, (13, 99)) == known and split() == known


def test_a_topic_is_one_line():
    day = lambda n, topic, light=False, test=False: {"date": TUE + timedelta(days=n), "topic": topic, "light": light, "test": test}
    out = runs([day(0, "A"), day(1, "A"), day(2, None, light=True), day(3, "A"), day(4, None, test=True)])
    assert [(r["topic"], r["test"], (r["first"] - TUE).days, (r["last"] - TUE).days) for r in out] == [
        ("A", False, 0, 3), (None, True, 4, 4)]
