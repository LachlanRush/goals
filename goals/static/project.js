// A goal's project: what's sent goes up without leaving the page, and what changes there (Claude's reply, a draft, how a build is
// going) is swapped in. A draft that's being edited is never replaced; its text is saved as it's typed.
const PARTS = ["chat", "going", "decided"], source = {};   // each part as the server last wrote it: taken now, before md.js draws it
for (const id of PARTS) source[id] = document.getElementById(id).innerHTML;
for (const d of document.querySelectorAll(".draft")) source[d.id] = d.outerHTML;

document.addEventListener("DOMContentLoaded", () => {
  const $ = id => document.getElementById(id), say = $("say"), box = say.elements.text;
  const URLS = { page: location.pathname, quiet: location.pathname + "?quiet=1" }, KEPT = "project:" + location.pathname;
  const drafts = root => [...root.querySelectorAll(".draft")];
  const atEnd = () => innerHeight + scrollY > document.documentElement.scrollHeight - 80;
  let timer, loading = 0;

  const typed = form => [...form.querySelectorAll("input, textarea")].map(x => x.value).join("\0");

  function swap(html) {
    const doc = new DOMParser().parseFromString(html, "text/html"), end = atEnd();
    if (!doc.getElementById("live")) return false;
    let news = null;
    for (const id of PARTS) {
      const now = doc.getElementById(id).innerHTML, el = $(id);
      if (now === source[id] || el.contains(document.activeElement) && document.activeElement.matches("input")) continue;
      const open = new Set([...el.querySelectorAll("details[open]")].map(d => d.dataset.key));
      el.innerHTML = source[id] = now;
      for (const d of el.querySelectorAll("details")) d.open = open.has(d.dataset.key);
      renderMd(el);
    }
    const fresh = new Map(drafts(doc).map(d => [d.id, d]));
    for (const old of drafts(document)) if (!fresh.has(old.id)) old.remove();
    for (const [id, d] of fresh) {
      const old = $(id), now = d.outerHTML;
      if (now === source[id]) continue;
      if (old && (old.dataset.typed || old.contains(document.activeElement) && document.activeElement.matches("input, textarea"))) continue;
      source[id] = now;
      if (!old || typed(old) !== typed(d)) news = d;   // new, or written again by Claude
      if (old) old.replaceWith(d); else $("drafts").append(d);
    }
    Object.assign($("live").dataset, doc.getElementById("live").dataset);
    if (news) news.scrollIntoView({ block: "start" });
    else if (end) scrollTo(0, document.documentElement.scrollHeight);
    return true;
  }

  function wait() {   // soon while something is going on, now and then while a build isn't done
    clearTimeout(timer);
    const { busy, waits } = $("live").dataset;
    if (busy === "1") timer = setTimeout(() => load(URLS.quiet), 2500);
    else if (+waits) timer = setTimeout(() => load(URLS.page), 60000);
  }

  async function load(url) {
    const mine = ++loading;
    try {
      const r = await fetch(url), html = await r.text();
      if (r.ok && mine === loading) swap(html);   // not over what was sent since
    } catch { /* offline: next time */ }
    wait();
  }

  async function post(form, button) {
    if (form.dataset.going) return;
    form.dataset.going = "1";
    if (button) button.disabled = true;
    form.querySelector(".failed-post")?.remove();
    clearTimeout(form.saving);
    const text = form === say && box.value;
    let problem = "";
    try {
      const mine = ++loading;
      const r = await fetch(button?.hasAttribute("formaction") ? button.formAction : form.action, { method: "POST", body: new URLSearchParams(new FormData(form)) });
      const html = await r.text();
      if (!r.ok) problem = (() => { try { return String(JSON.parse(html).detail); } catch { return `error ${r.status}`; } })();
      else {
        delete form.dataset.typed;
        delete source[form.id];
        document.activeElement?.blur?.();
        if (form === say && box.value === text) box.value = "";
        if (mine === loading && !swap(html)) location.reload();
        if (form === say) scrollTo(0, document.documentElement.scrollHeight);
      }
    } catch { problem = "no connection"; }
    if (problem) {
      const p = Object.assign(document.createElement("p"), { className: "warned small failed-post", textContent: `That didn't go through: ${problem}. What you typed is still here.` });
      form.append(p);
    }
    delete form.dataset.going;
    if (button) button.disabled = false;
    wait();
  }

  document.addEventListener("submit", e => {
    if (!e.target.closest("#live, #say")) return;
    e.preventDefault();
    if (e.target === say && !box.value.trim()) return;
    post(e.target, e.submitter);
  });

  // a draft's text, saved a moment after it's typed
  function save(form, leaving) {
    clearTimeout(form.saving);
    if (!form.dataset.typed || form.dataset.going) return;
    const at = form.dataset.typed, body = new URLSearchParams(new FormData(form));
    fetch(form.action.replace(/send$/, "save"), { method: "POST", body, keepalive: leaving })
      .then(r => { if (r.ok && form.dataset.typed === at) delete form.dataset.typed; }).catch(() => {});
  }
  document.addEventListener("input", e => {
    const form = e.target.closest(".draft");
    if (!form) return;
    form.dataset.typed = String(+(form.dataset.typed || 0) + 1);
    clearTimeout(form.saving);
    form.saving = setTimeout(() => save(form), 700);
  });
  addEventListener("pagehide", () => {
    for (const d of drafts(document)) save(d, true);
    sessionStorage.setItem(KEPT, box.value);
  });
  box.value ||= sessionStorage.getItem(KEPT) || "";

  // Enter sends where there's a keyboard; on a phone it's a new line, as in what's pasted.
  box.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.isComposing && (e.ctrlKey || e.metaKey || !e.shiftKey && matchMedia("(pointer: fine)").matches)) {
      e.preventDefault(); say.requestSubmit();
    }
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(URLS.page); });   // back from idle-code

  // the milestones' form
  const list = $("milestones"), blank = list.querySelector("template");
  list.querySelector(".more").addEventListener("click", () => {
    blank.before(blank.content.cloneNode(true));
    [...list.querySelectorAll("[name=m_title]")].at(-1).focus();
  });
  list.addEventListener("click", e => {
    const row = e.target.closest(".milestone");
    if (e.target.closest(".gone")) row.remove();
    if (e.target.closest(".up") && row.previousElementSibling) row.previousElementSibling.before(row);
  });

  const first = drafts(document)[0];
  if (first) first.scrollIntoView({ block: "start" }); else scrollTo(0, document.documentElement.scrollHeight);
  wait();
});
