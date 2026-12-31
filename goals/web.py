"""The pages. Plain forms that post and redirect back; the session chat and test drafts use a little JavaScript."""
from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta
from itertools import groupby
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import check, claude, coach, core, dayplan, db, idle, jobs, ladder, llm, news, pace, parts, project, python, sprint, tutor
from . import days as D

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.globals.update(amount_text=core.amount_text, mins_input=core.mins_input, mins_short=core.mins_short, DAYS=D.DAYS,
                             DAY_NAMES=D.DAY_NAMES, date=date, KINDS=ladder.KINDS,
                             # in their URLs, so an old cached one isn't used
                             V=int(max(f.stat().st_mtime for f in (HERE / "static").glob("*.*s"))))

ERROR = "\x00"   # in a streamed reply: it failed here, and the rest is the reason
DONE = "\x01"    # at the end of one: how many of the lesson's questions are covered, of how many


def back(url: str = "/") -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def found(x):
    if x is None:
        raise HTTPException(404)
    return x


def iso(text: str) -> date:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise HTTPException(400, f"Couldn't read {text!r} as a date (like 2027-01-10)")


def minutes(text: str) -> int:
    """'45', '1:30', '1h30', '1.5h', '90m', '1 hour 30 mins' -> minutes."""
    t = re.sub(r"hours?|hrs?", "h", re.sub(r"(minutes?|mins)$", "m", text.strip().lower().replace(" ", "")))
    try:
        if ":" in t:
            h, m = t.split(":", 1)
            return int(h or 0) * 60 + int(m or 0)
        if "h" in t:
            h, m = t.split("h", 1)
            return round(float(h or 0) * 60) + int(m.rstrip("min") or 0)
        return int(float(t.rstrip("min")))
    except ValueError:
        raise HTTPException(400, f"Couldn't read {text!r} as minutes")


def count(text: str) -> int:
    """'3', '3x' -> 3."""
    if not (m := re.fullmatch(r"\s*(\d{1,3})\s*[x×]?\s*", text)):
        raise HTTPException(400, f"Couldn't read {text!r} as a number")
    return int(m[1])


def typed(name: str, time: str, unit: str) -> int:
    """What's typed into a +, checked: how many minutes. A number by itself is in the unit picked; 1h30 says its own."""
    time = time.strip().replace(",", ".")
    n = minutes(time + "h" if unit == "hours" and re.fullmatch(r"[\d.]+", time) else time)
    if not name.strip() or not 0 < n <= 24 * 60:
        raise HTTPException(400, "It needs a name, and a time like 45 or 1h30")
    return n


def nice_date(s: str | None) -> str:
    if not s:
        return ""
    d = date.fromisoformat(s[:10])
    if abs((d - D.today()).days) > 150:
        return f"{d.day} {d.strftime('%b %Y')}"
    return f"{D.DAY_NAMES[d.weekday()][:3]} {d.day} {d.strftime('%b')}"


def clock(m: int) -> str:
    """Minutes after midnight -> '9 am', '5:30 pm'."""
    h, rest = divmod(m, 60)
    return f"{(h - 1) % 12 + 1}{f':{rest:02d}' if rest else ''} {'am' if h % 24 < 12 else 'pm'}"


def runs(days: list[dict]) -> list[dict]:
    """What a sprint covers, in order, each from its first day to its last: {topic, test, first, last}."""
    out = []
    for (topic, test), group in groupby((d for d in days if not d["light"]), key=lambda d: (d["topic"], d["test"])):
        dates = [d["date"] for d in group]
        out.append({"topic": topic, "test": test, "first": dates[0], "last": dates[-1]})
    return out


templates.env.filters["nice_date"] = nice_date
templates.env.filters["clock"] = clock
templates.env.filters["fromjson"] = json.loads
templates.env.globals.update(changed=check.changed, current=sprint.current, place=sprint.place)
templates.env.globals.update(ticket_link=idle.link, FIELDS=project.FIELDS, STATES=project.STATES)


def create_app() -> FastAPI:
    app = FastAPI(title="goals", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    def page(request: Request, template: str, **ctx) -> HTMLResponse:
        return templates.TemplateResponse(request, template, ctx)

    # --- today -------------------------------------------------------------------------------------------------

    def today_page(request: Request, c, note: str = "", problem: bool = False) -> HTMLResponse:
        d = D.today()
        core.day(c, d)
        jobs.kick(c)
        jobs.warm(c, d)
        return page(request, "today.html", today=d, goals=core.goals(c),
                    plan=dayplan.view(c, d, d), note=note, problem=problem,
                    OPEN=dayplan.OPEN, CLOSE=dayplan.CLOSE, nav="today")

    @app.get("/", response_class=HTMLResponse)
    def today(request: Request):
        return today_page(request, db.connect())

    @app.post("/slots", response_class=HTMLResponse)
    def slots(request: Request, day: str = Form(...), goal_id: int = Form(...), task: str = Form(""),
              do: str = Form(...), start: int = Form(0)):
        """A change to the day plan. Answers with the whole page; dayplan.js takes the list and the plan from it."""
        c, d = db.connect(), D.today()
        if iso(day) != d:
            raise HTTPException(400, "It's a new day: reload the page")
        note, problem = None, False
        core.day(c, d)
        try:
            if do == "place":
                dayplan.place(c, d, goal_id, task, start, d)
            elif do == "remove":
                dayplan.unplace(c, d, goal_id, task, d)
            else:
                raise HTTPException(400, f"Can't {do!r}")
        except dayplan.NoRoom as e:
            note, problem = str(e), True
        return today_page(request, c, note or "", problem)

    @app.get("/reminders.json")
    def reminders():
        """For the phone app, which sets its own alarms from it."""
        c, d = db.connect(), D.today()
        core.day(c, d)
        return dayplan.reminders(c, d)

    @app.get("/plan.json")
    def plan(day: str = Query("", alias="date")):
        """For the focus app: which goals today or tomorrow has, for how long, and whether they're done. Nothing else."""
        c, today = db.connect(), D.today()
        d = iso(day) if day.strip() else today
        if d not in (today, today + timedelta(days=1)):
            raise HTTPException(404, "Only today and tomorrow")
        if d == today:
            core.day(c, d)
        return {"date": d.isoformat(), "goals": dayplan.planned(c, d, today)}

    @app.post("/items/{item_id}/done")
    def done(item_id: int, amount: str = Form(""), note: str = Form(""), to: str = Form("/")):
        c, d = db.connect(), D.today()
        n = minutes(amount) if amount.strip() else None
        it = found(core.item(c, item_id))
        if tutor.is_session(it):
            tutor.finish(c, it, d)
        else:
            core.complete(c, item_id, d, n, note=note.strip())
        jobs.kick(c)   # a learning session: its note and weak points
        return back(to)

    @app.post("/items/{item_id}/undo")
    def undo(item_id: int):
        core.undo(db.connect(), item_id, D.today())
        return back()

    @app.get("/run/{goal_id}")
    def run(request: Request, goal_id: int):
        """Today's work on a goal: a sprint's day wherever it's up to, a lesson or a test, or the goal's parts."""
        c, d = db.connect(), D.today()
        core.day(c, d)
        if (g := with_parts(c, goal_id)):
            jobs.kick(c)
            jobs.warm(c, d, goal_id)
            on, half = python.ready(c, goal_id), tutor.next_topic(c, goal_id, d)
            return page(request, "parts.html", g=g, topic=half, python=on, nav="today", proj=project_card(c, g), **dayplan.parts_today(c, d, goal_id),
                        python_done=python.last_done(c, goal_id, d))
        steps = sprint.run(c, goal_id, d)
        if steps:
            return back(f"/items/{next((s for s in steps if not s['done']), steps[0])['id']}")
        item = dayplan.item_for(c, d, goal_id)
        return back(f"/items/{item}" if item else "/")

    def with_parts(c, goal_id: int):
        """The goal, if it has parts and is in use."""
        g = core.goal(c, goal_id)
        return g if g and g["active"] and parts.of(c, goal_id) else None

    @app.get("/run/{goal_id}/session")
    def run_session(goal_id: int):
        """The lessons' part of a goal with parts: today's lesson, or the test when one's due."""
        c, d = db.connect(), D.today()
        core.day(c, d)
        return back(f"/items/{dayplan.open_session(c, d, goal_id)}" if with_parts(c, goal_id) else "/")

    @app.post("/parts/{part_id}")
    def log_part(part_id: int, on: str = Form("")):
        """One of a part, ticked by hand, or not done after all."""
        c, d = db.connect(), D.today()
        p = found(c.execute("SELECT * FROM parts WHERE id = ? AND NOT app", (part_id,)).fetchone())
        core.day(c, d)
        parts.log(c, p, d, bool(on))
        return back(f"/run/{p['goal_id']}")

    @app.post("/active")
    def active(key: str = Form(...), seconds: int = Form(...)):
        """Time at the screen, for what isn't finished yet (active.js)."""
        c, (kind, _, n) = db.connect(), key.partition(":")
        still = {"item": "SELECT 1 FROM items WHERE id = ? AND state = 'todo'", "python": "SELECT 1 FROM python_lessons WHERE id = ? AND state != 'done'",
                 "project": "SELECT 1 FROM goals WHERE id = ? AND kind = 'learning'"}.get(kind)
        if still and n.isdecimal() and 0 < seconds <= 3600 and c.execute(still, (int(n),)).fetchone():
            pace.add(c, key, seconds)
        return Response(status_code=204)

    @app.post("/tick")
    def tick(goal_id: int = Form(...), on: str = Form("")):
        c, d = db.connect(), D.today()
        core.day(c, d)
        dayplan.tick(c, d, goal_id, bool(on))
        jobs.kick(c)
        return back()

    def home(c, goal_id: int) -> tuple[str, str]:
        """Where a session or a test was opened from, to go back to: (address, name)."""
        g = with_parts(c, goal_id)
        return (f"/run/{goal_id}", g["name"]) if g else ("/", "Today")

    # --- a lesson with the local model -----------------------------------------------------------------------

    @app.get("/items/{item_id}", response_class=HTMLResponse)
    def session(request: Request, item_id: int):
        c = db.connect()
        it = found(core.item(c, item_id))
        if it["test_id"]:
            return back(f"/tests/{it['test_id']}")
        if it["task"]:
            return task_page(request, c, it)
        if it["kind"] != "learning":
            return back("/")
        jobs.kick(c)
        if it["state"] == "todo":
            tutor.open_ready(c, it)
            if tutor.messages(c, item_id):
                jobs.warm(c, D.today(), it["goal_id"])
        it = core.item(c, item_id)
        planning = jobs.state(c, f"goal:{it['goal_id']}")
        return page(request, "item.html", it=it, home=home(c, it["goal_id"]), said=tutor.messages(c, item_id),
                    L=ladder.learning(c, it["goal_id"]), answered=tutor.answered(c, item_id), w=tutor.work(it),
                    covered=tutor.covered_so_far(tutor.work(it)), next=dayplan.next_part(c, D.today(), it["goal_id"]) if it["state"] == "done" else None,
                    # its lessons are being written: it waits for them, unless it has begun
                    planning=planning if planning["busy"] and it["state"] == "todo" and not it["work"] and not tutor.messages(c, item_id) else None,
                    note=c.execute("SELECT text FROM notes WHERE item_id = ?", (item_id,)).fetchone(),
                    job=jobs.state(c, f"item:{item_id}"), nav="today")

    @app.post("/items/{item_id}/say")
    def say(item_id: int, text: str = Form("")):
        """The learner's turn (empty: start the session, or answer again after a failed reply); the tutor's reply
        streams back as plain text. Only a whole reply is kept: one that broke off is asked for again. The reply after the last
        question is covered ends the lesson."""
        c = db.connect()
        it = found(core.item(c, item_id))
        if it["state"] != "todo" or it["kind"] != "learning":
            raise HTTPException(409, "This session is finished.")
        said = tutor.messages(c, item_id)
        if text.strip():
            c.execute("INSERT INTO session_messages (item_id, role, text) VALUES (?, 'user', ?)", (item_id, text.strip()))
        elif said and said[-1]["role"] == "assistant":
            raise HTTPException(400, "Nothing to send.")
        c.close()
        d = D.today()

        def reply():
            parts, c = [], db.connect()
            try:
                if not said and not text.strip():   # the page came before its first message was written
                    until = time.monotonic() + 60
                    while jobs.busy(f"opening:{it['goal_id']}") and time.monotonic() < until:
                        time.sleep(0.2)
                    if ready := tutor.open_ready(c, it):
                        n, of = tutor.covered_so_far(tutor.work(core.item(c, item_id)))
                        c.close()
                        yield f"{ready}{DONE}{n}/{of}"
                        return
                tutor.begin(c, it)
                tutor.judge(c, it)
                msgs = tutor.session_prompt(c, core.item(c, item_id), d)
                c.close()
                for p in llm.stream(msgs):
                    parts.append(p)
                    yield p
            except llm.Unavailable as e:
                yield f"{ERROR}{e}"
                return
            if not parts:
                yield f"{ERROR}The local model said nothing"
                return
            w = db.connect()
            w.execute("INSERT INTO session_messages (item_id, role, text) VALUES (?, 'assistant', ?)",
                      (item_id, "".join(parts).strip()))
            now = core.item(w, item_id)
            n, of = tutor.covered_so_far(tutor.work(now))
            if of and n == of and tutor.finish(w, now, D.today()):
                jobs.kick(w)
            w.close()
            if of:
                yield f"{DONE}{n}/{of}"

        return StreamingResponse(reply(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # --- Python --------------------------------------------------------------------------------------------------------

    @app.get("/run/{goal_id}/python", response_class=HTMLResponse)
    def run_python(request: Request, goal_id: int):
        """The lesson to do now; while it's being written, a page that waits for it."""
        c, d = db.connect(), D.today()
        core.day(c, d)
        g = with_parts(c, goal_id)
        if not g or not parts.find(c, goal_id, "python"):
            return back(f"/run/{goal_id}")
        if L := python.ready(c, goal_id):
            return back(f"/python/{L['id']}")
        jobs.kick(c)
        if L := python.ready(c, goal_id):
            return back(f"/python/{L['id']}")
        return page(request, "python.html", L=None, home=home(c, goal_id), job=jobs.state(c, f"python:{goal_id}"), to=f"/run/{goal_id}/python", nav="today")

    @app.get("/python/{lesson_id}", response_class=HTMLResponse)
    def python_page(request: Request, lesson_id: int):
        c, d = db.connect(), D.today()
        L = python.lesson(c, lesson_id)
        if not L:   # its answers didn't work, so another one is written
            return back("/")
        return page(request, "python.html", L=L, data=python.shown(L), home=home(c, L["goal_id"]), nav="today",
                    next=dayplan.next_part(c, d, L["goal_id"]) if L["state"] == "done" else None)

    @app.get("/python/{lesson_id}/answers")
    def python_answers(lesson_id: int):
        L = found(python.lesson(db.connect(), lesson_id))
        if L["state"] != "new":
            raise HTTPException(409, "The lesson has begun")
        return python.answers(L)

    @app.post("/python/{lesson_id}/{action}")
    def python_step(lesson_id: int, action: str, i: int | None = Form(None), step: int | None = Form(None), code: str = Form(""),
                    text: str = Form(""), passed: str = Form(""), bad: str = Form("")):
        """Something done in a lesson (python.js). Most answer with the lesson as the page may have it."""
        c = db.connect()
        L = found(python.lesson(c, lesson_id))
        if i is not None and not 0 <= i < len(L["content"]["exercises"]):
            raise HTTPException(404)
        if action != "tried" and L["state"] != "open" or i is None and action in ("checked", "hint", "answer", "say", "read"):
            raise HTTPException(409, "This lesson isn't open")
        code = code.replace("\r\n", "\n")[:20000]
        try:
            if action == "tried":
                if not python.tried(c, L, [int(x) for x in bad.split(",") if x.strip().isdecimal()]):
                    jobs.kick(c)
                    return {"again": f"/run/{L['goal_id']}/python"}
            elif action == "save":
                python.save(c, lesson_id, step, i, code)
            elif action == "checked":
                python.checked(c, L, i, code, bool(passed))
            elif action == "hint":
                python.hint(c, L, i)
            elif action == "answer":
                if not python.show(c, L, i):
                    raise HTTPException(409, "Try it first")
            elif action == "say" and text.strip():
                python.say(c, L, i, text.strip()[:2000])
            elif action == "ask" and text.strip():
                return {"reply": python.ask(c, L, i, text.strip()[:2000], code)}
            elif action == "read":
                return python.read(c, L, i, code)
            elif action == "finish":
                if not python.finish(c, L, D.today()):
                    raise HTTPException(409, "There's an exercise left")
                jobs.kick(c)
            else:
                raise HTTPException(400, "Nothing to do")
        except claude.Failed as e:
            raise HTTPException(503, f"Claude isn't answering: {str(e)[:200]}")
        return python.shown(python.lesson(c, lesson_id))

    # --- a sprint's tasks ----------------------------------------------------------------------------------------

    def task_page(request: Request, c, it) -> HTMLResponse:
        key = f"item:{it['id']}"
        jobs.kick(c)
        now = core.item(c, it["id"])
        steps = sprint.run(c, it["goal_id"], date.fromisoformat(it["date"])) if it["date"] == D.today().isoformat() else []
        S, w = sprint.get(c, it["goal_id"]), sprint.work(now)
        return page(request, f"task_{it['task']}.html", it=it, w=w, final=sprint.final(S, now, w), keep=sprint.keep(now), kept=sprint.kept(c, now),
                    steps=steps, name=sprint.STEPS[it["task"]],
                    after=sprint.after(steps, it["id"]), S=S,
                    intro=sprint.before_news(c, now, D.today()) if it["task"] == "news" else None, job=jobs.state(c, key),
                    minutes=pace.on(c, D.today(), it["goal_id"], it["task"]), nav="today")

    @app.post("/items/{item_id}/ask", response_class=PlainTextResponse)
    def ask(item_id: int, text: str = Form(...), before: str = Form(""), i: int = Form(0), at: float = Form(0)):
        """A side question, while writing, watching the news or after it: only the answer, shown until the next question (task.js)."""
        c = db.connect()
        it = found(core.item(c, item_id))
        w = sprint.work(it)
        if not (it["task"] == "write" and w.get("step") in ("lines", "memory", "fix") or
                it["task"] == "news" and (0 <= i < len(w["result"]) if w.get("result") else it["state"] == "todo" and w.get("quiz"))):
            raise HTTPException(409, "There's nothing to ask about.")
        try:
            said, noted = sprint.ask(c, it, text, D.today(), before, i, at)
            return PlainTextResponse(said, headers={"X-Kept": "1"} if noted else None)
        except llm.Unavailable as e:
            return PlainTextResponse(f"That didn't work: {e}", 503)

    @app.get("/items/{item_id}/captions.vtt")
    def captions(item_id: int):
        cues = sprint.captions(sprint.work(found(core.item(db.connect(), item_id))))
        return Response(news.vtt(found(cues or None)), media_type="text/vtt", headers={"Cache-Control": "private, max-age=86400"})

    def answers(form) -> dict:
        return {k: str(v)[:20000] for k, v in form.items() if re.fullmatch(r"text|q\d", k)}

    @app.post("/items/{item_id}/draft")
    async def draft(request: Request, item_id: int):
        """What's typed so far, sent as it's typed (task.js). 409 from a page that's out of date."""
        form = await request.form()
        try:
            at = int(str(form.get("at")))
        except ValueError:
            raise HTTPException(400)

        def save() -> bool:
            c = db.connect()
            try:
                found(core.item(c, item_id))
                return sprint.save_draft(c, item_id, str(form.get("keep") or ""), at, answers(form))
            finally:
                c.close()

        return Response(status_code=204 if await run_in_threadpool(save) else 409)

    @app.post("/items/{item_id}/task/{action}")
    async def task(request: Request, item_id: int, action: str):
        """One step of a task. What was typed is kept if the model isn't answering."""
        form = await request.form()
        return await run_in_threadpool(task_step, item_id, action, form)

    def task_step(item_id: int, action: str, form) -> RedirectResponse:
        c, d = db.connect(), D.today()
        it = found(core.item(c, item_id))
        w, text = sprint.work(it), str(form.get("text") or "").strip()
        step, key = (it["task"], w.get("step"), action), sprint.keep(it)
        if it["state"] != "todo":
            return back(f"/items/{item_id}")
        try:
            if it["task"] == "page" and action == "done":
                sprint.finish_page(c, it, [str(x) for x in form.getlist("missed")], d)
                n = sprint.after(sprint.run(c, it["goal_id"], d), item_id)
                return back(f"/items/{n['id']}" if n else "/")
            elif it["task"] == "write" and w.get("step") in ("lines", "fix"):
                line = sprint.current(w)
                if form.get("i") != sprint.place(w):   # an old page
                    pass
                elif "de" in line:
                    if action == "next":
                        sprint.next_line(c, it, d)
                elif action == "answer" and text:
                    sprint.answer_line(c, it, text)
                elif action == "show" and line["tries"]:
                    sprint.show_line(c, it)
            elif step == ("write", "memory", "finish") and text:
                sprint.finish_writing(c, it, text, d)
            elif it["task"] == "news" and action == "start":
                sprint.start_news(c, it, [str(x) for x in form.getlist("right")], [str(x) for x in form.getlist("missed")], d)
            elif it["task"] == "news" and action == "answer":
                if key and form.get("keep") == key:
                    sprint.finish_news(c, it, [str(form.get(f"q{i}") or "").strip() for i in range(len(w["quiz"]))], d,
                                       subtitles=form.get("subtitles") == "1")
                else:   # from a page with an older quiz
                    sprint.save_draft(c, item_id, "", 0, answers(form))
        except llm.Unavailable as e:
            c.close()   # nothing of the failed step is kept but what was typed
            c = db.connect()
            sprint.put(c, item_id, w | {"error": str(e)})
            sprint.save_draft(c, item_id, key, int(time.time() * 1000), answers(form))
            return back(f"/items/{item_id}")
        jobs.kick(c)
        now = sprint.work(core.item(c, item_id))
        if now.pop("error", None):
            sprint.put(c, item_id, now)
        if now.get("step") == "done":
            db.kv_set(c, f"draft:{item_id}", None)
        return back(f"/items/{item_id}")

    @app.get("/book/{name}")
    def book_page(name: str):
        """A page of the learner's own book, from the app's data (never in the repo)."""
        f = db.DATA_DIR / "pages" / name
        if not re.fullmatch(r"[\w-]+\.(jpg|png|webp)", name) or not f.is_file():
            raise HTTPException(404)
        return FileResponse(f, headers={"Cache-Control": "private, max-age=86400"})

    # --- tests ---------------------------------------------------------------------------------------------------

    @app.get("/tests/{test_id}", response_class=HTMLResponse)
    def test_page(request: Request, test_id: int):
        c = db.connect()
        jobs.kick(c)
        t = found(ladder.test(c, test_id))
        g = core.goal(c, t["goal_id"])
        b = ladder.current_block(c, t["goal_id"])
        return page(request, "test.html", t=t, g=g, home=(f"/goals/{g['id']}", g["name"]) if t["kind"] == "diagnostic" else home(c, g["id"]), job=jobs.state(c, f"goal:{t['goal_id']}"),
                    total=sum(max(1, int(q.get("points") or 1)) for q in t["questions"]), PASS=ladder.PASS,
                    next_note=db.kv_get(c, f"block_note:{t['goal_id']}") if b and b["id"] != t["block_id"] else None,
                    L=ladder.learning(c, t["goal_id"]), nav="today" if t["kind"] != "diagnostic" else "goals")

    @app.post("/tests/{test_id}/start")
    def test_start(test_id: int):
        c = db.connect()
        c.execute("UPDATE tests SET started_at = COALESCE(started_at, datetime('now')) WHERE id = ? AND state = 'due'",
                  (test_id,))
        return back(f"/tests/{test_id}")

    @app.post("/tests/{test_id}/submit")
    async def test_submit(request: Request, test_id: int):
        form = await request.form()
        c = db.connect()
        t = found(ladder.test(c, test_id))
        answers = {str(i): str(form.get(f"a{i}") or "").strip() for i in range(len(t["questions"]))}
        ladder.submit(c, test_id, answers)
        jobs.clear(c, f"goal:{t['goal_id']}")
        jobs.kick(c)
        return back(f"/tests/{test_id}")

    # --- the feedback box ----------------------------------------------------------------------------------------

    @app.post("/feedback")
    def feedback(text: str = Form(""), at: str = Form("", alias="page"), title: str = Form("")):
        """A ticket for goals itself, from the box at the end of every page (feedback.js). 503: it wasn't made; 504: it may have been."""
        if not (text := text.replace("\r\n", "\n").strip()):
            raise HTTPException(400, "There's nothing written")
        try:
            idle.send("goals", text, {"page": at, "title": title.removesuffix(" · Goals")})
        except idle.Unavailable as e:
            raise HTTPException(503, str(e))
        except idle.Unsure as e:
            raise HTTPException(504, str(e))
        return {"sent": True}

    # --- background work -----------------------------------------------------------------------------------------

    @app.post("/jobs/retry")
    def retry(key: str = Form(...), to: str = Form("/")):
        c = db.connect()
        jobs.clear(c, key)
        jobs.kick(c)
        return back(to)

    # --- planning the week -------------------------------------------------------------------------------------

    @app.get("/week", response_class=HTMLResponse)
    def week(request: Request):
        c, d = db.connect(), D.today()
        core.day(c, d)
        return page(request, "week.html", week=dayplan.week(c, d), today=d, later=min(d.weekday() + 1, 6), nav="week")

    @app.post("/week", response_class=HTMLResponse)
    def move(request: Request, goal_id: int = Form(...), was: str = Form(""), to: str = Form("")):
        try:
            dayplan.move(db.connect(), goal_id, iso(was) if was else None, iso(to) if to else None, D.today())
        except dayplan.NoRoom as e:
            raise HTTPException(400, str(e))
        return week(request)

    @app.post("/add")
    def add(name: str = Form(...), time: str = Form(...), unit: str = Form("minutes"), day: str = Form(""), to: str = Form("/")):
        """Something to do once: today, from Today's +, or on the day picked on the Week page."""
        c, d, n = db.connect(), D.today(), typed(name, time, unit)
        core.day(c, d)
        try:
            dayplan.add(c, name, n, iso(day) if day else d, d)
        except dayplan.NoRoom as e:
            raise HTTPException(400, str(e))
        return back(to)

    def one_off(c, goal_id: int) -> None:
        if found(core.goal(c, goal_id))["kind"] != "once":
            raise HTTPException(404)

    @app.post("/once/{goal_id}")
    def edit_once(goal_id: int, name: str = Form(...), time: str = Form(...), unit: str = Form("minutes"), day: str = Form(""),
                  to: str = Form("/")):
        """Something added with a +, changed. The day only comes from the Week page."""
        c, d, n = db.connect(), D.today(), typed(name, time, unit)
        one_off(c, goal_id)
        core.day(c, d)
        try:
            dayplan.edit(c, goal_id, name, n, iso(day) if day else None, d)
        except dayplan.NoRoom as e:
            raise HTTPException(400, str(e))
        return back(to)

    @app.post("/once/{goal_id}/delete")
    def delete_once(goal_id: int, to: str = Form("/")):
        c = db.connect()
        one_off(c, goal_id)
        core.remove_once(c, goal_id)
        return back(to)

    @app.post("/entries/{entry_id}/delete")
    def delete_entry(entry_id: int, to: str = Form("/")):
        core.delete_entry(db.connect(), entry_id, D.today())
        return back(to)

    # --- goals -------------------------------------------------------------------------------------------------

    @app.get("/goals", response_class=HTMLResponse)
    def goals_page(request: Request):
        c = db.connect()
        states = {r["goal_id"]: r["state"] for r in c.execute("SELECT goal_id, state FROM learning")}
        ends = {r["goal_id"]: r["test_date"] for r in c.execute("SELECT goal_id, test_date FROM sprints")}
        return page(request, "goals.html", goals=core.goals(c, active_only=False), states=states, ends=ends,
                    split={r[0] for r in c.execute("SELECT DISTINCT goal_id FROM parts")}, nav="goals")

    def goal_fields(name, kind, unit, weekly_amount, days, session_minutes) -> dict:
        if kind not in ("target", "learning") or unit not in ("times", "minutes"):
            raise HTTPException(400, "kind is target or learning; unit is times or minutes")
        unit = "times" if kind == "learning" else unit
        return {"name": name, "kind": kind, "unit": unit,
                "weekly_amount": count(weekly_amount) if unit == "times" else minutes(weekly_amount),
                "default_days": ",".join(days),
                "session_minutes": minutes(session_minutes) or None if session_minutes.strip() else None}

    @app.post("/goals")
    def add_goal(name: str = Form(...), kind: str = Form("target"), unit: str = Form("times"),
                 weekly_amount: str = Form("0"), days: list[str] = Form([]), session_minutes: str = Form("")):
        c = db.connect()
        if kind == "learning":   # set up with Claude first; it goes on the list once its plan is approved
            gid = core.add_goal(c, name=name, kind="learning", unit="times", weekly_amount=0)
            c.execute("UPDATE goals SET active = 0 WHERE id = ?", (gid,))
            ladder.ensure(c, gid)
            return back(f"/goals/{gid}")
        gid = core.add_goal(c, **goal_fields(name, kind, unit, weekly_amount, days, session_minutes))
        return back("/goals")

    @app.get("/goals/{goal_id}", response_class=HTMLResponse)
    def goal_page(request: Request, goal_id: int):
        c = db.connect()
        g = found(core.goal(c, goal_id))
        ctx = {}
        if g["kind"] == "sprint":
            jobs.kick(c)
            S = sprint.get(c, goal_id)
            return page(request, "sprint.html", g=g, S=S, days=runs(sprint.schedule(c, S, D.today())), today=D.today(),
                        plan_text=sprint.format_plan(S["plan"]), weak=core.weak_points(c, goal_id),
                        words=core.words(c, goal_id), heard=sprint.understood(c, goal_id), resolved=core.weak_points(c, goal_id, resolved=True), tests=ladder.tests(c, goal_id),
                        job=jobs.state(c, f"goal:{goal_id}"), nav="goals",
                        texts=c.execute("SELECT * FROM sprint_texts WHERE goal_id = ? AND used IS NULL ORDER BY id",
                                        (goal_id,)).fetchall())
        if g["kind"] == "learning":
            jobs.kick(c)
            d = D.today()
            L = ladder.ensure(c, goal_id)
            b = ladder.current_block(c, goal_id)
            ctx = dict(L=L, proj=project_card(c, g), parts=parts.of(c, goal_id), over=ladder.too_many(c, goal_id, d) if L["state"] == "active" else 0, chat=coach.chat(c, goal_id), job=jobs.state(c, f"goal:{goal_id}"),
                       skills=ladder.skills(c, goal_id), stages=ladder.stages(c, goal_id), block=b,
                       weeks=ladder.block_weeks(c, b["id"]) if b else [], focus=ladder.week_focus(c, goal_id, d),
                       tests=ladder.tests(c, goal_id), this_week=D.week_start(d).isoformat(),
                       diag=ladder.test(c, c.execute("SELECT COALESCE(MAX(id), 0) FROM tests WHERE goal_id = ? AND "
                                                     "kind = 'diagnostic'", (goal_id,)).fetchone()[0]),
                       next_test=c.execute("SELECT * FROM tests WHERE goal_id = ? AND kind != 'diagnostic' AND "
                                           "state != 'marked' ORDER BY date LIMIT 1", (goal_id,)).fetchone(),
                       block_note=db.kv_get(c, f"block_note:{goal_id}"),
                       notes=c.execute("SELECT * FROM notes WHERE goal_id = ? ORDER BY id DESC LIMIT 8",
                                       (goal_id,)).fetchall())
        else:
            s = D.week_start(D.today())
            ctx = dict(amount=g["active"] and core.week_amount(c, goal_id, s), done=core.progress(c, goal_id, s),
                       entries=[e for e in core.entries(c, s) if e["goal_id"] == goal_id])
        return page(request, "goal.html", g=g, nav="goals", **ctx)

    def edit_parts(c, g, amount: int, typed: list[tuple[str, str, str]]) -> int:
        """The parts from the goal's settings, the lessons' first. Gives the goal's week: with parts, how many days it's on."""
        rows = [{"id": int(i) if i.isdigit() else None, "name": " ".join(name.split()), "times": count(n)} for i, name, n in typed]
        if len(rows) > 1 and not all(r["name"] and 0 < r["times"] <= 14 for r in rows):
            raise HTTPException(400, "Each part needs a name, and how many a week")
        before = [tuple(p) for p in parts.of(c, g["id"])]
        parts.save(c, g["id"], rows)
        if before != [tuple(p) for p in parts.of(c, g["id"])]:
            dayplan.resettle(c, g["id"], D.today())
        return parts.most(c, g["id"]) or amount

    @app.post("/goals/{goal_id}")
    def edit_goal(goal_id: int, name: str = Form(...), kind: str = Form(...), unit: str = Form(...),
                  weekly_amount: str = Form("0"), days: list[str] = Form([]), session_minutes: str = Form(""),
                  active: str = Form(""), part_id: list[str] = Form([]), part_name: list[str] = Form([]),
                  part_times: list[str] = Form([]), has_parts: str = Form(""), idle_project: str = Form("")):
        c = db.connect()
        old, new = found(core.goal(c, goal_id)), goal_fields(name, kind, unit, weekly_amount, days, session_minutes)
        if not re.fullmatch(r"[\w.-]*", idle_project := idle_project.strip()):
            raise HTTPException(400, "An idle-code project is one word, like bank-security")
        if has_parts and new["kind"] == "learning":
            new["weekly_amount"] = edit_parts(c, old, new["weekly_amount"], list(zip(part_id, part_name, part_times)))
        core.update_goal(c, goal_id, **new, active=bool(active))
        if has_parts and new["kind"] == "learning":
            c.execute("UPDATE goals SET project = ? WHERE id = ?", (idle_project, goal_id))
        if (old["weekly_amount"], old["unit"]) != (new["weekly_amount"], new["unit"]):
            core.set_amount(c, goal_id, new["weekly_amount"], D.today())
        if D.parse_days(old["default_days"]) != D.parse_days(core.goal(c, goal_id)["default_days"]):
            dayplan.refill(c, goal_id, D.today())
        return back(f"/goals/{goal_id}")

    # --- a goal's project ------------------------------------------------------------------------------------------

    def with_project(c, goal_id: int):
        g = found(core.goal(c, goal_id))
        return g if project.on(c, g) else None

    def project_card(c, g) -> dict | None:
        """What the goal's other pages say of its project."""
        if not project.on(c, g):
            return None
        waits = project.unfinished(c, g["id"])
        return {"now": project.current(c, g["id"]), "milestones": project.milestones(c, g["id"]), "drafts": len(project.drafts(c, g["id"])),
                "asks": any(d["ticket_state"] == "waiting" for d in waits), "building": any(d["ticket_state"] == "building" for d in waits)}

    @app.get("/goals/{goal_id}/project", response_class=HTMLResponse)
    def project_page(request: Request, goal_id: int, quiet: str = ""):
        """The current milestone, the chat about it and the decisions. `quiet`: project.js seeing whether what's going on is over."""
        c = db.connect()
        g = with_project(c, goal_id)
        if not g:
            return back(f"/goals/{goal_id}")
        jobs.kick(c)
        if not quiet:
            jobs.look(c)
        going = project.sending(c, goal_id)
        ms = project.milestones(c, goal_id)
        return page(request, "project.html", g=g, home=(f"/run/{goal_id}" if with_parts(c, goal_id) else f"/goals/{goal_id}"),
                    milestones=ms, now=project.current(c, goal_id), said=project.chat(c, goal_id), unanswered=project.unanswered(c, goal_id),
                    drafts=project.drafts(c, goal_id), going=going, sent=project.sent(c, goal_id), waits=project.unfinished(c, goal_id),
                    job=jobs.state(c, f"project:{goal_id}"), down=db.kv_get(c, "idle_down"), nav="goals",
                    busy=jobs.busy(f"project:{goal_id}") or jobs.busy(project.CHECK) or any(d["state"] == "sending" for d in going))

    @app.post("/goals/{goal_id}/project/say")
    def project_say(goal_id: int, text: str = Form("")):
        c = db.connect()
        if found(with_project(c, goal_id)) and text.strip():
            project.say(c, goal_id, text)
            jobs.clear(c, f"project:{goal_id}")
            jobs.kick(c)
        return back(f"/goals/{goal_id}/project?quiet=1")

    @app.post("/goals/{goal_id}/milestones")
    def edit_milestones(goal_id: int, m_id: list[str] = Form([]), m_title: list[str] = Form([]), m_detail: list[str] = Form([])):
        """All of them, in their order. One without a name goes."""
        c = db.connect()
        found(with_project(c, goal_id))
        with c:
            c.execute("BEGIN IMMEDIATE")
            project.save_milestones(c, goal_id, [
                {"id": int(i) if i.isdigit() else None, "title": " ".join(t.split()), "detail": d.replace("\r\n", "\n").strip()}
                for i, t, d in zip(m_id, m_title, m_detail) if t.strip()])
        return back(f"/goals/{goal_id}/project")

    @app.post("/milestones/{milestone_id}/done")
    def milestone_done(milestone_id: int, on: str = Form("")):
        c = db.connect()
        m = found(c.execute("SELECT * FROM milestones WHERE id = ?", (milestone_id,)).fetchone())
        if bool(on) != bool(m["done_at"]):
            c.execute("UPDATE milestones SET done_at = ? WHERE id = ?", (D.today().isoformat() if on else None, milestone_id))
            project.step(c, m["goal_id"], f"milestone {milestone_id}", bool(on))
        return back(f"/goals/{m['goal_id']}/project")

    @app.post("/decisions/{decision_id}/{action}")
    def decide(decision_id: int, action: str, title: str = Form(""), decided: str = Form(""), why: str = Form(""),
               gives_up: str = Form(""), build: str = Form(""), ticket: str = Form("")):
        """A decision that's written up: its text saved as it's typed, sent to be built, or thrown away. `again` and `arrived` are
        for one that got no answer."""
        c = db.connect()
        d = found(project.decision(c, decision_id))
        values = {"title": " ".join(title.split()), "decided": decided, "why": why, "gives_up": gives_up, "build": build}
        if action == "save":
            project.edit(c, decision_id, values)
            return Response(status_code=204)
        if action == "send":
            if not (values["title"] and build.strip()):
                raise HTTPException(400, "It needs a name, and what to build")
            project.send(c, decision_id, values)
        elif action == "again":
            project.send(c, decision_id, again=True)
        elif action == "arrived":
            if not ticket.strip().isdecimal():
                raise HTTPException(400, "It needs the ticket's number")
            project.found_it(c, decision_id, int(ticket))
        elif action == "discard":
            project.discard(c, decision_id)
        else:
            raise HTTPException(404)
        jobs.look(c)
        return back(f"/goals/{d['goal_id']}/project?quiet=1")

    @app.post("/sprints")
    def add_sprint(name: str = Form(...), test_date: str = Form(...), language: str = Form("")):
        return back(f"/goals/{sprint.add(db.connect(), name, D.today(), iso(test_date), language)}")

    @app.post("/goals/{goal_id}/sprint")
    def edit_sprint(goal_id: int, name: str = Form(...), start_date: str = Form(...), test_date: str = Form(...),
                    light: str = Form(""), language: str = Form(""), cards: str = Form(""), news: str = Form(""),
                    plan: str = Form(""), active: str = Form("")):
        c = db.connect()
        found(sprint.get(c, goal_id))
        try:
            groups = sprint.parse_plan(plan)
        except ValueError as e:
            raise HTTPException(400, str(e))
        c.execute("UPDATE goals SET name = ?, active = ? WHERE id = ?", (name.strip(), int(bool(active)), goal_id))
        c.execute("UPDATE tests SET date = ? WHERE goal_id = ? AND state = 'due'", (iso(test_date).isoformat(), goal_id))
        sprint.save(c, goal_id, D.today(), start_date=iso(start_date).isoformat(), test_date=iso(test_date).isoformat(),
                    light=[iso(x).isoformat() for x in re.split(r"[,\s]+", light) if x], language=language.strip().lower(),
                    cards=cards.strip(), news=int(bool(news)), plan=groups)
        return back(f"/goals/{goal_id}")

    @app.post("/goals/{goal_id}/texts")
    def add_text(goal_id: int, text: str = Form(...)):
        c = db.connect()
        found(sprint.get(c, goal_id))
        sprint.add_text(c, goal_id, text, D.today())
        return back(f"/goals/{goal_id}")

    @app.post("/texts/{text_id}/delete")
    def delete_text(text_id: int, to: str = Form("/goals")):
        db.connect().execute("DELETE FROM sprint_texts WHERE id = ? AND used IS NULL", (text_id,))
        return back(to)

    @app.post("/goals/{goal_id}/carry-on")
    def carry_on(goal_id: int, name: str = Form(...)):
        c = db.connect()
        found(sprint.get(c, goal_id))
        return back(f"/goals/{sprint.carry_on(c, goal_id, name)}")

    @app.post("/goals/{goal_id}/chat")
    def chat(goal_id: int, text: str = Form("")):
        """Setting up with Claude: what the learner says goes in, Claude's reply comes in the background."""
        c = db.connect()
        L = ladder.ensure(c, goal_id)
        if text.strip() and L["state"] in ("setup", "review") and not jobs.busy(f"goal:{goal_id}"):
            coach.say(c, goal_id, "user", text.strip())
            jobs.clear(c, f"goal:{goal_id}")
            jobs.kick(c)
        return back(f"/goals/{goal_id}")

    @app.post("/goals/{goal_id}/approve")
    def approve(goal_id: int):
        c = db.connect()
        L = found(ladder.learning(c, goal_id))
        if L["state"] == "review":
            ladder.approve(c, goal_id, D.today())
        return back(f"/goals/{goal_id}")

    @app.post("/goals/{goal_id}/weak")
    def add_weak(goal_id: int, text: str = Form(...), to: str = Form("")):
        if text.strip():
            core.add_weak_point(db.connect(), goal_id, text)
        return back(to or f"/goals/{goal_id}")

    @app.post("/weak/{wp_id}/resolve")
    def resolve_weak(wp_id: int, to: str = Form("/goals")):
        core.resolve_weak_point(db.connect(), wp_id)
        return back(to)

    @app.post("/words/{word_id}/resolve")
    def resolve_word(word_id: int, to: str = Form("/goals")):
        db.connect().execute("UPDATE words SET resolved_at = datetime('now') WHERE id = ?", (word_id,))
        return back(to)

    return app
