// A Python lesson, one thing on the screen at a time. The code runs in a worker (python-worker.js) in this browser; what's typed, tried and
// passed is kept by the app (python.py), which also decides when a hint or an answer may be seen.
document.addEventListener("DOMContentLoaded", () => {
  const box = document.getElementById("python");
  if (!box) return;
  let L = JSON.parse(document.getElementById("lesson").textContent), step = L.step, looking = L.state === "done";
  const LONGEST = 5000, bar = document.getElementById("covered"), topic = document.querySelector("header h1").textContent;
  const over = x => x.passed || x.answer !== null;
  let checking = null;   // a new lesson's exercises, tried while the idea is being read: nothing else is sent until that's done

  // --- small things ----------------------------------------------------------------------------------------------------

  function el(tag, props = {}, ...inside) {
    const e = Object.assign(document.createElement(tag), props);
    e.append(...inside.filter(x => x !== null && x !== undefined && x !== false));
    return e;
  }
  const text = s => { const d = el("div", { className: "md" }); d.innerHTML = md(s); d.dataset.done = "1"; return d; };
  const code = s => { const d = text("```python\n" + s.replace(/\s+$/, "") + "\n```"); return d; };
  const button = (name, onclick, cls = "") => el("button", { type: "button", className: "btn " + cls, textContent: name, onclick });

  async function post(action, data = {}) {
    if (action !== "tried") await checking;
    const r = await fetch(`/python/${L.id}/${action}`, { method: "POST", body: new URLSearchParams(data), keepalive: action === "save" });
    const got = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(got.detail || `error ${r.status}`);
    if (got.exercises && action !== "save") L = got;   // a save can be answered late, after something that matters more
    return got;
  }

  // --- running it -------------------------------------------------------------------------------------------------------

  let worker, ready, waiting = null, count = 0;
  function start() {
    worker = new Worker(box.dataset.worker, { type: "module" });
    ready = new Promise((yes, no) => {
      worker.onerror = e => no(new Error(e.message || "it didn't load"));
      worker.onmessage = ({ data }) => {
        if (data.ready) yes();
        else if (data.failed) no(new Error(data.failed));
        else if (waiting?.id === data.id) { clearTimeout(waiting.timer); waiting.done(data); waiting = null; }
      };
    });
    ready.catch(() => {});
  }
  let before = Promise.resolve();
  function run(source, tests) {   // one at a time
    const r = before.then(() => runNow(source, tests));
    before = r.catch(() => {});
    return r;
  }
  async function runNow(source, tests = []) {
    await ready.catch(() => { throw new Error("Python didn't load in this browser"); });
    return new Promise(done => {
      const id = ++count;
      waiting = { id, done, timer: setTimeout(() => {   // it's going round in circles: only stopping the worker stops it
        worker.terminate(); waiting = null; start();
        done({ out: "", error: `It ran for ${LONGEST / 1000} seconds without ending, so it was stopped. Look for a loop that never finishes.`, results: [] });
      }, LONGEST) };
      worker.postMessage({ id, code: source, tests });
    });
  }

  // --- the editor -------------------------------------------------------------------------------------------------------

  const KEYS = ["⇥", ":", "(", ")", "[", "]", "{", "}", "\"", "=", "_", "."];
  function editor(value, name, keep) {
    const area = el("textarea", { className: "code", value, spellcheck: false, autocomplete: "off", rows: Math.max(5, value.split("\n").length + 1) });
    for (const [k, v] of [["autocapitalize", "none"], ["autocorrect", "off"], ["aria-label", name], ["wrap", "off"]]) area.setAttribute(k, v);
    let timer;
    const typed = () => {
      area.rows = Math.max(5, area.value.split("\n").length + 1);
      clearTimeout(timer);
      timer = setTimeout(save, 700);
    };
    const save = () => { if (timer) { clearTimeout(timer); timer = null; keep(area.value); } };
    const insert = s => { area.focus(); area.setRangeText(s, area.selectionStart, area.selectionEnd, "end"); typed(); };
    area.addEventListener("input", typed);
    area.addEventListener("keydown", e => {
      if (e.isComposing) return;
      const before = area.value.slice(0, area.selectionStart), line = before.slice(before.lastIndexOf("\n") + 1);
      if (e.key === "Enter" && !e.ctrlKey && !e.metaKey) {   // as far in as the line above, and further after a colon
        e.preventDefault();
        insert("\n" + line.match(/^ */)[0] + (/:\s*$/.test(line) ? "    " : ""));
      } else if (e.key === "Enter") {
        e.preventDefault();
        area.dispatchEvent(new CustomEvent("go"));
      } else if (e.key === "Tab" && !e.shiftKey && area.dataset.left !== "1") {
        e.preventDefault();
        insert("    ");
      } else if (e.key === "Backspace" && area.selectionStart === area.selectionEnd && /^( {4})+$/.test(line)) {
        e.preventDefault();
        area.setSelectionRange(area.selectionStart - 4, area.selectionStart);
        insert("");
      }
      area.dataset.left = e.key === "Escape" ? "1" : "";   // Escape, then Tab, leaves the box
    });
    const keys = el("div", { className: "keys phone" }, ...KEYS.map(k => {
      const b = el("button", { type: "button", textContent: k, onclick: () => insert(k === "⇥" ? "    " : k) });
      if (k === "⇥") b.setAttribute("aria-label", "Indent");
      b.addEventListener("pointerdown", e => e.preventDefault());   // the keyboard stays up
      return b;
    }));
    addEventListener("pagehide", save);
    return { area, view: el("div", { className: "editor" }, area, keys), save, get value() { return area.value; } };
  }

  function output(r) {
    return [r.out && el("pre", { className: "out", textContent: r.out.replace(/\n$/, "") }), r.error && el("p", { className: "warned", textContent: r.error }),
      !r.out && !r.error && !r.results.length && el("p", { className: "muted", textContent: "It ran, and printed nothing." })];
  }
  function results(rs) {
    return el("ul", { className: "tests" }, ...rs.map(t => el("li", { className: t.ok ? "ok" : "not" }, el("code", { textContent: t.call }),
      !t.ok && el("dl", {}, el("dt", { textContent: "Should be" }), el("dd", {}, el("code", { textContent: t.want })),
        el("dt", { textContent: "Yours" }), el("dd", {}, el("code", { textContent: t.got }))))));
  }

  // while something is on its way: its button waits, and a failure says so under it
  async function busy(b, out, what, say) {
    const name = b.textContent;
    b.disabled = true;
    if (say) b.textContent = say;
    try { await what(); }
    catch (e) { out.replaceChildren(el("p", { className: "warned", textContent: `That didn't work: ${e.message}` })); }
    b.disabled = false; b.textContent = name;
  }

  function side(i, ed) {
    const out = el("div", { className: "answer" }), input = el("input", { autocomplete: "off", required: true, placeholder: "Ask about this" });
    input.setAttribute("aria-label", "Question");
    const b = el("button", { className: "btn", textContent: "Ask" }), form = el("form", { className: "inline grow" }, input, b);
    input.name = "text";
    form.addEventListener("submit", e => {
      e.preventDefault();
      if (!input.value.trim() || b.disabled) return;
      out.replaceChildren(el("p", { className: "working", textContent: "…" }));
      busy(b, out, async () => {
        const { reply } = await post("ask", { ...(i === null ? {} : { i }), text: input.value, code: ed.value });
        out.replaceChildren(text(reply));
        input.value = "";
      });
    });
    return el("div", { className: "side-question" }, form, out);
  }

  // --- the steps ----------------------------------------------------------------------------------------------------------

  function go(to) {
    step = to;
    if (!looking) post("save", { step }).catch(() => {});
    draw();
    scrollTo(0, 0);
  }
  const back = () => step > 0 && button("← Back", () => go(step - 1));

  function idea() {
    const ed = editor(L.example, "Example", v => { L.example = v; post("save", { code: v }).catch(() => {}); }), out = el("div", { className: "ran" });
    const go1 = button("Run", () => busy(go1, out, async () => out.replaceChildren(...output(await run(ed.value)).filter(Boolean)), "Running…"));
    ed.area.addEventListener("go", () => go1.click());
    const on = button(L.exercises.some(over) ? "Next →" : "Start the exercises →", async () => {
      if (checking) {
        on.disabled = true; on.textContent = "Getting the exercises ready…";
        try { await checking; } catch (e) { without(e); return; }
      }
      go(1);
    }, "primary");
    return [
      el("section", { className: "next" }, text(L.explain), side(null, ed)),
      el("section", {}, el("p", { className: "label", textContent: "Run it, then change something" }), ed.view, el("div", { className: "actions" }, go1), out,
        el("div", { className: "actions on" }, on)),
    ];
  }

  function exercise(i) {
    const x = L.exercises[i], ed = editor(x.code ?? x.starter, "Your code", v => { L.exercises[i].code = v; post("save", { i, code: v }).catch(() => {}); });
    const out = el("div", { className: "ran" }), help = el("div", { className: "hints" }), end = el("div");
    const show = r => out.replaceChildren(...output(r).filter(Boolean), ...(r.results.length ? [results(r.results)] : []));

    const runs = button("Run", () => busy(runs, out, async () => show(await run(ed.value)), "Running…"));
    const checks = button("Check", () => busy(checks, out, async () => {
      ed.save();
      let passed;
      if (await ready.then(() => true, () => false)) {
        const r = await run(ed.value, x.tests);
        passed = !r.error && r.results.length > 0 && r.results.every(t => t.ok);
        show(r);
      } else {
        const r = await post("read", { i, code: ed.value });
        passed = r.passes;
        out.replaceChildren(passed ? "" : text(r.reply));
      }
      await post("checked", { i, code: ed.value, ...(passed ? { passed: 1 } : {}) });
      rest();
    }, "Checking…"), "primary");
    ed.area.addEventListener("go", () => checks.click());

    function rest() {
      const now = L.exercises[i];
      progress();
      checks.classList.toggle("primary", !over(now));   // then what's next is
      help.replaceChildren(...now.hints.map((h, n) => el("div", { className: "hint" }, el("p", { className: "label", textContent: `Hint ${n + 1}` }), text(h))));
      if (now.answer !== null) help.append(el("p", { className: "label", textContent: "One way to write it" }), code(now.answer));
      const ask = el("div", { className: "actions" });
      if (!over(now) && !looking) {
        if (now.more) { const b = button(now.hints.length ? "Another hint" : "Hint", () => busy(b, end, async () => { await post("hint", { i }); rest(); })); ask.append(b); }
        if (now.tries) { const b = button("Show the answer", () => busy(b, end, async () => { await post("answer", { i }); rest(); })); ask.append(b); }
      }
      if (ask.children.length) help.append(ask);
      if (!over(now) && !looking) { end.replaceChildren(); return; }
      const last = i === L.exercises.length - 1, next = button(last ? (looking ? "Back to the start" : "Finish") : "Next →", () => {
        if (!last) return go(step + 1);
        if (looking) return go(0);
        busy(next, note, async () => {
          window.active?.();
          await post("finish");
          location.reload();
        });
      }, "primary"), note = el("div");
      const say = now.say && el("form", { className: "stack how" });
      if (say) {
        const area = el("textarea", { name: "text", rows: 2, required: true, value: now.said });
        area.setAttribute("aria-label", now.say);
        const send = el("button", { className: "btn", textContent: "Send" }), reply = el("div", { className: "answer" }, now.reply ? text(now.reply) : "");
        say.append(text(now.say), area, el("div", { className: "actions" }, !looking && send), reply);
        if (looking) area.readOnly = true;
        say.addEventListener("submit", e => {
          e.preventDefault();
          if (!area.value.trim() || send.disabled) return;
          const said = area.value;
          next.disabled = false;
          reply.replaceChildren(el("p", { className: "working", textContent: "…" }));
          busy(send, reply, async () => { await post("say", { i, text: said }); reply.replaceChildren(text(L.exercises[i].reply)); });
        });
        next.disabled = !now.said && !looking;
      }
      end.replaceChildren(...[now.passed && el("p", { className: "ok", textContent: "Solved" }),
        !now.passed && el("p", { className: "muted", textContent: "This one comes back in a later lesson." }), say || "", el("div", { className: "actions on" }, next), note].filter(Boolean));
    }
    rest();
    return [
      el("section", { className: "next" }, el("p", { className: "label", textContent: `${x.again ? "Again" : "Exercise"} · ${i + 1} of ${L.exercises.length}` }), text(x.prompt), help,
        !looking && side(i, ed)),
      el("section", {}, ed.view, el("div", { className: "actions" }, checks, runs, back()), out, end),
    ];
  }

  function finished() {
    const helped = L.exercises.filter(x => x.answer !== null).length, n = L.exercises.length;
    return [el("section", { className: "next quiet" }, el("h2", { textContent: "Lesson done" }),
      el("p", { textContent: helped ? `You solved ${n - helped} of ${n}. ${helped === 1 ? "The other one comes" : "The others come"} back in a later lesson.` : `You solved all ${n} yourself.` }),
      el("div", { className: "actions" }, el("a", { className: "btn primary", href: box.dataset.next, textContent: box.dataset.nextName }),
        button("Look back", () => { seen = true; go(0); })))];
  }

  let seen = false;
  function progress() {
    if (bar) { bar.max = L.exercises.length + 1; bar.value = Math.max(step > 0 ? 1 : 0, 0) + L.exercises.filter(over).length; }
  }
  function draw() {
    box.className = "python" + (looking && !seen ? " over" : "");
    box.replaceChildren(...(looking && !seen ? finished() : step === 0 ? idea() : exercise(step - 1)));
    progress();
  }

  // --- as a new one begins: do Claude's own answers work? ------------------------------------------------------------------

  async function prepare() {
    await ready;
    const answers = await (await fetch(`/python/${L.id}/answers`)).json(), bad = [];
    for (const [i, a] of answers.entries()) {
      const r = await run(a.code, a.tests);
      if (r.error || r.broken || !r.results.length || !r.results.every(t => t.ok)) bad.push(i);
    }
    await tried(bad.join(","));
  }
  async function tried(bad) {
    const was = L, got = await post("tried", { bad });
    if (got.again) { location.replace(got.again); return new Promise(() => {}); }
    L.example = was.example;   // changed while they waited: its save comes after this
    checking = null;
    progress();
  }
  function without(e) {
    const why = el("p", { className: "warned", textContent: `Python couldn't start in this browser: ${e.message}` }), note = el("div");
    const anyway = button("Go on without it", () => busy(anyway, note, async () => { await tried(""); go(1); }));
    box.replaceChildren(el("section", { className: "next" }, why, el("p", { className: "muted", textContent: "Without it you can't run code, but Claude can check it by reading it." }),
      el("div", { className: "actions" }, button("Try again", () => location.reload(), "primary"), anyway), note));
  }

  start();
  if (L.state === "new") { checking = prepare(); checking.catch(() => {}); }
  draw();
});
