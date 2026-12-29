// Tasks: one press per form while the model works, and answers kept as they're given: in the app (/items/{id}/draft), and in
// this browser for when there's no connection. The newer of the two is shown.
function keepAnswers(form, key) {
  const read = () => Object.fromEntries([...new FormData(form)].filter(([k]) => /^(text|q\d)$/.test(k)));
  let unsent = false, timer;
  const send = async () => {
    clearTimeout(timer);
    if (!unsent) return;
    unsent = false;
    let status = 0;
    try {
      const body = new URLSearchParams({...read(), keep: key, at: Date.now()});
      status = (await fetch(form.action.replace(/\/task\/\w+$/, "/draft"), {method: "POST", body, keepalive: true})).status;
    } catch {}
    if (status === 409 && !form.querySelector(".outdated")) {
      const p = document.createElement("p");
      p.className = "error outdated";
      p.textContent = "This task has changed since you opened the page. Copy what you've typed, then reload.";
      form.prepend(p);
    } else if (status !== 204 && status !== 409) { unsent = true; clearTimeout(timer); timer = setTimeout(send, 10000); }
  };
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(key) || "{}"); } catch {}
  const said = saved.said || saved;   // kept before it had a time: only the boxes
  if (Object.keys(said).length && (saved.at || 1) > Number(form.dataset.at)) {
    for (const b of form.elements) {
      if (!(b.name in said)) continue;
      if (b.type === "radio") b.checked = b.value === said[b.name];
      else b.value = said[b.name];
    }
    unsent = true;
    send();
  }
  form.addEventListener("input", e => {
    if (!e.target.name) return;   // a question's tick
    try { localStorage.setItem(key, JSON.stringify({at: Date.now(), said: read()})); } catch {}
    unsent = true;
    clearTimeout(timer);
    timer = setTimeout(send, 800);
  });
  form.addEventListener("focusout", send);
  addEventListener("pagehide", send);
  document.addEventListener("visibilitychange", () => { if (document.hidden) send(); });
  return () => { unsent = false; clearTimeout(timer); };   // being checked: that sends them too
}

document.addEventListener("DOMContentLoaded", () => {
  for (const form of document.querySelectorAll("form[data-wait]")) {
    const button = [...form.elements].find(x => x.type === "submit"), label = button.textContent, key = form.dataset.keep;
    const boxes = [...form.querySelectorAll("textarea")];
    const sent = key ? keepAnswers(form, key) : () => {};
    form.addEventListener("submit", e => {
      if (button.disabled) { e.preventDefault(); return; }
      sent();
      button.disabled = true;
      button.textContent = form.dataset.wait;
    });
    addEventListener("pageshow", () => { button.disabled = false; button.textContent = label; });
    // Enter sends; Shift+Enter is a new line. A phone's keyboard may only say that a line break is coming. In the news
    // quiz it ticks that question, which folds it up, and sends once all are ticked.
    const ticks = [...form.querySelectorAll(".shut input")];
    // A ticked question goes under the open ones (style.css), so the next one comes up in its place. One that's unticked goes
    // back to its own. The page only scrolls if what's next isn't all on screen.
    const show = tick => {
      const to = tick.checked ? ticks.slice(ticks.indexOf(tick)).find(t => !t.checked) || ticks.find(t => !t.checked) : tick;
      (to?.closest(".q") || button).scrollIntoView({block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"});
    };
    for (const t of ticks) t.addEventListener("change", () => show(t));
    const send = b => {
      const tick = b.closest(".q")?.querySelector(".shut input");
      const answered = tick && b.value.trim();
      if (answered) { b.blur(); tick.checked = true; }
      if (ticks.every(t => t.checked)) form.requestSubmit();
      else if (answered) show(tick);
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
  // Words from earlier news: a word, then its meaning. Right the first time counts towards closing it, wrong starts it over.
  const match = document.querySelector(".match");
  if (match) {
    const [words, meanings] = match.children, form = match.closest("form"), missed = new Set();
    const note = (name, id) => form.append(Object.assign(document.createElement("input"), {type: "hidden", name, value: id}));
    const picked = side => side.querySelector("[aria-pressed=true]");
    match.addEventListener("click", e => {
      const b = e.target.closest("button");
      if (!b) return;
      const was = picked(b.parentElement);
      if (was) was.ariaPressed = "false";
      if (was !== b) b.ariaPressed = "true";
      const word = picked(words), meaning = picked(meanings);
      if (!word || !meaning) return;
      word.ariaPressed = meaning.ariaPressed = "false";
      const id = word.dataset.id;
      if (word.dataset.means !== meaning.textContent) {
        if (!missed.has(id)) note("missed", id);
        missed.add(id);
        for (const x of [word, meaning]) { x.classList.add("wrong"); setTimeout(() => x.classList.remove("wrong"), 700); }
        return;
      }
      if (!missed.has(id)) note("right", id);
      word.disabled = true;
      word.classList.add("right");
      const said = document.createElement("span");
      said.lang = "en";
      said.textContent = meaning.textContent;
      word.append(said);
      meaning.remove();
      if (!words.querySelector("button:not(:disabled)")) meanings.remove();
    });
  }
  // The news: subtitles on or off, remembered in this browser.
  const video = document.querySelector(".screen video"), cc = document.getElementById("subtitles");
  if (cc) {
    const track = video.textTracks[0], sent = document.querySelector("input[name=subtitles]");
    const set = on => {
      track.mode = on ? "showing" : "disabled";
      cc.ariaPressed = on;
      sent.value = on ? "1" : "";
      try { localStorage.setItem("subtitles", on ? "on" : "off"); } catch {}
    };
    let on = true;
    try { on = localStorage.getItem("subtitles") !== "off"; } catch {}
    set(on);
    cc.addEventListener("click", () => set(track.mode !== "showing"));
    video.textTracks.addEventListener("change", () => { if ((track.mode === "showing") !== (cc.ariaPressed === "true")) set(track.mode === "showing"); });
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
  for (const form of document.querySelectorAll(".side-question form")) {
    // The news plays on while they type: it's about what was said when they began.
    const now = () => form.closest(".screen")?.querySelector("video").currentTime || 0;
    let at = null;
    form.elements.text.addEventListener("input", e => { at = e.target.value ? at ?? now() : null; });
    form.addEventListener("submit", async e => {
      e.preventDefault();
      const out = form.parentElement.querySelector(".answer"), button = form.querySelector("button"), q = form.elements.text.value;
      if (button.disabled) return;
      button.disabled = true;
      out.innerHTML = '<p class="small muted">…</p>';
      const more = [["before", form.dataset.before || ""], ["at", at ?? now()]];
      try {
        const r = await fetch(form.action, {method: "POST", body: new URLSearchParams([...new FormData(form), ...more])}), said = await r.text();
        const asked = document.createElement("p");
        asked.className = "small muted";
        asked.textContent = q;
        out.innerHTML = md(said);
        out.prepend(asked);
        if (r.headers.get("X-Kept")) asked.textContent += " · Saved for next time";
        if (r.ok) { form.elements.text.value = ""; at = null; form.dataset.before = `Question: ${q}\nAnswer: ${said}`; }
      } catch {
        out.textContent = "That didn't work. Try again.";
      }
      button.disabled = false;
    });
  }
  // Answers that have been checked needn't be kept. Only then: a page without the form may just be waiting for something.
  if (document.querySelector("[data-checked]")) {
    const id = location.pathname.split("/").pop();
    for (const k of Object.keys(localStorage)) if (k === "write-" + id || k.startsWith(`write-${id}-`) || k.startsWith(`news-${id}-`)) localStorage.removeItem(k);
  }
  const box = document.querySelector("textarea[autofocus]");
  if (box) box.setSelectionRange(box.value.length, box.value.length);
});
