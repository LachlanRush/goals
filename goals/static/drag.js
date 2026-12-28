// Dragging, for the day plan and the week: at once with a mouse, after a short hold by touch so the page still scrolls.
// `on` has lift(drag), over(drag) at each move, drop(drag), clear(drag) however it ends, and maybe tap(el) and busy().
function dragging(selector, on) {
  const HOLD = 300, SLOP = 8;   // ms to lift by touch; px that count as moving
  let drag = null, dragged = false;

  document.addEventListener("pointerdown", e => {
    const el = e.target.closest?.(selector);
    dragged = false;
    if (!el || e.target.closest(".do") || e.button || on.busy?.() || drag) return;
    drag = { el, id: e.pointerId, x: e.clientX, y: e.clientY, up: false };
    if (e.pointerType !== "mouse") drag.timer = setTimeout(lift, HOLD);
  });

  function lift() {
    drag.up = true;
    drag.ghost = document.createElement("div");
    drag.ghost.className = "chip ghost";
    drag.ghost.textContent = drag.el.querySelector(".name").textContent;
    document.body.append(drag.ghost);
    on.lift?.(drag);
    drag.el.classList.add("lifted");
    navigator.vibrate?.(15);
    follow();
    drag.scroll = setInterval(edges, 16);
  }

  // Near the top or bottom of the screen, the page scrolls. On a phone the tabs are the bottom.
  function edges() {
    const tabs = document.querySelector("nav.tabs").getBoundingClientRect(), zone = 44;
    const end = tabs.top > innerHeight / 2 ? tabs.top : innerHeight;
    const by = !drag.moved ? 0 : drag.y < zone ? -6 : drag.y > end - zone ? 6 : 0;
    if (by) { scrollBy(0, by); follow(); }
  }

  function follow() {
    drag.ghost.style.transform = `translate(${drag.x + 14}px, ${drag.y - 46}px)`;
    on.over(drag);
  }

  function stop() {
    clearTimeout(drag.timer);
    clearInterval(drag.scroll);
    drag.ghost?.remove();
    drag.el.classList.remove("lifted");
    on.clear?.(drag);
    drag = null;
  }

  document.addEventListener("pointermove", e => {
    if (!drag || e.pointerId !== drag.id) return;
    const far = Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > (e.pointerType === "mouse" ? 4 : SLOP);
    if (!drag.up) {
      if (!far) return;
      if (e.pointerType !== "mouse") return stop();   // scrolling
      lift();
    } else if (!drag.moved && !far) return;           // held still so far
    Object.assign(drag, { x: e.clientX, y: e.clientY, moved: true });
    follow();
  });

  document.addEventListener("pointerup", e => {
    if (!drag || e.pointerId !== drag.id) return;
    const was = drag;
    stop();
    if (!was.up) return;
    dragged = true;   // the click that follows isn't a tap
    setTimeout(() => { dragged = false; }, 50);
    if (was.moved) on.drop(was);
    else setTimeout(() => on.tap?.(was.el));   // held without moving (or a slow phone): still a tap. Later, as this pointerup closes sheets
  });
  document.addEventListener("click", e => {
    if (dragged) { dragged = false; e.preventDefault(); e.stopPropagation(); }
  }, true);
  document.addEventListener("pointercancel", e => { if (drag && e.pointerId === drag.id) stop(); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && drag) { stop(); dragged = true; } });
  document.addEventListener("touchmove", e => { if (drag?.up) e.preventDefault(); }, { passive: false });
  document.addEventListener("contextmenu", e => { if (e.target.closest?.(selector)) e.preventDefault(); });
}
