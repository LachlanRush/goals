// A test, one question at a time. Its answers, and which question is open, are kept in this browser as they're typed, so a
// reload or a dropped connection loses nothing.
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("test");
  if (!form) return;
  const key = "test-" + form.dataset.test, place = key + "-at";
  const saved = JSON.parse(localStorage.getItem(key) || "{}");
  const questions = [...form.querySelectorAll(".q")], boxes = questions.map(q => q.querySelector("textarea")), last = boxes.length - 1;
  const [next, back, handIn] = ["next", "back", "hand-in"].map(id => document.getElementById(id));
  const blanks = () => boxes.filter(b => !b.value.trim());
  let at = 0;

  // The box grows as it fills: by itself (style.css), or here in a browser that can't.
  const fit = CSS.supports("field-sizing", "content") ? () => {} : b => {
    b.style.height = "auto";
    b.style.height = b.scrollHeight + b.offsetHeight - b.clientHeight + "px";
  };
  const show = i => {
    at = Math.min(Math.max(i, 0), last);
    questions.forEach((q, n) => { q.hidden = n !== at; });
    back.hidden = at === 0;
    next.hidden = at === last;
    handIn.hidden = at !== last;
    fit(boxes[at]);
    localStorage.setItem(place, at);
  };
  const go = i => {
    show(i);
    boxes[at].focus({ preventScroll: true });   // in the tap itself, so that a phone's keyboard stays up
    window.scrollTo(0, 0);
  };

  for (const b of boxes) {
    if (saved[b.name]) b.value = saved[b.name];
    b.addEventListener("input", () => {
      fit(b);
      saved[b.name] = b.value;
      localStorage.setItem(key, JSON.stringify(saved));
    });
  }
  const was = localStorage.getItem(place);
  show(was !== null ? Number(was) : blanks().length ? boxes.indexOf(blanks()[0]) : last);
  next.addEventListener("click", () => go(at + 1));
  back.addEventListener("click", () => go(at - 1));
  form.addEventListener("enter", e => { if (at < last) { e.preventDefault(); go(at + 1); } });   // enter.js; on the last one it hands in
  form.addEventListener("submit", e => {
    const left = blanks();
    if (!confirm(left.length ? `Hand it in with ${left.length} left blank?` : "Hand it in?")) {
      e.preventDefault();
      if (left.length) go(boxes.indexOf(left[0]));
      return;
    }
    localStorage.removeItem(key);
    localStorage.removeItem(place);
  });
});
