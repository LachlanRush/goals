// Tasks: one press per form while the model works, and long answers kept in this browser as they're typed.
document.addEventListener("DOMContentLoaded", () => {
  for (const form of document.querySelectorAll("form[data-wait]")) {
    const button = [...form.elements].find(x => x.type === "submit"), label = button.textContent, key = form.dataset.keep;
    const boxes = [...form.querySelectorAll("textarea")];
    if (key) {
      const saved = JSON.parse(localStorage.getItem(key) || "{}");
      for (const b of boxes) {
        if (saved[b.name]) b.value = saved[b.name];
        b.addEventListener("input", () => { saved[b.name] = b.value; localStorage.setItem(key, JSON.stringify(saved)); });
      }
    }
    form.addEventListener("submit", e => {
      if (button.disabled) { e.preventDefault(); return; }
      button.disabled = true;
      button.textContent = form.dataset.wait;
    });
    addEventListener("pageshow", () => { button.disabled = false; button.textContent = label; });
    // Enter sends; Shift+Enter is a new line. A phone's keyboard may only say that a line break is coming. In the news
    // quiz it ticks that question, which folds it up, and sends once all are ticked.
    const ticks = [...form.querySelectorAll(".shut input")];
    const send = b => {
      const tick = b.closest(".q")?.querySelector(".shut input");
      if (tick && b.value.trim()) { b.blur(); tick.checked = true; }
      if (ticks.every(t => t.checked)) form.requestSubmit();
    };
    // One without an answer that's needed opens again when it's sent.
    form.addEventListener("invalid", e => {
      const tick = e.target.closest(".q")?.querySelector(".shut input");
      if (tick) tick.checked = false;
    }, true);
    for (const b of boxes) {
      let shift = false;
      if (form.id === "answer" && !CSS.supports("field-sizing", "content")) {   // a browser that can't grow it by itself
        const fit = () => { b.style.height = "auto"; b.style.height = b.scrollHeight + b.offsetHeight - b.clientHeight + "px"; };
        b.addEventListener("input", fit);
        fit();
      }
      b.addEventListener("keydown", e => {
        shift = e.shiftKey;
        if (e.key !== "Enter" || e.isComposing || shift) return;
        e.preventDefault();
        send(b);
      });
      b.addEventListener("beforeinput", e => {
        if (shift || !["insertLineBreak", "insertParagraph"].includes(e.inputType)) return;
        e.preventDefault();
        send(b);
      });
    }
  }
  // Back to the video from a box: leave the box, or a phone scrolls to it again when the keyboard goes.
  for (const v of document.querySelectorAll("video")) for (const on of ["pointerdown", "play"])
    v.addEventListener(on, () => { if (document.activeElement?.matches("textarea, input")) document.activeElement.blur(); });
  // On a computer a book page opens over this one: Esc, the × or a press beside it closes it. A phone opens the picture, to zoom.
  for (const a of document.querySelectorAll("a.full")) a.addEventListener("click", e => {
    if (!matchMedia("(min-width: 900px)").matches || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    const d = document.createElement("dialog"), img = a.querySelector("img").cloneNode(), x = document.createElement("button");
    d.className = "full";
    img.loading = "eager";
    x.textContent = "×";
    x.ariaLabel = "Close";
    d.append(img, x);
    d.addEventListener("click", e => { if (e.target !== img) d.close(); });
    d.addEventListener("close", () => d.remove());
    document.body.append(d);
    d.showModal();
  });
  // A side question: its answer stays until the next one, or the next sentence.
  let before = "";   // the last question and answer, so the next can be about them
  for (const form of document.querySelectorAll(".side-question form")) form.addEventListener("submit", async e => {
    e.preventDefault();
    const out = form.parentElement.querySelector(".answer"), button = form.querySelector("button"), q = form.elements.text.value;
    if (button.disabled) return;
    button.disabled = true;
    out.innerHTML = '<p class="small muted">…</p>';
    try {
      const r = await fetch(form.action, {method: "POST", body: new URLSearchParams({text: q, before})}), said = await r.text();
      const asked = document.createElement("p");
      asked.className = "small muted";
      asked.textContent = q;
      out.innerHTML = md(said);
      out.prepend(asked);
      if (r.ok) { form.elements.text.value = ""; before = `Question: ${q}\nAnswer: ${said}`; }
    } catch {
      out.textContent = "That didn't work. Try again.";
    }
    button.disabled = false;
  });
  // A finished task no longer needs its kept answers.
  if (!document.querySelector("form[data-keep]")) {
    const id = location.pathname.split("/").pop();
    for (const k of Object.keys(localStorage)) if (k === "write-" + id || k.startsWith(`write-${id}-`) || k.startsWith(`news-${id}-`)) localStorage.removeItem(k);
  }
  const box = document.querySelector("textarea[autofocus]");
  if (box) box.setSelectionRange(box.value.length, box.value.length);
});
