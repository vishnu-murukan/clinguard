"use strict";
/* Every value is added as text, never as HTML. Patient counts come only from the guarded API. */

const byId = (id) => document.getElementById(id);
const PAGES = { overview: "Overview", query: "Query", quality: "Data Quality", privacy: "Privacy" };

// --- Building blocks ------------------------------------------------------

function make(tag, className, ...content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...content); // strings become text nodes
  return node;
}

function shown(value) {
  if (typeof value === "number") return value.toLocaleString("en-US");
  const text = String(value);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/* The API hides small row counts as words. Adding up the rest would give them away. */
function total(values) {
  return values.every((value) => typeof value === "number")
    ? values.reduce((sum, value) => sum + value, 0) : "Hidden";
}

function badge(word, kind = "") {
  return make("span", `badge ${kind}`, word);
}

function card(label, value, className = "") {
  return make("dl", `card ${className}`, make("dt", "", label), make("dd", "", value));
}

function table(titleId, heads, rows) {
  const isNumber = heads.map((head) => head.number);
  const headRow = make("tr", "", ...heads.map((head) => {
    const cell = make("th", head.number ? "number" : "", head.name);
    cell.scope = "col";
    return cell;
  }));
  const body = rows.map((row) => make("tr", "", ...row.map((value, n) => {
    const cell = make(n ? "td" : "th", isNumber[n] ? "number" : "", value);
    if (!n) cell.scope = "row";
    return cell;
  })));
  const node = make("table", "", make("thead", "", headRow), make("tbody", "", ...body));
  node.setAttribute("aria-labelledby", titleId);
  const box = make("div", "scroll", node);
  box.tabIndex = 0; // so a wide table can be scrolled with the keyboard
  box.setAttribute("role", "region");
  box.setAttribute("aria-labelledby", titleId);
  return box;
}

function bar(share) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true"); // the label and count beside it say the same
  for (const [name, width] of [["track", 100], ["bar", share * 100]]) {
    const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    rect.setAttribute("class", name);
    rect.setAttribute("width", `${width}%`);
    rect.setAttribute("height", "100%");
    rect.setAttribute("rx", "3");
    svg.append(rect);
  }
  return svg;
}

// --- Talking to the API ---------------------------------------------------

async function get(path) {
  const reply = await fetch(path);
  if (!reply.ok) throw new Error(`status ${reply.status}`);
  return reply.json();
}

/* Shows Loading, then the result, or Unavailable with a Retry button. */
async function fill(ids, load, draw) {
  const boxes = ids.map(byId);
  boxes.forEach((box) => box.replaceChildren(make("p", "state", "Loading")));
  try {
    draw(await load(), ...boxes);
  } catch {
    boxes.forEach((box) => {
      const retry = make("button", "plain", "Retry");
      retry.type = "button";
      retry.addEventListener("click", () => fill(ids, load, draw));
      box.replaceChildren(make("div", "state error", "Unavailable", retry));
    });
  }
}

// --- Overview -------------------------------------------------------------

function drawRowCards({ files }, box) {
  const sum = (key) => shown(total(Object.values(files).map((file) => file[key])));
  box.replaceChildren(card("Rows in", sum("rows_in")), card("Rows kept", sum("kept")),
    card("Quarantined", sum("quarantined")), card("Duplicates removed", sum("duplicates_removed")));
}

function countOrRefused(count) {
  return count === undefined
    ? [make("p", "huge word", "Refused")]
    : [make("p", "huge", shown(count)), make("p", "under", "patients")];
}

function drawAnswer([answer, options], answerBox, funnelBox) {
  answerBox.replaceChildren(...countOrRefused(answer.count));
  const everyone = answer.funnel[0].count;
  funnelBox.replaceChildren(make("ol", "funnel", ...answer.funnel.map((step, n) => {
    const label = options.funnel[n] ?? step.step;
    if (step.hidden) return make("li", "", label, make("strong", "", "Hidden"));
    return make("li", "", label, make("strong", "", shown(step.count)), bar(everyone ? step.count / everyone : 0));
  })));
}

function drawChecks(status, box) {
  const shift = { true: ["On", "good"], false: ["Off", "bad"] }[status.dates_shifted] ?? ["Unknown", "warn"];
  box.replaceChildren(
    card("SQL and pandas", status.pandas_match ? badge("Match", "good") : badge("Different", "bad"), "check"),
    card("Leak scan", status.leaks === 0 ? badge("Passed", "good") : badge("Failed", "bad"), "check"),
    card("Date shift", badge(...shift), "check"));
}

// --- Query ----------------------------------------------------------------

const form = byId("query-form");
let options = null;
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
  if (!ask) {
    result.replaceChildren(make("p", "state error", "Check the form"));
    return;
  }
  const mine = ++latest;
  byId("submit").disabled = true;
  result.replaceChildren(make("p", "state", "Counting"));
  let content;
  try {
    const reply = await fetch("/count", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(ask),
    });
    if (reply.status === 403) content = countOrRefused(undefined);
    else if (reply.status === 422) content = [make("p", "state error", "Check the form")];
    else if (reply.ok) content = countOrRefused((await reply.json()).count);
    else throw new Error(`status ${reply.status}`);
  } catch {
    content = [make("p", "state error", "Unavailable")];
  }
  if (mine !== latest) return;
  byId("submit").disabled = false;
  result.replaceChildren(...content);
}

// --- Data Quality ---------------------------------------------------------

const SEVERITY = { critical: "bad", high: "warn", medium: "warn", low: "" };

function drawQuality([quality, names], filesBox, rulesBox) {
  const number = (name) => ({ name, number: true });
  filesBox.replaceChildren(table("files-title",
    [{ name: "File" }, number("Rows in"), number("Kept"), number("Rejected"), number("Quarantined"), number("Duplicates")],
    Object.entries(quality.files).map(([file, rows]) => [shown(file),
      ...["rows_in", "kept", "rejected", "quarantined", "duplicates_removed"].map((key) => shown(rows[key]))])));
  rulesBox.replaceChildren(table("rules-title",
    [{ name: "Rule" }, { name: "Severity" }, { name: "Action" }, number("Rows")],
    quality.rules.map((rule) => [names.rules[rule.rule] ?? rule.rule,
      badge(shown(rule.severity), SEVERITY[rule.severity]), shown(rule.action),
      shown(total(Object.values(rule.rows)))])));
}

// --- Privacy --------------------------------------------------------------

function drawPrivacy(status, cards, box) {
  const attacks = status.attacks;
  const blocked = attacks && attacks.filter((attack) => !attack.guard_on).length;
  cards.replaceChildren(card("Leaks found", shown(status.leaks)), card("Minimum count", shown(status.minimum_count)),
    card("Attacks blocked", attacks ? `${blocked} of ${attacks.length}` : "Not run"));
  if (!attacks) {
    box.replaceChildren(make("div", "state", "Not run", make("code", "", "python -m clinguard attack --data FOLDER")));
    return;
  }
  const outcome = (gotThrough) => (gotThrough ? "Got through" : "Stopped");
  box.replaceChildren(table("attacks-title",
    [{ name: "Attack" }, { name: "Guard off" }, { name: "Guard on" }, { name: "Result" }],
    attacks.map((attack) => [attack.attack, outcome(attack.guard_off), outcome(attack.guard_on),
      attack.guard_on ? badge("Got through", "bad strong") : badge("Blocked", "good")])));
}

// --- Pages ----------------------------------------------------------------

const quality = () => get("/quality");
const status = () => get("/dashboard/status");
const names = () => get("/dashboard/options");

const LOAD = {
  overview() {
    fill(["row-cards"], quality, drawRowCards);
    fill(["answer", "funnel"], () => Promise.all([get("/research-question"), names()]), drawAnswer);
    fill(["checks"], status, drawChecks);
  },
  query() {
    byId("submit").disabled = true;
    fill(["result"], names, (found) => {
      options = found;
      startForm();
    });
  },
  quality() { fill(["files", "rules"], () => Promise.all([quality(), names()]), drawQuality); },
  privacy() { fill(["privacy-cards", "attacks"], status, drawPrivacy); },
};
const opened = new Set();

function openPage(moveFocus) {
  const asked = location.hash.slice(1);
  const page = Object.hasOwn(PAGES, asked) ? asked : "overview";
  for (const id of Object.keys(PAGES)) byId(id).hidden = id !== page;
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === `#${page}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  document.title = `${PAGES[page]} - ClinGuard`;
  if (moveFocus) byId(`${page}-title`).focus();
  if (!opened.has(page)) {
    opened.add(page);
    LOAD[page]();
  }
}

form.addEventListener("submit", runQuery);
form.addEventListener("input", () => { if (options) formChanged(); });
form.addEventListener("reset", (event) => {
  event.preventDefault();
  if (options) startForm();
});
window.addEventListener("hashchange", () => openPage(true));
openPage(false);
