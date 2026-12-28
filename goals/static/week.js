// The week: drag a goal onto a day, or back off it. Each change goes to the server, and what it answers is swapped in.
document.addEventListener("DOMContentLoaded", () => {
  const week = () => document.getElementById("week");
  let busy = false;

  async function move(goal_id, was, to) {
    busy = true;
    try {
      const r = await fetch("/week", { method: "POST", body: new URLSearchParams({ goal_id, was, to }) });
      const fresh = new DOMParser().parseFromString(await r.text(), "text/html").getElementById("week");
      if (!r.ok || !fresh) throw new Error();
      week().replaceWith(fresh);
      window.GoalsApp?.planned();   // the phone app's reminders
    } catch { location.reload(); }
    busy = false;
  }

  dragging("#week .chip:not(.set)", {
    over(drag) {
      drag.to = [...week().querySelectorAll("[data-day]")].find(d => {
        const r = d.getBoundingClientRect();
        return drag.x >= r.left && drag.x <= r.right && drag.y >= r.top && drag.y <= r.bottom;
      });
      for (const d of week().querySelectorAll("[data-day]")) d.classList.toggle("over", d === drag.to);
    },
    clear() { for (const d of week().querySelectorAll(".over")) d.classList.remove("over"); },
    drop({ el, to }) {
      const was = el.closest("[data-day]").dataset.day;
      if (to && to.dataset.day !== was) move(el.dataset.goal, was, to.dataset.day);
    },
    tap, busy: () => busy,
  });

  // What was added with the + opens to change it.
  function tap(el) { if (el.dataset.once) editOnce(el, el.closest("[data-day]").dataset.day); }
  document.addEventListener("click", e => {
    const el = e.target.closest?.("#week .chip");
    if (el && !e.target.closest(".do")) tap(el);
  });
  window.GoalsApp?.sync();   // after a change in the sheet, which loads the page again
});
