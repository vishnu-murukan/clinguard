"use strict";
/* The Overview page: row cards, the patient field and the check badges. */

let field = null;

function drawRowCards({ files }, box) {
  const sum = (key) => total(Object.values(files).map((file) => file[key]));
  box.replaceChildren(numberCard("Rows in", sum("rows_in")), numberCard("Kept", sum("kept")),
    numberCard("Quarantined", sum("quarantined")), numberCard("Duplicates", sum("duplicates_removed")));
}

/* The funnel as moving dots. The list below holds the same names and counts for everyone. */
function drawField([answer, options], box) {
  const steps = answer.funnel.map((step, n) => ({ label: options.funnel[n] ?? step.step, count: step.hidden ? null : step.count }));
  const canvas = make("canvas"), name = make("p", "step"), number = make("p", "number"), under = make("p", "under", "patients");
  const middle = make("div", "middle", name, number, under);
  const list = make("ol", "funnel", ...steps.map((step) =>
    make("li", "", step.label, make("strong", "", step.count === null ? "Hidden" : shown(step.count)))));
  const run = make("button", "", "Run");
  run.type = "button";
  for (const node of [canvas, middle]) node.setAttribute("aria-hidden", "true");
  box.replaceChildren(canvas, middle, list, run);

  let before = 0;
  const show = (n) => {
    const { label, count } = steps[n], last = n === steps.length - 1;
    const word = count === null ? (last ? "Refused" : "Hidden") : null;
    middle.classList.toggle("final", last);
    number.classList.toggle("word", word !== null);
    name.textContent = label;
    under.hidden = word !== null;
    [...list.children].forEach((item, i) => item.classList.toggle("reached", i <= n));
    countTo(number, word ?? count, word ? 0 : before, 750);
    before = count ?? before;
  };
  field?.pause();
  field = new PatientField(canvas, steps, show);
  const wait = () => {
    box.classList.add("waiting");
    field.wait(lessMotion.matches);
  };
  const start = () => {
    before = 0;
    box.classList.remove("waiting");
    if (lessMotion.matches) field.finish();
    else field.play();
  };
  run.addEventListener("click", start);
  lessMotion.onchange = wait;
  wait();
  if (byId("overview").hidden) field.pause();
}

function drawChecks(status, box) {
  const shift = { true: ["On", "good"], false: ["Off", "bad"] }[status.dates_shifted] ?? ["Unknown", "warn"];
  const check = (label, mark) => card(label, mark, "glass", "check");
  box.replaceChildren(
    check("SQL and pandas", status.pandas_match ? badge("Match", "good") : badge("Different", "bad")),
    check("Leak scan", status.leaks === 0 ? badge("Passed", "good") : badge("Failed", "bad")),
    check("Date shift", badge(...shift)));
}
