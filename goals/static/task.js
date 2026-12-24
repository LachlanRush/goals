// Tasks: one press per form while the model works, and long answers kept in this browser as they're typed.
document.addEventListener("DOMContentLoaded", () => {
  for (const form of document.querySelectorAll("form[data-wait]")) {
    const button = [...form.elements].find(x => x.type === "submit"), label = button.textContent, key = form.dataset.keep;
    const boxes = [...form.querySelectorAll("textarea")];
    if (key) {
      const saved = JSON.parse(localStorage.getItem(key) || "{}");
      for (const b of boxes) {
        if (!b.value && saved[b.name]) b.value = saved[b.name];
        b.addEventListener("input", () => { saved[b.name] = b.value; localStorage.setItem(key, JSON.stringify(saved)); });
      }
    }
    form.addEventListener("submit", e => {
      if (button.disabled) { e.preventDefault(); return; }
      button.disabled = true;
      button.textContent = form.dataset.wait;
    });
    addEventListener("pageshow", () => { button.disabled = false; button.textContent = label; });
    for (const b of boxes) b.addEventListener("keydown", e => {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) form.requestSubmit();
    });
  }
  // A finished task no longer needs its kept answers.
  if (!document.querySelector("form[data-keep]")) {
    const id = location.pathname.split("/").pop();
    for (const k of Object.keys(localStorage)) if (k === "write-" + id || k.startsWith(`news-${id}-`)) localStorage.removeItem(k);
  }
  const box = document.querySelector("textarea[autofocus]");
  if (box) box.setSelectionRange(box.value.length, box.value.length);
});
