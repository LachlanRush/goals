"""The feedback box at the end of every page: a ticket for goals in idle-code, with the page it's from."""
import json

import pytest

from goals import jobs
from test_project import AT, builder, c   # noqa: F401
from test_web import client, fake, now  # noqa: F401

NOTE = {"text": " Größer, bitte\r\n<b> & so ", "page": "/goals/1", "title": "Cloud security · Goals"}


def test_a_note_is_a_ticket_for_goals(client, c, builder):   # noqa: F811
    r = client.post("/feedback", data=NOTE)          # the goal's own project is bank-security
    assert r.status_code == 200 and r.json() == {"sent": True}
    (path, form), = builder.posts
    assert path == "/api/tickets" and form["project"] == ["goals"] and form["text"] == ["Größer, bitte\n<b> & so"]
    assert json.loads(form["context"][0]) == {"page": "/goals/1", "title": "Cloud security"}
    assert client.post("/feedback", data=NOTE | {"text": " \n"}).status_code == 400 and len(builder.posts) == 1


def test_when_it_cant_be_sent(client, builder):   # noqa: F811
    builder.how = "422"
    r = client.post("/feedback", data=NOTE)
    assert r.status_code == 503 and r.json()["detail"] == "idle-code said no (422: No project called that)"
    builder.stop()
    r = client.post("/feedback", data=NOTE)
    assert r.status_code == 503 and r.json()["detail"] == "idle-code isn't answering"
    builder.start()
    assert not builder.posts


@pytest.mark.parametrize("how, arrived", [("hangs up", 1), ("500", 0)])
def test_no_answer_may_have_arrived(client, builder, how, arrived):   # noqa: F811
    builder.how = how
    assert client.post("/feedback", data=NOTE).status_code == 504 and len(builder.posts) == arrived


def test_on_every_page_and_in_no_other_form(client, c, builder):   # noqa: F811
    for url, title in [("/", "Today"), ("/week", "Week"), ("/goals", "Goals"), ("/goals/1", "Cloud security"), ("/run/1", "Cloud security"),
                       (AT, "Landing zone · Cloud security"), ("/tests/1", None)]:
        r = client.get(url)
        main, after = r.text.split("</main>")
        assert r.url.path == url and 'action="/feedback"' not in main and after.count('action="/feedback"') == 1
        assert f'name="page" value="{url}"' in after
        assert title is None or f'name="title" value="{title}' in after


def test_a_page_that_waits_leaves_the_reload_to_the_box(client, c, monkeypatch):   # noqa: F811
    monkeypatch.setattr(jobs, "busy", lambda key: True)
    page = client.get("/goals/1").text
    assert '<meta name="reload" content="5">' in page and "http-equiv" not in page


def test_enter_is_the_same_on_every_page(client, c, builder):   # noqa: F811
    """enter.js presses a form's first button, as a browser does from a one-line box: in a decision, never Discard."""
    from test_project import draft
    draft(c)
    for url in ("/", "/week", "/goals", "/goals/1", "/run/1", AT, "/tests/1"):
        assert client.get(url).text.count('src="/static/enter.js') == 1
    first = lambda: client.get(AT).text.split('class="next stack draft"')[1].split("<button")[1]   # noqa: E731
    assert first().startswith(' class="btn primary">Send to bank-security')
    c.execute("UPDATE goals SET project = ''")
    assert first().startswith(" hidden disabled>")
