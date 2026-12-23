// The day plan: drag goals onto the hours, or tap. Every change goes to the server, whose page has the list and the plan
// as they are now; both are swapped in, so nothing moves unless it was saved.
document.addEventListener("DOMContentLoaded", () => {
  const plan = () => document.getElementById("plan");
  if (!plan()) return;
  const STEP = 15, HOLD = 300, SLOP = 8;   // minutes a drag snaps to; ms to lift by touch; px that count as moving
  const find = key => key && plan().querySelector(`.block[data-goal="${key.goal}"][data-task="${key.task}"]`);
  const key = el => ({ goal: el.dataset.goal, task: el.dataset.task });
  const clock = m => `${(Math.floor(m / 60) + 11) % 12 + 1}${m % 60 ? ":" + String(m % 60).padStart(2, "0") : ""} ${m < 720 ? "am" : "pm"}`;
  const px = () => parseFloat(getComputedStyle(plan()).getPropertyValue("--m"));
  const say = (text, problem) => {
    const p = plan().querySelector(".says");
    p.textContent = text;
    p.classList.toggle("problem", !!problem);
  };
  const phone = () => window.GoalsApp;   // in the phone app: sets the reminders' alarms
  let selected = null, busy = false, drag = null, dragged = false;

  // --- the hours ---

  function nowLine() {
    const p = plan(), line = p.querySelector(".line"), t = new Date(), m = t.getHours() * 60 + t.getMinutes();
    line.hidden = !("today" in p.dataset) || m < +p.dataset.open || m > +p.dataset.close;
    line.style.setProperty("--at", m - p.dataset.open);
    return line.hidden ? null : m;
  }

  function scrollTo(minute) {
    plan().querySelector(".hours").scrollTop = Math.max(0, (minute - plan().dataset.open) * px() - 40);
  }

  function select(k) {
    const el = find(k), tools = plan().querySelector(".tools");
    for (const b of plan().querySelectorAll(".block")) b.setAttribute("aria-pressed", b === el);
    selected = el && !el.disabled ? k : null;
    tools.hidden = !selected;
    if (selected) tools.querySelector(".name").textContent = `${el.querySelector(".name").textContent}, ${clock(+el.dataset.start)}`;
  }

  // The hours open at what's next: now, or the first block.
  function open() {
    const now = nowLine(), first = plan().querySelector(".block:not(.done)");
    scrollTo(now ?? (first ? +first.dataset.start : +plan().dataset.open));
    plan().querySelector(".plan-days [aria-current]")?.scrollIntoView({ block: "nearest", inline: "center" });
  }

  // A phone shows the list or the plan. A desktop has both, whichever this says.
  function show(view) {
    const planning = view === "plan";
    document.body.classList.toggle("planning", planning);
    for (const a of document.querySelectorAll(".switch a")) {
      if (a.dataset.view === view) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current");
    }
    history.replaceState(null, "", planning ? "/?plan=" + plan().dataset.day : "/");
    window.scrollTo(0, 0);
    if (planning) open();
  }

  // --- saving ---

  function swap(html) {
    const page = new DOMParser().parseFromString(html, "text/html"), top = plan().querySelector(".hours").scrollTop;
    const sameDay = page.getElementById("plan")?.dataset.day === plan().dataset.day;
    for (const id of ["now", "plan"]) document.getElementById(id).replaceWith(page.getElementById(id));
    if (sameDay) { nowLine(); plan().querySelector(".hours").scrollTop = top; } else open();
  }

  async function load(url, options) {
    if (busy) return false;
    busy = true;
    plan().classList.add("busy");
    try {
      const r = await fetch(url, options);
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `error ${r.status}`);
      const html = await r.text();
      if (!html.includes('id="plan"')) throw new Error("signed out? Reload the page");
      swap(html);
      return true;
    } catch (e) {
      say(`Not saved: ${e.message}.`, true);
      return false;
    } finally {
      busy = false;
      plan().classList.remove("busy");
    }
  }

  async function change(k, what, start) {
    const body = new URLSearchParams({ day: plan().dataset.day, goal_id: k.goal, task: k.task, do: what, start: start ?? 0 });
    if (!await load("/slots", { method: "POST", body })) return;
    phone()?.planned();
    const el = find(k);
    if (what === "earlier" || what === "later") {
      select(k);
      plan().querySelector(`[data-do="${what}"]`).focus({ preventScroll: true });
    }
    if (el) {
      const box = plan().querySelector(".hours"), a = el.offsetTop, b = a + el.offsetHeight;
      if (a < box.scrollTop || b > box.scrollTop + box.clientHeight) scrollTo(+el.dataset.start);
    }
  }

  function tap(el) {
    if (el.classList.contains("chip")) change(key(el), "next");
    else select(selected && el === find(selected) ? null : key(el));
  }

  document.addEventListener("click", e => {
    if (dragged) { dragged = false; e.preventDefault(); return; }
    const view = e.target.closest?.("a[data-view]");
    if (view && !e.ctrlKey && !e.metaKey) { e.preventDefault(); show(view.dataset.view); return; }
    const at = s => e.target.closest?.("#plan " + s);
    const thing = at(".chip, #plan .block"), tool = at("[data-do]"), day = at(".plan-days a");
    if (thing) tap(thing);
    else if (tool && selected) change(selected, tool.dataset.do);
    else if (day && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      const url = day.href;
      load(url).then(ok => { if (ok) { selected = null; history.replaceState(null, "", url.replace("#plan", "")); } });
    }
  });

  // --- dragging: at once with a mouse, after a short hold by touch so the page still scrolls ---

  document.addEventListener("pointerdown", e => {
    const el = e.target.closest?.("#plan .chip, #plan .block:not(:disabled)");
    dragged = false;
    if (!el || e.button || busy || drag) return;
    const r = el.getBoundingClientRect();
    drag = { el, id: e.pointerId, x: e.clientX, y: e.clientY, grab: el.classList.contains("block") ? e.clientY - r.top : 12, on: false };
    if (e.pointerType !== "mouse") drag.timer = setTimeout(lift, HOLD);
  });

  function lift() {
    const { el } = drag;
    drag.on = true;
    drag.ghost = document.createElement("div");
    drag.ghost.className = "chip ghost";
    drag.ghost.textContent = el.querySelector(".name").textContent;
    drag.mark = document.createElement("div");
    drag.mark.className = "drop";
    drag.mark.style.setProperty("--room", el.dataset.room);
    document.body.append(drag.ghost);
    el.classList.add("lifted");
    navigator.vibrate?.(15);
    follow();
    drag.scroll = setInterval(edges, 16);
  }

  // The part of the hours on screen: the tabs cover the bottom of it on a phone.
  function shown() {
    const r = plan().querySelector(".hours").getBoundingClientRect(), tabs = document.querySelector("nav.tabs").getBoundingClientRect();
    return { left: r.left, right: r.right, top: Math.max(r.top, 0), bottom: Math.min(r.bottom, tabs.top > innerHeight / 2 ? tabs.top : innerHeight) };
  }

  // Near the hours' top or bottom, they scroll.
  function edges() {
    const box = plan().querySelector(".hours"), r = shown(), zone = 44;
    if (drag.x < r.left || drag.x > r.right || drag.y < r.top - 10 || drag.y > r.bottom + 60) return;
    const by = drag.y < r.top + zone ? -6 : drag.y > r.bottom - zone ? 6 : 0;
    if (by) { box.scrollTop += by; follow(); }
  }

  function follow() {
    const p = plan(), box = shown(), grid = p.querySelector(".grid");
    drag.ghost.style.transform = `translate(${drag.x + 14}px, ${drag.y - 46}px)`;
    const inside = drag.x >= box.left && drag.x <= box.right && drag.y >= box.top - 10 && drag.y <= box.bottom + 60;
    const tray = p.querySelector(".tray"), t = tray.getBoundingClientRect();
    drag.off = drag.el.classList.contains("block") && !inside && drag.y >= t.top - 10 && drag.y <= t.bottom + 10;
    tray.classList.toggle("over", drag.off);
    drag.start = null;
    if (!inside) { drag.mark.remove(); return; }
    const from = +p.dataset.open, m = from + (drag.y - drag.grab - grid.getBoundingClientRect().top) / px();
    drag.start = Math.min(Math.max(from, Math.round(m / STEP) * STEP), p.dataset.close - drag.el.dataset.room);
    drag.mark.style.setProperty("--at", drag.start - from);
    drag.mark.textContent = clock(drag.start);
    if (!drag.mark.isConnected) grid.append(drag.mark);
  }

  function stop() {
    clearTimeout(drag.timer);
    clearInterval(drag.scroll);
    drag.ghost?.remove();
    drag.mark?.remove();
    drag.el.classList.remove("lifted");
    plan().querySelector(".tray").classList.remove("over");
    drag = null;
  }

  document.addEventListener("pointermove", e => {
    if (!drag || e.pointerId !== drag.id) return;
    const far = Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > (e.pointerType === "mouse" ? 4 : SLOP);
    if (!drag.on) {
      if (!far) return;
      if (e.pointerType !== "mouse") return stop();   // scrolling
      Object.assign(drag, { x: e.clientX, y: e.clientY, moved: true });
      return lift();
    }
    if (!drag.moved && !far) return;   // held still so far
    Object.assign(drag, { x: e.clientX, y: e.clientY, moved: true });
    follow();
  });

  document.addEventListener("pointerup", e => {
    if (!drag || e.pointerId !== drag.id) return;
    const { on, moved, el, start, off } = drag;
    stop();
    if (!on) return;
    dragged = true;   // the click that follows isn't a tap
    setTimeout(() => { dragged = false; }, 50);
    if (!moved) tap(el);   // held without moving (or a slow phone): still a tap
    else if (off) change(key(el), "remove");
    else if (start !== null && start !== +el.dataset.start) change(key(el), "place", start);
  });
  document.addEventListener("pointercancel", e => { if (drag && e.pointerId === drag.id) stop(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && drag) { stop(); dragged = true; } });
  document.addEventListener("touchmove", e => { if (drag?.on) e.preventDefault(); }, { passive: false });
  document.addEventListener("contextmenu", e => { if (e.target.closest?.("#plan .chip, #plan .block")) e.preventDefault(); });

  open();
  setInterval(nowLine, 30000);
  phone()?.sync();
});
