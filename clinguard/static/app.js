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

function card(label, value, className = "", kind = "card") {
  return make("dl", `${kind} ${className}`, make("dt", "", label), make("dd", "", value));
}

function draw(tag, attributes, ...content) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  node.append(...content);
  return node;
}

/* Every picture repeats what the words beside it say, so screen readers skip it. */
function picture(box, attributes, ...content) {
  return draw("svg", { viewBox: box, "aria-hidden": "true", ...attributes }, ...content);
}

function bar(share) {
  const row = { height: "100%", rx: 3 };
  return picture("0 0 100 8", { preserveAspectRatio: "none" },
    draw("rect", { ...row, class: "track", width: 100 }), draw("rect", { ...row, class: "bar", width: share * 100 }));
}

// --- Motion ---------------------------------------------------------------

const lessMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

/* Counts a number up or down to its real value. Words are shown as they are. */
function countTo(node, value, from = 0, length = 900) {
  const run = (node.countRun = (node.countRun ?? 0) + 1); // a newer count replaces an older one
  if (typeof value !== "number" || lessMotion.matches || from === value) {
    node.textContent = shown(value);
    return;
  }
  const start = performance.now();
  const tick = (now) => {
    if (node.countRun !== run) return;
    const share = Math.min(1, Math.max(0, now - start) / length);
    node.textContent = shown(Math.round(from + (value - from) * (1 - (1 - share) ** 3)));
    if (share < 1) requestAnimationFrame(tick);
  };
  node.textContent = shown(from);
  requestAnimationFrame(tick);
}

function numberCard(label, value) {
  const node = card(label, "", "glass");
  countTo(node.lastChild, value);
  return node;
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

// --- Query ----------------------------------------------------------------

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

// --- Data Quality ---------------------------------------------------------

const SEVERITY = { critical: "bad", high: "warn", medium: "warn", low: "" };
const ENDS = [["Kept", "kept"], ["Quarantined", "quarantined"], ["Duplicates", "duplicates_removed"], ["Rejected", "rejected"]];

/* Line width follows the number of rows, but never drops below 2 pixels, or small flows would vanish. */
function drawFlow(files) {
  const all = Object.entries(files);
  const most = Math.max(...all.map(([, rows]) => (typeof rows.rows_in === "number" ? rows.rows_in : 0)), 1);
  const height = (n, rows) => ((n + 0.5) / rows) * 100;
  const lines = [];
  all.forEach(([, rows], from) => ENDS.forEach(([, key], to) => {
    if (rows[key] === 0) return;
    const width = typeof rows[key] === "number" ? Math.max(2, (rows[key] / most) * 42) : 2;
    const d = `M0 ${height(from, all.length)}C50 ${height(from, all.length)} 50 ${height(to, 4)} 100 ${height(to, 4)}`;
    lines.push(draw("path", { class: `stream ${key.split("_")[0]}`, d, "stroke-width": width }), draw("path", { class: "spark", d }));
  }));
  const inputs = make("div", "column", ...all.map(([file, rows]) => node(shown(file), rows.rows_in)));
  const ends = make("div", "column", ...ENDS.map(([label, key]) =>
    node(label, total(all.map(([, rows]) => rows[key])), key.split("_")[0])));
  return make("div", "flow", inputs, picture("0 0 100 100", { preserveAspectRatio: "none" }, ...lines), ends);
}

function node(label, value, className = "") {
  const box = card(label, "", className, "node");
  countTo(box.lastChild, value);
  return box;
}

/* The picture shows totals. This table gives screen readers the number behind every line. */
function spokenTable(files) {
  const row = (tag, cells) => make("tr", "", ...cells.map((cell) => make(tag, "", shown(cell))));
  return make("div", "spoken", make("table", "", make("thead", "", row("th", ["File", "Rows in", ...ENDS.map(([label]) => label)])),
    make("tbody", "", ...Object.entries(files).map(([file, rows]) =>
      row("td", [file, rows.rows_in, ...ENDS.map(([, key]) => rows[key])])))));
}

function drawQuality([quality, names], flowBox, rulesBox) {
  flowBox.replaceChildren(drawFlow(quality.files), spokenTable(quality.files));
  const rules = quality.rules.map((rule) => ({ ...rule, sum: total(Object.values(rule.rows)) }));
  const size = (n) => (typeof n === "number" ? Math.log10(n + 1) : 0); // from 70 to 1.8 million needs a log scale
  const most = Math.max(...rules.map((rule) => size(rule.sum)), 1);
  const list = make("ol", "rules", ...rules.map((rule) => make("li", "", make("span", "", names.rules[rule.rule] ?? rule.rule),
    badge(shown(rule.severity), SEVERITY[rule.severity]), bar(size(rule.sum) / most), make("strong", "", shown(rule.sum)))));
  list.style.setProperty("--rows", Math.ceil(rules.length / 2));
  list.setAttribute("aria-labelledby", "rules-title");
  rulesBox.replaceChildren(list);
}

// --- Privacy --------------------------------------------------------------

const outcome = (gotThrough) => (gotThrough ? "Got through" : "Stopped");

/* The still picture is the real result. Playing it only adds the movement that leads there. */
function attackCard(attack, n) {
  const through = attack.guard_on, end = through ? 282 : 128;
  const scene = picture("0 0 320 110", {},
    draw("line", { class: "lane", x1: 26, y1: 55, x2: 294, y2: 55 }),
    ...[[294, 55], [304, 42], [304, 68], [312, 55]].map(([cx, cy]) => draw("circle", { class: "goal", cx, cy, r: 4 })),
    draw("line", { class: "trail", x1: 26, y1: 55, x2: end, y2: 55, pathLength: 1 }),
    draw("path", { class: "wall", d: "M170 10 206 23V55C206 80 191 94 170 102 149 94 134 80 134 55V23Z" }),
    ...(through ? [draw("line", { class: "trail", x1: 26, y1: 55, x2: end, y2: 55, pathLength: 1 })]
      : [draw("circle", { class: "ripple", cx: 134, cy: 55, r: 16 })]),
    draw("circle", { class: "shot", cx: end, cy: 55, r: 6 }));
  const box = make("li", `attack glass ${through ? "through" : "blocked"}`,
    make("div", "top", make("h3", "", attack.attack), through ? badge("Got through", "strong") : badge("Blocked", "good")),
    scene, make("dl", "outcomes", make("div", "", make("dt", "", "Guard off"), make("dd", "", outcome(attack.guard_off))),
      make("div", "", make("dt", "", "Guard on"), make("dd", "", outcome(attack.guard_on)))));
  box.style.setProperty("--wait", `${0.3 + n * 0.55}s`);
  return box;
}

function playAttacks() {
  const list = document.querySelector(".attacks");
  list.classList.remove("play");
  void list.offsetWidth; // makes the browser start the animations again
  list.classList.add("play");
}

function drawPrivacy(status, cards, box) {
  const attacks = status.attacks;
  const blocked = attacks && attacks.filter((attack) => !attack.guard_on).length;
  cards.replaceChildren(numberCard("Leaks found", status.leaks), numberCard("Minimum count", status.minimum_count),
    card("Attacks blocked", attacks ? `${blocked} of ${attacks.length}` : "Not run", "glass"));
  byId("play-attacks").hidden = !attacks || lessMotion.matches;
  if (!attacks) {
    box.replaceChildren(make("div", "state glass", "Not run", make("code", "", "python -m clinguard attack --data FOLDER")));
    return;
  }
  box.replaceChildren(make("ol", "attacks", ...attacks.map(attackCard)));
  playAttacks();
}

// --- Pages ----------------------------------------------------------------

const quality = () => get("/quality");
const status = () => get("/dashboard/status");
const names = () => get("/dashboard/options");

const LOAD = {
  overview() {
    fill(["row-cards"], quality, drawRowCards);
    fill(["field"], () => Promise.all([get("/research-question"), names()]), drawField);
    fill(["checks"], status, drawChecks);
  },
  query() {
    byId("submit").disabled = true;
    fill(["result"], names, (found) => {
      options = found;
      startForm();
    });
  },
  quality() { fill(["flow", "rules"], () => Promise.all([quality(), names()]), drawQuality); },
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
  if (page !== "overview") field?.pause();
  else if (field && !lessMotion.matches) field.run();
  if (!opened.has(page)) {
    opened.add(page);
    LOAD[page]();
  }
}

byId("play-attacks").addEventListener("click", playAttacks);
form.addEventListener("submit", runQuery);
byId("download").addEventListener("click", downloadReport);
form.addEventListener("input", () => { if (options) formChanged(); });
form.addEventListener("reset", (event) => {
  event.preventDefault();
  if (options) startForm();
});
window.addEventListener("hashchange", () => openPage(true));
openPage(false);
