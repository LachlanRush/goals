// The + sheet (add_sheet in _macros.html): a time in minutes or hours, and what was added opened again to change or delete.
let editOnce;   // (token, day): day is the one it's on, "" for none, and isn't given on Today
document.addEventListener("DOMContentLoaded", () => {
  const sheet = document.getElementById("add");
  if (!sheet) return;
  const form = sheet.querySelector("form"), { name, time } = form.elements, title = sheet.querySelector("h2");
  const add = form.querySelector(".primary"), del = form.querySelector(".delete"), days = form.querySelector(".day");
  const NEW = title.textContent;
  let stored = 0;   // minutes it has, until another time is typed
  let closing = false;   // the tap that closes the sheet doesn't also open what's under it
  document.addEventListener("pointerdown", () => { closing = sheet.matches(":popover-open"); }, true);

  const hours = () => form.elements.unit.value === "hours";
  const show = () => { time.value = hours() ? +(stored / 60).toFixed(2) : stored; };

  function check() {
    const text = time.value.trim().replace(",", "."), n = +text;   // 1h30 isn't a number: it says its own unit
    time.setCustomValidity(!text || isNaN(n) ? "" : n <= 0 ? "More than 0" : n > (hours() ? 24 : 1440) ? "At most 24 hours"
      : !hours() && n % 1 ? "Whole minutes, or pick Hours" : "");
  }
  time.addEventListener("input", () => { stored = 0; check(); });
  // Switched: a typed number stays and means the other unit; the time it had is the same one, said the other way.
  form.addEventListener("change", e => {
    if (e.target.name !== "unit") return;
    if (stored) show();
    check();
  });

  function mode(id) {
    form.reset();
    stored = 0;
    form.action = id ? `/once/${id}` : "/add";
    title.textContent = id ? "Change or delete" : NEW;
    add.textContent = id ? "Save" : "Add";
    del.hidden = !id;
    del.formAction = `/once/${id}/delete`;
    name.autofocus = !id;   // or the keyboard would cover it before it's read
    if (days) days.hidden = days.disabled = false;
    check();
  }

  editOnce = (el, day) => {
    if (closing) return;
    mode(el.dataset.goal);
    name.value = el.querySelector(".name").textContent;
    stored = +el.dataset.once;
    form.elements.unit.value = stored >= 60 && stored % 30 === 0 ? "hours" : "minutes";
    show();
    check();
    if (days) {
      days.hidden = days.disabled = el.classList.contains("done");   // it was done when it was done
      for (const d of days.querySelectorAll("input")) d.checked = d.value === day;
    }
    sheet.showPopover();
  };
  sheet.addEventListener("toggle", e => { if (e.newState === "closed" && !del.hidden) mode(); });
});
