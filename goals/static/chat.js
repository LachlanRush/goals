// What every chat shares (the lesson, a project, setting up with Claude): the page scrolls, with the message box at the bottom of the
// window and the feedback line under that.

// Where a chat is scrolled to its end.
function chatEnd() {
  return document.querySelector("main").getBoundingClientRect().bottom + scrollY - innerHeight;
}

// Scrolling there as the page opens: again once the type has loaded, which can make the messages taller.
function settle(scroll) {
  scroll();
  document.fonts.ready.then(scroll);
}

// The message box grows as it fills: by itself (style.css), or here in a browser that can't.
function fitBox(box) {
  if (CSS.supports("field-sizing", "content")) return;
  box.style.height = "auto";
  box.style.height = box.scrollHeight + "px";
}
document.addEventListener("input", e => { if (e.target.matches(".composer textarea")) fitBox(e.target); });

// Setting up with Claude is a plain form, so the page comes again with each message: at the end, or where they had scrolled up to.
// Beside the plan it's the messages that scroll, by themselves.
document.addEventListener("DOMContentLoaded", () => {
  const chat = document.querySelector("[data-plain]");
  if (!chat) return;
  const AWAY = "read-back:" + location.pathname, inside = () => getComputedStyle(chat).overflowY === "auto";
  const [at, end] = [() => inside() ? chat.scrollTop : scrollY, () => inside() ? chat.scrollHeight - chat.clientHeight : chatEnd()];
  const main = document.body.matches(".chatting");
  const again = performance.getEntriesByType("navigation")[0]?.type === "reload", kept = again ? sessionStorage.getItem(AWAY) : null;
  sessionStorage.removeItem(AWAY);
  history.scrollRestoration = main ? "manual" : "auto";
  settle(() => {
    if (inside()) chat.scrollTop = kept ?? end();
    else if (main && !feedback.typing()) scrollTo(0, kept ?? end());
  });
  // only while it waits for a reply: after sending something it's the end that matters
  let sent = false;
  document.addEventListener("submit", () => { sent = true; });
  addEventListener("pagehide", () => { if (!sent && at() < end() - 80) sessionStorage.setItem(AWAY, at()); });
});
