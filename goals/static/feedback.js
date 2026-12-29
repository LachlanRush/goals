// The feedback box at the end of every page (base.html): what's written goes to goals' own server, which makes it a ticket in
// idle-code. It's kept in this browser until it has arrived. Here too: what the box shares the page with, a page that loads
// itself again and a chat that scrolls to its end.
const feedback = (() => {
  const details = document.querySelector(".feedback details"), form = details.querySelector("form"), box = form.elements.text;
  const button = form.querySelector("button"), sent = details.querySelector(".sent"), label = button.textContent;
  const maybe = form.querySelector(".maybe"), failed = form.querySelector(".failed");
  const KEPT = "feedback:" + location.pathname, MAYBE = "maybe";
  let sending = false, said = "", timer;   // said: why it isn't gone, or MAYBE

  const typing = () => form.contains(document.activeElement);

  function keep() {
    try {
      if (box.value.trim()) sessionStorage.setItem(KEPT, JSON.stringify({ text: box.value, said }));
      else sessionStorage.removeItem(KEPT);
    } catch { /* no room: it's still in the box */ }
  }

  function show(why) {
    said = why;
    maybe.hidden = why !== MAYBE;
    failed.hidden = !why || why === MAYBE;
    failed.textContent = failed.hidden ? "" : why;
  }

  function sign(on) {
    clearTimeout(timer);
    sent.hidden = !on;
    if (on) timer = setTimeout(sign, 6000, false);
  }

  // Whether it went: "" if it did. Only goals' own answer says so; without one, it may have.
  async function send() {
    const offline = !navigator.onLine;
    try {
      const r = await fetch(form.action, { method: "POST", body: new URLSearchParams(new FormData(form)), redirect: "manual" });
      if (r.type === "opaqueredirect" || r.status === 401 || r.status === 403) return "Not sent: you're signed out. Reload the page; your note stays here.";
      const answer = await r.json();
      if (answer.sent) return "";
      if (r.status !== 504 && typeof answer.detail === "string") return `Not sent: ${answer.detail}. Your note is still here.`;
    } catch { if (offline) return "Not sent: no connection. Your note is still here."; }
    return MAYBE;
  }

  form.addEventListener("submit", async e => {
    e.preventDefault();
    if (sending || !box.value.trim()) return;
    sending = button.disabled = box.readOnly = true;
    button.textContent = "Sending…";
    said = MAYBE;
    keep();   // for if the page goes before the answer comes
    show("");
    show(await send());
    sending = button.disabled = box.readOnly = false;
    button.textContent = label;
    if (!said) {
      box.value = "";
      details.open = false;
      sign(true);
    } else form.scrollIntoView({ block: "nearest" });   // the tabs are back: what went wrong, clear of them
    keep();
  });

  box.addEventListener("input", keep);
  details.querySelector("summary").addEventListener("click", e => {
    e.preventDefault();
    details.open = !details.open;
    sign(false);
    if (!details.open) return;
    box.focus();
    form.scrollIntoView({ block: "nearest" });
  });
  addEventListener("resize", () => { if (typing()) form.scrollIntoView({ block: "nearest" }); });   // a phone's keyboard came up: Send too

  try {
    const kept = JSON.parse(sessionStorage.getItem(KEPT));
    if (kept) {
      box.value = kept.text;
      show(kept.said);
      details.open = true;
    }
  } catch { /* nothing kept */ }

  // A page that waits for something loads itself again (reload_in in _macros.html), but not from under a note.
  const again = document.querySelector("meta[name=reload]");
  if (again) setTimeout(function reload() {
    if (sending || typing() || !sent.hidden) setTimeout(reload, 1000);
    else location.reload();
  }, again.content * 1000);

  return { typing };
})();

// Where a chat is scrolled to its end: its composer at the bottom of a phone's screen, with the feedback line below that.
function chatEnd() {
  return (wide.matches ? document.documentElement.scrollHeight : document.querySelector("main").getBoundingClientRect().bottom + scrollY) - innerHeight;
}
