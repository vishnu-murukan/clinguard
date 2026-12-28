"use strict";
/* The Data Quality page: where rows went, and rows by rule. */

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
