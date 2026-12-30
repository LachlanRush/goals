// A learning goal's parts, in its settings: + adds one, × takes one off. The lessons' own comes with the first and goes with the last, and
// says how many lessons there are instead of the goal's own box.
document.addEventListener("DOMContentLoaded", () => {
  const box = document.querySelector("fieldset.parts");
  if (!box) return;
  const [app, other] = box.querySelectorAll("template"), rows = () => box.querySelectorAll(".part");
  const amount = document.getElementById("amount"), which = () => { amount.hidden = rows().length > 0; };
  const add = t => { app.before(t.content.cloneNode(true)); };
  box.querySelector(".btn").addEventListener("click", () => {
    if (!rows().length) add(app);
    add(other);
    which();
    [...rows()].at(-1).querySelector("[name=part_name]").focus();
  });
  box.addEventListener("click", e => {
    if (!e.target.closest(".off")) return;
    e.target.closest(".part").remove();
    if (rows().length === 1) rows()[0].remove();
    which();
  });
});
