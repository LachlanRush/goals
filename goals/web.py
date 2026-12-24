"""The pages. Plain forms that post and redirect back; the session chat and test drafts use a little JavaScript."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from itertools import groupby
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import check, coach, core, dayplan, db, jobs, ladder, llm, sprint, tutor
from . import days as D

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.globals.update(amount_text=core.amount_text, mins_input=lambda n: core.mins_input(n), DAYS=D.DAYS,
                             DAY_NAMES=D.DAY_NAMES, date=date, KINDS=ladder.KINDS,
                             # in their URLs, so an old cached one isn't used
                             STYLE=int((HERE / "static/style.css").stat().st_mtime),
                             DAYPLAN=int((HERE / "static/dayplan.js").stat().st_mtime))

ERROR = "\x00"   # starts a streamed reply that failed; the rest is the reason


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
    """'45', '1:30', '1h30', '1.5h', '90m' -> minutes."""
    t = text.strip().lower().replace(" ", "")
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
    """A sprint's days, with the same thing on days in a row as one: {topic, light, test, first, last}."""
    out = []
    for (topic, light, test), group in groupby(days, key=lambda d: (d["topic"], d["light"], d["test"])):
        dates = [d["date"] for d in group]
        out.append({"topic": topic, "light": light, "test": test, "first": dates[0], "last": dates[-1]})
    return out


templates.env.filters["nice_date"] = nice_date
templates.env.filters["clock"] = clock
templates.env.filters["fromjson"] = json.loads
templates.env.globals["changed"] = check.changed


def create_app() -> FastAPI:
    app = FastAPI(title="goals", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    def page(request: Request, template: str, **ctx) -> HTMLResponse:
        return templates.TemplateResponse(request, template, ctx)

    # --- today -------------------------------------------------------------------------------------------------

    def today_page(request: Request, c, plan: date | None = None, note: str = "", problem: bool = False) -> HTMLResponse:
        """The day plan, today's unless asked for."""
        d, now = D.today(), D.minute()
        core.day(c, d)
        jobs.kick(c)
        jobs.warm(c, d)
        plan = min(max(plan or d, d), dayplan.last_day(d))
        view = dayplan.view(c, plan, d)
        return page(request, "today.html", today=d, goals=core.goals(c),
                    plan=view, note=note, problem=problem,
                    plan_days=[d, dayplan.last_day(d)],
                    OPEN=dayplan.opens(view["blocks"], now) if plan == d else dayplan.OPEN, CLOSE=dayplan.CLOSE, nav="today")

    @app.get("/", response_class=HTMLResponse)
    def today(request: Request, plan: str = ""):
        return today_page(request, db.connect(), iso(plan) if plan else None)

    @app.post("/slots", response_class=HTMLResponse)
    def slots(request: Request, day: str = Form(...), goal_id: int = Form(...), task: str = Form(""),
              do: str = Form(...), start: int = Form(0)):
        """A change to the day plan. Answers with the whole page; dayplan.js takes the list and the plan from it."""
        c, d, today = db.connect(), iso(day), D.today()
        if not today <= d <= dayplan.last_day(today):
            raise HTTPException(400, "That day can't be planned.")
        note, problem = None, False
        core.day(c, today)
        try:
            if do == "place":
                dayplan.place(c, d, goal_id, task, start, today)
            elif do == "next":
                note = dayplan.place_next(c, d, goal_id, task, today, D.minute())
            elif do in ("earlier", "later"):
                dayplan.nudge(c, d, goal_id, task, 1 if do == "later" else -1, today)
            elif do == "remove":
                dayplan.unplace(c, d, goal_id, task, today)
            else:
                raise HTTPException(400, f"Can't {do!r}")
        except dayplan.NoRoom as e:
            note, problem = str(e), True
        return today_page(request, c, d, note or "", problem)

    @app.get("/reminders.json")
    def reminders():
        """For the phone app, which sets its own alarms from it."""
        c, d = db.connect(), D.today()
        core.day(c, d)
        return dayplan.reminders(c, d)

    @app.post("/items/{item_id}/done")
    def done(item_id: int, amount: str = Form(""), note: str = Form(""), to: str = Form("/")):
        c = db.connect()
        core.complete(c, item_id, D.today(), minutes(amount) if amount.strip() else None, note=note.strip())
        jobs.kick(c)   # a learning session: its note and weak points
        return back(to)

    @app.post("/items/{item_id}/undo")
    def undo(item_id: int):
        core.undo(db.connect(), item_id, D.today())
        return back()

    @app.post("/items/{item_id}/later")
    def later(item_id: int, to: str = Form("/")):
        core.not_today(db.connect(), item_id)
        return back(to)

    @app.get("/run/{goal_id}")
    def run(goal_id: int):
        """Today's work on a goal: a sprint's day wherever it's up to, a session or a test."""
        c, d = db.connect(), D.today()
        core.day(c, d)
        steps = sprint.run(c, goal_id, d)
        if steps:
            return back(f"/items/{next((s for s in steps if not s['done']), steps[0])['id']}")
        item = dayplan.item_for(c, d, goal_id)
        return back(f"/items/{item}" if item else "/")

    @app.post("/tick")
    def tick(goal_id: int = Form(...), on: str = Form("")):
        c, d = db.connect(), D.today()
        core.day(c, d)
        dayplan.tick(c, d, goal_id, bool(on))
        jobs.kick(c)
        return back()

    @app.post("/log")
    def log(goal_id: int = Form(...), amount: str = Form("1"), note: str = Form("")):
        c = db.connect()
        g = found(core.goal(c, goal_id))
        n = 1 if g["unit"] == "times" and not amount.strip() else (
            int(amount) if g["unit"] == "times" else minutes(amount))
        core.log_extra(c, goal_id, n, D.today(), note.strip())
        return back()

    # --- a learning session with the local model -------------------------------------------------------------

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
        d = D.today()
        start = D.week_start(d)
        planned = tutor.minutes_for(c, it, d)
        spent = tutor.elapsed(c, item_id)
        return page(request, "item.html", it=it, said=tutor.messages(c, item_id), focus=ladder.week_focus(c, it["goal_id"], d),
                    L=ladder.learning(c, it["goal_id"]), weak=core.weak_points(c, it["goal_id"]),
                    done=core.progress(c, it["goal_id"], start), target=core.week_amount(c, it["goal_id"], start), planned=planned,
                    suggest=max(5, round(spent / 5) * 5) if spent else planned,
                    note=c.execute("SELECT text FROM notes WHERE item_id = ?", (item_id,)).fetchone(),
                    job=jobs.state(c, f"item:{item_id}"), nav="today")

    @app.post("/items/{item_id}/say")
    def say(item_id: int, text: str = Form("")):
        """The learner's turn (empty: start the session, or answer again after a failed reply); the tutor's reply
        streams back as plain text."""
        c = db.connect()
        it = found(core.item(c, item_id))
        if it["state"] != "todo" or it["kind"] != "learning":
            raise HTTPException(409, "This session is finished.")
        said = tutor.messages(c, item_id)
        if text.strip():
            c.execute("INSERT INTO session_messages (item_id, role, text) VALUES (?, 'user', ?)", (item_id, text.strip()))
        elif said and said[-1]["role"] == "assistant":
            raise HTTPException(400, "Nothing to send.")
        msgs = tutor.session_prompt(c, it, D.today())
        c.close()

        def reply():
            parts = []
            try:
                for p in llm.stream(msgs):
                    parts.append(p)
                    yield p
            except llm.Unavailable as e:
                yield f"{ERROR}{e}"
            finally:
                if parts:
                    w = db.connect()
                    w.execute("INSERT INTO session_messages (item_id, role, text) VALUES (?, 'assistant', ?)",
                              (item_id, "".join(parts).strip()))
                    w.close()

        return StreamingResponse(reply(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # --- a sprint's tasks ----------------------------------------------------------------------------------------

    def task_page(request: Request, c, it) -> HTMLResponse:
        key = f"item:{it['id']}"
        jobs.kick(c)
        w = sprint.work(core.item(c, it["id"]))
        steps = sprint.run(c, it["goal_id"], date.fromisoformat(it["date"])) if it["date"] == D.today().isoformat() else []
        return page(request, f"task_{it['task']}.html", it=it, w=w, steps=steps, name=sprint.STEPS[it["task"]],
                    after=next((s for s in steps if not s["done"] and s["id"] != it["id"]), None), S=sprint.get(c, it["goal_id"]),
                    job=jobs.state(c, key),
                    note=c.execute("SELECT text FROM notes WHERE item_id = ?", (it["id"],)).fetchone(),
                    minutes=sprint.MINUTES[it["task"]], nav="today")

    @app.post("/items/{item_id}/task/{action}")
    async def task(request: Request, item_id: int, action: str):
        """One step of a task. What was typed is kept if the model isn't answering."""
        form = await request.form()
        return await run_in_threadpool(task_step, item_id, action, form)

    def task_step(item_id: int, action: str, form) -> RedirectResponse:
        c, d = db.connect(), D.today()
        it = found(core.item(c, item_id))
        w, text = sprint.work(it), str(form.get("text") or "").strip()
        step = (it["task"], w.get("step"), action)
        if it["state"] != "todo":
            return back(f"/items/{item_id}")
        try:
            if it["task"] == "page" and action == "done":
                sprint.finish_page(c, it, [str(x) for x in form.getlist("missed")], text, d)
            elif step == ("write", None, "start"):
                sprint.start_writing(c, it, text)
            elif step == ("write", "lines", "answer") and text and str(form.get("i")) == str(w["i"]):
                sprint.answer_line(c, it, text)
            elif step == ("write", "lines", "show") and str(form.get("i")) == str(w["i"]):
                sprint.show_line(c, it)
            elif it["task"] == "write" and w.get("step") in ("lines", "memory") and action == "ask" and text:
                sprint.ask(c, it, text)
            elif step == ("write", "memory", "finish") and text:
                sprint.finish_writing(c, it, text, d)
            elif it["task"] == "news" and w.get("step") in ("watch", "quiz") and action == "answer":
                sprint.finish_news(c, it, int(form.get("choice") or -1), str(form.get("short") or ""), text, d)
            elif step == ("news", "watch", "newer"):
                sprint.put(c, item_id, {})
        except llm.Unavailable as e:
            c.close()   # nothing of the failed step is kept but what was typed
            c = db.connect()
            sprint.put(c, item_id, w | {"error": str(e), "draft": {k: str(v) for k, v in form.items()}})
            return back(f"/items/{item_id}")
        jobs.kick(c)
        now = sprint.work(core.item(c, item_id))
        if now.pop("error", None) or now.pop("draft", None):
            now.pop("draft", None)
            sprint.put(c, item_id, now)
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
        return page(request, "test.html", t=t, g=g, job=jobs.state(c, f"goal:{t['goal_id']}"),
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

    # --- background work -----------------------------------------------------------------------------------------

    @app.post("/jobs/retry")
    def retry(key: str = Form(...), to: str = Form("/")):
        c = db.connect()
        jobs.clear(c, key)
        jobs.kick(c)
        return back(to)

    # --- planning the week -------------------------------------------------------------------------------------

    @app.get("/week", response_class=HTMLResponse)
    def week(request: Request, start: str | None = None):
        c = db.connect()
        d = D.today()
        s = D.week_start(date.fromisoformat(start)) if start else D.week_start(d)
        core.ensure_week(c, D.week_start(d))
        rows = []
        for g in core.goals(c):
            rows.append({"goal": g, "done": core.progress(c, g["id"], s),
                         "amount": core.week_amount(c, g["id"], s)})   # none for a sprint, which has no weekly target
        ease = [e for e in core.ease_suggestions(c, d) if s == D.week_start(d) and
                not db.kv_get(c, f"ease_kept:{e['goal']['id']}:{s.isoformat()}")]
        return page(request, "week.html", start=s, end=s + timedelta(days=6), today=d,
                    proposed=core.proposed_week(c, s), progress=rows,
                    entries=core.entries(c, s), prev=s - timedelta(days=7), next=s + timedelta(days=7),
                    this_week=D.week_start(d), ease=ease, nav="week")

    @app.post("/week")
    async def plan_week(request: Request):
        form = await request.form()
        s = D.week_start(date.fromisoformat(str(form["start"])))
        c = db.connect()
        amounts = {}
        for g in core.goals(c):
            k = str(g["id"])
            if g["kind"] != "sprint" and form.get(f"in_{k}"):
                amt = str(form.get(f"amount_{k}") or g["weekly_amount"])
                amounts[g["id"]] = int(amt) if g["unit"] == "times" else minutes(amt)
        core.save_week(c, s, amounts)
        return back(f"/week?start={s.isoformat()}")

    @app.post("/goals/{goal_id}/ease")
    def ease(goal_id: int, amount: int = Form(...)):
        c = db.connect()
        found(core.goal(c, goal_id))
        core.set_amount(c, goal_id, amount, D.today())
        return back("/week")

    @app.post("/goals/{goal_id}/keep")
    def keep(goal_id: int):
        db.kv_set(db.connect(), f"ease_kept:{goal_id}:{D.week_start(D.today()).isoformat()}", "1")
        return back("/week")

    @app.post("/entries/{entry_id}/delete")
    def delete_entry(entry_id: int, to: str = Form("/week")):
        core.delete_entry(db.connect(), entry_id, D.today())
        return back(to)

    # --- goals -------------------------------------------------------------------------------------------------

    @app.get("/goals", response_class=HTMLResponse)
    def goals_page(request: Request, order: bool = False):
        """`order`: with the arrows to reorder them on a phone too; a desktop always has them."""
        c = db.connect()
        states = {r["goal_id"]: r["state"] for r in c.execute("SELECT goal_id, state FROM learning")}
        ends = {r["goal_id"]: r["test_date"] for r in c.execute("SELECT goal_id, test_date FROM sprints")}
        return page(request, "goals.html", goals=core.goals(c, active_only=False), states=states, ends=ends,
                    ordering=order, nav="goals")

    def goal_fields(name, kind, unit, weekly_amount, days, session_minutes) -> dict:
        if kind not in ("target", "learning") or unit not in ("times", "minutes"):
            raise HTTPException(400, "kind is target or learning; unit is times or minutes")
        return {"name": name, "kind": kind, "unit": unit,
                "weekly_amount": int(weekly_amount) if unit == "times" else minutes(weekly_amount),
                "default_days": ",".join(days),
                "session_minutes": minutes(session_minutes) or None if session_minutes.strip() else None}

    @app.post("/goals")
    def add_goal(name: str = Form(...), kind: str = Form("target"), unit: str = Form("times"),
                 weekly_amount: str = Form("0"), days: list[str] = Form([]), session_minutes: str = Form("")):
        c = db.connect()
        if kind == "learning":   # set up with Claude first; it goes on the list once its plan is approved
            gid = core.add_goal(c, name=name, kind="learning", unit="minutes", weekly_amount=0)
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
                        resolved=core.weak_points(c, goal_id, resolved=True), tests=ladder.tests(c, goal_id),
                        job=jobs.state(c, f"goal:{goal_id}"), nav="goals",
                        texts=c.execute("SELECT * FROM sprint_texts WHERE goal_id = ? AND used IS NULL ORDER BY id",
                                        (goal_id,)).fetchall(),
                        notes=c.execute("SELECT * FROM notes WHERE goal_id = ? ORDER BY id DESC LIMIT 8",
                                        (goal_id,)).fetchall())
        if g["kind"] == "learning":
            jobs.kick(c)
            d = D.today()
            L = ladder.ensure(c, goal_id)
            b = ladder.current_block(c, goal_id)
            ctx = dict(L=L, chat=coach.chat(c, goal_id), job=jobs.state(c, f"goal:{goal_id}"),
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
        return page(request, "goal.html", g=g, weak=core.weak_points(c, goal_id),
                    resolved=core.weak_points(c, goal_id, resolved=True), nav="goals", **ctx)

    @app.post("/goals/{goal_id}")
    def edit_goal(goal_id: int, name: str = Form(...), kind: str = Form(...), unit: str = Form(...),
                  weekly_amount: str = Form(...), days: list[str] = Form([]), session_minutes: str = Form(""),
                  active: str = Form("")):
        c = db.connect()
        old, new = found(core.goal(c, goal_id)), goal_fields(name, kind, unit, weekly_amount, days, session_minutes)
        core.update_goal(c, goal_id, **new, active=bool(active))
        if (old["weekly_amount"], old["unit"]) != (new["weekly_amount"], new["unit"]):
            core.set_amount(c, goal_id, new["weekly_amount"], D.today())
        return back(f"/goals/{goal_id}")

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

    @app.post("/goals/{goal_id}/groups/{i}/move")
    def move_group(goal_id: int, i: int, step: int = Form(...)):
        c = db.connect()
        found(sprint.get(c, goal_id))
        sprint.move_group(c, goal_id, i, 1 if step > 0 else -1, D.today())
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

    @app.post("/goals/{goal_id}/move")
    def move_goal(goal_id: int, step: int = Form(...), to: str = Form("/goals")):
        core.move_goal(db.connect(), goal_id, 1 if step > 0 else -1)
        return back(to)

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

    return app
