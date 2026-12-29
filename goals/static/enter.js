// Enter in a text box, on every page: at a keyboard it sends, as pressing the form's button would, and Shift+Enter is a new line.
// On a phone it's a new line, and the button sends. Ctrl+Enter sends anywhere. A box where every line counts has data-enter="line".
// A form with something else to do first (a test, the news quiz) takes the "enter" event and prevents it.
document.addEventListener("keydown", e => {
  const box = e.target;
  if (e.key !== "Enter" || e.isComposing || e.shiftKey || e.altKey || !box.matches("form textarea")) return;
  if (!e.ctrlKey && !e.metaKey && (box.dataset.enter === "line" || !matchMedia("(pointer: fine)").matches)) return;
  e.preventDefault();
  if (e.repeat || !box.dispatchEvent(new CustomEvent("enter", { bubbles: true, cancelable: true }))) return;
  const button = [...box.form.elements].find(x => x.type === "submit");   // the one Enter presses from a one-line box, too
  if (button && !button.disabled) box.form.requestSubmit(button);
});
