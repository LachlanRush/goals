// How long something takes, for predicting the next one (pace.py): the time between one touch, key, scroll or moment of video and the
// next, on a page that's in view. More than five minutes without any is time away, and isn't counted.
(() => {
  const key = document.currentScript.dataset.key, AWAY = 5 * 60 * 1000;
  let last = document.hidden ? 0 : Date.now(), ms = 0;

  function here() {
    const now = Date.now();
    if (last && now - last < AWAY) ms += now - last;
    last = now;
    if (ms > 30000) send();
  }
  function send() {
    const seconds = Math.round(ms / 1000);
    if (seconds && navigator.sendBeacon("/active", new URLSearchParams({ key, seconds }))) ms = 0;
  }
  for (const e of ["pointerdown", "keydown", "input", "scroll", "wheel", "touchmove"]) addEventListener(e, here, { passive: true, capture: true });
  document.addEventListener("timeupdate", here, true);   // a video playing
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { here(); send(); last = 0; } else last = Date.now();
  });
  addEventListener("pagehide", () => { if (last) here(); send(); last = 0; });
  addEventListener("submit", () => { here(); send(); }, true);   // before what it finishes is logged
  window.active = () => { here(); send(); };
})();
