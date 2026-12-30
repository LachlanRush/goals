// The day plan: drag goals onto the hours, or back off them. Every change goes to the server, whose page has the plan as it is
// now; that is swapped in, so nothing moves unless it was saved.
document.addEventListener("DOMContentLoaded", () => {
  const plan = () => document.getElementById("plan");
  if (!plan()) return;
  const STEP = 15;   // minutes a drag snaps to
  const find = key => plan().querySelector(`.block[data-goal="${key.goal}"][data-task="${key.task}"]`);
  const key = el => ({ goal: el.dataset.goal, task: el.dataset.task });
  const clock = m => `${(Math.floor(m / 60) + 11) % 12 + 1}${m % 60 ? ":" + String(m % 60).padStart(2, "0") : ""} ${m < 720 ? "am" : "pm"}`;
  const px = () => plan().querySelector(".grid").offsetHeight / (plan().dataset.close - plan().dataset.open);   // a minute
  const say = (text, problem) => {
    const p = plan().querySelector(".says");
    p.textContent = text;
    p.classList.toggle("problem", !!problem);
  };
  const phone = () => window.GoalsApp;   // in the phone app: sets the reminders' alarms
  let busy = false;

  // --- the hours ---

  function nowLine() {
    const p = plan(), line = p.querySelector(".line"), t = new Date(), m = t.getHours() * 60 + t.getMinutes();
    line.hidden = m < +p.dataset.open || m > +p.dataset.close;
    line.style.setProperty("--at", m - p.dataset.open);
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
    find(k)?.scrollIntoView({ block: "nearest" });
  }

  // A click anywhere on it opens what's done in the app, as its name does, and what was added with the + to change it.
  function tap(el) {
    if (el.dataset.once) return editOnce(el);
    const link = el.querySelector("a.name");
    if (link) location.href = link.href;
  }
  document.addEventListener("click", e => {
    const el = e.target.closest?.("#plan :is(.chip, .block)");
    if (el && !e.target.closest(".do, a")) tap(el);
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
      drag.off = drag.el.classList.contains("block") && drag.y < box.top - 4;
      p.querySelector(".tray").classList.toggle("over", drag.off);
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
