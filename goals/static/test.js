// A test's answers are kept in this browser as they're typed, so a reload or a dropped connection loses nothing.
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("test");
  if (!form) return;
  const key = "test-" + form.dataset.test;
  const saved = JSON.parse(localStorage.getItem(key) || "{}");
  for (const t of form.querySelectorAll("textarea")) {
    if (saved[t.name]) t.value = saved[t.name];
    t.addEventListener("input", () => {
      saved[t.name] = t.value;
      localStorage.setItem(key, JSON.stringify(saved));
    });
  }
  form.addEventListener("submit", e => {
    const blank = [...form.querySelectorAll("textarea")].filter(t => !t.value.trim()).length;
    if (!confirm(blank ? `Hand it in with ${blank} left blank?` : "Hand it in?")) { e.preventDefault(); return; }
    localStorage.removeItem(key);
  });
});
