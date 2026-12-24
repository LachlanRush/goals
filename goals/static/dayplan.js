// The day plan: drag goals onto the hours, or tap. Every change goes to the server, whose page has the plan as it is
// now; that is swapped in, so nothing moves unless it was saved.
document.addEventListener("DOMContentLoaded", () => {
  const plan = () => document.getElementById("plan");
  if (!plan()) return;
  const STEP = 15;   // minutes a drag snaps to
  const find = key => key && plan().querySelector(`.block[data-goal="${key.goal}"][data-task="${key.task}"]`);
  const key = el => ({ goal: el.dataset.goal, task: el.dataset.task });
  const clock = m => `${(Math.floor(m / 60) + 11) % 12 + 1}${m % 60 ? ":" + String(m % 60).padStart(2, "0") : ""} ${m < 720 ? "am" : "pm"}`;
  const px = () => plan().querySelector(".grid").offsetHeight / (plan().dataset.close - plan().dataset.open);   // a minute
  const say = (text, problem) => {
    const p = plan().querySelector(".says");
    p.textContent = text;
    p.classList.toggle("problem", !!problem);
  };
  const phone = () => window.GoalsApp;   // in the phone app: sets the reminders' alarms
  let selected = null, busy = false;

  // --- the hours ---

  function nowLine() {
    const p = plan(), line = p.querySelector(".line"), t = new Date(), m = t.getHours() * 60 + t.getMinutes();
    line.hidden = !("today" in p.dataset) || m < +p.dataset.open || m > +p.dataset.close;
    line.style.setProperty("--at", m - p.dataset.open);
  }

  function select(k) {
    const el = find(k), tools = plan().querySelector(".tools");
    for (const b of plan().querySelectorAll(".block")) b.classList.toggle("on", b === el);
    selected = el && !el.classList.contains("done") ? k : null;
    tools.hidden = !selected;
    if (selected) tools.querySelector(".name").textContent = `${el.querySelector(".name").textContent}, ${clock(+el.dataset.start)}`;
  }

  // --- saving ---

  function swap(html) {
    plan().replaceWith(new DOMParser().parseFromString(html, "text/html").getElementById("plan"));
    nowLine();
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
    el?.scrollIntoView({ block: "nearest" });
  }

  function tap(el) {
    if (el.classList.contains("chip")) change(key(el), "next");
    else select(selected && el === find(selected) ? null : key(el));
  }

  document.addEventListener("click", e => {
    if (e.target.closest?.("#plan .do")) return;   // the tick box, or Start
    const at = s => e.target.closest?.("#plan " + s);
    const thing = at(".chip, #plan .block"), tool = at("[data-do]"), day = at(".plan-days a");
    if (thing) { if (!thing.matches(".done")) tap(thing); }
    else if (tool && selected) change(selected, tool.dataset.do);
    else if (day && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      const url = day.href;
      load(url).then(ok => { if (ok) { selected = null; history.replaceState(null, "", url); } });
    }
  });

  // --- dragging ---

  dragging("#plan :is(.chip, .block):not(.done)", {
    lift(drag) {
      drag.grab = drag.el.classList.contains("block") ? drag.y - drag.el.getBoundingClientRect().top : 12;
      drag.mark = document.createElement("div");
      drag.mark.className = "drop";
      drag.mark.style.setProperty("--room", drag.el.dataset.room);
    },
    over(drag) {
      const p = plan(), box = p.querySelector(".hours").getBoundingClientRect(), grid = p.querySelector(".grid");
      const inside = drag.x >= box.left && drag.x <= box.right && drag.y >= box.top - 4 && drag.y <= box.bottom + 40;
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
    },
    clear(drag) {
      drag.mark?.remove();
      plan().querySelector(".tray").classList.remove("over");
    },
    drop({ el, start, off }) {
      if (off) change(key(el), "remove");
      else if (start !== null && start !== +el.dataset.start) change(key(el), "place", start);
    },
    tap, busy: () => busy,
  });

  nowLine();
  setInterval(nowLine, 30000);
  phone()?.sync();
});
