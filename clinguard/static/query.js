"use strict";
/* The Query page: the form, its answer and the report to download. */

const SHIELD = { left: "M200 40 80 82V190C80 272 130 322 200 352Z", right: "M200 40 320 82V190C320 272 270 322 200 352Z" };

function countOrRefused(count) {
  if (count === undefined) {
    return [make("div", "reveal closed", picture("0 0 400 380", {},
      draw("path", { class: "pulse", d: "M200 40 320 82V190C320 272 270 322 200 352 130 322 80 272 80 190V82Z" }),
      draw("path", { class: "half left", d: SHIELD.left }), draw("path", { class: "half right", d: SHIELD.right }),
      draw("path", { class: "bolt", d: "M172 172 228 228M228 172 172 228" })), make("p", "word", "Refused"))];
  }
  const number = make("p", `huge${shown(count).length > 3 ? " long" : ""}`);
  countTo(number, count);
  return [make("div", "reveal", picture("0 0 400 400", {},
    draw("circle", { class: "orbit", cx: 200, cy: 200, r: 188, "stroke-dasharray": "2 12" }),
    draw("circle", { class: "orbit thin", cx: 200, cy: 200, r: 172, "stroke-dasharray": "150 60 20 60" })),
  number, make("p", "under", "patients"))];
}

const form = byId("query-form");
let options = null;
let answered = null; // the filters behind the count on the page, for its report
let latest = 0; // a slow reply to an earlier query must not replace a newer one

function fillSelect(id, items, chosen) {
  const list = chosen && !items.some((item) => item.value === chosen)
    ? [{ value: chosen, label: chosen }, ...items] : items;
  byId(id).replaceChildren(new Option("Any", ""), ...list.map((item) => new Option(item.label, item.value)));
  byId(id).value = chosen ?? "";
}

function startForm() {
  const start = options.default;
  fillSelect("diagnosis", options.diagnoses, start.diagnosis_code);
  fillSelect("drug", options.drugs, start.drug);
  fillSelect("lab", options.labs, start.lab_code);
  byId("cutoff").value = start.lab_above ?? "";
  byId("age").value = start.min_age ?? "";
  byId("timing").value = start.lab_timing;
  formChanged();
}

function chosenLab() {
  const code = byId("lab").value;
  return options.labs.find((lab) => lab.value === code)
    ?? { unit: options.default.lab_unit, unit_label: options.default.lab_unit };
}

/* Age needs a drug, a cutoff needs a lab, and timing needs both. An old result is cleared. */
function formChanged() {
  const drug = byId("drug").value, lab = byId("lab").value;
  byId("age").disabled = !drug;
  byId("cutoff").disabled = !lab;
  byId("timing").disabled = !(drug && lab);
  const unit = lab ? chosenLab().unit_label : "";
  byId("unit").textContent = unit ? `(${unit})` : "";
  for (const id of ["age", "cutoff"]) markField(id, true);
  latest += 1;
  byId("submit").disabled = false;
  offerReport(null);
  byId("result").replaceChildren(make("p", "state", "Not run"));
}

function markField(id, valid) {
  byId(id).setAttribute("aria-invalid", String(!valid));
  byId(`${id}-error`).hidden = valid;
}

/* The filters to send, or null if a field is not valid. The API checks everything again. */
function readForm() {
  const drug = byId("drug").value, lab = byId("lab").value;
  const age = byId("age").value.trim(), cutoff = byId("cutoff").value.trim();
  const ageOk = !drug || age === "" || (/^\d{1,3}$/.test(age) && Number(age) <= options.max_age);
  const cutoffOk = !lab || /^-?\d{1,9}(\.\d{1,6})?$/.test(cutoff);
  markField("age", ageOk);
  markField("cutoff", cutoffOk);
  if (!ageOk || !cutoffOk) {
    byId(cutoffOk ? "age" : "cutoff").focus();
    return null;
  }
  const ask = {};
  if (byId("diagnosis").value) ask.diagnosis_code = byId("diagnosis").value;
  if (drug) ask.drug = drug;
  if (drug && age !== "") ask.min_age = Number(age);
  if (lab) Object.assign(ask, { lab_code: lab, lab_unit: chosenLab().unit, lab_above: Number(cutoff) });
  if (drug && lab) ask.lab_timing = byId("timing").value;
  return ask;
}

async function runQuery(event) {
  event.preventDefault();
  const result = byId("result"), ask = readForm();
  offerReport(null);
  if (!ask) {
    result.replaceChildren(make("p", "state error", "Check the form"));
    return;
  }
  const mine = ++latest;
  byId("submit").disabled = true;
  result.replaceChildren(make("p", "state", "Counting"));
  let content, count;
  try {
    const reply = await fetch("/count", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(ask),
    });
    if (reply.status === 403) content = countOrRefused(undefined);
    else if (reply.status === 422) content = [make("p", "state error", "Check the form")];
    else if (reply.ok) content = countOrRefused(count = (await reply.json()).count);
    else throw new Error(`status ${reply.status}`);
  } catch {
    content = [make("p", "state error", "Unavailable")];
  }
  if (mine !== latest) return;
  byId("submit").disabled = false;
  result.replaceChildren(...content);
  if (count !== undefined) offerReport(ask);
}

/* The button is there only while an answer is on the page. */
function offerReport(ask) {
  answered = ask;
  byId("download").hidden = !ask;
  byId("download").textContent = "Download report";
}

async function downloadReport() {
  const ask = answered, button = byId("download");
  button.disabled = true;
  let label = "Download report";
  try {
    const reply = await fetch("/report", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(ask),
    });
    if (!reply.ok) throw new Error(`status ${reply.status}`);
    const link = make("a"), address = URL.createObjectURL(await reply.blob());
    link.href = address;
    link.download = "clinguard-report.html";
    link.click();
    setTimeout(() => URL.revokeObjectURL(address), 10000);
  } catch {
    label = "Report unavailable";
  }
  button.disabled = false;
  if (ask === answered) button.textContent = label;
}

form.addEventListener("submit", runQuery);
byId("download").addEventListener("click", downloadReport);
form.addEventListener("input", () => { if (options) formChanged(); });
form.addEventListener("reset", (event) => {
  event.preventDefault();
  if (options) startForm();
});
