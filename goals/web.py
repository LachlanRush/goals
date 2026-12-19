"""The pages. Plain forms that post and redirect back; no JavaScript needed to use it."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import core, db
from . import days as D

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.globals.update(amount_text=core.amount_text, mins_input=lambda n: core.mins_input(n), DAYS=D.DAYS, DAY_NAMES=D.DAY_NAMES)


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
        nxt = D.week_start(d) + timedelta(days=7)
        w = core.week(c, nxt)
        plan_next = nxt if d.weekday() >= 5 and not (w and w["approved_at"]) and core.goals(c) else None
        return page(request, "today.html", today=d, day=core.day(c, d), strip=core.week_strip(c, d),
                    goals=core.goals(c), plan_next=plan_next, nav="today")

    @app.post("/items/{item_id}/done")
    def done(item_id: int, amount: str = Form(""), note: str = Form(""), to: str = Form("/")):
        c = db.connect()
        core.complete(c, item_id, D.today(), minutes(amount) if amount.strip() else None, note=note.strip())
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

    # --- the learning area (the local model's sessions come later; for now: the plan, weak points, finishing) --

    @app.get("/items/{item_id}", response_class=HTMLResponse)
    def learn(request: Request, item_id: int):
        c = db.connect()
        it = found(core.item(c, item_id))
        d = D.today()
        start = D.week_start(d)
        wa = core.week_amount(c, it["goal_id"], start)
        return page(request, "item.html", it=it, plan=core.plan(c, it["goal_id"]),
                    weak=core.weak_points(c, it["goal_id"]), done=core.progress(c, it["goal_id"], start),
                    target=wa[0] if wa else None,
                    suggest=core.per_item(core.goal(c, it["goal_id"]), *wa) if wa else 30, nav="today")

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
        return page(request, "week.html", start=s, end=s + timedelta(days=6), today=d,
                    proposed=core.proposed_week(c, s), planned=bool(w and w["approved_at"]), progress=rows,
                    entries=core.entries(c, s), prev=s - timedelta(days=7), next=s + timedelta(days=7),
                    this_week=D.week_start(d), nav="week")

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

    @app.post("/entries/{entry_id}/delete")
    def delete_entry(entry_id: int, to: str = Form("/week")):
        core.delete_entry(db.connect(), entry_id, D.today())
        return back(to)

    # --- goals -------------------------------------------------------------------------------------------------

    @app.get("/goals", response_class=HTMLResponse)
    def goals_page(request: Request):
        c = db.connect()
        return page(request, "goals.html", goals=core.goals(c, active_only=False), nav="goals")

    def goal_fields(name, kind, unit, weekly_amount, days, session_minutes) -> dict:
        if kind not in ("target", "learning") or unit not in ("times", "minutes"):
            raise HTTPException(400, "kind is target or learning; unit is times or minutes")
        return {"name": name, "kind": kind, "unit": unit,
                "weekly_amount": int(weekly_amount) if unit == "times" else minutes(weekly_amount),
                "default_days": ",".join(days),
                "session_minutes": minutes(session_minutes) if unit == "minutes" and session_minutes.strip() else None}

    @app.post("/goals")
    def add_goal(name: str = Form(...), kind: str = Form("target"), unit: str = Form("times"),
                 weekly_amount: str = Form(...), days: list[str] = Form([]), session_minutes: str = Form("")):
        c = db.connect()
        gid = core.add_goal(c, **goal_fields(name, kind, unit, weekly_amount, days, session_minutes))
        return back(f"/goals/{gid}" if kind == "learning" else "/goals")

    @app.get("/goals/{goal_id}", response_class=HTMLResponse)
    def goal_page(request: Request, goal_id: int):
        c = db.connect()
        g = found(core.goal(c, goal_id))
        return page(request, "goal.html", g=g, plan=core.plan(c, goal_id), weak=core.weak_points(c, goal_id),
                    resolved=core.weak_points(c, goal_id, resolved=True), nav="goals")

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

    @app.post("/goals/{goal_id}/plan")
    def save_plan(goal_id: int, text: str = Form(""), to: str = Form("")):
        core.set_plan(db.connect(), goal_id, text.strip())
        return back(to or f"/goals/{goal_id}")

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
