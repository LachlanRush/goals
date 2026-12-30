// The session: the learner's answer goes up, the tutor's reply streams back and is drawn as it arrives.
document.addEventListener("DOMContentLoaded", () => {
  const chat = document.getElementById("chat"), form = document.getElementById("say");
  if (!chat || !form) return;
  const box = form.querySelector("textarea"), button = form.querySelector(".send");
  const bottom = () => { if (!feedback.typing()) window.scrollTo(0, Math.max(scrollY, chatEnd())); };   // never back up from the feedback line

  function bubble(who, text) {
    const d = document.createElement("div");
    d.className = "msg " + who;
    const inner = document.createElement("div");
    if (who === "claude") inner.innerHTML = md(text); else inner.innerHTML = typedHtml(text);
    d.appendChild(inner);
    chat.appendChild(d);
    return inner;
  }

  const FAILED = "\u0000", DONE = "\u0001", covered = document.getElementById("covered");   // web.py's ERROR and DONE

  async function send(text) {
    button.disabled = box.disabled = true;
    if (text) {
      bubble("me", text);
      for (const f of document.querySelectorAll(".early")) f.hidden = false;
      window.active?.();
    }
    const out = bubble("claude", "");
    out.innerHTML = '<p class="working">Thinking…</p>';
    const slow = setTimeout(() => {
      if (!got) out.innerHTML = '<p class="working">Waking the model up. It can take a minute or two…</p>';
    }, 8000);
    bottom();
    let got = "";
    try {
      const r = await fetch(form.action, { method: "POST", body: new URLSearchParams({ text }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `error ${r.status}`);
      const reader = r.body.getReader(), dec = new TextDecoder();
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        got += dec.decode(value, { stream: true });
        if (got.includes(FAILED)) continue;
        out.innerHTML = md(got.split(DONE)[0]);
        bottom();
      }
      if (got.includes(FAILED)) throw new Error(got.slice(got.indexOf(FAILED) + 1));
      const [n, of] = (got.split(DONE)[1] || "").split("/").map(Number);
      if (of && n === of) { location.reload(); return; }   // that was the last question: the lesson is done
      if (of && covered) { covered.max = of; covered.value = n; }
    } catch (e) {
      out.parentNode.classList.add("failed");
      out.innerHTML = "";
      const p = document.createElement("p");
      p.textContent = "No reply: " + e.message + " ";
      const again = document.createElement("button");
      again.className = "link"; again.textContent = "Try again";
      again.onclick = () => { out.parentNode.remove(); send(""); };
      p.appendChild(again);
      out.appendChild(p);
      bottom();
    }
    clearTimeout(slow);
    button.disabled = box.disabled = false;
    if (!feedback.typing()) box.focus({ preventScroll: true });
  }

  form.addEventListener("submit", e => {
    e.preventDefault();
    const text = box.value.trim();
    if (!text || button.disabled) return;
    box.value = "";
    fitBox(box);
    send(text);
  });
  if (chat.dataset.start === "1") send("");
  else settle(bottom);
});
