"""The pages. Plain forms that post and redirect back; the session chat and test drafts use a little JavaScript."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import coach, core, db, jobs, ladder, llm, tutor
from . import days as D

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.globals.update(amount_text=core.amount_text, mins_input=lambda n: core.mins_input(n), DAYS=D.DAYS,
                             DAY_NAMES=D.DAY_NAMES, date=date)

ERROR = "\x00"   # starts a streamed reply that failed; the rest is the reason


def back(url: str = "/") -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def found(x):
    if x is None:
        raise HTTPException(404)
    return x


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


templates.env.filters["nice_date"] = nice_date


def create_app() -> FastAPI:
    app = FastAPI(title="goals", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    def page(request: Request, name: str, **ctx) -> HTMLResponse:
        return templates.TemplateResponse(request, name, ctx)

    # --- today -------------------------------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def today(request: Request):
        c = db.connect()
        d = D.today()
        day = core.day(c, d)
        jobs.kick(c)
        jobs.warm(c, d)
        nxt = D.week_start(d) + timedelta(days=7)
        w = core.week(c, nxt)
        plan_next = nxt if d.weekday() >= 5 and not (w and w["approved_at"]) and core.goals(c) else None
        return page(request, "today.html", today=d, day=day, strip=core.week_strip(c, d),
                    goals=core.goals(c), plan_next=plan_next, nav="today")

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
    def later(item_id: int):
        core.not_today(db.connect(), item_id, D.today())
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
        if it["kind"] != "learning":
            return back("/")
        d = D.today()
        start = D.week_start(d)
        wa = core.week_amount(c, it["goal_id"], start)
        planned = tutor.minutes_for(c, it, d)
        spent = tutor.elapsed(c, item_id)
        return page(request, "item.html", it=it, said=tutor.messages(c, item_id), focus=ladder.week_focus(c, it["goal_id"], d),
                    L=ladder.learning(c, it["goal_id"]), weak=core.weak_points(c, it["goal_id"]),
                    done=core.progress(c, it["goal_id"], start), target=wa[0] if wa else None, planned=planned,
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
        w = core.week(c, s)
        rows = []
        for g in core.goals(c):
            wa = core.week_amount(c, g["id"], s)
            rows.append({"goal": g, "done": core.progress(c, g["id"], s), "amount": wa[0] if wa else None})
        ease = [e for e in core.ease_suggestions(c, d) if s == D.week_start(d) and
                not db.kv_get(c, f"ease_kept:{e['goal']['id']}:{s.isoformat()}")]
        return page(request, "week.html", start=s, end=s + timedelta(days=6), today=d,
                    proposed=core.proposed_week(c, s), planned=bool(w and w["approved_at"]), progress=rows,
                    entries=core.entries(c, s), prev=s - timedelta(days=7), next=s + timedelta(days=7),
                    this_week=D.week_start(d), ease=ease, nav="week")

    @app.post("/week")
    async def plan_week(request: Request):
        form = await request.form()
        s = D.week_start(date.fromisoformat(str(form["start"])))
        c = db.connect()
        rows = []
        for g in core.goals(c):
            k = str(g["id"])
            if form.get(f"in_{k}"):
                amt = str(form.get(f"amount_{k}") or g["weekly_amount"])
                rows.append({"goal_id": g["id"], "amount": int(amt) if g["unit"] == "times" else minutes(amt),
                             "days": [str(x) for x in form.getlist(f"days_{k}")]})
        core.approve_week(c, s, rows, D.today())
        return back("/" if s == D.week_start(D.today()) else f"/week?start={s.isoformat()}")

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
    def goals_page(request: Request):
        c = db.connect()
        states = {r["goal_id"]: r["state"] for r in c.execute("SELECT goal_id, state FROM learning")}
        return page(request, "goals.html", goals=core.goals(c, active_only=False), states=states, nav="goals")

    def goal_fields(name, kind, unit, weekly_amount, days, session_minutes) -> dict:
        if kind not in ("target", "learning") or unit not in ("times", "minutes"):
            raise HTTPException(400, "kind is target or learning; unit is times or minutes")
        return {"name": name, "kind": kind, "unit": unit,
                "weekly_amount": int(weekly_amount) if unit == "times" else minutes(weekly_amount),
                "default_days": ",".join(days),
                "session_minutes": minutes(session_minutes) if unit == "minutes" and session_minutes.strip() else None}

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
        return page(request, "goal.html", g=g, weak=core.weak_points(c, goal_id),
                    resolved=core.weak_points(c, goal_id, resolved=True), nav="goals", **ctx)

    @app.post("/goals/{goal_id}")
    def edit_goal(goal_id: int, name: str = Form(...), kind: str = Form(...), unit: str = Form(...),
                  weekly_amount: str = Form(...), days: list[str] = Form([]), session_minutes: str = Form(""),
                  active: str = Form("")):
        c = db.connect()
        core.update_goal(c, goal_id, **goal_fields(name, kind, unit, weekly_amount, days, session_minutes),
                         active=bool(active))
        return back(f"/goals/{goal_id}")

    @app.post("/goals/{goal_id}/move")
    def move_goal(goal_id: int, step: int = Form(...)):
        core.move_goal(db.connect(), goal_id, 1 if step > 0 else -1)
        return back("/goals")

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
